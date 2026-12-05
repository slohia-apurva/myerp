# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Purchase › Purchase Returns and Debit Notes (Sidharth, 2026-12-05,
preview mockups/purchase-returns-debit-notes/1)."""

import datetime
from decimal import Decimal as D

import pytest

from buying.models import Gstr2bLine, Gstr2bReturn
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import _body, _inv_url, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401
from tests.test_purchase_returns import _bill, _dn_url, _send_back

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

FROM = TODAY - datetime.timedelta(days=30)


def report(client, g, **params):
    params.setdefault("from", FROM.isoformat())
    params.setdefault("to", TODAY.isoformat())
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{g['company']}/purchase-returns-debit-notes/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def _note(client, g, ret, inv):
    made = call(client, "get", f"{_dn_url(g)}draft-from/?return={ret['id']}").json()
    body = {"invoice": inv["id"], "note_date": TODAY.isoformat(),
            "lines": [{k: ln[k] for k in ("invoice_line", "return_line", "qty")}
                      for ln in made["lines"]],
            "submit": True}  # fmt: skip
    done = call(client, "post", _dn_url(g), body)
    assert done.status_code == 201, done.json()
    return done.json()


def test_a_return_waits_for_its_debit_note_then_shows_settled(store, buyer, received):
    g = received
    ret = _send_back(store, g)
    inv = _bill(buyer, g)

    data = report(buyer, g, tab="returns")
    assert data["count"] == 1
    r = data["results"][0]
    assert (r["number"], r["qty"], r["unit"], r["reason_name"]) == (
        ret["number"],
        "3",
        r["unit"],
        "Damaged in transit",
    )
    assert D(r["due"]) > 0 and r["notes"] == [] and r["draft"] is None
    sm = data["summary"]
    assert (sm["returns"], sm["due_returns"], sm["notes"]) == (1, 1, 0)
    assert [w["kind"] for w in sm["watch"]] == ["due"]
    assert report(buyer, g, tab="returns", supplier_text="nobody")["count"] == 0

    note = _note(buyer, g, ret, inv)
    r = report(buyer, g, tab="returns")["results"][0]
    assert r["due"] == "0.00" and [n["number"] for n in r["notes"]] == [note["number"]]

    data = report(buyer, g)
    assert data["tab"] == "notes" and data["count"] == 1
    n = data["results"][0]
    assert (n["number"], n["kind"], n["taxable"], n["invoice"]) == (
        note["number"],
        "returned",
        "60.00",
        inv["number"],
    )
    assert [x["number"] for x in n["returns"]] == [ret["number"]]
    assert n["b2"] == ""  # no GSTR-2B uploaded yet
    assert data["summary"]["kinds"]["returned"] == 1
    assert data["summary"]["watch"][0]["kind"] == "number"  # no supplier note number typed
    # Fold-out: the item lines of the note.
    base = f"companies/{g['company']}/purchase-returns-debit-notes"
    lines = call(buyer, "get", f"{base}/?lines={n['id']}")
    assert [(x["item"], x["qty"], x["return"]) for x in lines.json()["lines"]] == [
        ("Tea Box", "3", ret["number"])
    ]
    # Kind filter, number search and group by supplier and reason.
    assert report(buyer, g, kind="rate")["count"] == 0
    assert report(buyer, g, number_text=note["number"])["count"] == 1
    by = report(buyer, g, by="supplier")["results"][0]
    assert (by["notes"], by["taxable"]) == (1, "60.00")
    assert report(buyer, g, by="reason")["results"][0]["name"].startswith("Goods returned")


def test_debit_notes_checked_against_gstr_2b(store, buyer, received, alpha):
    g = received
    ret = _send_back(store, g)
    inv = _bill(buyer, g)
    note = _note(buyer, g, ret, inv)
    if not D(note["total"]) > D(note["taxable_total"]):
        pytest.skip("the box carries no GST")
    with use_tenant(alpha):
        two_b = Gstr2bReturn.objects.create(
            company_id=g["company"], gstin="19AAAAA0000A1Z5", period=TODAY.replace(day=1)
        )
    assert report(buyer, g)["results"][0]["b2"] == "missing"
    with use_tenant(alpha):
        line = Gstr2bLine.objects.create(
            ret=two_b, kind="credit", supplier_gstin="19BBBBB0000B1Z5", number="CN1", key="cn1",
            taxable=D("60.00"), debit_note_id=note["id"],
        )  # fmt: skip
    assert report(buyer, g)["results"][0]["b2"] == "found"
    with use_tenant(alpha):
        Gstr2bLine.objects.filter(pk=line.pk).update(taxable=D("70.00"))
    data = report(buyer, g)
    assert (data["results"][0]["b2"], data["results"][0]["b2_taxable"]) == ("differs", "70.00")
    assert data["summary"]["differs"] == 1
    assert "differs" in {w["kind"] for w in data["summary"]["watch"]}
    assert report(buyer, g, b2_text="differs")["count"] == 1


def test_the_prints_and_who_may_see_it(store, buyer, received, alpha):
    g = received
    ret = _send_back(store, g)
    _note(buyer, g, ret, _bill(buyer, g))
    base = f"companies/{g['company']}/purchase-returns-debit-notes"
    for tab in ("notes", "returns"):
        got = call(buyer, "get", f"{base}/pdf/?from={FROM.isoformat()}&tab={tab}")
        assert got.status_code == 200 and got.content.startswith(b"%PDF")
    assert call(buyer, "get", f"{base}/?tab=nothing").status_code == 400
    sales = client_for(alpha, "sales@x.in", "sales")
    assert call(sales, "get", f"{base}/").status_code == 403
