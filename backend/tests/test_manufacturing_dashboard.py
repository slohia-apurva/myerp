# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""The manufacturing home page (Sidharth, 2026-12-09, preview mockups/role-dashboards/5):
the supervisor's own orders (Supervisor linked to them, made by them, shared with them)
and drafts nobody supervises yet; an Owner sees every order."""

import datetime

import pytest

from accounts.models import User
from manufacturing.models import ManufacturingOrder
from tenancy.context import use_tenant
from tests.test_manufacturing_orders import order, setup_boms, url
from tests.test_sales_orders import TODAY, call, client_for, owner, stock_in, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def home(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/manufacturing-dashboard/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def todo(data):
    return {x["key"]: x["count"] for x in data["todo"]}


def test_owner_sees_short_and_late_orders(owner, world):
    w = world
    setup_boms(owner, w)
    stock_in(w, "store", "60", item="loose")
    mo = call(owner, "post", url(w), order(w, submit=True)).json()
    draft = call(owner, "post", url(w), order(w, qty="5")).json()
    d = home(owner, w)
    assert d["everyone"] is True
    f = d["figures"]
    assert (f["drafts"], f["waiting"], f["not_started"], f["due_week"] >= 0) == (1, 1, 1, True)
    [short] = d["shorts"]
    assert (
        short["mo_id"] == mo["id"]
        and short["free"] == "60"
        and short["done"]["status"] == "Nothing yet"
    )
    rows = {o["id"]: o["status"] for o in d["orders"]}
    assert rows == {mo["id"]: "waiting", draft["id"]: "draft"}
    assert todo(d)["drafts"] == 1 and todo(d)["waiting"] == 1
    # Past its Due Date: late.
    with use_tenant(w["tenant"]):
        ManufacturingOrder.objects.filter(pk=mo["id"]).update(
            due_date=TODAY - datetime.timedelta(days=2),
            start_date=TODAY - datetime.timedelta(days=4),
        )
    d = home(owner, w)
    assert d["figures"]["late"] == 1 and todo(d)["not_started"] == 1
    assert next(x for x in d["weeks"] if x["key"] == "late")["count"] == 1
    assert {s["key"] for s in d["statuses"]} == {"late", "draft"}


def test_supervisor_sees_own_orders(owner, world, alpha):
    w = world
    setup_boms(owner, w)
    boss = client_for(alpha, "boss@x.in", "production")
    with use_tenant(alpha):
        uid = User.objects.get(email="boss@x.in").pk
    person = call(
        owner, "post", "sales-people/", {"name": "Rakesh", "is_stores": True, "user": uid}
    )
    assert person.status_code == 201, person.json()
    theirs = call(
        owner, "post", url(w), order(w, submit=True, supervisor=person.json()["id"])
    ).json()
    call(owner, "post", url(w), order(w, submit=True))  # someone else's
    loose = call(owner, "post", url(w), order(w, qty="5")).json()  # a draft nobody supervises
    d = home(boss, w)
    assert d["everyone"] is False and d["linked"] is True
    assert {o["id"] for o in d["orders"]} == {theirs["id"], loose["id"]}


def test_needs_production_view(world, alpha):
    w = world
    nobody = client_for(alpha, "nobody@x.in", "sales")
    got = call(nobody, "get", f"companies/{w['company']}/manufacturing-dashboard/")
    assert got.status_code == 403
