"""Reports › Sales › Salesman-wise › Salesman-wise Sales and Commission (Sidharth,
2026-12-16, preview mockups/salesman-sales-commission/2) and the dated "Commission
and Target" lines on People."""

import calendar
import datetime
from decimal import Decimal as D

import pytest

from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401  (fixtures)
from tests.test_sales_register import billed
from tests.test_salesman_sales_helpers import received

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/salesman-sales/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def month(today=None):
    today = today or datetime.date.today()
    last = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    return today.replace(day=1).isoformat(), last.isoformat()


def test_commission_and_target_from_people(owner, seller, books):  # noqa: F811
    w = books
    start, end = month()
    terms = [
        {"from_date": "2020-04-01", "commission_pct": "2.00", "monthly_target": "50000"},
        {"from_date": start, "commission_pct": "1.00", "monthly_target": "100000"},
    ]
    saved = call(owner, "patch", f"sales-people/{w['ravi']}/", {"terms": terms})
    assert saved.status_code == 200, saved.json()
    assert [t["commission_pct"] for t in saved.json()["terms"]] == ["2.00", "1.00"]
    twice = call(owner, "patch", f"sales-people/{w['ravi']}/", {"terms": terms + terms[-1:]})
    assert twice.status_code == 400

    inv = billed(seller, w, salesman=w["ravi"])  # 10 ctn at 2,280 = 22,800 before GST
    got = report(seller, w, **{"from": start, "to": end})
    [row] = got["results"]
    assert (row["name"], row["invoices"], row["net"], row["target"]) == (
        "Ravi",
        1,
        "22800.00",
        "100000.00",
    )
    # The rate in force on the invoice date: 1% of 22,800.
    assert (row["achieved"], row["rate"], row["commission"]) == ("22.8", "1.00", "228.00")
    s = got["summary"]
    assert (s["net"], s["commission"], s["vs_target"]) == ("22800.00", "228.00", "22.8")
    assert s["top"]["name"] == "Ravi"
    assert any(x["kind"] == "below" for x in s["watch"])
    assert s["months"]["people"] == ["Ravi"]

    # Nothing collected yet: no commission on collected.
    collected = report(seller, w, basis="collected", **{"from": start, "to": end})
    assert collected["results"][0]["commission"] == "0.00"
    assert collected["results"][0]["collected"] == "0.00"
    # Half the invoice comes in (money + TDS): 1% of its pre-GST half, 114.00.
    half = str(D(inv["total"]) / 2)
    received(owner, w, inv, str(D(half) - D("114.00")), tds="114.00")
    collected = report(seller, w, basis="collected", **{"from": start, "to": end})
    row2 = collected["results"][0]
    assert (row2["collected"], row2["commission"]) == (half, "114.00")
    assert collected["summary"]["collected"] == half
    assert collected["summary"]["collected_pct"] == "50.0"  # 11,400 before GST of 22,800 net
    # The fold-out: Ravi's customers.
    [cust] = report(seller, w, lines=row["key"], **{"from": start, "to": end})["results"]
    assert (cust["invoices"], cust["net"], cust["commission"]) == (1, "22800.00", "228.00")
    assert report(seller, w, name="nobody-like-it")["count"] == 0
    assert report(seller, w, last_year="1")["results"][0]["last_year"] == "0.00"

    bad = call(seller, "get", f"companies/{w['company']}/salesman-sales/?basis=x")
    assert bad.status_code == 400
    pdf = call(seller, "get", f"companies/{w['company']}/salesman-sales/pdf/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"


def test_only_a_salesman_gets_commission_lines(owner, world):  # noqa: F811
    made = call(
        owner,
        "post",
        "sales-people/",
        {
            "name": "Store Keeper",
            "is_stores": True,
            "terms": [{"from_date": "2026-04-01", "commission_pct": "1", "monthly_target": "0"}],
        },
    )
    assert made.status_code == 400 and "terms" in made.json()


def test_a_buyer_cannot_see_salesman_sales(alpha, world):  # noqa: F811
    from tests.test_sales_orders import client_for

    buyer = client_for(alpha, "buyer-only@x.in", "purchase")
    got = call(buyer, "get", f"companies/{world['company']}/salesman-sales/")
    assert got.status_code == 403
