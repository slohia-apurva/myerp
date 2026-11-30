"""Entry lists page on the server, 25 rows at a time (Sidharth, 2026-11-30: "make sure
these listing screens load faster"): column searches, sorting and totals over every page."""

import datetime

import pytest

from buying.models import PurchaseOrder
from core import paging
from tenancy.context import use_tenant
from tests.test_purchase_orders import TODAY, buyer, call, order, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _page(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in {"view": "all", "page": 1, **params}.items())
    r = call(client, "get", f"companies/{w['company']}/purchase-orders/?{q}")
    assert r.status_code == 200, r.json()
    return r.json()


def _many(client, w, n):
    url = f"companies/{w['company']}/purchase-orders/"
    for _ in range(n):
        assert call(client, "post", url, order(w)).status_code == 201


def test_purchase_orders_come_25_a_page_with_totals_over_every_page(buyer, world, alpha):  # noqa: F811,E501
    _many(buyer, world, 27)
    first = _page(buyer, world)
    assert (first["count"], first["pages"], len(first["results"])) == (27, 2, 25)
    second = _page(buyer, world, page=2)
    assert len(second["results"]) == 2
    ids = {o["id"] for o in first["results"]} | {o["id"] for o in second["results"]}
    assert len(ids) == 27
    with use_tenant(alpha):
        one = PurchaseOrder.objects.first()
    assert first["totals"]["total"] == str(one.total * 27)
    every = _page(buyer, world, page="all")
    assert len(every["results"]) == 27
    # Newest first, as before.
    assert first["results"][0]["id"] == max(ids)


def test_column_searches_and_sort_run_on_the_server(buyer, world, alpha):  # noqa: F811
    url = f"companies/{world['company']}/purchase-orders/"
    local = call(buyer, "post", url, order(world)).json()
    far = call(buyer, "post", url, order(world, "far", submit=True)).json()
    older = (TODAY - datetime.timedelta(days=40)).isoformat()
    small = call(buyer, "post", url, order(world, "small", order_date=older)).json()

    def found(**params):
        return [o["id"] for o in _page(buyer, world, **params)["results"]]

    assert found(supplier="assam") == [far["id"]]
    # Drafts by supplier name: Darjeeling Tea Traders, then Village Farmer; Z to A reversed.
    assert found(number="draft", sort="supplier") == [local["id"], small["id"]]
    assert found(number="draft", sort="-supplier") == [small["id"], local["id"]]
    assert far["id"] not in found(number="draft")
    assert found(status="order") == [far["id"]]
    d = datetime.date.fromisoformat(older)
    assert found(date=d.strftime("%d-%m-%Y")) == [small["id"]]
    assert small["id"] in found(date=d.strftime("%b"))
    assert found(total="90,367") == [small["id"]]
    assert found(transporter="by supplier") == found()
    assert found(supplier="nobody") == []
    by_total = _page(buyer, world, sort="-total")["results"]
    assert [o["total"] for o in by_total] == sorted(
        (o["total"] for o in by_total), key=float, reverse=True
    )  # noqa: E501
    assert found(items="2") == found()


def test_date_search_reads_what_the_list_shows():
    q = str(paging.date_search("d")("25-08-2026"))
    assert "d__day', 25" in q and "d__month', 8" in q and "d__year', 2026" in q
    assert "d__month', 8" in str(paging.date_search("d")("Aug"))
    assert str(paging.date_search("d")("tea")) == str(paging.NOTHING)
