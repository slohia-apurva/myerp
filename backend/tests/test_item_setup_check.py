"""Reports › Stock › Item Setup Check (Sidharth, 2026-12-08, previews
mockups/item-setup-check/1-2): items whose setup is not complete for planning,
draft orders, posting and GST to run on their own, with an Owner's "Mark Not
Needed"."""

import datetime
from decimal import Decimal

import pytest

from core.models import (
    Item,
    ItemGroup,
    ItemGroupAccount,
    ItemPlan,
    Ledger,
    LedgerGroup,
    PartyItemPrice,
    PriceList,
)
from manufacturing.models import Bom
from tenancy.context import use_tenant
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

TODAY = datetime.date.today()


def url(w, **params):
    query = "&".join(f"{k}={v}" for k, v in {"items": "all", **params}.items())
    return f"companies/{w['company']}/item-setup-check/?{query}"


def codes(data, item_id) -> list[str]:
    row = next((r for r in data["results"] if r["id"] == item_id), None)
    return [m["code"] for m in row["marks"]] if row else []


@pytest.fixture
def setup(world):  # noqa: F811
    """Green Tea is bought from Leaf Supplier at the head office; Loose Leaf is
    made there, in batches."""
    w = world
    with use_tenant(w["tenant"]):
        supplier = Ledger.objects.get(pk=w["maker"]).party
        Item.objects.filter(pk=w["tea"]).update(
            default_request_type=Item.PURCHASE, preferred_supplier=supplier
        )
        Item.objects.filter(pk=w["loose"]).update(
            default_request_type=Item.MANUFACTURE, batch_tracked=True
        )
        ItemPlan.objects.create(
            item_id=w["tea"], branch_id=w["branch"], fulfilment=ItemPlan.PURCHASE, safety_qty=10
        )
        ItemPlan.objects.create(
            item_id=w["loose"],
            branch_id=w["branch"],
            fulfilment=ItemPlan.MANUFACTURE,
            safety_qty=5,
        )
    return {**w, "supplier": supplier.pk}


def test_marks_what_each_item_lacks(owner, setup):  # noqa: F811
    w = setup
    got = call(owner, "get", url(w))
    assert got.status_code == 200, got.json()
    data = got.json()
    tea = codes(data, w["tea"])
    # Bought, with a supplier ledger here but no lead time and no price.
    assert "P6" in tea and "P7" in tea
    assert not {"P1", "P2", "P4", "P5", "M1"} & set(tea)
    loose = codes(data, w["loose"])
    assert "M1" in loose and "M2" in loose and "P6" not in loose
    # The item group has no ledgers for the company yet.
    assert {"A1", "A2", "A3"} <= set(tea)
    # Freight is a charge: never planned, and no delivery HSN.
    assert not {"P1", "P2", "T2"} & set(codes(data, w["freight"]))
    marks = next(r for r in data["results"] if r["id"] == w["tea"])["marks"]
    p6 = next(m for m in marks if m["code"] == "P6")
    assert p6["amber"] and p6["fix"] == {"kind": "item", "section": "purchase"}
    assert data["tiles"]["checked"] == data["count"] + data["tiles"]["complete"]
    assert data["may_skip"] is True
    assert len(data["checks"]) == 16


def test_filling_in_clears_the_marks(owner, setup):  # noqa: F811
    w = setup
    with use_tenant(w["tenant"]):
        Item.objects.filter(pk=w["tea"]).update(lead_time_days=7)
        PartyItemPrice.objects.create(
            party_id=w["supplier"],
            side=PriceList.BUYING,
            item_id=w["tea"],
            unit_id=w["pcs"],
            rate=Decimal("4"),
            from_date=TODAY - datetime.timedelta(days=3),
        )
        Bom.objects.create(
            number="BOM-1",
            item_id=w["loose"],
            version=1,
            name="Standard",
            is_default=True,
            makes_qty=1,
            makes_unit_id=w["kg"],
        )
        group = ItemGroup.objects.get(name="General")
        ledger = Ledger.objects.filter(company_id=w["company"], party__isnull=True).first()
        ItemGroupAccount.objects.create(
            group=group,
            company_id=w["company"],
            stock_ledger=ledger,
            cogs_ledger=ledger,
            sales_ledger=ledger,
        )
    data = call(owner, "get", url(w)).json()
    assert codes(data, w["tea"]) == []
    assert codes(data, w["loose"]) == ["M2"]


def test_an_expired_price_is_no_rate(owner, setup):  # noqa: F811
    w = setup
    with use_tenant(w["tenant"]):
        PartyItemPrice.objects.create(
            party_id=w["supplier"],
            side=PriceList.BUYING,
            item_id=w["tea"],
            unit_id=w["pcs"],
            rate=Decimal("4"),
            from_date=TODAY - datetime.timedelta(days=30),
            valid_upto=TODAY - datetime.timedelta(days=1),
        )
    assert "P7" in codes(call(owner, "get", url(w)).json(), w["tea"])


