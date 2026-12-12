"""Production Entry (Sidharth, 2026-12-12, preview 6): one entry per day with
its own batch, materials taken at BOM quantities at what they cost the order,
goods into bins as numbered packages; "Complete The Order" gives every batch
of the order one cost per unit and leaves Work in Progress at nil."""

from decimal import Decimal

import pytest

from core.models import Batch, Company, Item, Package
from manufacturing.models import ManufacturingOrder
from posting import accounts
from posting.models import GLEntry, StockLot
from tenancy.context import use_tenant
from tests.test_boms import bom, line
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_material_issues import bags, give_back, issue, make_order, row, scan
from tests.test_sales_orders import TODAY, call, owner, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def produce(client, w, mo, cartons, batch, complete=False, submit=True, byproducts=()):
    body = {
        "order": mo["id"],
        "date": TODAY.isoformat(),
        "batch_no": batch,
        "complete": complete,
        "puts": [
            {"location": w["bin"], "packages": cartons, "package_type": "carton",
             "package_qty": "24"}
        ],
        "byproducts": list(byproducts),
        "submit": submit,
    }  # fmt: skip
    return call(client, "post", f"companies/{w['company']}/production-entries/", body)


def wip(w):
    with use_tenant(w["tenant"]):
        led = accounts.system_ledger(Company.objects.get(pk=w["company"]), accounts.WIP)
        rows = GLEntry.objects.filter(ledger=led)
        return sum((e.debit - e.credit for e in rows), Decimal("0"))


def tea_value(w):
    with use_tenant(w["tenant"]):
        lots = StockLot.objects.filter(item_id=w["tea"], qty_left__gt=0)
        return sum((x.value_left for x in lots), Decimal("0"))


def setup_order(owner, w):  # noqa: F811
    with use_tenant(w["tenant"]):
        Item.objects.filter(pk=w["tea"]).update(batch_tracked=True)
    call(owner, "post", "boms/", bom(w, "tea", [line(w["loose"], "2.4", w["kg"])]))
    p1, p2, p3 = bags(w, w["loose"], w["bin"], "L1", 3, each="10", rate="10")
    mo = make_order(owner, w)  # 10 cartons of 24 packets: 24 kg of leaf
    rows = [row(scan(owner, mo, p.number).json(), "10") for p in (p1, p2, p3)]
    assert issue(owner, w, mo, rows).status_code == 201  # 30 kg, ₹300
    return mo, (p1, p2, p3)


def test_daily_entries_and_order_closing(owner, books):  # noqa: F811
    w = books
    mo, (_p1, _p2, p3) = setup_order(owner, w)
    now = call(owner, "get", f"manufacturing-orders/{mo['id']}/production-now/").json()
    assert now["to_make"] == "240" and now["made_before"] == "0"

    # Day 1: 5 cartons (120 packets) take 12 kg at ₹10.
    look = call(owner, "post", f"manufacturing-orders/{mo['id']}/production-now/", {"qty": "120"})
    assert look.json()["value"] == "120.00", look.json()
    day1 = produce(owner, w, mo, 5, "B-14")
    assert day1.status_code == 201, day1.json()
    d1 = day1.json()
    assert (d1["status"], d1["value"], d1["qty"]) == ("submitted", "120.00", "120")
    assert [u["qty"] for u in d1["work"]["uses"]] == ["12"]
    assert len(d1["packages"]) == 5 and d1["packages"][0]["batch"] == "B-14"
    with use_tenant(w["tenant"]):
        assert Batch.objects.filter(item_id=w["tea"], number="B-14").exists()
        order = ManufacturingOrder.objects.get(pk=mo["id"])
        assert (order.made_qty, order.status) == (Decimal("5"), "in_process")
    assert wip(w) == Decimal("180.00")  # 300 issued less 120 made
    now = call(owner, "get", f"manufacturing-orders/{mo['id']}/production-now/").json()
    assert now["next_batch"] == "B-15"

    # Back to the store: 4 kg left in the third bag.
    back = {"item": w["loose"], "location": w["bin"], "batch": p3.batch_id, "package": p3.pk}
    assert give_back(owner, w, mo, [{**back, "qty": "4"}]).status_code == 201
    assert wip(w) == Decimal("140.00")

    # The same batch twice is refused.
    again = produce(owner, w, mo, 5, "B-14")
    assert "B-14" in str(again.json()), again.json()

    # Day 2 completes the order: 26 kg really used, 24 kg taken at BOM.
    look = call(
        owner, "post", f"manufacturing-orders/{mo['id']}/production-now/",
        {"qty": "120", "complete": True, "batch_no": "B-15"},
    ).json()  # fmt: skip
    closing = look["closing"]
    assert closing["order_cost"] == "260.00" and closing["adjustment"] == "20.00", closing
    assert [m["difference"] for m in closing["materials"]] == ["2"]
    day2 = call(owner, "patch", f"production-entries/{again.json()['id']}/", {
        "date": TODAY.isoformat(), "batch_no": "B-15", "complete": True, "submit": True,
        "puts": [{"location": w["bin"], "packages": 5, "package_type": "carton",
                  "package_qty": "24"}],
    }) if again.status_code == 400 and again.json().get("id") else produce(
        owner, w, mo, 5, "B-15", complete=True
    )  # fmt: skip
    assert day2.status_code in (200, 201), day2.json()
    d2 = day2.json()
    assert d2["closing_value"] == "20.00"
    assert [r["cost_after"] for r in d2["closing"]["batches"]] == ["130.00", "130.00"]
    assert wip(w) == Decimal("0.00")
    assert tea_value(w) == Decimal("260.00")  # every packet at the one order cost
    with use_tenant(w["tenant"]):
        order = ManufacturingOrder.objects.get(pk=mo["id"])
        assert (order.made_qty, order.status) == (Decimal("10"), "completed")
    posting = call(owner, "get", f"production-entries/{d2['id']}/ledger-posting/").json()
    assert posting["posted"] is True
    pdf = call(owner, "get", f"production-entries/{d2['id']}/pdf/")
    assert pdf.status_code == 200

    # Day 1 cannot go while the order is completed by day 2.
    stuck = call(owner, "post", f"production-entries/{d1['id']}/cancel/", {"reason": "x"})
    assert d2["number"] in str(stuck.json())
    # Cancelling day 2 undoes the closing too.
    done = call(owner, "post", f"production-entries/{d2['id']}/cancel/", {"reason": "Wrong"})
    assert done.status_code == 200, done.json()
    assert wip(w) == Decimal("140.00") and tea_value(w) == Decimal("120.00")
    with use_tenant(w["tenant"]):
        order = ManufacturingOrder.objects.get(pk=mo["id"])
        assert (order.made_qty, order.status) == (Decimal("5"), "in_process")
        made = Package.objects.filter(voucher_type="production_entry", voucher_id=d2["id"])
        assert {k.status for k in made} == {"cancelled"}
    links = call(
        owner, "get", f"companies/{w['company']}/connections/manufacturing_order/{mo['id']}/"
    )
    assert d1["number"] in str(links.json())


def test_nothing_issued_is_refused(owner, books):  # noqa: F811
    w = books
    call(owner, "post", "boms/", bom(w, "tea", [line(w["loose"], "2.4", w["kg"])]))
    bags(w, w["loose"], w["bin"], "L1", 3, each="10", rate="10")
    mo = make_order(owner, w)
    made = produce(owner, w, mo, 1, "", submit=True)
    assert made.status_code == 400
    assert "issue it first" in str(made.json()), made.json()
