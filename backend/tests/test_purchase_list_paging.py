"""The purchase entry lists page on the server, 25 rows at a time (Sidharth, 2026-11-30):
Goods Receipt ("Bills Pending" included, with what is still to bill added up over every
receipt), Purchase Invoice, Purchase Return and Debit Note."""

from decimal import Decimal as D

import pytest

from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import _body, _inv_url, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401
from tests.test_purchase_returns import _bill, _dn_url, _ret_url, _send_back

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _page(client, g, at=None, **params):
    q = "&".join(f"{k}={v}" for k, v in {"page": 1, **params}.items())
    r = call(client, "get", f"{at or url(g)}?{q}")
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


def test_purchase_invoices_page_search_and_sort(buyer, received):  # noqa: F811
    g = received
    draft = call(buyer, "get", f"{_inv_url(g)}draft-from/?receipt={g['receipt']}").json()
    made = call(buyer, "post", _inv_url(g), _body(g, draft))
    assert made.status_code == 201, made.json()
    inv = made.json()

    def found(**params):
        page = _page(buyer, g, at=_inv_url(g), view="all", **params)
        return [r["id"] for r in page["results"]]

    assert found() == [inv["id"]]
    assert found(number="draft") == [inv["id"]]
    assert found(bill=inv["bill_no"]) == [inv["id"]]
    assert found(receipts=g["receipt_number"]) == [inv["id"]]
    assert found(receipts="no grn") == []
    assert found(kind="purchase inv") == [inv["id"]]
    assert found(status="cancel") == []
    assert found(sort="-due") == [inv["id"]]
    page = _page(buyer, g, at=_inv_url(g), view="all")
    assert D(page["totals"]["total"]) == D(inv["total"])


def test_returns_and_debit_notes_page_on_the_server(store, buyer, received):  # noqa: F811
    g = received
    ret = _send_back(store, g)

    def returns(**params):
        page = _page(buyer, g, at=_ret_url(g), **params)
        return [r["id"] for r in page["results"]]

    assert returns(view="all") == [ret["id"]]
    assert returns(view="all", debit="waiting") == [ret["id"]]
    assert returns(view="debit_pending") == []
    assert returns(view="all", reason="damag", receipt=g["receipt_number"]) == [ret["id"]]
    inv = _bill(buyer, g)
    assert returns(view="debit_pending") == [ret["id"]]
    assert returns(view="debit_pending", debit="done") == []

    made = call(buyer, "get", f"{_dn_url(g)}draft-from/?return={ret['id']}").json()
    body = {"invoice": inv["id"], "note_date": TODAY.isoformat(),
            "lines": [{k: ln[k] for k in ("invoice_line", "return_line", "qty")}
                      for ln in made["lines"]]}  # fmt: skip
    note = call(buyer, "post", _dn_url(g), body).json()
    page = _page(buyer, g, at=_dn_url(g), view="all", invoice=inv["number"])
    assert [r["id"] for r in page["results"]] == [note["id"]]
    assert D(page["totals"]["total"]) == D(note["total"])
    assert _page(buyer, g, at=_dn_url(g), view="all", reason="rate")["count"] == 0
