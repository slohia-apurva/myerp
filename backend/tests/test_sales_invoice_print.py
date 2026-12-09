"""The tax invoice print (Sidharth, 2026-12-01, preview mockups/sales/25c): one
page, details as "Label value" in three columns with Reverse Charge, no sales
order, delivery note or packages line, quantities in the stock unit with the
next unit up, each line's batch, expiry and packages under the item, and the
company's bank account and UPI QR beside the totals."""

from decimal import Decimal

import pytest

from core.models import Package
from selling.invoices import _packages, print_data
from selling.models import DeliveryNoteBin, SalesInvoice
from tenancy.context import use_tenant
from tests.test_books_reports import _pdf_text
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_sales_invoices import sent_note
from tests.test_sales_order_print import bank
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def packed(w, note):
    """Each bin of the note sent as numbered cartons PK-000101 on."""
    with use_tenant(w["tenant"]):
        for i, b in enumerate(DeliveryNoteBin.objects.filter(line__note_id=note["id"])):
            for k in range(3):
                seq = 101 + 3 * i + k
                p = Package.objects.create(
                    company_id=w["company"],
                    seq=seq,
                    number=f"PK-{seq:06d}",
                    kind="carton",
                    item=b.line.item,
                    batch=b.batch,
                    location=b.location,
                    qty=Decimal("24"),
                    left_qty=Decimal("0"),
                    voucher_type="test",
                    voucher_id=1,
                    voucher_number="T-1",
                    position=k + 1,
                    of_count=3,
                )
            b.package = p
            b.save(update_fields=["package"])
            # Two more of the run sent in the same bin.
            for extra in Package.objects.filter(seq__in=[seq - 2, seq - 1]):
                DeliveryNoteBin.objects.create(
                    line=b.line, location=b.location, batch=b.batch, package=extra
                )


def test_one_page_invoice(owner, seller, books):  # noqa: F811
    w = books
    call(
        owner,
        "patch",
        f"companies/{w['company']}/",
        {"payment_ledger": bank(w), "upi_id": "apurvam@hdfcbank"},
    )
    note = sent_note(seller, w)
    packed(w, note)
    inv = call(seller, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    with use_tenant(w["tenant"]):
        data = print_data(SalesInvoice.objects.get(pk=inv["id"]))
    labels = [label for label, _ in data["print_meta"]]
    assert labels == [
        "Place of Supply",
        "Reverse Charge",
        "Due Date",
        "Credit Term",
        "Your PO",
        "Salesman",
        "Transport",
        "Vehicle / LR",
        "e-Way Bill",
        "IRN",
    ]
    assert dict(data["print_meta"])["Reverse Charge"] == "No"
    assert data["meta_inline"] and data["payment_beside"] and data["meta_wide"] == ("IRN",)
    line = data["lines"][0]
    # 10 cartons of 24 packets at 2,280 a carton: 240 packets at 95.
    assert (line["qty"], line["unit_name"], line["qty_alt"], line["unit_alt"]) == (
        "240",
        "pkt",
        "10",
        "ctn",
    )
    assert Decimal(line["rate"]) == Decimal("95")
    assert "Batch A-LATE · Exp " in line["description"]
    assert line["description"].endswith("PK-000101 to PK-000103")
    assert dict(data["payment"]["rows"])["Account No"] == "50200012345678"
    for layout in ("invoice", "copies"):
        pdf = seller.get(
            f"/api/v1/sales-invoices/{inv['id']}/pdf/?layout={layout}",
            HTTP_HOST="alpha.localhost",
        )
        assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
        assert "LEDGER POSTING" not in _pdf_text(pdf.content)
    # Our Office Copy adds a page of postings; the party's copy has none
    # (Sidharth, 2026-12-09).
    office = seller.get(
        f"/api/v1/sales-invoices/{inv['id']}/pdf/?layout=office", HTTP_HOST="alpha.localhost"
    )
    text = _pdf_text(office.content)
    assert "Office Copy" in text and "OFFICE COPY · POSTINGS" in text
    assert "LEDGER POSTING" in text and "STOCK ENTRIES" in text and "Delivery Note" in text


def test_package_runs():
    class P:
        def __init__(self, seq):
            self.seq, self.number = seq, f"PK-{seq:06d}"

    assert _packages([P(3), P(1), P(2)]) == "PK-000001 to PK-000003"
    assert _packages([P(1), P(4)]) == "PK-000001, PK-000004"
    assert _packages([P(7)]) == "PK-000007"
