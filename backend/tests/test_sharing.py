# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""The "Share With" box (Sidharth, 2026-12-08, preview mockups/role-dashboards/2): an
entry shared with a person shows on their home page and gives them a bell notice.
Sharing only shows; it never lets them change the entry."""

import pytest

from accounts.models import User
from audit.models import AuditEntry
from core.models import Notification
from tenancy.context import use_tenant
from tests.test_pick_lists import receive, submit
from tests.test_sales_orders import (  # noqa: F401
    call,
    client_for,
    owner,
    seller,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def uid(alpha, email):
    with use_tenant(alpha):
        return User.objects.get(email=email).pk


def home(client, w):
    got = call(client, "get", f"companies/{w['company']}/sales-dashboard/")
    assert got.status_code == 200, got.json()
    return got.json()


def test_share_an_order(seller, world, alpha):
    w = world
    receive(w, w["bin"], "600")
    so = submit(seller, w, cases="5")
    other = client_for(alpha, "other@x.in", "sales")
    assert home(other, w)["orders"] == []
    where = f"shares/?type=sales_order&id={so['id']}"
    got = call(seller, "get", where).json()
    assert got["rows"] == [] and uid(alpha, "other@x.in") in [p["id"] for p in got["people"]]

    body = {"type": "sales_order", "id": so["id"], "user": uid(alpha, "other@x.in")}
    shared = call(seller, "post", "shares/", body)
    assert shared.status_code == 201, shared.json()
    rows = shared.json()["rows"]
    assert [(r["name"], r["shared_by_name"]) for r in rows] == [("Other", "Seller")]
    assert uid(alpha, "other@x.in") not in [p["id"] for p in shared.json()["people"]]
    # Their bell, their home page and the order's Activity.
    with use_tenant(alpha):
        note = Notification.objects.get(user__email="other@x.in")
        assert note.title == f"Seller shared Sales Order {so['number']} with you"
        assert note.link.endswith(f"/sales-orders?view={so['id']}")
        assert AuditEntry.objects.filter(
            record_type="sales_order", record_id=so["id"], changes__0__new="Shared with Other"
        ).exists()
    assert [o["order_id"] for o in home(other, w)["orders"]] == [so["id"]]
    # Once only; a person from the list only.
    again = call(seller, "post", "shares/", body)
    assert again.status_code == 400 and "Already shared" in str(again.json())
    bad = call(seller, "post", "shares/", {**body, "user": 999999})
    assert bad.status_code == 400

    # Taken off: gone from their home page.
    off = call(seller, "delete", f"shares/{rows[0]['id']}/")
    assert off.status_code == 200 and off.json()["rows"] == []
    assert home(other, w)["orders"] == []


def test_only_who_may_see_the_entry(seller, world, alpha):
    w = world
    receive(w, w["bin"], "600")
    so = submit(seller, w, cases="5")
    buyer = client_for(alpha, "buyer@x.in", "purchase")
    got = call(buyer, "get", f"shares/?type=sales_order&id={so['id']}")
    assert got.status_code in (403, 404)
    assert call(seller, "get", "shares/?type=nothing&id=1").status_code == 404


def test_share_an_item(seller, world, alpha):
    """A master shared by every company is shared within the company being worked in;
    its Activity stays with the group-wide change log."""
    w = world
    client_for(alpha, "other@x.in", "sales")
    other = uid(alpha, "other@x.in")
    where = f"shares/?type=item&id={w['tea']}&company={w['company']}"
    got = call(seller, "get", where)
    assert got.status_code == 200, got.json()
    assert other in [p["id"] for p in got.json()["people"]]
    # With no company given, the first one the person may work in.
    first = call(seller, "get", f"shares/?type=item&id={w['tea']}")
    assert first.status_code == 200, first.json()
    body = {"type": "item", "id": w["tea"], "user": other, "company": w["company"]}
    shared = call(seller, "post", "shares/", body)
    assert shared.status_code == 201, shared.json()
    with use_tenant(alpha):
        note = Notification.objects.get(user__email="other@x.in")
        assert note.title.startswith("Seller shared Item ") and note.company_id == w["company"]
        assert note.link == f"#/items?open={w['tea']}"
        assert AuditEntry.objects.filter(
            record_type="item",
            record_id=w["tea"],
            company=None,
            changes__0__new="Shared with Other",
        ).exists()
    log = call(seller, "get", f"audit/?type=item&id={w['tea']}").json()["entries"]
    assert log[0]["changes"][0]["new"] == "Shared with Other"
    off = call(seller, "delete", f"shares/{shared.json()['rows'][0]['id']}/")
    assert off.status_code == 200 and off.json()["rows"] == []


def test_shared_customer_brings_its_orders(seller, world, alpha):
    w = world
    receive(w, w["bin"], "600")
    so = submit(seller, w, cases="5")
    other = client_for(alpha, "other@x.in", "sales")
    assert home(other, w)["orders"] == []
    body = {"type": "ledger", "id": w["local"], "user": uid(alpha, "other@x.in")}
    assert call(seller, "post", "shares/", body).status_code == 201
    with use_tenant(alpha):
        note = Notification.objects.get(user__email="other@x.in")
        assert note.link == f"#/companies/{w['company']}/ledgers?open={w['local']}"
    assert [o["order_id"] for o in home(other, w)["orders"]] == [so["id"]]


def test_masters_need_masters_view(world, alpha):
    w = world
    nobody = client_for(alpha, "nobody@x.in", "nothing")
    got = call(nobody, "get", f"shares/?type=item&id={w['tea']}&company={w['company']}")
    assert got.status_code in (403, 404)
