"""Reports › Sales › Item-wise › Rate Variance (Sidharth, 2026-12-16, preview
mockups/sales-rate-variance/1): sales below the price list or party price and
rate-difference credit notes, with what they gave away."""

import pytest

from tests.test_credit_notes import body as note_body
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401  (fixtures)
from tests.test_sales_register import billed

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/sales-rate-variance/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_rate_credit_note_is_given_away(seller, books):  # noqa: F811
    w = books
    inv = billed(seller, w, salesman=w["ravi"])  # 10 ctn at 2,280
    got = report(seller, w)
    assert got["summary"]["lines"] == 1 and got["summary"]["given"] in ("0", "0.00")

    note = call(seller, "post", f"sales-invoices/{inv['id']}/credit-note/", {"kind": "rate"})
    note = note.json()
    lower = note_body(
        note, reason="rate_lower", lines=[{"id": note["lines"][0]["id"], "new_rate": "2200"}]
    )
    done = call(seller, "patch", f"credit-notes/{note['id']}/", {**lower, "submit": True})
    assert done.status_code == 200, done.json()

    got = report(seller, w)
    [row] = got["results"]
    assert (row["kind"], row["list"], row["rate"], row["diff"]) == (
        "note",
        "2280.00",
        "2200.00",
        "-80.00",
    )
    assert (row["given"], row["how"], row["salesman"]) == ("800.00", "Rate credit note", "Ravi")
    s = got["summary"]
    assert (s["notes"], s["notes_total"], s["given"]) == (1, "800.00", "800.00")
    assert s["by_salesman"][0]["lines"] == 1 and s["by_customer"][0]["given"] == "800.00"
    assert s["watch"][0]["kind"] == "notes"
    assert got["totals"]["given"] == "800.00"

    # Under the line: its order, then earlier rates (none here).
    trail = report(seller, w, trail=row["key"])["results"]
    assert trail[0]["kind"] == "order"
    # Without credit notes, or by last rate, nothing is below.
    assert report(seller, w, notes="0")["count"] == 0
    assert report(seller, w, notes="0", compare="last")["count"] == 0
    assert report(seller, w, customer_text="nothing-like-it")["count"] == 0
    bad = call(seller, "get", f"companies/{w['company']}/sales-rate-variance/?compare=x")
    assert bad.status_code == 400
    pdf = call(seller, "get", f"companies/{w['company']}/sales-rate-variance/pdf/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"


def test_a_buyer_cannot_see_sales_rate_variance(alpha, world):  # noqa: F811
    from tests.test_sales_orders import client_for

    buyer = client_for(alpha, "buyer-only@x.in", "purchase")
    got = call(buyer, "get", f"companies/{world['company']}/sales-rate-variance/")
    assert got.status_code == 403
