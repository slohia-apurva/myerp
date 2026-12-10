"""Goods billed but never sent (Sidharth, 2026-12-10, preview
mockups/not-despatched/1): an item kept out of stock (a printing cylinder left
with the printer) on a Sales Order is never picked; the order's first Delivery
Note carries it with no bins and no stock, so its first Sales Invoice bills it.
An order of only such lines gets its invoice from "Create ▾ › Sales Invoice"."""

from decimal import Decimal

import pytest

from core.models import Item, ItemGstRate, ItemUnit, Unit
from posting.models import GLEntry, StockMove
from selling.models import DeliveryNote, SalesOrder
from tenancy.context import use_tenant
from tests.test_delivery_notes import LATER, books, new_note  # noqa: F401
from tests.test_delivery_notes import body as note_body
from tests.test_pick_lists import receive
from tests.test_sales_orders import (  # noqa: F401  (fixtures)
    TODAY,
    call,
    order,
    owner,
    seller,
    url,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def cylinder(books):  # noqa: F811
    w = books
    with use_tenant(w["tenant"]):
        tea = Item.objects.get(pk=w["tea"])
        nos = Unit.objects.get(name="Packet")
        cyl = Item.objects.create(
            item_number="ITEM-90",
            name="Printing Cylinder",
            hsn="8442",
            item_group=tea.item_group,
            brand=tea.brand,
            stock_unit=nos,
            maintain_stock=False,
        )
        ItemUnit.objects.create(item=cyl, unit=nos, factor=1, whole_numbers=True)
        ItemGstRate.objects.create(item=cyl, valid_from=TODAY.replace(day=1), rate="18")
    return {**w, "cyl": cyl.pk, "nos": nos.pk}


def cyl_line(w):
    return {"item": w["cyl"], "unit": w["nos"], "qty": "2", "rate": "6500"}


def test_not_sent_line_goes_on_the_first_note_and_invoice(seller, cylinder):  # noqa: F811
    w = cylinder
    receive(w, w["bin"], "300", "A-LATE", LATER)
    # An order with the tea and a cylinder: only the tea is picked.
    lines = [
        {"item": w["tea"], "unit": w["case"], "qty": "10", "rate": "2280"},
        cyl_line(w),
    ]
    made = call(seller, "post", url(w), order(w, lines=lines, area=w["fg"]))
    assert made.status_code == 201, made.json()
    so = call(seller, "post", f"sales-orders/{made.json()['id']}/submit/", {}).json()
    assert [ln["stock"] for ln in so["lines"]] == [True, False]
    assert so["bill_not_sent"] is False  # the tea's note will carry it
    pl = call(seller, "get", f"pick-lists/{so['pick_lists'][-1]['id']}/").json()
    assert [i["item_name"] for i in pl["items"]] == ["Green Tea 100 g"]
    assert call(seller, "post", f"pick-lists/{pl['id']}/submit/", {}).status_code == 200
    note = new_note(seller, pl)
    cyl = note["lines"][1]
    assert (cyl["item_name"], cyl["qty"], cyl["not_sent"], cyl["bins"]) == (
        "Printing Cylinder",
        "2",
        True,
        [],
    )
    done = call(seller, "patch", f"delivery-notes/{note['id']}/", note_body(note, submit=True))
    assert done.status_code == 200, done.json()
    sent = done.json()
    assert [ln["qty"] for ln in sent["lines"]] == ["10", "2"]
    assert sent["lines"][1]["cost"] == "0.00"
    with use_tenant(w["tenant"]):
        assert not StockMove.objects.filter(item_id=w["cyl"]).exists()
        assert SalesOrder.objects.get(pk=so["id"]).status == SalesOrder.DELIVERED
    inv = call(seller, "post", f"delivery-notes/{sent['id']}/invoice/", {}).json()
    assert [(ln["item_name"], ln["qty"], ln["taxable"], ln["not_sent"]) for ln in inv["lines"]] == [
        ("Green Tea 100 g", "10", "22800.00", False),
        ("Printing Cylinder", "2", "13000.00", True),
    ]


def test_order_of_only_not_sent_lines_is_billed_from_the_order(seller, cylinder):  # noqa: F811
    w = cylinder
    made = call(seller, "post", url(w), order(w, lines=[cyl_line(w)]))
    assert made.status_code == 201, made.json()
    so = call(seller, "post", f"sales-orders/{made.json()['id']}/submit/", {}).json()
    assert so["status"] == "ordered" and so["pick_lists"] == []
    assert so["waiting_for_stock"] is False
    assert so["bill_not_sent"] is True and so["not_sent_draft"] is None
    path = f"sales-orders/{so['id']}/bill-not-sent/"
    first = call(seller, "post", path, {})
    assert first.status_code == 200, first.json()
    inv = call(seller, "get", f"sales-invoices/{first.json()['invoice']}/").json()
    assert inv["status"] == "draft"
    assert [(ln["item_name"], ln["qty"], ln["taxable"]) for ln in inv["lines"]] == [
        ("Printing Cylinder", "2", "13000.00")
    ]
    # A second press opens the same draft ("Open Saved Draft").
    assert call(seller, "post", path, {}).json()["invoice"] == inv["id"]
    again = call(seller, "get", f"sales-orders/{so['id']}/").json()
    assert again["status"] == "delivered"
    assert again["not_sent_draft"] == inv["id"] and again["bill_not_sent"] is False
    with use_tenant(w["tenant"]):
        n = DeliveryNote.objects.get(order_id=so["id"])
        assert n.status == DeliveryNote.SUBMITTED and n.cost_total == Decimal("0")
        assert not GLEntry.objects.filter(voucher_type="delivery_note", voucher_id=n.pk).exists()


def test_order_with_goods_to_send_is_not_billed_from_the_order(seller, cylinder):  # noqa: F811
    w = cylinder
    lines = [{"item": w["tea"], "unit": w["case"], "qty": "1", "rate": "2280"}, cyl_line(w)]
    made = call(seller, "post", url(w), order(w, lines=lines))
    so = call(seller, "post", f"sales-orders/{made.json()['id']}/submit/", {}).json()
    refused = call(seller, "post", f"sales-orders/{so['id']}/bill-not-sent/", {})
    assert refused.status_code == 400
    assert "made from the Delivery Note" in refused.json()["detail"]
