# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Goods bought but never received (Sidharth, 2026-12-10, preview
mockups/not-despatched/2): a purchase order line of goods kept out of stock
(a printing cylinder left with the printer) never goes on a goods receipt;
"Create ▾ › Purchase Invoice" on the order makes a bill without goods receipt
tied to the line, and its Submit counts the line as received."""

import pytest

from buying.models import PurchaseOrder
from core.models import Item
from tenancy.context import use_tenant
from tests.test_direct_bills import office  # noqa: F401
from tests.test_goods_receipts import store  # noqa: F401
from tests.test_purchase_orders import buyer, call, order, owner, world  # noqa: F401

pytestmark = pytest.mark.django_db(databases="__all__")


def _paper_order(client, o, alpha):
    from core.models import ItemUnit

    with use_tenant(alpha):
        paper = Item.objects.get(pk=o["paper"])
        unit = paper.stock_unit_id
        ItemUnit.objects.get_or_create(item=paper, unit_id=unit, defaults={"factor": 1})
    lines = [{"item": o["paper"], "unit": unit, "qty": "40", "rate": "250"}]
    url = f"companies/{o['company']}/purchase-orders/"
    made = call(client, "post", url, order(o, lines=lines, submit=True))
    assert made.status_code == 201, made.json()
    return made.json()


def test_not_received_lines_are_billed_from_the_order(buyer, owner, office, alpha):
    po = _paper_order(buyer, office, alpha)
    assert po["status"] == "ordered" and po["lines"][0]["stock"] is False
    assert po["bill_not_received"] is True and po["not_received_draft"] is None
    path = f"purchase-orders/{po['id']}/bill-not-received/"
    first = call(buyer, "post", path, {})
    assert first.status_code == 200, first.json()
    bill_id = first.json()["invoice"]
    bill = call(buyer, "get", f"purchase-invoices/{bill_id}/").json()
    assert bill["kind"] == "direct" and bill["status"] == "draft"
    [line] = bill["expense_lines"]
    assert (line["name"], line["qty"], line["rate"], line["order_number"]) == (
        "Copier Paper",
        "40",
        "250",
        po["number"],
    )
    # A second press opens the same draft.
    assert call(buyer, "post", path, {}).json()["invoice"] == bill_id
    again = call(buyer, "get", f"purchase-orders/{po['id']}/").json()
    assert again["not_received_draft"] == bill_id and again["bill_not_received"] is False
    # Saved from the screen (the line keeps its order line) and submitted.
    body = {
        "supplier": bill["supplier"],
        "branch": bill["branch"],
        "bill_no": "PR/77",
        "bill_date": bill["posting_date"] or again["order_date"],
        "bill_total": bill["total"],
        "lines": [
            {
                "item": line["item"],
                "unit": line["unit"],
                "qty": line["qty"],
                "rate": line["rate"],
                "gst_rate": line["gst_rate"],
                "order_line": line["order_line"],
            }
        ],
        "submit": True,
    }
    done = call(buyer, "patch", f"direct-bills/{bill_id}/", body)
    assert done.status_code == 200, done.json()
    with use_tenant(alpha):
        o = PurchaseOrder.objects.get(pk=po["id"])
        assert o.status == PurchaseOrder.RECEIVED
        assert o.lines.get().received_qty == 40
    after = call(buyer, "get", f"purchase-orders/{po['id']}/").json()
    assert after["bill_not_received"] is False and after["not_received_draft"] is None
    # Cancelling the bill puts the line back to be billed.
    cancelled = call(owner, "post", f"purchase-invoices/{bill_id}/cancel/", {"reason": "Wrong"})
    assert cancelled.status_code == 200, cancelled.json()
    with use_tenant(alpha):
        o = PurchaseOrder.objects.get(pk=po["id"])
        assert o.status == PurchaseOrder.ORDERED and o.lines.get().received_qty == 0


def test_an_order_of_stock_goods_may_be_billed_before_they_come(buyer, world):
    """Sidharth, 2026-12-11: goods kept in stock offer both "Goods Receipt" and
    "Purchase Invoice" until one of them is done (tests/test_bill_before_goods.py)."""
    made = call(buyer, "post", f"companies/{world['company']}/purchase-orders/",
                order(world, submit=True))  # fmt: skip
    po = made.json()
    assert po["bill_not_received"] is True and po["receivable"] is True
    assert po["lines"][0]["bill_only"] is False


def test_services_on_an_order_are_billed_from_it_never_received(buyer, store, office, alpha):
    """Preview service-po/1 (Sidharth, 2026-12-11): a service line is "Bill
    Only" like goods kept out of stock; a Goods Receipt from an order of such
    lines alone says "No items for receipt"."""
    from core.models import ItemUnit
    from tests.test_goods_receipts import receipt

    with use_tenant(alpha):
        amc = Item.objects.get(pk=office["amc"])
        unit = amc.stock_unit_id
        ItemUnit.objects.get_or_create(item=amc, unit_id=unit, defaults={"factor": 1})
    lines = [{"item": office["amc"], "unit": unit, "qty": "1", "rate": "12000"}]
    url = f"companies/{office['company']}/purchase-orders/"
    made = call(buyer, "post", url, order(office, lines=lines, submit=True))
    assert made.status_code == 201, made.json()
    po = made.json()
    assert po["lines"][0]["bill_only"] is True
    assert po["bill_not_received"] is True and po["receivable"] is False
    # Not offered for a receipt, and refused if picked anyway.
    pending = call(
        store, "get", f"companies/{office['company']}/goods-receipts/pending/"
        f"?supplier={office['local']}"
    ).json()  # fmt: skip
    assert po["id"] not in [o["id"] for o in pending]
    grn = call(
        store, "post", f"companies/{office['company']}/goods-receipts/",
        receipt({**office, "po": po["id"]}, []),
    )  # fmt: skip
    assert grn.status_code == 400
    assert "No items for receipt" in grn.json()["orders"][0]
    # Billed from the order; Submit counts it, and the order is Received.
    bill_id = call(buyer, "post", f"purchase-orders/{po['id']}/bill-not-received/", {}).json()[
        "invoice"
    ]
    bill = call(buyer, "get", f"purchase-invoices/{bill_id}/").json()
    [line] = bill["expense_lines"]
    body = {
        "supplier": bill["supplier"],
        "branch": bill["branch"],
        "bill_no": "AMC/9",
        "bill_date": po["order_date"],
        "bill_total": bill["total"],
        "lines": [{k: line[k] for k in ("item", "unit", "qty", "rate", "gst_rate", "order_line")}],
        "submit": True,
    }
    done = call(buyer, "patch", f"direct-bills/{bill_id}/", body)
    assert done.status_code == 200, done.json()
    with use_tenant(alpha):
        assert PurchaseOrder.objects.get(pk=po["id"]).status == PurchaseOrder.RECEIVED


def test_a_service_line_can_be_closed(buyer, office, alpha):
    from core.models import ItemUnit

    with use_tenant(alpha):
        amc = Item.objects.get(pk=office["amc"])
        unit = amc.stock_unit_id
        ItemUnit.objects.get_or_create(item=amc, unit_id=unit, defaults={"factor": 1})
    lines = [{"item": office["amc"], "unit": unit, "qty": "1", "rate": "12000"}]
    url = f"companies/{office['company']}/purchase-orders/"
    po = call(buyer, "post", url, order(office, lines=lines, submit=True)).json()
    line = po["lines"][0]["id"]
    closed = call(
        buyer, "post", f"purchase-orders/{po['id']}/lines/{line}/close/", {"reason": "Not needed"}
    )
    assert closed.status_code == 200, closed.json()
    with use_tenant(alpha):
        assert PurchaseOrder.objects.get(pk=po["id"]).status == PurchaseOrder.CLOSED
