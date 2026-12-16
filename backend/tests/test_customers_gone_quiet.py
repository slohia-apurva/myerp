"""Reports › Sales › Customer-wise › Customers Gone Quiet (Sidharth, 2026-12-16, preview
mockups/customers-gone-quiet/1)."""

import datetime

import pytest

from selling.customers_quiet import _quarter_start
from selling.models import SalesInvoice, SalesOrder
from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401  (fixtures)
from tests.test_sales_register import billed

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]
TODAY = datetime.date.today()


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/customers-gone-quiet/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def ordered_on(w, *days_ago):
    """The one submitted order moved to the first day; copies of it on the others."""
    with use_tenant(w["tenant"]):
        order = SalesOrder.objects.filter(company_id=w["company"]).latest("pk")
        first, *rest = days_ago
        SalesOrder.objects.filter(pk=order.pk).update(
            order_date=TODAY - datetime.timedelta(days=first)
        )
        SalesInvoice.objects.filter(company_id=w["company"]).update(
            invoice_date=TODAY - datetime.timedelta(days=first)
        )
        for n, ago in enumerate(rest, 1):
            copy = SalesOrder.objects.get(pk=order.pk)
            copy.pk = None
            copy.number = f"{order.number}-{n}"
            copy.order_date = TODAY - datetime.timedelta(days=ago)
            copy.save()
        return order.customer_id


def test_customer_past_twice_the_usual_gap(seller, books):  # noqa: F811
    w = books
    billed(seller, w, salesman=w["ravi"])  # 22,800 before GST
    customer = ordered_on(w, 40, 60, 80, 100)  # every 20 days, last 40 days ago
    got = report(seller, w, min="0")
    [row] = got["results"]
    assert row["id"] == customer
    assert (row["days"], row["gap"], row["orders"], row["overdue"]) == (40, 20, 4, "2.0")
    assert row["sales"] == "22800.00" and row["used"]
    s = got["summary"]
    assert (s["quiet"], s["buying"], s["sales"]) == (1, 1, "22800.00")
    assert s["by_salesman"][0]["customers"] == 1

    # Not yet quiet at three times the gap; left out below Min Yearly Sales (₹50,000 default).
    assert report(seller, w, min="0", times="3")["count"] == 0
    assert report(seller, w)["count"] == 0
    # Searches and the salesman filter.
    assert report(seller, w, min="0", customer_text="nobody-like-it")["count"] == 0
    assert report(seller, w, min="0", salesman=w["ravi"])["count"] == 1
    # Two orders are not enough for a usual gap.
    assert report(seller, w, min="0", as_on=(TODAY - datetime.timedelta(days=70)).isoformat())[
        "count"
    ] == 0  # fmt: skip

    bad = call(seller, "get", f"companies/{w['company']}/customers-gone-quiet/?times=9")
    assert bad.status_code == 400
    pdf = call(seller, "get", f"companies/{w['company']}/customers-gone-quiet/pdf/?min=0")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"


def test_financial_quarters():
    assert _quarter_start(datetime.date(2026, 12, 16)) == datetime.date(2026, 10, 1)
    assert _quarter_start(datetime.date(2027, 2, 1)) == datetime.date(2027, 1, 1)
    assert _quarter_start(datetime.date(2026, 4, 1)) == datetime.date(2026, 4, 1)
    assert _quarter_start(datetime.date(2026, 9, 30)) == datetime.date(2026, 7, 1)
