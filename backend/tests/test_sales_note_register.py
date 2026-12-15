"""Reports › Sales › Registers › Sales Returns and Credit Notes (Sidharth,
2026-12-16, preview mockups/sales-returns-credit-notes/1): every submitted credit
note with its kind and reason, the GST taken back, the goods back at cost, the
e-invoice, Returns % of Sales, the boxes and Watch, grouped as asked."""

import pytest

from core.models import Company
from tenancy.context import use_tenant
from tests.test_credit_notes import body as note_body
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401  (fixtures)
from tests.test_sales_register import billed

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/sales-returns-credit-notes/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def credit(client, inv, kind, reason, qty):
    note = call(client, "post", f"sales-invoices/{inv['id']}/credit-note/", {"kind": kind}).json()
    line = note["lines"][0]
    done = note_body(note, reason=reason, lines=[{"id": line["id"], "qty": qty}], submit=True)
    got = call(client, "patch", f"credit-notes/{note['id']}/", done)
    assert got.status_code == 200, got.json()
    return got.json()


def test_credit_notes_with_reason_cost_share_and_watch(seller, owner, books):  # noqa: F811
    w = books
    inv = billed(seller, w, salesman=w["ravi"])  # 10 ctn at 2,280 + 5%: taxable 22,800
    back = credit(seller, inv, "goods_back", "damaged", "2")
    kept = credit(seller, inv, "goods_kept", "destroyed", "1")

    got = report(seller, w)
    rows = {r["number"]: r for r in got["results"]}
    assert set(rows) == {back["number"], kept["number"]}
    b = rows[back["number"]]
    assert (b["kind"], b["reason_name"], b["invoice"], b["salesman"]) == (
        "goods_back",
        "Damaged in transit",
        inv["number"],
        "Ravi",
    )
    assert (b["taxable"], b["gst"], b["total"], b["cost"]) == (
        "4560.00",
        "228.00",
        "4788.00",
        "480.00",
    )
    # A registered customer's note needs its e-invoice.
    assert b["irn"] == "missing" and b["irn_label"] == "No IRN"
    k = rows[kept["number"]]
    assert (k["taxable"], k["cost"]) == ("2280.00", "0.00")

    s = got["summary"]
    assert (s["notes"], s["customers"], s["taxable"], s["cost"]) == (2, 1, "6840.00", "480.00")
    assert s["kinds"] == {"goods_back": 1, "goods_kept": 1, "rate": 0}
    # 6,840 of 22,800 sold in the same dates; nothing last year.
    assert (s["sold"], s["share"], s["share_before"]) == ("22800.00", "30.00", None)
    assert s["no_irn"] == 2
    assert s["by_customer"][0]["share"] == "30.00"
    assert [x["name"] for x in s["by_reason"]] == [
        "Goods come back: Damaged in transit",
        "Goods not coming back: Damaged, destroyed at customer",
    ]
    assert {x["kind"] for x in s["watch"]} == {"high", "irn"}
    assert got["totals"] == {
        "lines": 2,
        "taxable": "6840.00",
        "gst": "342.00",
        "total": "7182.00",
        "cost": "480.00",
    }

    # The fold-out: the batch and bin the goods went back into, and their cost.
    lines = call(
        seller, "get", f"companies/{w['company']}/sales-returns-credit-notes/?lines={b['id']}"
    ).json()["lines"]
    [line] = lines
    assert (line["batch"], line["qty"], line["cost"], line["taxable"]) == (
        "A-LATE",
        "2",
        "480.00",
        "4560.00",
    )
    assert line["bin"]

    # Filters and searches.
    assert report(seller, w, kind="goods_back")["totals"]["lines"] == 1
    assert report(seller, w, reason="destroyed")["results"][0]["number"] == kept["number"]
    assert report(seller, w, salesman=w["ravi"])["totals"]["lines"] == 2
    assert report(seller, w, salesman="999999")["totals"]["lines"] == 0
    assert report(seller, w, kind_text="transit")["totals"]["lines"] == 1
    assert report(seller, w, irn_text="no irn")["totals"]["lines"] == 2
    assert report(seller, w, sort="-taxable")["results"][0]["number"] == back["number"]
    bad = call(seller, "get", f"companies/{w['company']}/sales-returns-credit-notes/?kind=x")
    assert bad.status_code == 400

    # Group By Item: one row, both notes, 3 cartons.
    items = report(seller, w, by="item")
    [row] = items["results"]
    assert (row["notes"], row["qty"], row["taxable"], row["cost"]) == (
        2,
        "3 ctn",
        "6840.00",
        "480.00",
    )
    assert report(seller, w, by="reason")["totals"]["lines"] == 2
    assert report(seller, w, by="salesman")["results"][0]["name"] == "Ravi"

    # The coloured print and the mailed schedule.
    for by in ("note", "customer"):
        pdf = call(
            seller, "get", f"companies/{w['company']}/sales-returns-credit-notes/pdf/?by={by}"
        )
        assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    from accounts.models import User
    from core import report_kinds
    from tests.test_sales_orders import TODAY

    with use_tenant(w["tenant"]):
        run = report_kinds.Run(
            User.objects.get(email="owner@x.in"),
            Company.objects.get(pk=w["company"]),
            {},
            None,
            TODAY,
        )
        built = report_kinds.get("sales-returns-credit-notes").build(run)
    assert built.rows == 2 and built.pdf


def test_a_buyer_cannot_see_credit_notes(alpha, world):  # noqa: F811
    from tests.test_sales_orders import client_for

    buyer = client_for(alpha, "buyer-only@x.in", "purchase")
    got = call(buyer, "get", f"companies/{world['company']}/sales-returns-credit-notes/")
    assert got.status_code == 403
