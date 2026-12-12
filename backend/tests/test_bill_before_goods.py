# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""A bill before the goods (Sidharth, 2026-12-11, preview service-po/3): a PO of
goods kept in stock offers "Goods Receipt" and "Purchase Invoice"; a bill made
first books "Bills Received but Goods not Received" and holds its GST; the
receipt then brings the goods in at the bill's rate and clears both."""

from decimal import Decimal as D

import pytest

from core.models import Ledger
from posting import accounts
from posting.service import gl_balance
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401

pytestmark = pytest.mark.django_db(databases="__all__")


def _balance(g, code):
    led = Ledger.objects.filter(company_id=g["company"], system_code=code).first()
    return gl_balance(led) if led else D("0")


def _bill_first(buyer, g):
    po = call(buyer, "get", f"purchase-orders/{g['po']}/").json()
    assert po["bill_not_received"] is True and po["receivable"] is True
    assert po["received_unbilled"] is False
    made = call(buyer, "post", f"purchase-orders/{g['po']}/bill-not-received/", {})
    assert made.status_code == 200, made.json()
    bill = call(buyer, "get", f"purchase-invoices/{made.json()['invoice']}/").json()
    assert [(x["what"], x["qty"]) for x in bill["expense_lines"]] == [
        ("Goods to come", "600"),
        ("Goods to come", "30"),
    ]
    body = {
        "supplier": bill["supplier"],
        "branch": bill["branch"],
        "bill_no": "DTT/BILL/9",
        "bill_date": TODAY.isoformat(),
        "bill_total": bill["total"],
        "lines": [
            {k: x[k] for k in ("item", "unit", "qty", "rate", "gst_rate", "order_line")}
            for x in bill["expense_lines"]
        ],
        "submit": True,
    }
    done = call(buyer, "patch", f"direct-bills/{bill['id']}/", body)
    assert done.status_code == 200, done.json()
    return done.json()


def test_a_bill_before_the_goods_is_cleared_by_their_receipt(buyer, owner, store, grn, alpha):
    g = grn
    bill = _bill_first(buyer, g)
    gst = D(bill["cgst_total"]) + D(bill["sgst_total"]) + D(bill["igst_total"])
    with use_tenant(alpha):
        assert _balance(g, accounts.BILLS_NOT_RECEIVED_GOODS) == D("150600.00")
        assert _balance(g, accounts.GST_GOODS_NOT_RECEIVED) == gst
    po = call(buyer, "get", f"purchase-orders/{g['po']}/").json()
    # Billed: only the receipt is left to do.
    assert po["bill_not_received"] is False and po["receivable"] is True
    # The goods come: at the bill's rate, clearing the bill's ledgers, not GRNI.
    made = call(store, "post", url(g), receipt(g, [tea_line(g), box_line(g)]))
    assert made.status_code == 201, made.json()
    done = call(store, "post", f"goods-receipts/{made.json()['id']}/submit/")
    assert done.status_code == 200, done.json()
    assert done.json()["stock_value"] == "150600.00"
    with use_tenant(alpha):
        assert _balance(g, accounts.BILLS_NOT_RECEIVED_GOODS) == 0
        assert _balance(g, accounts.GST_GOODS_NOT_RECEIVED) == 0
        assert _balance(g, accounts.GRNI) == 0
    po = call(buyer, "get", f"purchase-orders/{g['po']}/").json()
    assert po["status"] == "received" and po["received_unbilled"] is False
    assert po["bill_not_received"] is False
    # The bill can't go while its goods are received; the receipt first.
    held = call(owner, "post", f"purchase-invoices/{bill['id']}/cancel/", {"reason": "x"})
    assert held.status_code == 400
    gone = call(owner, "post", f"goods-receipts/{done.json()['id']}/cancel/", {"reason": "x"})
    assert gone.status_code == 200, gone.json()
    with use_tenant(alpha):
        assert _balance(g, accounts.BILLS_NOT_RECEIVED_GOODS) == D("150600.00")
    gone = call(owner, "post", f"purchase-invoices/{bill['id']}/cancel/", {"reason": "x"})
    assert gone.status_code == 200, gone.json()
    po = call(buyer, "get", f"purchase-orders/{g['po']}/").json()
    assert po["bill_not_received"] is True


def test_a_receipt_first_leaves_only_the_bill(buyer, store, grn):
    g = grn
    made = call(store, "post", url(g), receipt(g, [tea_line(g), box_line(g)]))
    done = call(store, "post", f"goods-receipts/{made.json()['id']}/submit/")
    assert done.status_code == 200, done.json()
    po = call(buyer, "get", f"purchase-orders/{g['po']}/").json()
    assert po["received_unbilled"] is True
    assert po["bill_not_received"] is False and po["receivable"] is False


def test_goods_billed_first_that_never_come_take_a_debit_note(buyer, owner, store, grn, alpha):
    """Preview service-po/3 part 4 (Sidharth, 2026-12-12): 50 Kg of the tea
    billed never came; the debit note clears it and its held GST."""
    g = grn
    bill = _bill_first(buyer, g)
    puts = [{"location": g["bin1"], "batch_number": "DTT-26-118", "qty": "550"}]
    made = call(store, "post", url(g), receipt(g, [tea_line(g, "550", puts=puts), box_line(g)]))
    assert made.status_code == 201, made.json()
    done = call(store, "post", f"goods-receipts/{made.json()['id']}/submit/")
    assert done.status_code == 200, done.json()
    with use_tenant(alpha):
        assert _balance(g, accounts.BILLS_NOT_RECEIVED_GOODS) == D("12500.00")
    dn_url = f"companies/{g['company']}/debit-notes/"
    got = call(buyer, "get", f"{dn_url}draft-from/?invoice={bill['id']}")
    assert got.status_code == 200, got.json()
    [tea] = got.json()["lines"]
    assert tea["to_come"] is True and tea["left_qty"] == "50"
    body = {
        "invoice": bill["id"],
        "note_date": TODAY.isoformat(),
        "reason": "bill_only",
        "lines": [{"expense_line": tea["expense_line"], "qty": "50", "new_rate": None}],
    }
    # A lower rate is refused on goods billed first.
    refused = call(
        buyer, "post", dn_url, {**body, "lines": [{**body["lines"][0], "new_rate": "1"}]}
    )
    assert refused.status_code == 400
    note = call(buyer, "post", dn_url, {**body, "submit": True})
    assert note.status_code == 201, note.json()
    assert note.json()["status"] == "submitted"
    with use_tenant(alpha):
        assert _balance(g, accounts.BILLS_NOT_RECEIVED_GOODS) == 0
        assert _balance(g, accounts.GST_GOODS_NOT_RECEIVED) == 0
    po = call(buyer, "get", f"purchase-orders/{g['po']}/").json()
    # The 50 Kg is no longer billed: it may be closed, or billed again.
    assert po["bill_not_received"] is True
    gone = call(owner, "post", f"debit-notes/{note.json()['id']}/cancel/", {"reason": "x"})
    assert gone.status_code == 200, gone.json()
    po = call(buyer, "get", f"purchase-orders/{g['po']}/").json()
    assert po["bill_not_received"] is False
