# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""The sales home page (Sidharth, 2026-12-08, preview mockups/role-dashboards/1): only the
person's own records count; an Owner sees everyone's."""

import datetime

import pytest

from selling.models import SalesOrder
from tenancy.context import use_tenant
from tests.test_delivery_notes import LATER, books  # noqa: F401
from tests.test_pick_lists import receive, submit
from tests.test_sales_invoices import body, sales_ledger, sent_note
from tests.test_sales_orders import (  # noqa: F401
    TODAY,
    call,
    client_for,
    order,
    owner,
    seller,
    url,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def home(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/sales-dashboard/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def todo(data):
    return {x["key"]: x["count"] for x in data["todo"]}


def test_order_to_bill(seller, owner, books):
    w = books
    draft = call(seller, "post", url(w), order(w))
    assert draft.status_code == 201, draft.json()
    receive(w, w["bin"], "600", "A-1", LATER)
    so = submit(seller, w, cases="5")
    d = home(seller, w)
    assert d["everyone"] is False and todo(d)["drafts"] == 1
    # The submitted order is due in 7 days and its pick list is open.
    line = next(o for o in d["orders"] if o["order_id"] == so["id"])
    assert (line["status"], line["days"], line["pending"]) == ("picking", 7, "5")
    assert d["figures"]["waiting_orders"] == 0
    # Late once its Delivery By has passed.
    with use_tenant(w["tenant"]):
        SalesOrder.objects.filter(pk=so["id"]).update(
            delivery_date=TODAY - datetime.timedelta(days=2)
        )
    d = home(seller, w)
    assert d["figures"]["late_orders"] == 1
    assert next(o for o in d["orders"] if o["order_id"] == so["id"])["late"] == 2

    # A delivery note sent and not billed, then billed.
    note = sent_note(seller, w)
    d = home(seller, w)
    assert d["figures"]["not_billed_notes"] == 1 and todo(d)["not_billed"] == 1
    listed = call(seller, "get", f"companies/{w['company']}/delivery-notes/?view=not_billed")
    assert [n["id"] for n in listed.json()] == [note["id"]]
    inv = call(seller, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    assert todo(home(seller, w))["invoice_drafts"] == 1
    sales_ledger(w)
    saved = call(seller, "patch", f"sales-invoices/{inv['id']}/", body(inv))
    assert saved.status_code == 200, saved.json()
    done = call(seller, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    d = home(seller, w)
    f = d["figures"]
    assert f["not_billed_notes"] == 0 and f["sold"] == "22800.00"
    assert d["months"][-1] == {"short": f"{TODAY:%b}", "value": "22800.00", "part": True}
    assert d["groups"][0]["share"] == 100
    assert todo(d)["irn"] == 1  # a registered customer needs an e-invoice
    # Due today: to collect this week.
    assert (d["collections"]["total"], d["collections"]["count"]) == ("23940.00", 1)
    assert d["customers"][0]["value"] == "22800.00"

    # Someone else in sales sees none of it; the Owner sees it all.
    other = client_for(w["tenant"], "other@x.in", "sales")
    d = home(other, w)
    assert d["linked"] is False
    assert d["figures"]["sold"] == "0.00" and d["orders"] == [] and todo(d)["drafts"] == 0
    d = home(owner, w)
    assert d["everyone"] is True and d["figures"]["sold"] == "22800.00"
    assert todo(d)["drafts"] == 1


def test_who_may_see_it(seller, world, alpha):
    w = world
    base = f"companies/{w['company']}/sales-dashboard/"
    assert call(seller, "get", f"{base}?branch=999999").status_code == 400
    buyer = client_for(alpha, "buyer@x.in", "purchase")
    assert call(buyer, "get", base).status_code == 403


def test_part_delivered_balance(seller, books):
    """A note sending less than was picked: the order counts as "Part Delivered"
    and its line shows the balance as picked (Sidharth, 2026-12-14, preview
    mockups/so-pending/3)."""
    from tests.test_delivery_notes import body as note_body
    from tests.test_delivery_notes import new_note, picked_list

    w = books
    receive(w, w["bin"], "300", "A-LATE", LATER)
    so, pl = picked_list(seller, w)
    note = new_note(seller, pl)
    less = note_body(note, reasons=[{"line": note["lines"][0]["id"], "reason": "Truck Full"}])
    less["bins"][0]["qty"] = "120"
    sent = call(seller, "patch", f"delivery-notes/{note['id']}/", {**less, "submit": True})
    assert sent.status_code == 200, sent.json()
    d = home(seller, w)
    assert d["figures"]["part_orders"] == 1 and d["figures"]["waiting_orders"] == 0
    line = next(o for o in d["orders"] if o["order_id"] == so["id"])
    assert (line["status"], line["part"], line["pending"], line["ordered"]) == (
        "balance",
        True,
        "5",
        "10",
    )
