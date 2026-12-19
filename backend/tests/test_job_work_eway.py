"""Job work e-way bill (Sidharth, 2026-12-19, preview mockups/job-work-eway/1): the
invoice carries the SAC and our charge; the goods go on the Delivery Challan with
their Delivery HSN and no tax, and get their own e-way bill under that code
(Outward, Supply, Tax Invoice, as made on the portal today), valued at our
charge with its GST."""

import datetime
import json
from unittest import mock

import pytest

from core import gst_portal
from core.models import Item
from selling.models import SalesInvoice
from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_invoices import sales_ledger, sent_note
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def job_work_invoice(client, w, submit=True, sub_type="supply"):
    sales_ledger(w)
    note = sent_note(client, w)
    with use_tenant(w["tenant"]):
        Item.objects.filter(pk=w["tea"]).update(
            item_type=Item.SERVICE,
            hsn="998818",
            delivery_hsn="09024040",
            maintain_stock=True,
            delivery_description="Assam Black Tea, 100 g packs",
        )
    inv = call(client, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    if sub_type:
        picked = call(
            client, "post", f"sales-invoices/{inv['id']}/eway-sub-type/", {"sub_type": sub_type}
        )
        assert picked.status_code == 200, picked.json()
        inv = picked.json()
    if submit:
        done = call(client, "post", f"sales-invoices/{inv['id']}/submit/", {})
        assert done.status_code == 200, done.json()
        inv = done.json()
    return inv, note


def test_invoice_shows_the_goods_on_the_challan(seller, books):  # noqa: F811
    inv, note = job_work_invoice(seller, books)
    box = inv["job_work"]
    assert box["needed"] is True and box["sub_type"] == "supply"
    assert box["doc_type"] == "Tax Invoice"
    assert [c["number"] for c in box["challans"]] == [note["number"]]
    line = box["lines"][0]
    assert line["hsn"] == "09024040"
    # The goods' name: the item's Delivery Description.
    assert line["item_name"] == "Assam Black Tea, 100 g packs"
    # Our charge only: the invoice line's taxable value, no tax.
    assert line["value"] == inv["lines"][0]["taxable"] == box["total"]


def test_goods_invoice_has_no_job_work_box(seller, books):  # noqa: F811
    sales_ledger(books)
    note = sent_note(seller, books)
    inv = call(seller, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    assert inv["job_work"] is None


def test_eway_bill_file_for_the_portal(seller, books):  # noqa: F811
    inv, note = job_work_invoice(seller, books)
    got = seller.get(f"/api/v1/sales-invoices/{inv['id']}/eway-json/", HTTP_HOST="alpha.localhost")
    assert got.status_code == 200, got.content
    data = json.loads(got.content)
    assert data["version"] and len(data["billLists"]) == 1
    bill = data["billLists"][0]
    assert (bill["supplyType"], bill["subSupplyType"], bill["docType"]) == ("O", 1, "INV")
    assert bill["docNo"] == inv["number"]
    assert bill["transType"] in (1, 2, 3, 4) and "transactionType" not in bill
    assert bill["userGstin"] == bill["fromGstin"]
    line = inv["lines"][0]
    taxable = float(line["taxable"])
    assert bill["totalValue"] == taxable
    taxes = (bill["cgstValue"], bill["sgstValue"], bill["igstValue"])
    assert taxes == (float(line["cgst"]), float(line["sgst"]), float(line["igst"]))
    assert bill["totInvValue"] == float(line["amount"])
    row = bill["itemList"][0]
    assert (row["hsnCode"], row["taxableAmount"]) == ("09024040", taxable)
    assert row["productName"] == "Assam Black Tea, 100 g packs"
    rate = float(line["gst_rate"])
    assert row["igstRate"] + row["cgstRate"] + row["sgstRate"] == rate
    assert "cessNonAdvol" in row


def test_eway_bill_file_needs_submit_and_job_work(seller, books):  # noqa: F811
    inv, _note = job_work_invoice(seller, books, submit=False)
    url = f"/api/v1/sales-invoices/{inv['id']}/eway-json/"
    assert seller.get(url, HTTP_HOST="alpha.localhost").status_code == 400


def test_challan_print_shows_nil_tax(seller, books):  # noqa: F811
    _inv, note = job_work_invoice(seller, books)
    got = seller.get(
        f"/api/v1/delivery-notes/{note['id']}/pdf/?layout=challan", HTTP_HOST="alpha.localhost"
    )
    assert got.status_code == 200
    shown = call(seller, "get", f"delivery-notes/{note['id']}/").json()
    assert shown["lines"][0]["job_work"] is True


def test_make_eway_bill_through_the_portal(seller, books):  # noqa: F811
    inv, _note = job_work_invoice(seller, books)
    facts = {
        "eway_bill_no": "331009876543",
        "eway_bill_date": datetime.datetime(2026, 12, 19, 11, 40, tzinfo=gst_portal.IST),
        "eway_valid_until": datetime.datetime(2026, 12, 20, 23, 59, tzinfo=gst_portal.IST),
    }
    sent = {}

    def make(login, body):
        sent.update(body)
        return facts

    with (
        mock.patch("selling.einvoice_api._login", return_value=object()),
        mock.patch.object(gst_portal, "make_eway", side_effect=make),
        mock.patch("selling.einvoice_api._pdfs", return_value=""),
    ):
        got = call(seller, "post", f"sales-invoices/{inv['id']}/portal/make-eway/", {})
    assert got.status_code == 200, got.json()
    assert got.json()["eway_bill_no"] == "331009876543"
    assert sent["transactionType"] in (1, 2, 3, 4) and sent["subSupplyType"] == 1
    with use_tenant(books["tenant"]):
        assert SalesInvoice.objects.get(pk=inv["id"]).eway_bill_no == "331009876543"
    again = call(seller, "post", f"sales-invoices/{inv['id']}/portal/make-eway/", {})
    assert again.status_code == 400


def test_status_report_counts_job_work_as_needing_an_eway_bill(seller, books):  # noqa: F811
    from selling.einvoice_status import NEEDED, UNDER, facts

    inv, _note = job_work_invoice(seller, books)
    with use_tenant(books["tenant"]):
        company = SalesInvoice.objects.get(pk=inv["id"]).company
        day = SalesInvoice.objects.get(pk=inv["id"]).invoice_date
        rows = facts(company, day, day, {}, datetime.datetime.now(gst_portal.IST))
    mine = [r for r in rows if r["kind"] == "invoice" and r["id"] == inv["id"]]
    assert mine and mine[0]["eway"] in (NEEDED, UNDER)


def test_sub_type_needed_for_submit_and_fixed_after(seller, books):  # noqa: F811
    """Blank to start; Submit refused until it is picked; fixed after Submit."""
    inv, _note = job_work_invoice(seller, books, submit=False, sub_type="")
    assert inv["job_work"]["sub_type"] == ""
    refused = call(seller, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert refused.status_code == 400 and "eway_sub_type" in refused.json()
    wrong = call(seller, "post", f"sales-invoices/{inv['id']}/eway-sub-type/", {"sub_type": "x"})
    assert wrong.status_code == 400
    url = f"sales-invoices/{inv['id']}/eway-sub-type/"
    assert call(seller, "post", url, {"sub_type": "job_work"}).status_code == 200
    done = call(seller, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    assert done.json()["job_work"]["doc_type"] == "Delivery Challan"
    late = call(seller, "post", url, {"sub_type": "supply"})
    assert late.status_code == 400


def test_challan_sub_types_name_the_challan(seller, books):  # noqa: F811
    """Job Work and Others ("Job Work Returns") go on the Delivery Challan."""
    inv, note = job_work_invoice(seller, books, sub_type="others")
    url = f"/api/v1/sales-invoices/{inv['id']}/eway-json/"
    bill = json.loads(seller.get(url, HTTP_HOST="alpha.localhost").content)["billLists"][0]
    assert (bill["subSupplyType"], bill["subSupplyDesc"], bill["docType"]) == (
        8,
        "Job Work Returns",
        "CHL",
    )
    assert bill["docNo"] == note["number"]


def test_tax_invoice_prints_with_its_challan(seller, books):  # noqa: F811
    import pypdfium2 as pdfium

    inv, _note = job_work_invoice(seller, books)
    base = f"/api/v1/sales-invoices/{inv['id']}/pdf/"
    one = seller.get(base, HTTP_HOST="alpha.localhost")
    three = seller.get(base + "?layout=copies", HTTP_HOST="alpha.localhost")
    office = seller.get(base + "?layout=office", HTTP_HOST="alpha.localhost")
    pages = [len(pdfium.PdfDocument(r.content)) for r in (one, three, office)]
    assert pages[0] >= 2  # the invoice, then the challan
    assert pages[1] == 3 * pages[0]  # each copy followed by the challan
    assert pages[2] < pages[1]


def test_item_keeps_its_delivery_description(seller, books):  # noqa: F811
    inv, _note = job_work_invoice(seller, books)
    item = call(seller, "get", f"items/{books['tea']}/").json()
    assert item["delivery_description"] == "Assam Black Tea, 100 g packs"
