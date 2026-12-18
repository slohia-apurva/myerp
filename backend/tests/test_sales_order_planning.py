"""Sales order Submit plans its shortages (Sidharth, 2026-11-21): an item the
branch buys that falls below its safety stock gets a draft purchase order,
one per supplier, linked to the order; items to make are noted; Submit never
fails because of it, and "Purchase Orders for Shortages" never orders twice."""

from decimal import Decimal

import pytest

from buying.models import PurchaseOrder
from core.models import Item, ItemPlan
from manufacturing.models import ManufacturingOrder
from tenancy.context import use_tenant
from tests.test_boms import add_item, bom, line
from tests.test_sales_orders import (  # noqa: F401  (fixtures)
    call,
    order,
    owner,
    seller,
    stock_in,
    url,
    world,
)
from tests.test_stock_check import planned  # noqa: F401  (fixture)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def submit(client, w, cartons: str) -> dict:
    lines = [{"item": w["tea"], "unit": w["case"], "qty": cartons, "rate": "2280"}]
    response = call(client, "post", url(w), order(w, lines=lines, submit=True))
    assert response.status_code == 201, response.json()
    return response.json()


def test_submit_makes_a_draft_po_for_the_shortage_once(seller, planned):  # noqa: F811
    w = planned
    stock_in(w, "fg", "420")
    so = submit(seller, w, "25")  # 600 Packets out: Expected -180, safety 600
    [po] = so["purchase_orders"]
    assert po["status"] == "draft" and po["supplier_name"] == "Leaf Supplier"
    with use_tenant(w["tenant"]):
        made = PurchaseOrder.objects.get(pk=po["id"])
        assert made.sales_order_id == so["id"]
        assert [(ln.qty, ln.rate) for ln in made.lines.all()] == [
            (Decimal("120"), Decimal("2040"))
        ]  # refill to 2,400: 2,580 Packets, up to whole steps of 24 Cartons
        assert so["number"] in made.notes
    [line] = so["lines"]
    assert line["expected"] == "-7.5"  # -180 Packets in Cartons
    assert line["cover"] == {
        "kind": "po",
        "text": "Draft PO",
        "order": po["id"],
        "supplier": "Leaf Supplier",
    }
    [note] = so["shortages"]
    assert (note["action"], note["qty"], note["unit_name"]) == ("po", "120", "ctn")

    again = call(seller, "post", f"sales-orders/{so['id']}/plan/", {})
    assert again.status_code == 200, again.json()
    assert len(again.json()["purchase_orders"]) == 1  # the draft is Incoming now


def test_main_fulfilment_purchase_buys_the_shortage_only(seller, planned):  # noqa: F811
    w = planned
    with use_tenant(w["tenant"]):
        ItemPlan.objects.filter(item_id=w["tea"]).delete()
    stock_in(w, "fg", "100")
    so = submit(seller, w, "10")  # 240 Packets out: 140 short = 5.8 Cartons, MOQ 24
    [po] = so["purchase_orders"]
    with use_tenant(w["tenant"]):
        [ln] = PurchaseOrder.objects.get(pk=po["id"]).lines.all()
        assert ln.qty == Decimal("24")


def test_enough_stock_orders_nothing(seller, planned):  # noqa: F811
    w = planned
    stock_in(w, "fg", "3000")
    so = submit(seller, w, "25")
    assert so["purchase_orders"] == []
    assert so["lines"][0]["cover"]["kind"] == "ok"


def test_items_to_make_or_without_supplier_are_noted_and_submit_goes_on(seller, planned):  # noqa: F811
    w = planned
    with use_tenant(w["tenant"]):
        ItemPlan.objects.filter(item_id=w["tea"]).update(fulfilment=ItemPlan.MANUFACTURE)
    so = submit(seller, w, "25")
    assert so["status"] == "ordered" and so["purchase_orders"] == []
    # No BOM: no manufacturing order, noted (Sidharth, 2026-12-08).
    assert so["lines"][0]["cover"] == {"kind": "make_failed", "text": "No MO made", "order": None}
    assert "has no active BOM" in so["shortages"][0]["message"]

    with use_tenant(w["tenant"]):
        ItemPlan.objects.filter(item_id=w["tea"]).update(fulfilment=ItemPlan.PURCHASE)
        Item.objects.filter(pk=w["tea"]).update(preferred_supplier=None)
    so = submit(seller, w, "1")
    assert so["status"] == "ordered" and so["purchase_orders"] == []
    assert so["lines"][0]["cover"]["kind"] == "no_supplier"


def test_preferred_supplier_not_listing_the_item_is_noted_and_submit_goes_on(seller, planned):  # noqa: F811
    """Staging 2026-12-18: Submit failed with HTTP 500 when the item's Preferred
    Supplier lists its products and this item is not one of them."""
    from core.models import PartyProduct

    w = planned
    with use_tenant(w["tenant"]):
        leaf = Item.objects.get(pk=w["tea"]).preferred_supplier
        PartyProduct.objects.create(party=leaf, item_id=w["loose"])  # lists another item only
    so = submit(seller, w, "25")
    assert so["status"] == "ordered" and so["purchase_orders"] == []
    [note] = so["shortages"]
    assert note["action"] == "failed"
    assert "is not bought from this supplier" in note["message"]


