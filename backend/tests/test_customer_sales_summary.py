"""Reports › Sales › Customer-wise › Customer-wise Sales Summary (Sidharth,
2026-12-16, preview mockups/customer-wise-sales-summary/1): per customer the
invoices, taxable, GST, credit notes, net sales, share, change, still owed and a
grade, with the items each customer bought under the line."""

import pytest

from core.models import Company
from tenancy.context import use_tenant
from tests.test_credit_notes import body as note_body
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401  (fixtures)
from tests.test_sales_register import billed

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/customer-sales-summary/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_customer_summary_net_of_credit_notes(seller, owner, books):  # noqa: F811
    w = books
    inv = billed(seller, w, salesman=w["ravi"])  # 10 ctn at 2,280
    note = call(seller, "post", f"sales-invoices/{inv['id']}/credit-note/", {"kind": "goods_kept"})
    note = note.json()
    kept = note_body(
        note, reason="destroyed", lines=[{"id": note["lines"][0]["id"], "qty": "1"}], submit=True
    )
    assert call(seller, "patch", f"credit-notes/{note['id']}/", kept).status_code == 200

    got = report(seller, w)
    [row] = got["results"]
    assert row["name"] == "Organic Harvest Foods"
    assert (row["invoices"], row["taxable"], row["notes"], row["net"]) == (
        1,
        "22800.00",
        "-2280.00",
        "20520.00",
    )
    assert row["share"] == "100.0" and row["new"] is True
    assert row["grade"] in ("A", "B", "C")
    assert got["totals"]["net"] == "20520.00"
    assert got["summary"]["customers"] == 1

    # Without credit notes the whole invoice counts.
    assert report(seller, w, notes="0")["results"][0]["net"] == "22800.00"
    # The items behind the line.
    [item] = report(seller, w, items=row["key"])["results"]
    assert (item["qty"], item["net"], item["share"]) == ("9", "20520.00", "100.0")
    # Filters and searches.
    assert report(seller, w, customer="organic")["count"] == 1
    assert report(seller, w, customer="nothing-like-it")["count"] == 0
    assert report(seller, w, same_pan="1")["count"] == 1
    assert report(seller, w, compare="none")["results"][0]["new"] is False
    bad = call(seller, "get", f"companies/{w['company']}/customer-sales-summary/?compare=x")
    assert bad.status_code == 400

    pdf = call(seller, "get", f"companies/{w['company']}/customer-sales-summary/pdf/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    from accounts.models import User
    from core import report_kinds

    with use_tenant(w["tenant"]):
        run = report_kinds.Run(
            User.objects.get(email="owner@x.in"),
            Company.objects.get(pk=w["company"]),
            {},
            None,
            TODAY,
        )
        built = report_kinds.get("customer-sales-summary").build(run)
    assert built.rows == 1 and built.pdf


def test_a_buyer_cannot_see_customer_sales(alpha, world):  # noqa: F811
    from tests.test_sales_orders import client_for

    buyer = client_for(alpha, "buyer-only@x.in", "purchase")
    got = call(buyer, "get", f"companies/{world['company']}/customer-sales-summary/")
    assert got.status_code == 403
