# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Debit notes on a bill without goods receipt (Sidharth, 2026-12-11, preview
mockups/service-po/2): goods not kept in stock take a lower rate or pieces
sent back, credited to the ledger the bill booked them to; services take none."""

from decimal import Decimal as D

import pytest

from tests.test_direct_bills import _body, _url, office  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401

pytestmark = pytest.mark.django_db(databases="__all__")


def _bill(buyer, office):
    made = call(buyer, "post", _url(office), _body(office))
    assert made.status_code == 201, made.json()
    bill = made.json()
    done = call(buyer, "patch", f"direct-bills/{bill['id']}/",
                {**_body(office), "bill_total": bill["total"], "submit": True})  # fmt: skip
    assert done.status_code == 200, done.json()
    return done.json()


def _dn(office):
    return f"companies/{office['company']}/debit-notes/"


def test_goods_on_a_bill_without_receipt_take_a_debit_note(buyer, owner, office):
    bill = _bill(buyer, office)
    got = call(buyer, "get", f"{_dn(office)}draft-from/?invoice={bill['id']}")
    assert got.status_code == 200, got.json()
    made = got.json()
    # Only the copier paper: the AMC service and the courier ledger line take none.
    assert made["reason"] == "bill_only"
    [paper] = made["lines"]
    assert (paper["item_name"], paper["qty"], paper["rate"]) == ("Copier Paper", "40", "250")
    body = {
        "invoice": bill["id"],
        "note_date": TODAY.isoformat(),
        "reason": "bill_only",
        "lines": [
            {"expense_line": paper["expense_line"], "qty": "40", "new_rate": "230"},
            {"expense_line": paper["expense_line"], "qty": "4", "new_rate": None},
        ],
    }
    draft = call(buyer, "post", _dn(office), body)
    assert draft.status_code == 201, draft.json()
    note = draft.json()
    # 40 x 20 = 800 lower rate, 4 x 250 = 1,000 sent back; GST 12%.
    assert note["reason"] == "bill_only" and note["taxable_total"] == "1800.00"
    assert note["total"] == "2016.00"
    assert [x["claim"] for x in note["lines"]] == ["rate", "sent_back"]
    preview = {e["ledger"]: e for e in note["entries"]}
    assert D(preview["Office"]["credit"]) == D("1800")
    done = call(buyer, "patch", f"debit-notes/{note['id']}/", {**body, "submit": True})
    assert done.status_code == 200, done.json()
    note = done.json()
    assert note["status"] == "submitted" and note["number"]
    entries = note["entries"]
    assert sum(D(str(e["debit"] or 0)) for e in entries) == sum(
        D(str(e["credit"] or 0)) for e in entries
    )
    assert {e["ledger"]: D(str(e["credit"] or 0)) for e in entries}["Office"] == D("1800")
    # What is left: 36 pieces, and ₹8,200 of the line.
    over = {
        **body,
        "lines": [{"expense_line": paper["expense_line"], "qty": "37", "new_rate": None}],
    }
    refused = call(buyer, "post", _dn(office), over)
    assert refused.status_code == 400 and "left to send back" in str(refused.json())
    # Not a debit note for a service line.
    amc = next(x for x in bill["expense_lines"] if x["item"] == office["amc"])
    service = {**body, "lines": [{"expense_line": amc["id"], "qty": "1", "new_rate": "100"}]}
    refused = call(buyer, "post", _dn(office), service)
    assert refused.status_code == 400 and "takes no debit note" in str(refused.json())
    # Cancel: the line can be debited again in full.
    gone = call(owner, "post", f"debit-notes/{note['id']}/cancel/", {"reason": "Wrong"})
    assert gone.status_code == 200, gone.json()
    again = call(buyer, "get", f"{_dn(office)}draft-from/?invoice={bill['id']}").json()
    assert again["lines"][0]["left_qty"] == "40"


def test_a_bill_of_services_only_takes_no_debit_note(buyer, office):
    body = _body(office)
    body["lines"] = body["lines"][:1]
    made = call(buyer, "post", _url(office), body).json()
    done = call(buyer, "patch", f"direct-bills/{made['id']}/",
                {**body, "bill_total": made["total"], "submit": True})  # fmt: skip
    assert done.status_code == 200, done.json()
    got = call(buyer, "get", f"{_dn(office)}draft-from/?invoice={made['id']}")
    assert got.status_code == 400 and "Nothing on this bill" in str(got.json())
