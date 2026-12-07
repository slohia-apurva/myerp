# ruff: noqa: F811  (the purchase order fixtures are imported and used as arguments)
"""Fixed Assets register (Sidharth, 2026-12-07, preview
mockups/fixed-assets/1-fixed-asset-register-preview): the basic master."""

import pytest

from tests.test_purchase_orders import (  # noqa: F401  (fixtures)
    buyer,
    call,
    owner,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def add_ledger(client, company, name, group_name):
    detail = call(client, "get", f"companies/{company}/").json()
    group = next(g["id"] for g in detail["ledger_groups"] if g["name"] == group_name)
    made = call(client, "post", f"companies/{company}/ledgers/", {"name": name, "group": group})
    assert made.status_code == 201, made.json()
    return made.json()["id"]


@pytest.fixture
def plant(owner, world):
    return add_ledger(owner, world["company"], "Plant & Machinery", "Fixed Assets")


def asset(world, plant, **more):
    return {
        "name": "Tea Bag Machine PT 221B #1",
        "group": plant,
        "branch": world["branch"],
        "place": "Line 3",
        "make_model": "IMA · PT 221B",
        "serial_no": "PT221B-2026-0417",
        "supplier": world["far"],
        "bought_on": "2026-09-20",
        "status": "being_installed",
        **more,
    }


def add(client, world, plant, **more):
    return call(
        client, "post", f"companies/{world['company']}/fixed-assets/", asset(world, plant, **more)
    )


def test_an_asset_gets_its_number_and_shows_in_the_list(owner, world, plant):
    made = add(owner, world, plant)
    assert made.status_code == 201, made.json()
    a = made.json()
    assert a["number"] == "FA-00001"
    assert (a["group_name"], a["status_label"]) == ("Plant & Machinery", "Being Installed")
    second = add(owner, world, plant, name="Forklift 2 T", serial_no="")
    assert second.json()["number"] == "FA-00002"
    page = call(owner, "get", f"companies/{world['company']}/fixed-assets/?page=1&name=forklift")
    assert [r["number"] for r in page.json()["results"]] == ["FA-00002"]
    setup = call(owner, "get", f"companies/{world['company']}/fixed-assets/setup/").json()
    assert [g["name"] for g in setup["groups"]] == ["Plant & Machinery"]
    found = call(owner, "get", f"companies/{world['company']}/fixed-assets/suppliers/?q=assam")
    assert [s["id"] for s in found.json()] == [world["far"]]


def test_names_and_serial_numbers_are_unique_in_a_company(owner, world, plant):
    add(owner, world, plant)
    again = add(owner, world, plant, name=" tea bag machine  PT 221B #1", serial_no="")
    assert again.status_code == 400
    assert "already has an asset named" in again.json()["name"][0]
    assert again.json()["existing"]["kind"] == "fixed_asset"
    same_serial = add(owner, world, plant, name="Another machine", serial_no="pt221b-2026-0417")
    assert "is already on another asset" in same_serial.json()["serial_no"][0]


def test_the_group_must_be_an_asset_ledger_and_dates_are_checked(owner, world, plant):
    rent = add_ledger(owner, world["company"], "Rent", "Indirect Expenses")
    bad = add(owner, world, rent)
    assert "under Fixed Assets" in bad.json()["group"][0]
    bad = add(owner, world, plant, supplier=world["shop"])
    assert "suppliers" in bad.json()["supplier"][0]
    bad = add(owner, world, plant, status="in_use")
    assert "put to use" in bad.json()["put_to_use_on"][0]
    bad = add(owner, world, plant, status="in_use", put_to_use_on="2026-09-01")
    assert "before it was bought" in bad.json()["put_to_use_on"][0]
    bad = add(owner, world, plant, opening_cost="-1")
    assert bad.status_code == 400


def test_only_an_owner_adds_or_changes_an_asset(owner, buyer, world, plant):
    refused = add(buyer, world, plant)
    assert refused.status_code == 403
    a = add(owner, world, plant).json()
    changed = call(
        owner,
        "patch",
        f"fixed-assets/{a['id']}/",
        {"status": "in_use", "put_to_use_on": "2026-11-02", "is_active": True},
    )
    assert changed.status_code == 200, changed.json()
    assert changed.json()["status_label"] == "In Use"
    assert call(buyer, "patch", f"fixed-assets/{a['id']}/", {"place": "Line 4"}).status_code == 403
