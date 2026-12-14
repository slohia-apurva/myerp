# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Stock › Batch Cost (Sidharth, 2026-12-05, preview
mockups/batch-cost/2-batch-cost-period-preview.png): each batch received in the
period, under its item, with its cost built up from the receipt, bills, debit
notes and bills of entry."""

import datetime
from decimal import Decimal as D

import pytest

from buying.models import DebitNote, DebitNoteLine, PurchaseInvoice
from core.models import Batch, Branch, Company, Item, WarehouseLocation
from posting.service import StockLine, Voucher, post
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import _body, _inv_url, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

START = TODAY.replace(day=1)


def report(client, g, **params):
    params.setdefault("from", START.isoformat())
    params.setdefault("to", TODAY.isoformat())
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{g['company']}/batch-cost/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def tea_batch(data):
    (tea,) = [r for r in data["results"] if r["name"] == "CTC Tea"]
    (b,) = tea["batches"]
    return tea, b


def bill(buyer, g, tea_rate="260"):
    """Bill the receipt, the tea at `tea_rate` a Kg (ordered at 250)."""
    draft = call(buyer, "get", f"{_inv_url(g)}draft-from/?receipt={g['receipt']}").json()
    for ln in draft["lines"]:
        if D(ln["rate"]) == D("250"):
            ln["rate"] = tea_rate
    made = call(buyer, "post", _inv_url(g), _body(g, draft)).json()
    link = f"purchase-invoices/{made['id']}/"
    done = call(buyer, "patch", link, _body(g, draft, bill_total=made["total"], submit=True))
    assert done.status_code == 200, done.json()
    return done.json()


def test_a_received_batch_waits_for_its_bill(buyer, received):
    g = received
    data = report(buyer, g)
    tea, b = tea_batch(data)
    assert (b["number"], b["qty_in"], b["qty_left"], b["unit"]) == (
        "DTT-26-118",
        "600.000",
        "450.000",
        "kg",
    )
    # 250 a Kg on the order and 10 a Kg of freight the receipt added to stock cost.
    assert (b["rate"], b["charges"], b["cost"], b["over"], b["status"]) == (
        "250.00",
        "10.00",
        "260.00",
        "4.0",
        "bill",
    )
    assert (b["value"], b["value_left"]) == ("156000.00", "117000.00")
    assert b["receipts"][0]["page"] == "goods-receipts"
    assert (tea["rate"], tea["cost"], tea["qty_in"]) == ("250.00", "260.00", "600.000")
    # The box is not batch-tracked, so it is not in a batch report.
    assert [r["name"] for r in data["results"]] == ["CTC Tea"]
    s = data["summary"]
    assert (s["batches"], s["not_final"], s["value"], s["added"]) == (1, 1, "156000.00", "6000.00")
    assert [w["kind"] for w in s["watch"]] == ["bill"]


def test_the_bill_difference_and_a_debit_note_build_the_cost(buyer, received, alpha):
    g = received
    inv = bill(buyer, g)
    _, b = tea_batch(report(buyer, g))
    # Billed 10 a Kg above the order on all 600 Kg, and the bill's freight came to
    # 263.86 more than the receipt took: 6,263.86, of which a quarter (the 150 Kg
    # already used) went to Purchase Price Difference.
    assert (b["rate"], b["charges"], b["bill"], b["cost"], b["over"], b["status"]) == (
        "250.00",
        "10.00",
        "10.44",
        "270.44",
        "8.2",
        "final",
    )
    assert (b["value"], b["value_left"]) == ("162263.86", "121697.90")
    data = report(buyer, g)
    steps = {x["step"]: x for x in data["summary"]["steps"]}
    assert (steps["bill"]["amount"], steps["bill"]["ppd"]) == ("6263.86", "1565.96")
    assert any(w["kind"] == "late" for w in data["summary"]["watch"])
    # A rate debit note takes 2 a Kg back.
    with use_tenant(alpha):
        pi = PurchaseInvoice.objects.get(pk=inv["id"])
        tea = pi.lines.get(item__name="CTC Tea")
        note = DebitNote.objects.create(
            company=pi.company, supplier=pi.supplier, branch=pi.branch, invoice=pi,
            number="DN-R1", note_date=TODAY, status=DebitNote.SUBMITTED, reason="rate",
        )  # fmt: skip
        DebitNoteLine.objects.create(
            note=note, position=1, invoice_line=tea, item=tea.item, unit=tea.unit,
            qty=D("600"), rate=D("260"), new_rate=D("258"), taxable=D("1200"), amount=D("1200"),
            stock_difference=D("-900"), price_difference=D("-300"),
        )  # fmt: skip
    _, b = tea_batch(report(buyer, g))
    assert (b["bill"], b["notes"], b["cost"]) == ("10.44", "-2.00", "268.44")
    # The batch's cost steps, what was used and what is left.
    got = report(buyer, g, batch=b["id"])
    assert [(x["step"], x["number"], x["amount"], x["per_unit"]) for x in got["steps"]] == [
        ("goods", g["receipt_number"], "150000.00", "250.00"),
        ("charges", g["receipt_number"], "6000.00", "10.00"),
        ("bill", inv["number"], "6263.86", "10.44"),
        ("notes", "DN-R1", "-1200.00", "-2.00"),
    ]
    assert got["steps"][2]["ppd"] == "1565.96"
    used = (got["used_qty"], got["used_value"], got["qty_left"])
    assert used == ("150.000", "39000.00", "450.000")
    assert got["used"][0]["number"] == "ISSUE-1"


def test_opening_stock_dates_shows_and_searches(buyer, received, alpha):
    g = received
    with use_tenant(alpha):
        company = Company.objects.get(pk=g["company"])
        tea = Item.objects.get(pk=g["tea"])
        old = Batch.objects.create(item=tea, number="OLD-1")
        post(
            Voucher(company, Branch.objects.get(pk=g["branch"]), TODAY, "opening_stock", 1, "OS-1"),
            stock=[StockLine(tea, WarehouseLocation.objects.get(pk=g["bin1"]), D("100"), D("240"),
                             batch=old)],
        )  # fmt: skip
    data = report(buyer, g)
    (row,) = data["results"]
    got = {b["number"]: b for b in row["batches"]}
    assert (got["OLD-1"]["rate"], got["OLD-1"]["cost"], got["OLD-1"]["suppliers"]) == (
        "240.00",
        "240.00",
        ["Opening Stock"],
    )
    assert got["OLD-1"]["status"] == "final"
    # The item line: 700 Kg at an average cost of (156,000 + 24,000) / 700.
    assert (row["qty_in"], row["low"], row["high"], row["cost"]) == (
        "700.000",
        "240.00",
        "260.00",
        "257.14",
    )
    assert any(w["kind"] == "apart" for w in data["summary"]["watch"])
    # Searches, dates, the Cost Not Final tick and batches in stock.
    assert report(buyer, g, item="ctc")["count"] == 1
    assert report(buyer, g, item="nothing")["count"] == 0
    # The batch has its own search (Sidharth, 2026-12-14): the item keeps only matching batches,
    # and its line and the key figures add up those alone, as for the other searches.
    assert report(buyer, g, item="old-1")["count"] == 0
    found = report(buyer, g, batch="old-1")
    ((row,),) = [found["results"]]
    assert [b["number"] for b in row["batches"]] == ["OLD-1"]
    assert (row["qty_in"], row["cost"], found["totals"]["batches"]) == ("100.000", "240.00", 1)
    assert found["summary"]["batches"] == 1
    assert report(buyer, g, batch="nothing")["count"] == 0
    assert report(buyer, g, batch_no="x")["count"] == 1  # an unknown choice is ignored
    assert report(buyer, g, supplier="opening")["count"] == 1
    assert report(buyer, g, not_final=1)["summary"]["batches"] == 1
    assert report(buyer, g, show="stock")["summary"]["batches"] == 2
    later = (TODAY + datetime.timedelta(days=1)).isoformat()
    assert report(buyer, g, **{"from": later, "to": later})["count"] == 0
    assert report(buyer, g, **{"from": later, "to": later, "show": "stock"})["count"] == 1
    assert report(buyer, g, sort="-cost")["results"][0]["name"] == "CTC Tea"


def test_the_print_and_who_may_see_it(buyer, received, alpha):
    g = received
    bill(buyer, g)
    for extra in ("", "&show=stock", "&not_final=1"):
        got = call(buyer, "get", f"companies/{g['company']}/batch-cost/pdf/?x=1{extra}")
        assert got.status_code == 200
        assert got.content.startswith(b"%PDF")
    bad = call(buyer, "get", f"companies/{g['company']}/batch-cost/?show=x")
    assert bad.status_code == 400
    nobody = client_for(alpha, "nobody@x.in", "no-such-role")
    assert call(nobody, "get", f"companies/{g['company']}/batch-cost/").status_code == 403
