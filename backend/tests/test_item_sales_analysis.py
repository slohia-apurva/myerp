"""Reports › Sales › Item-wise › Item-wise Sales Analysis (Sidharth, 2026-12-16,
previews mockups/item-wise-sales-analysis/1-2): per item the qty net of credit
notes, rates, value, share, customers and top customer, with the invoice lines
behind each line."""

import pytest

from core.models import Company
from tenancy.context import use_tenant
from tests.test_credit_notes import body as note_body
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401  (fixtures)
from tests.test_sales_register import billed

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/item-sales-analysis/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_item_sales_net_of_credit_notes(seller, owner, books):  # noqa: F811
    w = books
    inv = billed(seller, w, salesman=w["ravi"])  # 10 ctn at 2,280
    note = call(seller, "post", f"sales-invoices/{inv['id']}/credit-note/", {"kind": "goods_kept"})
    note = note.json()
    kept = note_body(
        note, reason="destroyed", lines=[{"id": note["lines"][0]["id"], "qty": "1"}], submit=True
    )
    assert call(seller, "patch", f"credit-notes/{note['id']}/", kept).status_code == 200

    got = report(seller, w)
    [row] = got["results"]
    assert (row["qty"], row["returned"], row["value"]) == ("9", "1", "20520.00")
    assert (row["invoices"], row["customers"], row["top_customer"]) == (
        1,
        1,
        "Organic Harvest Foods",
    )
    assert (row["avg"], row["last_rate"], row["share"]) == ("2280.00", "2280.00", "100.0")
    s = got["summary"]
    assert (s["items"], s["value"]) == (1, "20520.00")
    assert s["by_group"][0]["value"] == "20520.00"
    assert got["totals"]["value"] == "20520.00"

    # Without credit notes the full 10 cartons count.
    assert report(seller, w, notes="0")["results"][0]["qty"] == "10"
    # The invoice and credit note lines behind the line, newest first.
    lines = report(seller, w, lines=row["key"])["results"]
    assert {(x["kind"], x["qty"]) for x in lines} == {("invoice", "10"), ("credit_note", "-1")}
    # Filters, grouping, comparing.
    assert report(seller, w, salesman=w["ravi"])["count"] == 1
    assert report(seller, w, salesman="999999")["count"] == 0
    assert report(seller, w, item="nothing-like-it")["count"] == 0
    assert report(seller, w, by="group")["results"][0]["items"] == 1
    assert report(seller, w, compare="last_year")["results"][0]["new"] is True
    assert (
        call(seller, "get", f"companies/{w['company']}/item-sales-analysis/?by=x").status_code
        == 400
    )

    pdf = call(seller, "get", f"companies/{w['company']}/item-sales-analysis/pdf/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    from accounts.models import User
    from core import report_kinds

    with use_tenant(w["tenant"]):
        run = report_kinds.Run(
            User.objects.get(email="owner@x.in"),
            Company.objects.get(pk=w["company"]),
            {},
            None,
            TODAY,
        )
        built = report_kinds.get("item-sales-analysis").build(run)
    assert built.rows == 1 and built.pdf


def test_a_buyer_cannot_see_item_sales(alpha, world):  # noqa: F811
    from tests.test_sales_orders import client_for

    buyer = client_for(alpha, "buyer-only@x.in", "purchase")
    got = call(buyer, "get", f"companies/{world['company']}/item-sales-analysis/")
    assert got.status_code == 403
