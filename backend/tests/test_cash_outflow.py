# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Purchase › Payment Due and Cash Outflow (Sidharth, 2026-12-06, preview
mockups/payment-due-cash-outflow/1-2)."""

import datetime
from decimal import Decimal as D

import pytest

from core.models import CreditTerm, Ledger, LedgerGroup, PartyDocument
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_item_purchase_analysis import billed
from tests.test_purchase_invoices import received  # noqa: F401
from tests.test_purchase_orders import (  # noqa: F401
    TODAY,
    buyer,
    call,
    client_for,
    order,
    owner,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, g, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{g['company']}/payment-due-cash-outflow/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def later(days: int) -> str:
    return (TODAY + datetime.timedelta(days=days)).isoformat()


def test_goods_received_not_billed_then_the_bill_falls_overdue(buyer, received):
    g = received
    data = report(buyer, g)
    assert data["count"] == 1
    x = data["results"][0]
    # 600 Kg of tea at 250 + 5% GST and 30 boxes at 20 + 18%, at the order rate.
    assert (x["kind_label"], x["amount"], x["due"], x["band"], x["estimate"], x["tick"]) == (
        "Received, not billed",
        "158208.00",
        TODAY.isoformat(),
        0,
        True,
        False,
    )
    assert (x["against"], x["note"], x["how"]) == (
        g["receipt_number"],
        "no bill yet",
        "est. at order rate · due on receipt",
    )
    assert data["summary"]["week_estimates"] == 1
    assert report(buyer, g, unbilled="0")["count"] == 0
    # Billed with no credit term: due on the bill date, owed after TDS (none here).
    billed(buyer, g)
    data = report(buyer, g, **{"from": later(10)})
    assert data["count"] == 1
    x = data["results"][0]
    assert (x["kind_label"], x["amount"], x["late"], x["band"], x["tick"], x["bill_no"]) == (
        "Bill overdue",
        "165642.00",
        10,
        -1,
        True,
        "DTT/1201",
    )
    s = data["summary"]
    assert (s["overdue"], s["overdue_lines"], s["oldest"]) == ("165642.00", 1, 10)
    assert s["overdue_ticks"] == [{"id": x["id"], "amount": "165642.00"}]
    assert s["bars"][0]["band"] == -1 and s["bars"][0]["bill"] == "165642.00"
    # No cash or bank: the money runs short on what is already overdue.
    assert s["runout"] == "Overdue" and "short" in {w["kind"] for w in s["watch"]}
    sup = report(buyer, g, tab="suppliers", **{"from": later(10)})
    assert [(r["name"], r["overdue"], r["total"]) for r in sup["results"]] == [
        ("Darjeeling Tea Traders", "165642.00", "165642.00")
    ]
    assert sup["totals"]["overdue"] == "165642.00"
    assert report(buyer, g, pay_to_text="nobody")["count"] == 0


def test_an_order_advance_the_msme_45_days_and_the_cash(buyer, world, alpha):
    g = world
    with use_tenant(alpha):
        term = CreditTerm.objects.create(name="Half advance, half 60 days")
        term.parts.create(percent=50, event="order", days=0)
        term.parts.create(percent=50, event="bill", days=60)
        supplier = Ledger.objects.get(pk=g["local"])
        PartyDocument.objects.create(
            party=supplier.party, kind="udyam", number="UDYAM-WB-01-0000001"
        )
        bank = LedgerGroup.objects.get(company_id=g["company"], code="bank_accounts")
        Ledger.objects.create(company_id=g["company"], group=bank, name="HDFC Current",
                              opening_amount=D("150000"))  # fmt: skip
    lines = [{"item": g["tea"], "unit": g["kg"], "qty": "1000", "rate": "200"}]
    po = call(buyer, "post", f"companies/{g['company']}/purchase-orders/",
              order(g, lines=lines, credit_term=term.pk, submit=True))  # fmt: skip
    assert po.status_code == 201, po.json()
    data = report(buyer, g)
    got = [(x["kind_label"], x["amount"], x["due"], x["band"], x["msme"]) for x in data["results"]]
    # 2,10,000 with GST: half with the order, half 60 days after delivery (7 days
    # away), but an MSME is paid within 45 days of the goods.
    assert got == [
        ("Advance on order", "105000.00", TODAY.isoformat(), 0, True),
        ("On order", "105000.00", later(52), 7, True),
    ]
    assert "MSME: 45 days" in data["results"][1]["how"]
    s = data["summary"]
    assert (s["cash"], s["ahead"], s["ahead_kinds"]["order"]) == (
        "150000.00",
        "210000.00",
        "210000.00",
    )
    # 1,05,000 this week is covered; the 2,10,000 by the week of day 49 is not.
    assert s["runout"] == (TODAY + datetime.timedelta(days=49)).strftime("%d-%m")
    assert {"advance", "short"} <= {w["kind"] for w in s["watch"]}
    # Four weeks ahead: the second half falls "Later".
    data = report(buyer, g, weeks="4")
    assert [x["band"] for x in data["results"]] == [0, 4]
    assert data["summary"]["later"] == "105000.00"
    assert report(buyer, g, on_order="0")["count"] == 0


def test_the_prints_and_who_may_see_it(buyer, world, alpha):
    g = world
    base = f"companies/{g['company']}/payment-due-cash-outflow"
    for tab in ("payments", "suppliers"):
        got = call(buyer, "get", f"{base}/pdf/?tab={tab}")
        assert got.status_code == 200 and got.content.startswith(b"%PDF")
        assert call(buyer, "get", f"{base}/?tab={tab}&all=1").status_code == 200
    assert call(buyer, "get", f"{base}/?tab=nothing").status_code == 400
    assert call(buyer, "get", f"{base}/?weeks=5").status_code == 400
    sales = client_for(alpha, "sales@x.in", "sales")
    assert call(sales, "get", f"{base}/").status_code == 403
