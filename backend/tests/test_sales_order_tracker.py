"""Reports › Sales › Orders and Despatch › Sales Order Tracker (Sidharth, 2026-12-16,
preview mockups/sales-order-tracker/1): every sales order line from order to bill,
with its stage and the next step."""

import pytest

from tests.test_delivery_notes import books  # noqa: F401
from tests.test_pick_lists import submit
from tests.test_sales_invoices import sales_ledger, sent_note
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/sales-order-tracker/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_lines_move_from_waiting_to_billed(seller, books):  # noqa: F811
    w = books
    waiting = submit(seller, w, cases="5", manual=False)
    got = report(seller, w)
    [row] = got["results"]
    assert (row["number"], row["stage"], row["pending"]) == (waiting["number"], "waiting", "5")
    assert row["next"].startswith("Waiting for stock")
    s = got["summary"]
    assert (s["lines"], s["pending"], s["waiting"], s["billed"]) == (1, 1, 1, 0)
    assert s["watch"][-1]["kind"] == "waiting"

    sales_ledger(w)
    note = sent_note(seller, w)  # 10 cartons delivered on a submitted note
    rows = {r["number"]: r for r in report(seller, w)["results"]}
    sold = [r for n, r in rows.items() if n != waiting["number"]][0]
    assert (sold["ordered"], sold["picked"], sold["delivered"], sold["billed"]) == (
        "10",
        "10",
        "10",
        "0",
    )
    assert sold["stage"] == "not_billed" and sold["pending"] == "0"
    assert sold["next"] == f"Make Invoice from {note['number']}"
    assert sold["next_page"] == "delivery-notes" and sold["dn_number"] == note["number"]
    assert report(seller, w)["summary"]["not_billed_value"] == "22800.00"

    inv = call(seller, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    done = call(seller, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    # Billed lines leave "Pending only"; they show under "Billed" and "All".
    assert [r["number"] for r in report(seller, w)["results"]] == [waiting["number"]]
    [row] = report(seller, w, lines="billed")["results"]
    assert (row["stage_label"], row["billed"], row["next"]) == ("Billed", "10", "Done")
    assert row["invoice_number"] == done.json()["number"]
    assert report(seller, w, lines="all")["count"] == 2
    assert report(seller, w, stage="waiting")["count"] == 1
    assert report(seller, w, customer="999999")["count"] == 0
    # The Customer picker sends the ledger id; it must not also search names.
    assert report(seller, w, lines="all", customer=str(w["local"]))["count"] == 2
    assert report(seller, w, item_text="nothing-like-it")["count"] == 0

    # Under the line: its pick list, delivery note and invoice, each in its column.
    trail = report(seller, w, trail=row["key"])["results"]
    assert [t["kind"] for t in trail] == ["pick", "note", "invoice"]
    assert [t["qty"] for t in trail] == ["10", "10", "10"]

    bad = call(seller, "get", f"companies/{w['company']}/sales-order-tracker/?lines=x")
    assert bad.status_code == 400
    pdf = call(seller, "get", f"companies/{w['company']}/sales-order-tracker/pdf/?lines=all")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"


def test_a_buyer_cannot_see_the_tracker(alpha, world):  # noqa: F811
    from tests.test_sales_orders import client_for

    buyer = client_for(alpha, "buyer-only@x.in", "purchase")
    got = call(buyer, "get", f"companies/{world['company']}/sales-order-tracker/")
    assert got.status_code == 403