def test_in_use_leaves_out_items_never_used(owner, setup):  # noqa: F811
    w = setup
    data = call(owner, "get", url(w, items="in_use")).json()
    assert data["tiles"]["checked"] == 0 and data["count"] == 0


def test_check_filter_and_search(owner, setup):  # noqa: F811
    w = setup
    data = call(owner, "get", url(w, check="M1")).json()
    assert [r["id"] for r in data["results"]] == [w["loose"]]
    data = call(owner, "get", url(w, q_missing="lead time")).json()
    assert [r["id"] for r in data["results"]] == [w["tea"]]
    # The Item Group column search is text, apart from the Item Group filter (an id).
    data = call(owner, "get", url(w, q_group="general", q_name="loose")).json()
    assert [r["id"] for r in data["results"]] == [w["loose"]]
    data = call(owner, "get", url(w, q_group="nothing like this")).json()
    assert data["results"] == []
    data = call(owner, "get", url(w, q_fulfilment="manufacture")).json()
    assert [r["id"] for r in data["results"]] == [w["loose"]]
    data = call(owner, "get", url(w, area="manufacturing")).json()
    assert [r["id"] for r in data["results"]] == [w["loose"]]
    assert call(owner, "get", url(w, check="Z9")).status_code == 400


def test_mark_not_needed(owner, seller, setup):  # noqa: F811
    w = setup
    skip = f"companies/{w['company']}/item-setup-check/skip/"
    made = call(owner, "post", skip, {"item": w["tea"], "check": "P6", "reason": "Bought on call"})
    assert made.status_code == 201, made.json()
    assert "P6" not in codes(call(owner, "get", url(w)).json(), w["tea"])
    shown = call(owner, "get", url(w, skipped="1")).json()
    row = next(r for r in shown["results"] if r["id"] == w["tea"])
    p6 = next(m for m in row["marks"] if m["code"] == "P6")
    assert p6["skipped"] and p6["reason"] == "Bought on call"
    assert row["count"] == len(row["marks"]) - 1
    # Only an Owner may say so.
    refused = call(seller, "post", skip, {"item": w["tea"], "check": "P7"})
    assert refused.status_code == 403
    undone = call(owner, "delete", f"{skip}?item={w['tea']}&check=P6")
    assert undone.status_code == 204
    assert "P6" in codes(call(owner, "get", url(w)).json(), w["tea"])


def test_one_item_for_its_form(owner, setup):  # noqa: F811
    """The item form's "Setup Check" panel asks for one item, in use or not, and
    "Fix ›" opens the new sections of the form (Sidharth, 2026-12-08)."""
    w = setup
    got = call(owner, "get", url(w, item=w["tea"]))
    assert got.status_code == 200, got.json()
    rows = got.json()["results"]
    assert [r["id"] for r in rows] == [w["tea"]]
    fixes = {m["code"]: m["fix"] for m in rows[0]["marks"]}
    assert fixes["P7"] == {"kind": "item", "section": "purchase"}
    loose = call(owner, "get", url(w, item=w["loose"])).json()["results"][0]
    assert {m["code"]: m["fix"] for m in loose["marks"]}["M2"] == {
        "kind": "item",
        "section": "manufacturing",
    }
    # A missing group ledger opens the item's main group (where ledgers are kept).
    with use_tenant(w["tenant"]):
        main = Item.objects.get(pk=w["tea"]).item_group
        while main.parent_id:
            main = main.parent
    assert fixes["A1"] == {"kind": "group", "id": main.pk}
    assert call(owner, "get", url(w, item="x")).status_code == 400


def test_fix_for_a_supplier_without_ledger(owner, setup):  # noqa: F811
    """ "Fix ›" on "Supplier Has No Ledger Here" opens its disabled ledger here, else
    Add ledger under Sundry Creditors with the supplier picked (Sidharth, 2026-12-10)."""
    w = setup
    with use_tenant(w["tenant"]):
        Ledger.objects.filter(pk=w["maker"]).update(is_active=False)
        creditors = LedgerGroup.objects.get(company_id=w["company"], code="sundry_creditors").pk
    fix = lambda: next(  # noqa: E731
        m["fix"]
        for m in call(owner, "get", url(w, item=w["tea"])).json()["results"][0]["marks"]
        if m["code"] == "P5"
    )
    assert fix() == {"kind": "party", "id": w["supplier"], "ledger": w["maker"], "group": creditors}
    with use_tenant(w["tenant"]):
        Ledger.objects.filter(pk=w["maker"]).delete()
    assert fix() == {"kind": "party", "id": w["supplier"], "ledger": None, "group": creditors}
