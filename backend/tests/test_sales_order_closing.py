"""Closing sales order lines (Sidharth, 2026-12-08, preview mockups/so-line-close/1):
Close Line shows first what it will do, frees the stock its pick list kept
aside, only lists drafts made from the order, and "Close Order…" closes every
line still pending with one reason."""

import pytest

from buying.models import PurchaseOrder
from core.models import Company, Ledger
from selling.models import PickList, PickListLine, SalesOrder
from tenancy.context import use_tenant
from tests.test_pick_lists import receive
from tests.test_sales_orders import (  # noqa: F401  (fixtures)
    call,
    order,
    owner,
    seller,
    stock_in,
    url,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def two_lines(w):
    return [
        {"item": w["tea"], "unit": w["case"], "qty": "25", "rate": "2280"},
        {"item": w["loose"], "unit": w["kg"], "qty": "12.5", "rate": "410.4"},
    ]


def submitted(client, w):
    so = call(client, "post", url(w), order(w, lines=two_lines(w))).json()
    done = call(client, "post", f"sales-orders/{so['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    return done.json()


def held_rows(w, so_id):
    with use_tenant(w["tenant"]):
        return PickListLine.objects.filter(
            pick_list__order_id=so_id, pick_list__status__in=PickList.HOLDING
        ).count()


def test_close_line_frees_pick_list_and_lists_drafts(seller, world):  # noqa: F811
    # Every line in stock, so Submit makes the pick list (not Waiting for Stock).
    receive(world, world["bin"], "600")
    stock_in(world, "bin", "20", item="loose", n=900)
    so = submitted(seller, world)
    tea = next(ln for ln in so["lines"] if ln["item"] == world["tea"])
    assert held_rows(world, so["id"]) == 2
    # A draft PO made from this order for the tea, as planning would.
    with use_tenant(world["tenant"]):
        company = Company.objects.get(pk=world["company"])
        po = PurchaseOrder.objects.create(
            company=company,
            supplier=Ledger.objects.get(pk=world["maker"]),
            branch_id=world["branch"],
            order_date=so["order_date"],
            expected_date=so["delivery_date"],
            sales_order_id=so["id"],
        )
        po.lines.create(
            position=1, item_id=world["tea"], unit_id=world["pcs"], qty=600, rate=10,
            taxable=6000, amount=6000,
        )  # fmt: skip
    path = f"sales-orders/{so['id']}/lines/{tea['id']}/close/"
    shown = call(seller, "get", path).json()
    assert shown["lines"][0]["pending"] == "25"
    assert [(r["qty"], r["place"]) for r in shown["pick_lists"][0]["rows"]] == [("600", "FG-R1-B1")]
    assert [(d["kind"], d["id"]) for d in shown["drafts"]] == [("purchase_order", po.pk)]
    done = call(seller, "post", path, {"reason": "Customer took less"}).json()
    assert next(ln for ln in done["lines"] if ln["id"] == tea["id"])["pending_qty"] == "0"
    # The tea's stock is free again; the list stays for the loose leaf still to go.
    assert held_rows(world, so["id"]) == 1
    with use_tenant(world["tenant"]):
        assert PickList.objects.get(order_id=so["id"]).status == PickList.OPEN
        # The draft PO is only listed, never changed.
        assert PurchaseOrder.objects.get(pk=po.pk).status == PurchaseOrder.DRAFT
        assert po.lines.get().qty == 600


def test_close_order_closes_every_pending_line(seller, world):  # noqa: F811
    # Every line in stock, so Submit makes the pick list (not Waiting for Stock).
    receive(world, world["bin"], "600")
    stock_in(world, "bin", "20", item="loose", n=900)
    so = submitted(seller, world)
    path = f"sales-orders/{so['id']}/close/"
    assert "Say why" in str(call(seller, "post", path, {}).json())
    shown = call(seller, "get", path).json()
    assert len(shown["lines"]) == 2 and len(shown["pick_lists"]) == 1
    done = call(seller, "post", path, {"reason": "Order cut short"}).json()
    assert done["status"] == SalesOrder.CLOSED
    assert all(ln["closed_at"] and ln["close_reason"] == "Order cut short" for ln in done["lines"])
    with use_tenant(world["tenant"]):
        assert PickList.objects.get(order_id=so["id"]).status == PickList.CANCELLED
    assert "Only an order with goods still to go" in str(call(seller, "get", path).json())
    # Reopening one line puts it back as pending.
    line = done["lines"][0]["id"]
    back = call(seller, "post", f"sales-orders/{so['id']}/lines/{line}/close/", {"reopen": True})
    assert back.json()["status"] == SalesOrder.ORDERED


def test_closing_needs_submit_right(owner, world):  # noqa: F811
    so = submitted(owner, world)
    from tests.test_sales_orders import client_for

    viewer = client_for(world["tenant"], "viewer@x.in", "viewer")
    assert call(viewer, "post", f"sales-orders/{so['id']}/close/", {"reason": "x"}).status_code in (
        403,
        404,
    )


def test_closing_the_short_line_of_a_waiting_order_makes_its_pick_list(seller, world):  # noqa: F811
    receive(world, world["bin"], "600")  # the tea is in; the loose leaf is not
    so = submitted(seller, world)
    assert so["waiting_for_stock"] is True and held_rows(world, so["id"]) == 0
    loose = next(ln for ln in so["lines"] if ln["item"] == world["loose"])
    path = f"sales-orders/{so['id']}/lines/{loose['id']}/close/"
    done = call(seller, "post", path, {"reason": "Customer will buy loose leaf later"}).json()
    assert done["waiting_for_stock"] is False
    assert held_rows(world, so["id"]) == 1
