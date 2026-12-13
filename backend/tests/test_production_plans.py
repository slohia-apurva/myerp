"""Production Plan (Sidharth, 2026-12-12, preview 8): a project order's products in one
entry, every BOM level opened, common materials added up and compared with stock and
open orders; draft manufacturing orders (inner products first) and draft purchase
orders for the bought shortages are made from it. The plan itself holds nothing."""

import pytest

from buying.models import PurchaseOrder
from core.models import Item, ItemGstRate, ItemPlan, Ledger
from manufacturing.models import ManufacturingOrder
from tenancy.context import use_tenant
from tests.test_boms import add_item, bom, line
from tests.test_sales_orders import TODAY, call, owner, stock_in, world  # noqa: F401
from tests.test_stock_check import planned  # noqa: F401  (fixture)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def test_a_plan_adds_up_every_level_and_makes_the_orders(owner, planned):  # noqa: F811
    w = planned
    box = add_item(w, "Gift Box Outer", unit="pcs")
    shipper = add_item(w, "CFC Shipper", unit="pcs")
    gift = add_item(w, "Diwali Gift Box", unit="pcs")
    with use_tenant(w["tenant"]):
        ItemPlan.objects.filter(item_id=w["tea"]).delete()
        maker = Ledger.objects.get(pk=w["maker"]).party
        Item.objects.filter(pk=w["tea"]).update(default_request_type=Item.MANUFACTURE)
        Item.objects.filter(pk=gift).update(default_request_type=Item.MANUFACTURE)
        Item.objects.filter(pk__in=[w["loose"], box, shipper]).update(
            default_request_type=Item.PURCHASE, preferred_supplier=maker, allow_purchase=True,
            min_order_qty=None,
        )  # fmt: skip
        for i in (box, shipper):
            ItemGstRate.objects.create(item_id=i, valid_from=TODAY.replace(day=1), rate="18")
    for body in (
        bom(w, "tea", [line(w["loose"], "2.4", w["kg"]), line(shipper, "1", w["pcs"])]),
        bom(w, gift, [line(w["tea"], "2", w["pcs"]), line(box, "1", w["pcs"])], unit="pcs"),
    ):
        made = call(owner, "post", "boms/", body)
        assert made.status_code == 201, made.json()
    stock_in(w, "store", "10", item="loose")
    body = {
        "name": "Corporate Diwali Hampers",
        "plan_date": TODAY.isoformat(),
        "branch": w["branch"],
        "use_free_stock": True,
        "lines": [
            {"item": w["tea"], "qty": "10", "unit": w["case"]},  # 240 Packets
            {"item": gift, "qty": "5", "unit": w["pcs"]},
        ],
    }
    url = f"companies/{w['company']}/production-plans/"
    made = call(owner, "post", url, body)
    assert made.status_code == 201, made.json()
    plan = made.json()
    assert "PP" in plan["number"]
    products = {p["item_name"]: p for p in plan["products"]}
    tea = products["Green Tea 100 g"]
    # 240 ordered + 2 a gift box inside 5 boxes.
    assert (tea["ordered"], tea["inside"], tea["to_make"]) == ("240", "10", "250")
    assert tea["inside_of"] == ["Diwali Gift Box"]
    assert [p["item_name"] for p in plan["products"]] == ["Diwali Gift Box", "Green Tea 100 g"]
    mats = {m["item_name"]: m for m in plan["materials"]}
    leaf = mats["Loose Leaf"]
    assert (leaf["needed"], leaf["free"], leaf["shortage"], leaf["state"]) == (
        "25", "10", "15", "short",
    )  # fmt: skip
    assert [u["name"] for u in leaf["used_by"]] == ["Green Tea 100 g"]
    assert (mats["Gift Box Outer"]["needed"], mats["Gift Box Outer"]["shortage"]) == ("5", "5")
    # One shipper a case of 24: 250 Packets need 10.42, so 11 whole shippers.
    assert (mats["CFC Shipper"]["needed"], mats["CFC Shipper"]["shortage"]) == ("11", "11")
    assert plan["to_make_count"] == 2 and plan["to_buy_count"] == 3
    # Nothing is held by the plan: the same report again.
    again = call(owner, "get", f"production-plans/{plan['id']}/").json()
    assert again["materials"] == plan["materials"]

    pos = call(owner, "post", f"production-plans/{plan['id']}/make/", {"what": "pos"})
    assert pos.status_code == 200, pos.json()
    with use_tenant(w["tenant"]):
        [po] = PurchaseOrder.objects.filter(pk__in=[o["id"] for o in pos.json()["made_pos"]])
        assert po.status == "draft" and po.lines.count() == 3
    twice = call(owner, "post", f"production-plans/{plan['id']}/make/", {"what": "pos"})
    assert twice.status_code == 400

    mos = call(owner, "post", f"production-plans/{plan['id']}/make/", {"what": "mos"})
    assert mos.status_code == 200, mos.json()
    made_mos = mos.json()["made_mos"]
    with use_tenant(w["tenant"]):
        rows = ManufacturingOrder.objects.filter(pk__in=[m["id"] for m in made_mos]).order_by("pk")
        assert [(m.item_id, m.qty, m.status) for m in rows] == [
            (w["tea"], 250, "draft"), (gift, 5, "draft"),
        ]  # fmt: skip
    links = call(
        owner, "get", f"companies/{w['company']}/connections/production_plan/{plan['id']}/"
    )
    assert links.status_code == 200, links.json()
    listed = call(owner, "get", f"{url}?page=1")
    assert listed.status_code == 200 and listed.json()["results"][0]["name"] == body["name"]
    pdf = call(owner, "get", f"production-plans/{plan['id']}/pdf/?short=1")
    assert pdf.status_code == 200
