"""The credit note print (Sidharth, 2026-12-01, previews mockups/sales/26b, 26c):
details as "Label value" in three columns with Reverse Charge, quantities in the
stock unit with the next unit up, batch and expiry under a returned item, the
billed and new rate per stock unit for a rate difference, and the boxes
Customer, Issued From and, only when goods come back, Goods Returned To."""

from decimal import Decimal

import pytest

from selling.credit_notes import print_data
from selling.models import CreditNote
from tenancy.context import use_tenant
from tests.test_books_reports import _pdf_text
from tests.test_credit_notes import billed, body
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def made(client, inv, kind, **line):
    note = call(client, "post", f"sales-invoices/{inv['id']}/credit-note/", {"kind": kind}).json()
    lines = [{"id": note["lines"][0]["id"], **line}]
    done = call(client, "patch", f"credit-notes/{note['id']}/", body(note, lines=lines))
    assert done.status_code == 200, done.json()
    return done.json()


def printed(w, note):
    with use_tenant(w["tenant"]):
        return print_data(CreditNote.objects.get(pk=note["id"]))


def test_goods_back_print(seller, books):  # noqa: F811
    w = books
    inv = billed(seller, w)
    note = made(seller, inv, "goods_back", qty="1")
    data = printed(w, note)
    assert [label for label, _ in data["print_meta"]] == [
        "Place of Supply",
        "Reverse Charge",
        "Against Invoice",
        "Type",
        "Reason",
        "Your Ref",
        "IRN",
    ]
    assert dict(data["print_meta"])["Reverse Charge"] == "No"
    assert data["box_titles"] == ("Customer", "Issued From", "Goods Returned To")
    assert data["addresses"]["ship_to"]["title"]
    line = data["lines"][0]
    # 1 carton of 24 packets at 2,280: 24 packets at 95.
    assert (line["qty"], line["unit_name"], line["qty_alt"], line["unit_alt"]) == (
        "24",
        "pkt",
        "1",
        "ctn",
    )
    assert Decimal(line["rate"]) == Decimal("95")
    assert line["description"].startswith("Batch A-LATE · Exp ")
    pdf = seller.get(f"/api/v1/credit-notes/{note['id']}/pdf/", HTTP_HOST="alpha.localhost")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    assert "LEDGER POSTING" not in _pdf_text(pdf.content)
    # Our Office Copy adds a page of postings; the party's copy has none
    # (Sidharth, 2026-12-09).
    office = seller.get(
        f"/api/v1/credit-notes/{note['id']}/pdf/?layout=office", HTTP_HOST="alpha.localhost"
    )
    text = _pdf_text(office.content)
    assert "OFFICE COPY · POSTINGS" in text and "LEDGER POSTING" in text
    assert "STOCK ENTRIES" in text


def test_rate_difference_print(seller, books):  # noqa: F811
    w = books
    inv = billed(seller, w)
    note = made(seller, inv, "rate", new_rate="2196")
    data = printed(w, note)
    assert data["box_titles"] == ("Customer", "Issued From", None)
    assert "ship_to" not in data["addresses"]
    line = data["lines"][0]
    # 10 cartons billed at 2,280 now 2,196: 240 packets, 95 now 91.50, credit 3.50.
    assert (line["qty"], line["unit_name"], Decimal(line["rate"])) == ("240", "pkt", Decimal("3.5"))
    assert line["description"] == "Billed at 95.00, now 91.50 a pkt: credit 3.50 a pkt"
    pdf = seller.get(f"/api/v1/credit-notes/{note['id']}/pdf/", HTTP_HOST="alpha.localhost")
    assert pdf.status_code == 200
