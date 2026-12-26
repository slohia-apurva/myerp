# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Debit Note "Cash discount" (Sidharth, 2026-12-26): typed like a rate note,
but the difference is income ("Discount Received" under Other Income) and the
goods' cost stays as it was."""

from decimal import ROUND_HALF_UP
from decimal import Decimal as D

import pytest

from core.models import Ledger
from posting import accounts
from posting.service import gl_balance, stock_value
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import _body, _inv_url, g_company, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401
from tests.test_purchase_returns import _bill, _dn_url
from tests.test_rate_notes import _balanced, _tea

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def test_a_cash_discount_is_income_and_leaves_stock_value_alone(buyer, owner, received, alpha):
    g = received
    inv = _bill(buyer, g)
    made = call(buyer, "get", f"{_dn_url(g)}draft-from/?invoice={inv['id']}&reason=cash").json()
    assert made["reason"] == "cash"
    tea = _tea(made["lines"])
    assert tea["discount_pct"] is None
    off = (D(tea["qty"]) * D(tea["rate"]) * D("2.5") / 100).quantize(D("0.01"), ROUND_HALF_UP)
    body = {"invoice": inv["id"], "note_date": TODAY.isoformat(), "reason": "cash",
            "lines": [{"invoice_line": ln["invoice_line"], "qty": ln["qty"],
                       "discount_pct": "2.5" if ln is tea else None}
                      for ln in made["lines"]]}  # fmt: skip
    draft = call(buyer, "post", _dn_url(g), body)
    assert draft.status_code == 201, draft.json()
    note = draft.json()
    assert note["reason_label"] == "Cash discount" and D(note["taxable_total"]) == off
    assert len(note["lines"]) == 1 and note["lines"][0]["discount_pct"] == "2.5"
    preview = _balanced(note["entries"])
    assert preview["Discount Received"] == (0, off)
    assert "Purchase Price Difference" not in preview
    with use_tenant(alpha):
        before = stock_value(g_company(g))
    done = call(buyer, "patch", f"debit-notes/{note['id']}/", {**body, "submit": True})
    assert done.status_code == 200, done.json()
    note = done.json()
    entries = _balanced(note["entries"])
    assert entries["Discount Received"] == (0, off)
    gst = sum(entries.get(n, (0, 0))[1] for n in ("Input CGST", "Input SGST", "Input IGST"))
    assert gst == D(note["total"]) - off - D(note["round_off"])
    with use_tenant(alpha):
        assert stock_value(g_company(g)) == before
        income = Ledger.objects.get(company=g_company(g), system_code=accounts.DISCOUNT_RECEIVED)
        assert income.group.code == "indirect_incomes"
        assert gl_balance(income) == -off
        supplier = Ledger.objects.get(pk=g["local"])
        assert gl_balance(supplier) == -D(inv["total"]) + D(note["total"])

    gone = call(owner, "post", f"debit-notes/{note['id']}/cancel/", {"reason": "Wrong"})
    assert gone.status_code == 200, gone.json()
    with use_tenant(alpha):
        assert gl_balance(income) == 0
        assert stock_value(g_company(g)) == before


def test_a_cash_discount_is_at_most_100_percent(buyer, received):
    g = received
    inv = _bill(buyer, g)
    made = call(buyer, "get", f"{_dn_url(g)}draft-from/?invoice={inv['id']}&reason=cash").json()
    tea = _tea(made["lines"])
    body = {"invoice": inv["id"], "note_date": TODAY.isoformat(), "reason": "cash",
            "lines": [{"invoice_line": tea["invoice_line"], "qty": tea["qty"],
                       "discount_pct": "101"}]}  # fmt: skip
    refused = call(buyer, "post", _dn_url(g), body)
    assert refused.status_code == 400
