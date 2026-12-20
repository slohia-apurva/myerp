"""Reports › Stock › Stock Ageing (Sidharth, 2026-12-19, preview mockups/stock-ageing/1):
age from the day stock first came in, FIFO value, buckets, stores, slow movers."""

from datetime import date
from decimal import Decimal as D

import pytest

from accounts.models import Role, User
from posting.service import StockLine, cancel, post
from tenancy.context import tenant_atomic, use_tenant
from tests.test_posting import books, issue, receive, voucher  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db(databases="__all__")

AS_ON = date(2026, 11, 30)
MAY, OCT, NOV = date(2026, 5, 4), date(2026, 10, 31), date(2026, 11, 10)


@pytest.fixture
def stock(books):  # noqa: F811
    b = books
    with use_tenant(b["tenant"]), tenant_atomic():
        # Tea, no batch: 100 in May and 50 in October; 120 out in November, so the 30
        # left are October's (oldest out first).
        receive(b, 1, "100", "10", MAY)
        receive(b, 2, "50", "12", OCT)
        issue(b, 3, "120", NOV)
        # Green tea batch 1234: 200 in May, half moved bin to store in October. The
        # move is not "new" stock and nothing has gone out since.
        receive(b, 4, "200", "5", MAY, item="green", where="bin", batch="b1234")
        post(
            voucher(b, 5, date(2026, 10, 1), "test_move"),
            stock=[
                StockLine(b["green"], b["bin"], D("-100"), batch=b["b1234"]),
                StockLine(b["green"], b["store"], D("100"), D("5"), batch=b["b1234"]),
            ],
        )
        # A receipt made and cancelled changes nothing.
        receive(b, 6, "10", "99", date(2026, 11, 20))
        cancel("test_receipt", 6)
    return b


@pytest.fixture
def client(books, logged_in):  # noqa: F811
    c = logged_in("alpha", "owner-ageing@x.in")
    with use_tenant(books["tenant"]):
        User.objects.get(email="owner-ageing@x.in").roles.set(Role.objects.filter(code="owner"))
    return c


def ageing(client, b, **params):
    q = "&".join(f"{k}={v}" for k, v in {"as_on": AS_ON.isoformat(), **params}.items())
    res = client.get(
        f"/api/v1/companies/{b['company'].pk}/stock-ageing/?{q}", HTTP_HOST="alpha.localhost"
    )
    assert res.status_code == 200, res.json()
    return res.json()


def test_ages_value_and_buckets(stock, client):
    body = ageing(client, stock)
    s = body["summary"]
    # 30 tea at October's 12 = 360; 200 green at 5 = 1,000.
    assert s["total"] == "1360.00"
    assert [x["value"] for x in s["buckets"]] == ["360.00", "0.00", "0.00", "0.00", "1000.00"]
    assert s["old_value"] == "1000.00" and s["old_lines"] == 1
    # (360 × 30 + 1,000 × 210) / 1,360 = 162.4 days.
    assert s["avg_age"] == 162 and s["oldest"] == 210
    assert (s["items"], s["batches"], s["stores"]) == (2, 1, 1)
    # Oldest first; the batch's age is from May, not from the October move.
    keys = ("item_name", "batch", "bin", "age", "qty", "value")
    got = [tuple(r[k] for k in keys) for r in body["results"]]
    assert got == [
        ("Green tea", "1234", "A-02, Store", 210, "200.000", "1000.00"),
        ("Assam CTC", "", "Store", 30, "30.000", "360.00"),
    ]


def test_total_matches_stock_summary(stock, client):
    body = ageing(client, stock)
    res = client.get(
        f"/api/v1/companies/{stock['company'].pk}/stock-summary/?as_on={AS_ON.isoformat()}",
        HTTP_HOST="alpha.localhost",
    )
    assert res.json()["total_value"] == body["summary"]["total"]


def test_slow_moving_and_last_stock_out(stock, client):
    body = ageing(client, stock)
    s = body["summary"]
    # Green tea came in 210 days ago and nothing went out: slow, never out.
    assert (s["slow_items"], s["slow_value"]) == (1, "1000.00")
    green = [r for r in body["results"] if r["item_name"] == "Green tea"]
    assert {r["status"] for r in green} == {"none"} and green[0]["last_out"] is None
    tea = [r for r in body["results"] if r["item_name"] == "Assam CTC"][0]
    assert tea["status"] == "" and tea["last_out"] == NOV.isoformat()
    # Allowing a full year before an item counts as slow, nothing is.
    assert ageing(client, stock, slow=365)["summary"]["slow_items"] == 0


def test_a_best_before_date_shows(stock, client):
    with use_tenant(stock["tenant"]):
        stock["b1234"].expiry_date = date(2026, 12, 20)
        stock["b1234"].save()
    green = [r for r in ageing(client, stock)["results"] if r["item_name"] == "Green tea"]
    assert {r["status"] for r in green} == {"soon"}
    assert green[0]["best_before"] == "2026-12-20"


def test_by_store_and_filters(stock, client):
    s = ageing(client, stock)["summary"]
    [store] = s["by_store"]
    assert store["total"] == "1360.00" and store["old_share"] == "73.5"
    assert store["buckets"][-1] == "1000.00"
    # The "180+" bar narrows the oldest lines.
    rows = ageing(client, stock, bucket=4)["results"]
    assert {r["item_name"] for r in rows} == {"Green tea"}
    assert ageing(client, stock, item_text="ctc")["count"] == 1
    assert ageing(client, stock, status="none")["count"] == len(rows)


def test_before_anything_came_in_there_is_nothing(stock, client):
    body = ageing(client, stock, as_on="2026-05-01")
    assert body["summary"]["total"] == "0.00" and body["results"] == []


def test_on_an_earlier_day_all_tea_is_from_may(stock, client):
    # On 30-10 the 100 tea from May are all still there: 179 days old.
    body = ageing(client, stock, as_on="2026-10-30")
    tea = [r for r in body["results"] if r["item_name"] == "Assam CTC"]
    assert [(r["age"], r["value"]) for r in tea] == [(179, "1000.00")]


def test_the_print_and_the_right_to_see_stock(stock, client, logged_in):
    res = client.get(
        f"/api/v1/companies/{stock['company'].pk}/stock-ageing/pdf/?as_on={AS_ON.isoformat()}",
        HTTP_HOST="alpha.localhost",
    )
    assert res.status_code == 200 and res["Content-Type"] == "application/pdf"
    with use_tenant(stock["tenant"]):
        Role.objects.create(code="hr", name="HR", permissions=["masters.view"])
    hr = logged_in("alpha", "hr-ageing@x.in")
    with use_tenant(stock["tenant"]):
        User.objects.get(email="hr-ageing@x.in").roles.set(Role.objects.filter(code="hr"))
    res = hr.get(
        f"/api/v1/companies/{stock['company'].pk}/stock-ageing/", HTTP_HOST="alpha.localhost"
    )
    assert res.status_code == 403
