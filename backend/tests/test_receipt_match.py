# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Purchase › Order, Receipt and Bill Match (Sidharth, 2026-12-05,
preview mockups/three-way-match/1)."""

from decimal import Decimal as D

import pytest

from buying.models import (
    DebitNote,
    DebitNoteLine,
    GoodsReceiptLine,
    PurchaseInvoice,
    PurchaseInvoiceLine,
    PurchaseOrderLine,
)
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_item_purchase_analysis import billed
from tests.test_purchase_invoices import _body, _inv_url, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, g, **params):
    params.setdefault("from", TODAY.replace(day=1).isoformat())
    params.setdefault("to", TODAY.isoformat())
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{g['company']}/order-receipt-bill-match/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def by_item(data):
    return {r["item"]: r for r in data["results"]}


def test_received_goods_wait_for_their_bill(buyer, received):
    g = received
    data = report(buyer, g)
    rows = by_item(data)
    tea = rows["CTC Tea"]
    assert tea["flags"] == ["unbilled"] and tea["labels"][0].startswith("Not Billed · 0 days")
    assert (tea["ordered"], tea["accepted"], tea["billed"], tea["gap"]) == (
        "600",
        "600",
        "0",
        "-600",
    )
    assert (tea["value"], tea["action"], tea["bill_rate"]) == ("-150000.00", "bill", None)
    s = data["summary"]
    assert (s["checked"], s["matched"], s["unbilled"], s["unbilled_lines"]) == (
        2,
        0,
        "150600.00",
        2,
    )
    assert s["by_supplier"][0]["unbilled"] == "150600.00"
    # A saved draft bill for the receipt is what "Make Bill" opens.
    draft = call(buyer, "get", f"{_inv_url(g)}draft-from/?receipt={g['receipt']}").json()
    made = call(buyer, "post", _inv_url(g), _body(g, draft)).json()
    assert by_item(report(buyer, g))["CTC Tea"]["draft"] == made["id"]


def test_a_bill_that_agrees_is_matched(buyer, received):
    g = received
    billed(buyer, g)
    assert report(buyer, g)["count"] == 0  # "Not matched" is the default
    data = report(buyer, g, show="all")
    assert data["count"] == 2 and all(r["matched"] for r in data["results"])
    assert data["summary"]["matched_pct"] == 100 and data["summary"]["by_supplier"] == []


def test_rate_qty_gst_and_over_ordered_gaps(buyer, received, alpha):
    g = received
    bill = billed(buyer, g)
    with use_tenant(alpha):
        inv = PurchaseInvoice.objects.get(pk=bill["id"])
        tea = inv.lines.get(item__name="CTC Tea")
        box = inv.lines.get(item__name="Tea Box")
        PurchaseInvoiceLine.objects.filter(pk=tea.pk).update(rate=D("260"))
        PurchaseInvoiceLine.objects.filter(pk=box.pk).update(gst_rate=D("12"))
        # 5 boxes went back after the bill, with no debit note yet.
        GoodsReceiptLine.objects.filter(pk=box.receipt_line_id).update(returned_qty=D("5"))
        # The tea order was for 550 Kg, so 50 Kg came over.
        PurchaseOrderLine.objects.filter(pk=tea.receipt_line.order_line_id).update(
            qty=D("550"), taxable=D("137500")
        )
    rows = by_item(report(buyer, g))
    t, b = rows["CTC Tea"], rows["Tea Box"]
    assert t["flags"] == ["higher", "over"] and t["pct"] == "4.0"
    assert (t["value"], t["bill_rate"], t["action"]) == ("6000.00", "260.00", "note")
    assert t["labels"][1] == "Received 50 kg More Than Ordered"
    assert t["note_reason"] == "rate" and t["invoice_id"] == bill["id"]
    assert b["flags"] == ["more", "gst"] and b["gap"] == "5" and b["note_reason"] == "returned"
    assert b["value"] == "100.00"
    s = report(buyer, g)["summary"]
    assert (s["above"], s["more"], s["gst"], s["over"]) == ("6000.00", "100.00", 1, 1)
    assert {w["kind"] for w in s["watch"]} == {"more", "gst", "over"}
    # Under the margin a rate difference is ignored; a rate debit note settles it.
    assert "higher" not in by_item(report(buyer, g, tol="5"))["CTC Tea"]["flags"]
    with use_tenant(alpha):
        note = DebitNote.objects.create(
            company=inv.company, supplier=inv.supplier, branch=inv.branch, invoice=inv,
            number="DN-R1", note_date=TODAY, status=DebitNote.SUBMITTED, reason="rate",
        )  # fmt: skip
        DebitNoteLine.objects.create(
            note=note, position=1, invoice_line=tea, item=tea.item, unit=tea.unit,
            qty=D("600"), rate=D("260"), new_rate=D("250"), taxable=D("6000"), amount=D("6000"),
        )  # fmt: skip
    assert by_item(report(buyer, g))["CTC Tea"]["flags"] == ["over"]
    # Only what is asked for, grouped, searched and the trail.
    assert report(buyer, g, show="gst")["count"] == 1
    assert report(buyer, g, show="unbilled")["count"] == 0
    sup = report(buyer, g, by="supplier", show="all")["results"][0]
    assert (sup["lines"], sup["open"], sup["more"]) == (2, 2, "100.00")
    assert report(buyer, g, match="ordered")["count"] == 1
    assert report(buyer, g, billed=inv.number)["count"] == 2
    assert report(buyer, g, receipt="nothing-like-this")["count"] == 0
    # The Supplier column search is text, apart from the Supplier filter (an id).
    assert report(buyer, g, supplier_text="nobody-like-this")["count"] == 0
    trail = call(
        buyer, "get", f"companies/{g['company']}/order-receipt-bill-match/?trail={t['line_id']}"
    ).json()
    assert [x["step"] for x in trail["steps"]] == ["Ordered", "Received", "Billed", "Debit Note"]


def test_part_billed(buyer, received, alpha):
    g = received
    bill = billed(buyer, g)
    with use_tenant(alpha):
        PurchaseInvoiceLine.objects.filter(invoice_id=bill["id"], item__name="CTC Tea").update(
            qty=D("400")
        )
    tea = by_item(report(buyer, g))["CTC Tea"]
    assert (tea["flags"], tea["gap"], tea["value"]) == (["part"], "-200", "-50000.00")


def test_the_print_and_who_may_see_it(buyer, received, alpha):
    g = received
    billed(buyer, g)
    base = f"companies/{g['company']}/order-receipt-bill-match"
    for extra in ("show=all", "show=all&by=receipt", "by=supplier"):
        got = call(buyer, "get", f"{base}/pdf/?{extra}")
        assert got.status_code == 200
        assert got.content.startswith(b"%PDF")
    assert call(buyer, "get", f"{base}/?show=nope").status_code == 400
    sales = client_for(alpha, "sales@x.in", "sales")
    assert call(sales, "get", f"{base}/").status_code == 403
