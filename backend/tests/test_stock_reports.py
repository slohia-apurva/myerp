"""Stock Summary and Stock Ledger: read from the stock ledger after a goods receipt."""

from datetime import timedelta

import pytest

from accounts.models import Role
from core.models import Batch, Branch, Brand, Certification, Item, Origin, WarehouseLocation
from tenancy.context import use_tenant
from tests.test_goods_receipts import (  # noqa: F401  (fixtures)
    box_line,
    grn,
    receipt,
    store,
    tea_line,
    url,
)
from tests.test_purchase_orders import (  # noqa: F401  (fixtures)
    TODAY,
    buyer,
    call,
    client_for,
    owner,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def summary(client, g, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return call(client, "get", f"companies/{g['company']}/stock-summary/?{query}")


def ledger(client, g, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return call(client, "get", f"companies/{g['company']}/stock-ledger/?{query}")


@pytest.fixture
def received(store, grn):  # noqa: F811
    made = call(store, "post", url(grn), receipt(grn, [tea_line(grn), box_line(grn)], submit=True))
    assert made.status_code == 201, made.json()
    return made.json()


def test_summary_shows_items_batches_and_bins_with_values(store, grn, received, alpha):  # noqa: F811
    res = summary(store, grn)
    assert res.status_code == 200, res.json()
    body = res.json()
    # Tea 600 x 250 + 6,000 freight; box 30 x 20 + 300 freight (see the goods receipt test).
    assert body["total_value"] == "156900.00"
    got = [(r["item_name"], r["batch"], r["bin"], r["unit"], r["qty"], r["rate"], r["value"])
           for r in body["lines"]]  # fmt: skip
    assert got == [
        ("CTC Tea", "DTT-26-118", "A-02", "kg", "300.000000", "260.00", "78000.00"),
        ("CTC Tea", "DTT-26-118", "A-06", "kg", "300.000000", "260.00", "78000.00"),
        ("Tea Box", "", "Store", "pkt", "30.000000", "30.00", "900.00"),
    ]
    assert all(r["warehouse"] for r in body["lines"])
    # Each batch carries its id, for the link to Batch Trace (Sidharth, 2026-12-01).
    with use_tenant(alpha):
        tea_batch = Batch.objects.get(number="DTT-26-118").pk
    assert [r["batch_id"] for r in body["lines"]] == [tea_batch, tea_batch, None]


def test_bins_read_alone_and_names_show_as_typed(alpha):
    # A bin reads without its rack; branch and area names show exactly as typed.
    with use_tenant(alpha):
        here = Branch(name="Sankrail-2")
        rack = WarehouseLocation(branch=here, kind="rack", name="F01")
        assert str(WarehouseLocation(branch=here, kind="bin", name="A-02", parent=rack)) == "A-02"
        assert str(WarehouseLocation(branch=here, name="Store", is_default=True)) == "Store"


def test_summary_on_a_day_before_the_receipt_is_empty(store, grn, received):  # noqa: F811
    body = summary(store, grn, as_on=(TODAY - timedelta(days=1)).isoformat()).json()
    assert body["lines"] == [] and body["total_value"] == "0"


def test_summary_filters_by_item(store, grn, received):  # noqa: F811
    body = summary(store, grn, item=grn["box"]).json()
    assert [r["item_name"] for r in body["lines"]] == ["Tea Box"]


def test_stock_ledger_lists_each_move_with_a_running_balance(store, grn, received):  # noqa: F811
    res = ledger(store, grn, item=grn["tea"])
    assert res.status_code == 200, res.json()
    body = res.json()
    assert body["opening_qty"] == "0" and body["unit"] == "kg"
    rows = body["rows"]
    assert [(r["qty_in"], r["balance_qty"], r["balance_value"]) for r in rows] == [
        ("300.000000", "300.000000", "78000.00"),
        ("300.000000", "600.000000", "156000.00"),
    ]
    first = rows[0]["entry"]
    assert first["page"] == "goods-receipts" and first["id"] == received["id"]
    assert first["number"] == received["number"]
    assert body["closing_value"] == "156000.00"
    assert [b["number"] for b in body["batches"]] == ["DTT-26-118"]
    assert {r["batch_id"] for r in rows} == {body["batches"][0]["id"]}
    # One bin only.
    one = ledger(store, grn, item=grn["tea"], location=grn["bin2"]).json()
    assert [r["balance_qty"] for r in one["rows"]] == ["300.000000"]


def test_stock_ledger_after_the_period_starts_from_the_opening(store, grn, received):  # noqa: F811
    later = (TODAY + timedelta(days=1)).isoformat()
    body = ledger(store, grn, item=grn["tea"], **{"from": later, "to": later}).json()
    assert body["rows"] == []
    assert (body["opening_qty"], body["opening_value"]) == ("600.000000", "156000.00")


def test_a_cancelled_receipt_shows_its_reversal_and_leaves_nothing(owner, store, grn, received):  # noqa: F811
    res = call(owner, "post", f"goods-receipts/{received['id']}/cancel/", {"reason": "Wrong"})
    assert res.status_code == 200, res.json()
    body = ledger(store, grn, item=grn["tea"]).json()
    assert [r["cancel"] for r in body["rows"]] == [False, False, True, True]
    assert body["closing_qty"] == "0.000000" and body["closing_value"] == "0.00"
    assert summary(store, grn).json()["lines"] == []


def test_stock_reports_need_the_right_to_see_stock(alpha, grn):  # noqa: F811
    with use_tenant(alpha):
        Role.objects.create(code="hr", name="HR", permissions=["masters.view"])
    hr = client_for(alpha, "hr@x.in", "hr")
    assert summary(hr, grn).status_code == 403
    assert ledger(hr, grn, item=grn["tea"]).status_code == 403


def test_the_stock_ledger_needs_an_item(store, grn):  # noqa: F811
    assert ledger(store, grn).status_code == 400


def test_items_show_their_stock_in_the_company(store, grn, received):  # noqa: F811
    path = f"companies/{grn['company']}/item-stock/"
    every = call(store, "get", path).json()["items"]
    assert every[str(grn["tea"])] == "600.000000"
    one = call(store, "get", f"{path}?item={grn['tea']}").json()
    assert (one["qty"], one["value"], one["unit"]) == ("600.000000", "156000.00", "kg")
    assert [b["qty"] for b in one["branches"]] == ["600.000000"]
    assert [(b["number"], b["qty"]) for b in one["batches"]] == [("DTT-26-118", "600.000000")]
    last = one["last_received"]
    assert last["number"] == received["number"] and last["page"] == "goods-receipts"


def test_summary_lines_carry_item_group_and_brand(store, grn, received, alpha):  # noqa: F811
    # Item Group and Brand columns (Sidharth, 2026-12-04).
    with use_tenant(alpha):
        tea = Item.objects.get(name="CTC Tea")
        tea.brand = Brand.objects.create(name="Apurvam")
        tea.save(update_fields=["brand"])
        group = tea.item_group.name if tea.item_group else ""
    lines = summary(store, grn).json()["lines"]
    got = {(r["item_name"], r["item_group"], r["brand"]) for r in lines}
    assert ("CTC Tea", group, "Apurvam") in got
    assert all("item_group" in r and "brand" in r for r in lines)


def test_summary_picks_items_by_origin_and_certification(store, grn, received, alpha):  # noqa: F811
    # "Origin" and "Certification" pickers (Sidharth, 2026-12-24).
    with use_tenant(alpha):
        tea = Item.objects.get(name="CTC Tea")
        assam = Origin.objects.create(name="Assam")
        tea.origin = assam
        tea.save(update_fields=["origin"])
        fair = Certification.objects.get(name="Fairtrade")
        tea.certifications.add(fair)
        eu = Certification.objects.get(name="EU Organic").pk
    lines = summary(store, grn).json()["lines"]
    assert {(r["item_name"], r["origin"]) for r in lines} >= {("CTC Tea", "Assam")}
    by_origin = summary(store, grn, origin=assam.pk).json()
    assert {r["item_name"] for r in by_origin["lines"]} == {"CTC Tea"}
    assert by_origin["total_value"] == "156000.00"
    by_cert = summary(store, grn, certification=fair.pk).json()["lines"]
    assert {r["item_name"] for r in by_cert} == {"CTC Tea"}
    assert summary(store, grn, certification=eu).json()["lines"] == []


def test_summary_quantity_opens_the_ledger_of_its_batch_and_bin(store, grn, received):  # noqa: F811
    # The Quantity link (Sidharth, 2026-12-08) opens the Stock Ledger for the line's item,
    # batch, warehouse and bin up to As On; its closing balance is the line's quantity.
    lines = summary(store, grn).json()["lines"]
    for r in lines:
        params = {"item": r["item"], "to": TODAY.isoformat()}
        params.update(branch=r["branch_id"], location=r["location_id"])
        if r["batch_id"]:
            params["batch"] = r["batch_id"]
        body = ledger(store, grn, **params).json()
        assert body["closing_qty"] == r["qty"], (r, body)


def test_summary_print_is_one_line_per_item_or_with_batch_lines(store, grn, received):  # noqa: F811
    """Stock Summary print and scheduled mail (Sidharth, 2026-12-14): one line per item, or
    each item in bold with its batch and bin lines under it."""
    from core.report_kinds import stock_summary_sheet

    lines = summary(store, grn).json()["lines"]
    items = stock_summary_sheet(lines, batches=False)
    assert items["columns"][1:4] == ["Item Name", "Item Group", "Brand"]
    assert [r[1] for r in items["rows"]] == ["CTC Tea", "Tea Box", ""]
    tea = items["rows"][0]
    assert (tea[4], tea[5], tea[6], tea[7]) == ("kg", "600", "260.00", "1,56,000.00")
    assert items["rows"][-1][-1] == "1,56,900.00" and items["bold"] == []

    batches = stock_summary_sheet(lines, batches=True)
    assert batches["columns"][1:4] == ["Item Name / Batch", "Warehouse", "Bin"]
    assert batches["bold"] == [0, 3]
    assert batches["rows"][0][1].startswith("CTC Tea\n")
    assert [r[1:4] for r in batches["rows"][1:3]] == [
        ["Batch DTT-26-118", batches["rows"][1][2], "A-02"],
        ["Batch DTT-26-118", batches["rows"][2][2], "A-06"],
    ]
    assert batches["rows"][4][1] == "No batch"
