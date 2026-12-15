# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""The warehouse home page (Sidharth, 2026-12-09, preview mockups/role-dashboards/4): the
stock keeper sees the stores on their People record ("Stores"), plus what they made or
what was shared with them; an Owner sees every store."""

import datetime
from decimal import Decimal

import pytest

from accounts.models import User
from core.models import Batch, Package, WarehouseLocation
from tenancy.context import use_tenant
from tests.test_delivery_notes import LATER, books, new_note, picked_list  # noqa: F401
from tests.test_pick_lists import receive, submit
from tests.test_sales_orders import (  # noqa: F401
    TODAY,
    call,
    client_for,
    owner,
    seller,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def home(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/warehouse-dashboard/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def todo(data):
    return {x["key"]: x["count"] for x in data["todo"]}


def keeper(alpha, owner):
    """A storekeeper with a People record ticked "Stores", no stores picked yet."""
    client = client_for(alpha, "keeper@x.in", "storekeeper")
    with use_tenant(alpha):
        uid = User.objects.get(email="keeper@x.in").pk
    made = call(owner, "post", "sales-people/", {"name": "Amit", "is_stores": True, "user": uid})
    assert made.status_code == 201, made.json()
    return client, made.json()["id"]


def test_owner_sees_every_store(owner, seller, world):
    w = world
    receive(w, w["bin"], "600")
    so = submit(seller, w, cases="5")
    d = home(owner, w)
    assert d["everyone"] is True and d["linked"] is True
    assert w["branch"] in [s["id"] for s in d["stores"]]
    assert d["figures"]["to_pick"] == 1 and todo(d)["to_pick"] == 1
    assert [p["order_id"] for p in d["picks"]] == [so["id"]]
    assert len(d["bags"]) == 7 and d["bags"][-1]["part"] is True
    # One store picked; a store that is not theirs is refused.
    assert home(owner, w, store=w["branch"])["figures"]["to_pick"] == 1
    bad = call(owner, "get", f"companies/{w['company']}/warehouse-dashboard/?store=999999")
    assert bad.status_code == 400


def test_keeper_sees_own_stores(owner, seller, world, alpha):
    w = world
    receive(w, w["bin"], "600")
    submit(seller, w, cases="5")
    client, person = keeper(alpha, owner)
    d = home(client, w)
    assert d["everyone"] is False and d["linked"] is False
    assert d["figures"]["to_pick"] == 0 and d["stores"] == []

    # The People form offers every store of the companies, as "Company · Branch".
    choices = call(owner, "get", "sales-people/stores/").json()
    assert w["branch"] in [c["id"] for c in choices] and " · " in choices[0]["name"]
    # "Stores" only for a person ticked Stores; then the store's work shows.
    picked = call(owner, "patch", f"sales-people/{person}/", {"stores": [w["branch"]]})
    assert picked.status_code == 200, picked.json()
    assert picked.json()["store_names"] and picked.json()["stores"] == [w["branch"]]
    d = home(client, w)
    assert d["linked"] is True and d["figures"]["to_pick"] == 1
    assert [s["id"] for s in d["stores"]] == [w["branch"]]

    untick = call(
        owner,
        "patch",
        f"sales-people/{person}/",
        {"is_stores": False, "is_salesman": True, "stores": [w["branch"]]},
    )
    assert untick.status_code == 400 and "stores" in untick.json()


def test_batches_and_bags(owner, world):
    w = world
    soon = TODAY + datetime.timedelta(days=10)
    receive(w, w["bin"], "50", "EXP-1", soon)
    receive(w, w["bin"], "20", "HOLD-1", status=Batch.QUARANTINE)
    receive(w, w["bin"], "30", "FINE-1", TODAY + datetime.timedelta(days=300))
    with use_tenant(w["tenant"]):
        loc = WarehouseLocation.objects.get(pk=w["bin"])
        for n in range(3):
            Package.objects.create(
                company_id=w["company"], seq=900 + n, number=f"PK-T{n}", kind="bag",
                item_id=w["tea"], location=loc, qty=Decimal("10"), left_qty=Decimal("10"),
                voucher_type="test", voucher_id=1, voucher_number="T-1", position=n + 1, of_count=3,
            )  # fmt: skip
    d = home(owner, w)
    rows = {b["number"]: b for b in d["batches"]}
    assert set(rows) == {"EXP-1", "HOLD-1"}
    assert rows["EXP-1"]["label"] == "10 days" and rows["EXP-1"]["kind"] == "bad"
    assert rows["HOLD-1"]["label"].startswith("Quarantine")
    assert d["figures"]["expiring"] == 1 and d["figures"]["quarantine"] == 1
    assert d["bags"][-1]["in"] == 3
    assert sum(g["bags"] for g in d["groups"]) == 3


def test_needs_stock_view(world, alpha):
    w = world
    seller = client_for(alpha, "nostock@x.in", "accountant")
    got = call(seller, "get", f"companies/{w['company']}/warehouse-dashboard/")
    assert got.status_code == 200
    nobody = client_for(alpha, "nobody@x.in", "nothing")
    got = call(nobody, "get", f"companies/{w['company']}/warehouse-dashboard/")
    assert got.status_code == 403


def test_production_picking_shown_apart(owner, world):
    """Manufacturing orders short of materials have their own rows, apart from the
    despatch pick lists, so different people can take each (Sidharth, 2026-12-15)."""
    from tests.test_manufacturing_orders import order, setup_boms, url

    w = world
    setup_boms(owner, w)
    mo = call(owner, "post", url(w), order(w, submit=True)).json()
    d = home(owner, w)
    assert d["figures"]["mo"] == 1 and d["picks"] == [] and d["production_more"] == 0
    [row] = d["production"]
    assert (row["id"], row["number"], row["picked"], row["draft"]) == (
        mo["id"],
        mo["number"],
        False,
        None,
    )
    assert 0 < row["short"] <= row["lines"]


def test_pending_despatch(owner, seller, books):
    """A picked pick list counts as "Pending Despatch" in To Do, and its row in
    "Pick Lists for Despatch" opens the saved draft note once there is one
    (Sidharth, 2026-12-15)."""
    w = books
    receive(w, w["bin"], "300", "A-LATE", LATER)
    so, pl = picked_list(seller, w)
    d = home(owner, w)
    assert todo(d)["picked"] == 1 and d["figures"]["picked"] == 1
    [row] = d["picks"]
    assert (row["id"], row["status"], row["draft"]) == (pl["id"], "picked", None)
    note = new_note(seller, pl)
    assert home(owner, w)["picks"][0]["draft"] == note["id"]