def test_items_to_make_get_draft_orders_and_their_materials_are_planned(seller, owner, planned):  # noqa: F811, E501
    """Sidharth, 2026-12-08: a made item gets a draft manufacturing order (no Max
    Stock or Min Order Qty: the shortage plus Retention Sample Qty); its short
    materials get draft POs, or draft MOs of their own, level by level."""
    w = planned
    pouch = add_item(w, "Pouch Laminate", unit="pcs")
    film = add_item(w, "Printed Film", unit="pcs")
    with use_tenant(w["tenant"]):
        ItemPlan.objects.filter(item_id=w["tea"]).delete()
        Item.objects.filter(pk=w["tea"]).update(
            default_request_type=Item.MANUFACTURE, min_order_qty=None, retention_sample_qty=10
        )
        leaf = Item.objects.get(pk=w["tea"]).preferred_supplier
        Item.objects.filter(pk=w["loose"]).update(
            default_request_type=Item.PURCHASE, preferred_supplier=leaf, allow_purchase=True
        )
        Item.objects.filter(pk=pouch).update(default_request_type=Item.MANUFACTURE)
        Item.objects.filter(pk=film).update(default_request_type=Item.PURCHASE)
    tea_bom = bom(w, "tea", [line(w["loose"], "2.4", w["kg"]), line(pouch, "24", w["pcs"])])
    pouch_bom = bom(w, pouch, [line(film, "1", w["pcs"])], unit="pcs")
    for body in (tea_bom, pouch_bom):
        made = call(owner, "post", "boms/", body)
        assert made.status_code == 201, made.json()

    so = submit(seller, w, "10")  # 240 Packets, none in stock
    tea = so["shortages"][0]
    assert tea["action"] == "mo" and tea["qty"] == "250"  # 240 + 10 retention samples
    with use_tenant(w["tenant"]):
        mo = ManufacturingOrder.objects.get(pk=tea["mo"])
        assert (mo.status, mo.sales_order_id, mo.qty) == ("draft", so["id"], Decimal("250"))
        pouch_mo = ManufacturingOrder.objects.get(item_id=pouch)
        assert pouch_mo.status == "draft" and pouch_mo.qty == Decimal("250")
    [cover] = [ln["cover"] for ln in so["lines"]]
    assert cover["kind"] == "mo" and cover["mo"] == mo.pk
    materials = [n for n in so["shortages"] if n.get("used_by")]
    assert [(n["item_name"], n["action"], n["level"]) for n in materials] == [
        ("Loose Leaf", "po", 1),
        ("Pouch Laminate", "mo", 1),
        ("Printed Film", "no_supplier", 2),
    ]
    assert len(so["purchase_orders"]) == 1  # the leaf, for the tea's order
    # Planning again orders nothing twice: the drafts count as Incoming.
    again = call(seller, "post", f"sales-orders/{so['id']}/plan/", {})
    assert again.status_code == 200, again.json()
    with use_tenant(w["tenant"]):
        assert ManufacturingOrder.objects.filter(sales_order_id=so["id"]).count() == 2


def _cylinder(w, supplier=True):
    """A printing cylinder: goods kept out of stock, left with the printer."""
    from core.models import ItemGstRate, ItemUnit, Ledger, Unit
    from tests.test_sales_orders import TODAY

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
            preferred_supplier=Ledger.objects.get(pk=w["maker"]).party if supplier else None,
        )
        ItemUnit.objects.create(item=cyl, unit=nos, factor=1, whole_numbers=True)
        ItemGstRate.objects.create(item=cyl, valid_from=TODAY.replace(day=1), rate="18")
    return {"item": cyl.pk, "unit": nos.pk, "qty": "2", "rate": "6500"}


def test_goods_never_received_go_on_the_draft_po_in_full_once(seller, planned):  # noqa: F811
    """Sidharth, 2026-12-10 (preview mockups/not-despatched/2): a cylinder sold but
    kept by the printer is ordered in full from its Preferred Supplier, on the same
    draft as the order's other shortages, and never twice."""
    w = planned
    cyl = _cylinder(w)
    tea = {"item": w["tea"], "unit": w["case"], "qty": "25", "rate": "2280"}
    made = call(seller, "post", url(w), order(w, lines=[tea, cyl], submit=True))
    assert made.status_code == 201, made.json()
    so = made.json()
    [po] = so["purchase_orders"]  # one supplier, one draft
    with use_tenant(w["tenant"]):
        lines = {ln.item.name: ln.qty for ln in PurchaseOrder.objects.get(pk=po["id"]).lines.all()}
    assert lines["Printing Cylinder"] == Decimal("2")
    note = next(n for n in so["shortages"] if n.get("not_received"))
    assert (note["action"], note["qty"], note["order"]) == ("po", "2", po["id"])
    again = call(seller, "post", f"sales-orders/{so['id']}/plan/", {}).json()
    assert len(again["purchase_orders"]) == 1
    note = next(n for n in again["shortages"] if n.get("not_received"))
    assert note["action"] == "ok" and "Already on a purchase order" in note["message"]


