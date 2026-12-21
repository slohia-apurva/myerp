"""Manufacturing Orders "Ready for Production" and "Waiting for Inputs"
(Sidharth, 2026-12-21, preview mockups/mo-waiting-inputs/1): an open order
with any material not fully picked waits; when stock comes in its short
materials are picked by themselves and it moves to Ready."""

from decimal import Decimal

import pytest

from core.models import Branch, Company
from manufacturing import waiting
from manufacturing.models import ManufacturingOrder
from selling import picking
from tenancy.context import use_tenant
from tests.test_manufacturing_orders import order, setup_boms, url
from tests.test_sales_orders import call, owner, stock_in, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _ids(client, w, view):
    r = call(client, "get", f"{url(w)}?view={view}")
    assert r.status_code == 200, r.json()
    return {o["id"] for o in r.json()}


def test_short_orders_wait_and_move_to_ready_when_stock_comes_in(owner, world):  # noqa: F811
    w = world
    setup_boms(owner, w)
    stock_in(w, "store", "60", item="loose")
    # 40 cases need 96.48 kg; 60 kg in stock: 36.48 short.
    short = call(owner, "post", url(w), order(w, submit=True)).json()
    assert short["lines"][0]["pick_short"] == "36.48"
    assert _ids(owner, w, "waiting") == {short["id"]}
    assert _ids(owner, w, "ready") == set()
    assert _ids(owner, w, "open") == {short["id"]}
    # The list row says what it waits for.
    [row] = call(owner, "get", f"{url(w)}?view=waiting").json()
    assert row["materials"] == 1
    assert [(x["item"], x["short"]) for x in row["waiting"]] == [(w["loose"], "36.48")]
    detail = call(owner, "get", f"manufacturing-orders/{short['id']}/waiting/").json()
    assert detail["lines"][0]["needed"] == "96.48" and detail["lines"][0]["picked"] == "60"
    assert detail["lines"][0]["coming_in"] is None
    # A draft is in neither section.
    draft = call(owner, "post", url(w), order(w, qty="1")).json()
    assert draft["id"] not in _ids(owner, w, "waiting") | _ids(owner, w, "ready")

    # Goods come in: the short kilos are picked by themselves (the 60 kg kept).
    stock_in(w, "bin", "50", item="loose", n=2)
    with use_tenant(w["tenant"]):
        company = Company.objects.get(pk=w["company"])
        branch = Branch.objects.get(pk=w["branch"])
        picking.recheck(company, branch, None)
        mo = ManufacturingOrder.objects.get(pk=short["id"])
        picks = sorted((p.location_id, p.qty) for p in mo.picks.all())
    assert picks == sorted([(w["store"], Decimal("60")), (w["bin"], Decimal("36.48"))])
    assert _ids(owner, w, "ready") == {short["id"]}
    assert _ids(owner, w, "waiting") == set()
    assert call(owner, "get", f"manufacturing-orders/{short['id']}/waiting/").json()["lines"] == []


def test_earliest_due_order_picks_first(owner, world):  # noqa: F811
    w = world
    setup_boms(owner, w)
    late = call(owner, "post", url(w), order(w, qty="5", due_date="2099-12-31", submit=True)).json()
    soon = call(owner, "post", url(w), order(w, qty="5", submit=True)).json()
    assert _ids(owner, w, "waiting") == {late["id"], soon["id"]}
    stock_in(w, "store", "12.06", item="loose")  # what one order of 5 cases needs
    with use_tenant(w["tenant"]):
        company = Company.objects.get(pk=w["company"])
        done = waiting.recheck(company, Branch.objects.get(pk=w["branch"]))
    assert [mo.pk for mo in done] == [soon["id"]]
    assert _ids(owner, w, "ready") == {soon["id"]}
    assert _ids(owner, w, "waiting") == {late["id"]}


def test_dashboard_counts_waiting_and_ready(owner, world):  # noqa: F811
    w = world
    setup_boms(owner, w)
    stock_in(w, "store", "20", item="loose")
    call(owner, "post", url(w), order(w, qty="5", submit=True))  # 12.06 kg: ready
    call(owner, "post", url(w), order(w, qty="40", submit=True))  # waits
    r = call(owner, "get", f"companies/{w['company']}/manufacturing-dashboard/").json()
    assert (r["figures"]["waiting"], r["figures"]["ready"]) == (1, 1)
    todo = {t["key"]: t for t in r["todo"]}
    assert todo["waiting"]["link"] == "manufacturing-orders?show=waiting"
