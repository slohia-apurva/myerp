"""Reports › Sales › Item-wise › Sales Price History (Sidharth, 2026-12-16,
preview mockups/sales-price-history/1): every rate an item was sold at, customer
by customer, against the price list, after rate-difference credit notes."""

import pytest

from tests.test_credit_notes import body as note_body
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401  (fixtures)
from tests.test_sales_register import billed

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/sales-price-history/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_sales_price_history_of_one_item(seller, books):  # noqa: F811
    w = books
    inv = billed(seller, w, salesman=w["ravi"])  # 10 ctn at 2,280
    item = inv["lines"][0]["item"]

    # Nothing picked: no lines.
    assert report(seller, w)["count"] == 0
    # The picker lists the items sold.
    found = call(seller, "get", f"companies/{w['company']}/sales-price-history/?search=1&q=")
    assert [x["id"] for x in found.json()] == [item]

    got = report(seller, w, item=item)
    [row] = got["results"]
    # In the item's main unit: 10 cartons of 24 = 240 at 95.
    assert (row["qty"], row["rate"], row["customer"]) == ("240", "95.00", "Organic Harvest Foods")
    assert row["salesman"] and row["source"] in ("Party price", "Price list", "Typed")
    s = got["summary"]
    assert (s["times"], s["customers"], s["avg"], s["low"], s["high"]) == (
        1,
        1,
        "95.00",
        "95.00",
        "95.00",
    )
    assert s["by_customer"][0]["times"] == 1 and s["chart"]["series"][0]["points"]

    # A rate-difference credit note lowers the rate sold at.
    note = call(seller, "post", f"sales-invoices/{inv['id']}/credit-note/", {"kind": "rate"})
    note = note.json()
    lowered = note_body(
        note,
        reason="rate_lower",
        lines=[{"id": note["lines"][0]["id"], "new_rate": "2180"}],
        submit=True,
    )
    done = call(seller, "patch", f"credit-notes/{note['id']}/", lowered)
    assert done.status_code == 200, done.json()
    # 10 × 100 off 22,800 over 240 = 90.83.
    assert report(seller, w, item=item)["results"][0]["rate"] == "90.83"

    assert report(seller, w, item=item, customer_text="nothing-like-it")["count"] == 0
    bad = call(seller, "get", f"companies/{w['company']}/sales-price-history/?by=x")
    assert bad.status_code == 400
    pdf = call(seller, "get", f"companies/{w['company']}/sales-price-history/pdf/?item={item}")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"


def test_a_buyer_cannot_see_sales_prices(alpha, world):  # noqa: F811
    from tests.test_sales_orders import client_for

    buyer = client_for(alpha, "buyer-only@x.in", "purchase")
    got = call(buyer, "get", f"companies/{world['company']}/sales-price-history/")
    assert got.status_code == 403
