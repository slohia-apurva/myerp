"""The Goods Receipt list pages on the server, 25 rows at a time (Sidharth, 2026-11-30),
"Bills Pending" included, with what is still to bill added up over every receipt."""

from decimal import Decimal as D

import pytest

from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _page(client, g, **params):
    q = "&".join(f"{k}={v}" for k, v in {"page": 1, **params}.items())
    r = call(client, "get", f"{url(g)}?{q}")
    assert r.status_code == 200, r.json()
    return r.json()


def test_receipts_page_search_sort_and_bills_pending(store, buyer, grn):  # noqa: F811
    g = grn
    done = call(store, "post", url(g), receipt(g, [box_line(g)], submit=True))
    assert done.status_code == 201, done.json()
    g = {**g, "receipt": done.json()["id"]}
    draft = call(store, "post", url(g), receipt(g, [tea_line(g)], challan_no="X/9"))
    assert draft.status_code == 201, draft.json()
    every = _page(buyer, g, view="all")
    assert every["count"] == 2 and len(every["results"]) == 2
    assert [r["id"] for r in _page(buyer, g, view="all", number="draft")["results"]] == [
        draft.json()["id"]
    ]
    assert [r["id"] for r in _page(buyer, g, view="all", challan="1187")["results"]] == [
        g["receipt"]
    ]
    assert _page(buyer, g, view="all", orders=g["po_number"])["count"] == 2
    assert _page(buyer, g, view="all", status="submit")["count"] == 1
    by_value = [r["stock_value"] for r in _page(buyer, g, view="all", sort="-value")["results"]]
    assert by_value == sorted(by_value, key=D, reverse=True)

    pending = _page(buyer, g, view="unbilled")
    assert [r["id"] for r in pending["results"]] == [g["receipt"]]
    assert D(pending["totals"]["pending"]) == D(pending["results"][0]["bill_pending_value"]) > 0
    assert _page(buyer, g, view="unbilled", days="0")["count"] == 1
    assert _page(buyer, g, view="unbilled", days="3")["count"] == 0
    # The list without ?page stays as it was for other screens.
    assert [r["id"] for r in call(buyer, "get", f"{url(g)}?view=unbilled").json()] == [g["receipt"]]