def test_goods_never_received_without_supplier_are_noted(seller, planned):  # noqa: F811
    w = planned
    cyl = _cylinder(w, supplier=False)
    made = call(seller, "post", url(w), order(w, lines=[cyl], submit=True))
    assert made.status_code == 201, made.json()
    so = made.json()
    assert so["purchase_orders"] == []
    [note] = so["shortages"]
    assert note["action"] == "no_supplier"
    assert note["message"] == "The item has no Preferred Supplier."


def _made_tea(w, owner):  # noqa: F811
    with use_tenant(w["tenant"]):
        ItemPlan.objects.filter(item_id=w["tea"]).delete()
        Item.objects.filter(pk=w["tea"]).update(
            default_request_type=Item.MANUFACTURE, min_order_qty=None, retention_sample_qty=10
        )
        Item.objects.filter(pk=w["loose"]).update(default_request_type=Item.PURCHASE)
    made = call(owner, "post", "boms/", bom(w, "tea", [line(w["loose"], "2.4", w["kg"])]))
    assert made.status_code == 201, made.json()


def test_sales_orders_for_the_same_product_grow_one_draft_mo(seller, owner, planned):  # noqa: F811
    """Sidharth, 2026-12-12 (preview 9): a second sales order short of the same
    product adds to the draft order (no second Retention Sample), cancelling it takes
    its quantity back off, and once the order is submitted the next one starts a new
    draft."""
    from manufacturing.models import MoSalesOrder

    w = planned
    _made_tea(w, owner)
    first = submit(seller, w, "10")  # 240 Packets + 10 retention samples
    second = submit(seller, w, "5")  # 120 more, 10 of them from the spare samples
    note = second["shortages"][0]
    assert (note["action"], note["joined"], note["mo_qty"], note["mo_orders"]) == (
        "mo", True, "360", 2,
    )  # fmt: skip
    with use_tenant(w["tenant"]):
        [mo] = ManufacturingOrder.objects.filter(item_id=w["tea"])
        assert mo.qty == Decimal("360") and mo.sales_order_id == first["id"]
        rows = list(MoSalesOrder.objects.filter(order=mo).values_list("sales_order", "qty"))
        assert rows == [(first["id"], Decimal("250")), (second["id"], Decimal("110"))]
        # Materials worked out again: 2.4 kg a carton of 24 Packets.
        assert mo.lines.get().required == Decimal("36")
    shown = call(owner, "get", f"manufacturing-orders/{mo.pk}/").json()
    assert [r["number"] for r in shown["for_sales"]] == [first["number"], second["number"]]
    cancel = call(owner, "post", f"sales-orders/{second['id']}/cancel/", {"reason": "Trial"})
    assert cancel.status_code == 200, cancel.json()
    with use_tenant(w["tenant"]):
        mo.refresh_from_db()
        assert mo.qty == Decimal("250") and mo.for_sales.count() == 1
    # Removed by hand on the draft: nothing left to make, the draft goes.
    [row] = shown["for_sales"][:1]
    gone = call(owner, "post", f"manufacturing-orders/{mo.pk}/for-sales/{row['id']}/remove/", {})
    assert gone.status_code == 200 and gone.json() == {"deleted": True}
    # A submitted order is never grown: the next sales order makes a new draft.
    third = submit(seller, w, "2")
    with use_tenant(w["tenant"]):
        mo = ManufacturingOrder.objects.get(pk=third["shortages"][0]["mo"])
        ManufacturingOrder.objects.filter(pk=mo.pk).update(status="not_started")
    fourth = submit(seller, w, "1")
    assert fourth["shortages"][0]["mo"] != mo.pk and not fourth["shortages"][0].get("joined")


def test_a_sales_order_covered_by_an_existing_mo_makes_none(seller, owner, planned):  # noqa: F811
    """Sidharth, 2026-12-12: an order already making enough (here 1,000 with no sales
    order) covers a sales order for 80: no new order, the sales order is listed on it."""
    from tests.test_manufacturing_orders import order as mo_body

    w = planned
    _made_tea(w, owner)
    body = mo_body(w, qty="1000", unit=w["pcs"])
    mo = call(owner, "post", f"companies/{w['company']}/manufacturing-orders/", body)
    assert mo.status_code == 201, mo.json()
    so = submit(seller, w, "2")  # 48 Packets
    assert not [n for n in so["shortages"] if n["action"] == "mo"]
    with use_tenant(w["tenant"]):
        assert ManufacturingOrder.objects.filter(item_id=w["tea"]).count() == 1
    shown = call(owner, "get", f"manufacturing-orders/{mo.json()['id']}/").json()
    assert [(r["number"], r["qty"], r["covered"]) for r in shown["for_sales"]] == [
        (so["number"], "0", True)
    ]
