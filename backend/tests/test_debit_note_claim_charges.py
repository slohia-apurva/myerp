# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Debit note "Charges claimed back" (Sidharth, 2026-12-04, charge-debit-note
previews 1-2): the bill's charges alone, no goods. Freight the receipt put into
the goods' cost comes off the stock still on hand."""

from decimal import Decimal as D

import pytest

from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import g_company, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401
from tests.test_purchase_returns import _bill, _dn_url

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _entries(note):
    rows = note["entries"]
    assert sum(D(e["debit"] or 0) for e in rows) == sum(D(e["credit"] or 0) for e in rows)
    return {e["ledger"]: (D(e["debit"] or 0), D(e["credit"] or 0)) for e in rows}


def _claim(client, g, inv, amount=None, submit=True):
    made = call(client, "get", f"{_dn_url(g)}draft-from/?invoice={inv['id']}&reason=charges")
    assert made.status_code == 200, made.json()
    made = made.json()
    charges = [
        {k: c[k] for k in ("item", "bill_charge", "amount", "gst_rate", "in_stock_cost")}
        for c in made["charges"]
    ]
    if amount is not None:
        charges[0]["amount"] = amount
    body = {"invoice": inv["id"], "note_date": TODAY.isoformat(), "reason": "charges",
            "charges": charges, "submit": submit}  # fmt: skip
    return made, call(client, "post", _dn_url(g), body)


def _stock_value(g):
    from posting.service import stock_value

    return stock_value(g_company(g))


def test_freight_in_stock_cost_comes_off_the_stock_on_hand(buyer, owner, received, alpha):
    g = received
    inv = _bill(buyer, g)
    with use_tenant(alpha):
        before = _stock_value(g)
    made, done = _claim(buyer, g, inv)
    assert made["reason"] == "charges" and made["lines"] == []
    freight = made["charges"][0]
    # ₹6,300 of freight: ₹6,000 spread on the 600 Kg of tea, ₹300 on the 30 packets.
    assert D(freight["bill_amount"]) == D(freight["amount"]) == D("6300")
    assert D(freight["claimed_before"]) == 0
    assert done.status_code == 201, done.json()
    note = done.json()
    assert note["status"] == "submitted" and note["reason_label"] == "Charges claimed back"
    assert note["lines"] == [] and note["taxable_total"] == "6300.00"
    entries = _entries(note)
    supplier = next(k for k, (dr, _) in entries.items() if dr == D(note["total"]))
    assert supplier
    assert entries["Input CGST"][1] + entries["Input SGST"][1] == D(note["total"]) - D("6300")
    # 150 of the 600 Kg of tea is used: its quarter of the tea's ₹6,000 goes to
    # "Purchase Price Difference"; the rest comes off the stock still in store.
    assert entries["Purchase Price Difference"] == (0, D("1500.00"))
    with use_tenant(alpha):
        assert _stock_value(g) == before - D("4800.00")
    pdf = buyer.get(f"/api/v1/debit-notes/{note['id']}/pdf/", HTTP_HOST="alpha.localhost")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    # Nothing is left to claim now.
    again = call(buyer, "get", f"{_dn_url(g)}draft-from/?invoice={inv['id']}&reason=charges")
    assert again.status_code == 400
    # Cancel puts the stock value back and frees the freight again.
    cancelled = call(owner, "post", f"debit-notes/{note['id']}/cancel/", {"reason": "Wrong"})
    assert cancelled.status_code == 200, cancelled.json()
    with use_tenant(alpha):
        assert _stock_value(g) == before
    made, _ = _claim(buyer, g, inv, submit=False)
    assert D(made["charges"][0]["amount"]) == D("6300")


def test_part_claim_and_no_more_than_is_left(buyer, received):
    g = received
    inv = _bill(buyer, g)
    _, first = _claim(buyer, g, inv, amount="100")
    assert first.status_code == 201, first.json()
    made, over = _claim(buyer, g, inv, amount="6250", submit=False)
    assert D(made["charges"][0]["claimed_before"]) == D("100")
    assert D(made["charges"][0]["amount"]) == D("6200")
    assert over.status_code == 400
    assert "only ₹6,200.00" in str(over.json())
    # The GST % comes from the bill, whatever is sent.
    body = {"invoice": inv["id"], "note_date": TODAY.isoformat(), "reason": "charges",
            "charges": [{**{k: made["charges"][0][k] for k in ("item", "bill_charge")},
                         "amount": "200", "gst_rate": "0", "in_stock_cost": False}]}  # fmt: skip
    draft = call(buyer, "post", _dn_url(g), body)
    assert draft.status_code == 201, draft.json()
    c = draft.json()["charges"][0]
    assert c["gst_rate"] == "18" and c["in_stock_cost"] is True
    # Items are refused on a charges note.
    body["lines"] = [{"invoice_line": inv["lines"][0]["id"], "qty": "1"}]
    assert call(buyer, "post", _dn_url(g), body).status_code == 400
