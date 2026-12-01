"""The pick list print (Sidharth, 2026-11-25): each item shows its code, and the
quantity to pick in the stock unit with the unit just above it under it."""

import datetime

import pytest

from selling.pick_lists import _with_print_units
from selling.pick_print import next_qty
from tests.test_pick_lists import picked, receive, submit
from tests.test_sales_orders import TODAY, owner, seller, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def test_stock_unit_first_with_item_code(seller, world):  # noqa: F811
    receive(world, world["bin"], "300", "A-LATE", TODAY + datetime.timedelta(days=200))
    pl = picked(seller, submit(seller, world, cases="2"))
    from tenancy.context import use_tenant

    with use_tenant(world["tenant"]):
        _with_print_units(pl)
    item = pl["items"][0]
    assert item["item_number"] == "ITEM-81"
    # 2 cartons of 24 packets: pick 48 packets, "2 ctn" under it.
    assert item["rows"][0]["qty"] == "48"
    assert next_qty(item, item["rows"][0]["qty"]) == f"2 {item['next_unit_name']}"
    assert next_qty(item, "10") == f"0.417 {item['next_unit_name']}"
    got = seller.get(f"/api/v1/pick-lists/{pl['id']}/pdf/", HTTP_HOST="alpha.localhost")
    assert got.status_code == 200 and got["Content-Type"] == "application/pdf"


def test_no_second_line_without_a_bigger_unit():
    assert next_qty({"next_factor": "", "next_unit_name": ""}, "12.5") == ""
