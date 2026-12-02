"""'Export Filtered to Excel' (Sidharth 2026-12-02): a masters list exports only the
rows its column searches find, over all pages, as a file that imports straight
back (here or in production)."""

import io

import pytest
from openpyxl import load_workbook

from core.models import Item, SalesPerson, Unit
from tenancy.context import use_tenant
from tests.test_exchange import HOST, ITEMS, UNITS, _client, send

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def owner(alpha):
    return _client(alpha, "owner@x.in", "owner")


@pytest.fixture
def viewer(alpha):
    return _client(alpha, "view@x.in", "viewer")


def filtered(client, key, body, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return client.post(
        f"/api/v1/exchange/{key}/?{query}", body, content_type="application/json", HTTP_HOST=HOST
    )


def sheets(res):
    wb = load_workbook(io.BytesIO(res.content))
    return {ws.title: [list(r) for r in ws.values] for ws in wb.worksheets}


def test_a_list_searched_on_screen_exports_the_rows_shown(viewer, alpha):
    with use_tenant(alpha):
        kg = Unit.objects.get(name="Kilogram")
    res = filtered(viewer, "units", {"as": "xlsx", "ids": [kg.pk]})
    assert res.status_code == 200, res.content
    assert "units-filtered-" in res["Content-Disposition"]
    rows = sheets(res)["Units"]
    assert [r[1] for r in rows[1:]] == ["Kilogram"]

    data = filtered(viewer, "units", {"as": "json", "ids": [kg.pk]}).json()
    assert [r[0] for r in data["sheets"][0]["rows"]] == ["Kilogram"]

    assert filtered(viewer, "units", {"as": "xlsx", "ids": "1,2"}).status_code == 400
    # Units are searched on the screen: there is no server search to run.
    assert filtered(viewer, "units", {"as": "xlsx", "search": {"name": "kilo"}}).status_code == 400


def test_a_paged_list_exports_what_its_searches_find_with_their_own_rows(owner, alpha):
    for path, body in (("item-groups", '{"name": "Dairy"}'), ("brands", '{"name": "Apurvam"}')):
        owner.post(f"/api/v1/{path}/", data=body, content_type="application/json", HTTP_HOST=HOST)
    names = ["Ghee 500 ml", "Ghee 1 l", "Butter 100 g", "Old Ghee 200 ml"]
    out = send(
        owner,
        "items",
        {
            "Items": [ITEMS] + [[n, "Goods", "Dairy", "pkt", "0405", "Apurvam"] for n in names],
            "Units of measure": [
                UNITS,
                ["Ghee 500 ml", "Carton", "24", "Packet", "", ""],
                ["Butter 100 g", "Carton", "48", "Packet", "", ""],
            ],
        },
        commit=True,
    ).json()
    assert out["saved"] is True, out
    with use_tenant(alpha):
        Item.objects.filter(name="Old Ghee 200 ml").update(is_active=False)

    res = filtered(owner, "items", {"as": "xlsx", "search": {"name": "ghee"}})
    assert res.status_code == 200, res.content
    got = sheets(res)
    head = got["Items"][0]
    assert sorted(r[head.index("Name")] for r in got["Items"][1:]) == ["Ghee 1 l", "Ghee 500 ml"]
    # The item's own rows come along, and only those of the items exported.
    owners = [r[0] for r in got["Units of measure"][1:]]
    assert set(owners) == {"Ghee 1 l", "Ghee 500 ml"}, owners
    assert "24" in [str(r[2]) for r in got["Units of measure"][1:]]
    # Item numbers come along, so production keeps them.
    assert head[0] == "ID" and "Item number" in head

    # "Show Inactive" ticked: the inactive one too.
    res = filtered(owner, "items", {"as": "xlsx", "search": {"name": "ghee", "inactive": "1"}})
    assert len(sheets(res)["Items"]) == 1 + 3


def test_people_export_by_works_as(owner, alpha):
    with use_tenant(alpha):
        SalesPerson.objects.create(name="Ravi", is_salesman=True)
        SalesPerson.objects.create(name="Mohan", is_purchaser=True)
    res = filtered(owner, "sales-people", {"as": "json", "search": {"works": "purch"}})
    assert res.status_code == 200, res.content
    assert [r[0] for r in res.json()["sheets"][0]["rows"]] == ["Mohan"]
