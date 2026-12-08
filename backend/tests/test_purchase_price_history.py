# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Purchase › Purchase Price History (Sidharth, 2026-12-05, previews
mockups/purchase-price-history/1 and 2)."""

import datetime
from decimal import Decimal as D

import pytest

from buying.models import DebitNote, DebitNoteLine, PurchaseInvoice, PurchaseInvoiceLine
from core.models import Item, PriceList, PriceListLine
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_item_purchase_analysis import billed
from tests.test_purchase_invoices import _body, _inv_url, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

START = TODAY.replace(day=1)
BEFORE = (START - datetime.timedelta(days=1)).replace(day=1)


def report(client, g, **params):
    params.setdefault("from", BEFORE.isoformat())
    params.setdefault("to", TODAY.isoformat())
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{g['company']}/purchase-price-history/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


@pytest.fixture
def history(buyer, received, alpha):
    """Tea: 240 a Kg last month on 100 Kg; 600 Kg at 250 now, less a 2,000 rate
    debit note (246.67 a Kg). A buying price list at 245 from last month."""
    g = received
    bill = billed(buyer, g)
    with use_tenant(alpha):
        inv = PurchaseInvoice.objects.get(pk=bill["id"])
        tea = inv.lines.get(item__name="CTC Tea")
        note = DebitNote.objects.create(
            company=inv.company, supplier=inv.supplier, branch=inv.branch, invoice=inv,
            number="DN-R1", note_date=TODAY, status=DebitNote.SUBMITTED, reason="rate",
        )  # fmt: skip
        DebitNoteLine.objects.create(
            note=note, position=1, invoice_line=tea, item=tea.item, unit=tea.unit,
            qty=D("600"), rate=D("250"), new_rate=D("246.666667"), taxable=D("2000"),
            amount=D("2000"),
        )  # fmt: skip
        old = PurchaseInvoice.objects.create(
            company=inv.company, supplier=inv.supplier, branch=inv.branch, number="OLD-1",
            posting_date=BEFORE, bill_date=BEFORE, bill_no="OLD", status=PurchaseInvoice.SUBMITTED,
        )  # fmt: skip
        PurchaseInvoiceLine.objects.create(
            invoice=old, position=1, receipt_line=tea.receipt_line, item=tea.item,
            unit=tea.unit, qty=D("100"), rate=D("240"), taxable=D("24000"), amount=D("24000"),
        )  # fmt: skip
        plist = PriceList.objects.create(name="Estate", kind=PriceList.BUYING)
        PriceListLine.objects.create(
            price_list=plist, item=tea.item, unit=tea.item.stock_unit, rate=D("235"),
            from_date=BEFORE - datetime.timedelta(days=40),
        )  # fmt: skip
        PriceListLine.objects.create(
            price_list=plist, item=tea.item, unit=tea.item.stock_unit, rate=D("245"),
            from_date=BEFORE,
        )  # fmt: skip
        group = Item.objects.get(pk=tea.item_id).item_group_id
    return {**g, "tea": tea.item_id, "group": group}


def test_one_item_over_time_with_its_agreed_price(buyer, history):
    g = history
    data = report(buyer, g, item=g["tea"])
    assert [(r["number"], r["rate"]) for r in data["results"]] == [
        (data["results"][0]["number"], "246.67"),
        ("OLD-1", "240.00"),
    ]
    now = data["results"][0]
    assert (now["agreed"], now["change"], now["unit"], now["qty"]) == ("250.00", "2.8", "kg", "600")
    assert now["batches"] and now["batches"][0]["number"] == "DTT-26-118"
    s = data["summary"]
    assert (s["last"]["rate"], s["low"]["rate"], s["high"]["rate"]) == (
        "246.67",
        "240.00",
        "246.67",
    )
    assert (s["bills"], s["qty"], s["agreed_low"]) == (2, "700", "245.00")
    assert s["avg"] == "245.71"  # (24,000 + 148,000) / 700
    assert len(s["chart"]["labels"]) == 2 and s["chart"]["series"][0]["points"] == [
        "240.00",
        "246.67",
    ]
    assert [(c["rate"], c["change"]) for c in s["agreed_changes"]] == [
        ("245.00", "4.3"),
        ("235.00", None),
    ]
    # Landed rate, the item picker, a search and the earlier bill only.
    assert report(buyer, g, item=g["tea"], rate="landed")["results"][0]["landed"] is not None
    found = call(buyer, "get", f"companies/{g['company']}/purchase-price-history/?search=1&q=ctc")
    assert [x["name"] for x in found.json()] == ["CTC Tea"]
    assert report(buyer, g, item=g["tea"], invoice="OLD")["count"] == 1
    # The picked item's id is not a column search.
    assert report(buyer, g, item=g["tea"], item_text="box")["count"] == 0
    assert report(buyer, g, item=g["tea"], item_text="ctc")["count"] == 2
    # The Supplier column search is text, apart from the Supplier filter (an id).
    assert report(buyer, g, item=g["tea"], supplier_text="nobody-like-this")["count"] == 0
    assert (
        report(buyer, g, item=g["tea"], to=(START - datetime.timedelta(days=1)).isoformat())[
            "count"
        ]
        == 1
    )


def test_an_item_group_together(buyer, history):
    g = history
    data = report(buyer, g, **{"for": "group", "group": g["group"]})
    names = {r["item"] for r in data["results"]}
    assert "CTC Tea" in names and "Tea Box" in names
    s = data["summary"]
    tea = next(x for x in s["by_item"] if x["name"] == "CTC Tea")
    box = next(x for x in s["by_item"] if x["name"] == "Tea Box")
    # The box is in another unit: listed, but kept out of the group figures.
    assert tea["counted"] and not box["counted"]
    assert s["unit"] == "kg" and s["qty"] == "700"
    assert report(buyer, g, **{"for": "group"})["count"] == 0  # nothing picked yet


def test_the_print_and_who_may_see_it(buyer, history, alpha):
    g = history
    for extra in (f"&item={g['tea']}", f"&for=group&group={g['group']}&by=week&rate=landed"):
        got = call(buyer, "get", f"companies/{g['company']}/purchase-price-history/pdf/?x=1{extra}")
        assert got.status_code == 200
        assert got.content.startswith(b"%PDF")
    bad = call(buyer, "get", f"companies/{g['company']}/purchase-price-history/?by=year")
    assert bad.status_code == 400
    sales = client_for(alpha, "sales@x.in", "sales")
    got = call(sales, "get", f"companies/{g['company']}/purchase-price-history/")
    assert got.status_code == 403
