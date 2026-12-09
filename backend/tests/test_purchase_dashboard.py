# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""The purchase home page (Sidharth, 2026-12-06, preview mockups/purchase-mis/2)."""

import datetime

import pytest

from buying.models import PurchaseOrder
from core.models import SalesPerson
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_item_purchase_analysis import billed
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


def home(client, g, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{g['company']}/purchase-dashboard/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def todo(data):
    return {x["key"]: x["count"] for x in data["todo"]}


def test_goods_received_then_billed(buyer, received):
    g = received
    d = home(buyer, g)
    f = d["figures"]
    # The goods receipt is waiting for its bill.
    assert (f["receipts"], f["unbilled"]) == (1, "158208.00")
    assert todo(d)["unbilled"] == 0  # received today, not over 7 days
    billed(buyer, g)
    d = home(buyer, g)
    f = d["figures"]
    assert (f["receipts"], f["bought"]) == (0, "156900.00")
    assert d["months"][-1]["value"] == "156900.00" and d["months"][-1]["part"]
    assert len(d["months"]) == 4
    assert d["suppliers"][0]["name"] == "Darjeeling Tea Traders"
    assert d["suppliers"][0]["value"] == "156900.00"
    assert [x["key"] for x in d["todo"]][:2] == ["drafts", "stock_check"]


def buyer_id(alpha):
    from accounts.models import User

    with use_tenant(alpha):
        return User.objects.get(email="buyer@x.in").pk


def test_goods_due_late_and_my_orders(buyer, owner, world, alpha):
    g = world
    po = call(buyer, "post", f"companies/{g['company']}/purchase-orders/", order(g, submit=True))
    assert po.status_code == 201, po.json()
    with use_tenant(alpha):  # three days late
        PurchaseOrder.objects.filter(pk=po.json()["id"]).update(
            expected_date=TODAY - datetime.timedelta(days=3)
        )
    draft = call(buyer, "post", f"companies/{g['company']}/purchase-orders/", order(g))
    assert draft.status_code == 201, draft.json()
    d = home(buyer, g)
    f = d["figures"]
    assert (f["late_orders"], f["today_lines"]) == (1, 0)
    assert d["goods"][0]["number"] == po.json()["number"]
    assert d["goods"][0]["late"] == 3 and d["goods"][0]["status"] in ("late", "risk")
    t = todo(d)
    assert t["drafts"] == 1 and t["remind"] == 1
    # Only the buyer's own orders count: they made both.
    assert d["everyone"] is False
    # Someone else's: none of these orders are theirs.
    with use_tenant(alpha):
        PurchaseOrder.objects.filter(company_id=g["company"]).update(created_by=None)
        assert not SalesPerson.objects.filter(user__email="buyer@x.in").exists()
    d = home(buyer, g)
    assert d["figures"]["late_orders"] == 0 and todo(d)["drafts"] == 0
    assert d["linked"] is False
    # Shared with the buyer ("Share With"): the late order counts again.
    shared = call(
        owner,
        "post",
        "shares/",
        {"type": "purchase_order", "id": po.json()["id"], "user": buyer_id(alpha)},
    )
    assert shared.status_code == 201, shared.json()
    assert home(buyer, g)["figures"]["late_orders"] == 1
    # The Owner sees everyone's.
    d = home(owner, g)
    assert d["everyone"] is True and d["figures"]["late_orders"] == 1


def test_who_may_see_it(buyer, world, alpha):
    g = world
    base = f"companies/{g['company']}/purchase-dashboard/"
    assert call(buyer, "get", f"{base}?branch=999999").status_code == 400
    sales = client_for(alpha, "sales@x.in", "sales")
    assert call(sales, "get", base).status_code == 403
