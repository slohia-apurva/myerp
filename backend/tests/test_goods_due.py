# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Purchase › Goods Due and Reorder (Sidharth, 2026-12-05, preview
mockups/goods-due-reorder/1-2)."""

import datetime
from decimal import Decimal as D

import pytest
from django.db.models import Sum

from buying.models import PurchaseOrder
from core.models import Batch, Branch, Company, Item, ItemPlan, Ledger, WarehouseLocation
from posting.models import StockMove
from posting.service import StockLine, Voucher, post
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import received  # noqa: F401
from tests.test_purchase_orders import (  # noqa: F401
    TODAY,
    buyer,
    call,
    client_for,
    order,
    owner,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, g, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{g['company']}/goods-due-reorder/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


@pytest.fixture
def due(received, buyer, alpha):
    """30 Kg of tea left (570 Kg used today) and 1,000 Kg more on an
    order that was expected 3 days ago."""
    g = received
    with use_tenant(alpha):
        company = Company.objects.get(pk=g["company"])
        tea = Item.objects.get(pk=g["tea"])
        branch = Branch.objects.get(pk=g["branch"])
        held = (
            StockMove.objects.filter(item=tea, branch=branch)
            .values("location", "batch")
            .annotate(q=Sum("qty"))
        )
        left, out = D("30"), []
        for h in held:
            take = h["q"] - min(left, h["q"])
            left -= h["q"] - take
            if take:
                out.append(StockLine(tea, WarehouseLocation.objects.get(pk=h["location"]), -take,
                                     batch=Batch.objects.get(pk=h["batch"])))  # fmt: skip
        post(Voucher(company, branch, TODAY, "test_issue", 2, "ISSUE-2"), stock=out)
    lines = [{"item": g["tea"], "unit": g["kg"], "qty": "1000", "rate": "200"}]
    po = call(buyer, "post", f"companies/{g['company']}/purchase-orders/",
              order(g, lines=lines, submit=True))  # fmt: skip
    assert po.status_code == 201, po.json()
    with use_tenant(alpha):
        PurchaseOrder.objects.filter(pk=po.json()["id"]).update(
            expected_date=TODAY - datetime.timedelta(days=3)
        )
    return {**g, "po": po.json()["id"], "po_number": po.json()["number"]}


def test_goods_due_late_and_stock_runs_out_first(buyer, due):
    g = due
    data = report(buyer, g, use="30")
    assert data["count"] == 1 and data["tab"] == "due"
    r = data["results"][0]
    assert (r["number"], r["pending"], r["late"], r["band"], r["value"]) == (
        g["po_number"],
        "1000",
        3,
        "overdue",
        "200000.00",
    )
    # 570 Kg used in 30 days is 19 a day: the 30 Kg left lasts 1 day.
    assert (r["stock"], r["use"], r["lasts"], r["status"]) == ("30", "19", 1, "risk")
    assert r["reminder_text"] == "No reminder yet"
    sm = data["summary"]
    assert (sm["late_lines"], sm["late_value"], sm["oldest"], sm["risk_items"]) == (
        1,
        "200000.00",
        3,
        1,
    )
    assert sm["weeks"][0] == {"label": "Overdue", "value": "200000.00", "late": True}
    assert "risk" in {w["kind"] for w in sm["watch"]}
    assert report(buyer, g, show="risk")["count"] == 1
    assert report(buyer, g, show="overdue")["count"] == 1
    assert report(buyer, g, supplier_text="nobody")["count"] == 0
    # The trail: ordered, then the stock and its daily use.
    base = f"companies/{g['company']}/goods-due-reorder"
    t = call(buyer, "get", f"{base}/?trail={r['line_id']}&use=30").json()
    assert [s["step"] for s in t["steps"]] == ["Ordered", "Stock"]
    assert "about 19 kg a day (last 30 days), lasts 1 day," in t["steps"][-1]["note"]


def test_reorder_short_and_soon(buyer, due, alpha):
    g = due
    with use_tenant(alpha):
        tea = Item.objects.get(pk=g["tea"])
        tea.lead_time_days = 5
        tea.preferred_supplier = Ledger.objects.get(pk=g["local"]).party
        tea.save()
        plan = ItemPlan.objects.create(
            item=tea, branch_id=g["branch"], fulfilment=ItemPlan.PURCHASE,
            safety_qty=1500, order_up_to=2000,
        )  # fmt: skip
    # 30 in stock + 1,000 due = 1,030, below the safety stock of 1,500: refill to 2,000.
    data = report(buyer, g, tab="reorder", use="30")
    assert data["count"] == 1
    r = data["results"][0]
    assert (r["kind"], r["suggested"], r["supplier_id"], r["incoming"]) == (
        "short",
        "970",
        g["local"],
        "1000",
    )
    assert r["first_late"] and r["order_by_past"] and r["lasts"] == 1
    assert data["summary"]["short"] == 1
    # Not short, but stock runs out before an order would come: order now.
    with use_tenant(alpha):
        ItemPlan.objects.filter(pk=plan.pk).update(safety_qty=500)
    r = report(buyer, g, tab="reorder", use="30")["results"][0]
    # 1,030 less 5 days at 19 a day leaves 935: 1,065 to refill to 2,000.
    assert (r["kind"], r["suggested"]) == ("soon", "1065")
    assert report(buyer, g, tab="reorder", item_text="nothing")["count"] == 0


def test_the_prints_and_who_may_see_it(buyer, due, alpha):
    g = due
    base = f"companies/{g['company']}/goods-due-reorder"
    for tab in ("due", "reorder"):
        got = call(buyer, "get", f"{base}/pdf/?tab={tab}")
        assert got.status_code == 200 and got.content.startswith(b"%PDF")
    assert call(buyer, "get", f"{base}/?tab=nothing").status_code == 400
    sales = client_for(alpha, "sales@x.in", "sales")
    assert call(sales, "get", f"{base}/").status_code == 403
