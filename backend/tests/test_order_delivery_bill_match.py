"""Reports › Sales › Orders and Despatch › Order, Delivery and Bill Match (Sidharth,
2026-12-16, preview mockups/order-delivery-bill-match/1): each delivery note line
against its order and its invoice, and any gap."""

import pytest

from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_invoices import sales_ledger, sent_note
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/order-delivery-bill-match/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_a_note_line_goes_from_not_billed_to_matched(seller, books):  # noqa: F811
    w = books
    sales_ledger(w)
    note = sent_note(seller, w)  # 10 cartons at 2,280
    got = report(seller, w)
    [row] = got["results"]
    assert (row["number"], row["match"], row["ordered"], row["delivered"], row["billed"]) == (
        note["number"],
        "not_billed",
        "10",
        "10",
        "0",
    )
    assert (row["gap"], row["gap_value"], row["draft"]) == ("10", "22800.00", None)
    s = got["summary"]
    assert (s["lines"], s["matched"], s["not_billed"], s["not_billed_value"]) == (
        1,
        0,
        1,
        "22800.00",
    )
    assert s["by_customer"][0]["not_billed"] == "22800.00"
    assert report(seller, w, customer=str(w["local"]))["count"] == 1

    # A saved draft invoice turns "Make Invoice" into "Open Saved Draft".
    inv = call(seller, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    assert report(seller, w)["results"][0]["draft"] == inv["id"]
    done = call(seller, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert done.status_code == 200, done.json()

    # Matched lines leave "Gaps only".
    assert report(seller, w)["count"] == 0
    [row] = report(seller, w, show="all")["results"]
    assert (row["match_label"], row["billed"], row["gap"]) == ("Matched", "10", "")
    assert row["invoice_number"] == done.json()["number"]
    assert report(seller, w, show="all", match="not_billed")["count"] == 0
    assert report(seller, w, show="all", customer_text="nothing-like-it")["count"] == 0

    # Under the line: order, pick list, the note and the invoice, with rates.
    trail = report(seller, w, trail=row["key"])["results"]
    assert [t["kind"] for t in trail] == ["order", "pick", "note", "invoice"]
    assert trail[0]["rate"] == trail[-1]["rate"] == "2280.00"

    bad = call(seller, "get", f"companies/{w['company']}/order-delivery-bill-match/?show=x")
    assert bad.status_code == 400
    pdf = call(seller, "get", f"companies/{w['company']}/order-delivery-bill-match/pdf/?show=all")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"


def test_a_buyer_cannot_see_the_match(alpha, world):  # noqa: F811
    from tests.test_sales_orders import client_for

    buyer = client_for(alpha, "buyer-only@x.in", "purchase")
    got = call(buyer, "get", f"companies/{world['company']}/order-delivery-bill-match/")
    assert got.status_code == 403
