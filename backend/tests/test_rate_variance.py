# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Purchase › Rate Variance (Sidharth, 2026-12-05, preview
mockups/rate-variance/1)."""

import datetime
from decimal import Decimal as D

import pytest

from buying.models import (
    DebitNote,
    DebitNoteLine,
    PurchaseInvoice,
    PurchaseInvoiceLine,
    PurchaseOrderLine,
)
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_item_purchase_analysis import billed
from tests.test_purchase_invoices import _body, _inv_url, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

START = TODAY.replace(day=1)
END = (START + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1)
BEFORE = (START - datetime.timedelta(days=1)).replace(day=1)


def report(client, g, **params):
    params.setdefault("from", START.isoformat())
    params.setdefault("to", END.isoformat())
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{g['company']}/rate-variance/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


@pytest.fixture
def above(buyer, received, alpha):
    """Tea billed at 260 against an order rate of 250 (a locked supplier price) on
    600 Kg; a rate debit note took back 2,000 of the 6,000. The box is at its rate."""
    g = received
    bill = billed(buyer, g)
    with use_tenant(alpha):
        inv = PurchaseInvoice.objects.get(pk=bill["id"])
        tea = inv.lines.get(item__name="CTC Tea")
        PurchaseOrderLine.objects.filter(pk=tea.receipt_line.order_line_id).update(
            rate_source="Supplier's own price"
        )
        PurchaseInvoiceLine.objects.filter(pk=tea.pk).update(rate=D("260"))
        note = DebitNote.objects.create(
            company=inv.company, supplier=inv.supplier, branch=inv.branch, invoice=inv,
            number="DN-R1", note_date=TODAY, status=DebitNote.SUBMITTED, reason="rate",
        )  # fmt: skip
        DebitNoteLine.objects.create(
            note=note, position=1, invoice_line=tea, item=tea.item, unit=tea.unit,
            qty=D("600"), rate=D("260"), new_rate=D("256.666667"), taxable=D("2000"),
            amount=D("2000"),
        )  # fmt: skip
        # Last month the same tea was bought at 240.
        old = PurchaseInvoice.objects.create(
            company=inv.company, supplier=inv.supplier, branch=inv.branch, number="OLD-1",
            posting_date=BEFORE, bill_date=BEFORE, bill_no="OLD", status=PurchaseInvoice.SUBMITTED,
        )  # fmt: skip
        PurchaseInvoiceLine.objects.create(
            invoice=old, position=1, receipt_line=tea.receipt_line, item=tea.item,
            unit=tea.unit, qty=D("100"), rate=D("240"), taxable=D("24000"), amount=D("24000"),
        )  # fmt: skip
    return {**g, "bill": bill, "tea_line": tea.pk}


def test_each_line_against_its_order_rate_and_what_is_left_to_recover(buyer, above):
    g = above
    data = report(buyer, g)
    assert data["count"] == 1  # the box billed at its order rate is not shown
    tea = data["results"][0]
    assert (tea["item"], tea["basis"], tea["rate"], tea["pct"]) == (
        "CTC Tea",
        "250.00",
        "260.00",
        "4.0",
    )
    assert (tea["variance"], tea["recovered"], tea["left"]) == ("6000.00", "2000.00", "4000.00")
    assert (tea["locked"], tea["source"], tea["notes"]) == (True, "Supplier's own price", ["DN-R1"])
    s = data["summary"]
    assert (s["checked"], s["differ"], s["above"], s["recovered"], s["left"]) == (
        2, 1, "6000.00", "2000.00", "4000.00",
    )  # fmt: skip
    assert s["by_supplier"][0]["left"] == "4000.00"
    assert any(w["kind"] == "last" for w in s["watch"])
    # Every line with no tolerance; only lines still to recover; below the order rate: none.
    assert report(buyer, g, tol=0)["count"] == 2
    assert report(buyer, g, show="open")["count"] == 1
    assert report(buyer, g, show="below")["count"] == 0
    # Against the last rate paid: 240 a Kg last month.
    last = report(buyer, g, compare="last")["results"][0]
    assert (last["basis"], last["variance"], last["left"]) == ("240.00", "12000.00", "4000.00")
    # One line per supplier, searches and the rate trail.
    grouped = report(buyer, g, by="supplier")["results"]
    assert (grouped[0]["lines"], grouped[0]["left"]) == (1, "4000.00")
    assert report(buyer, g, item="box", tol=0)["count"] == 1
    trail = report(buyer, g, trail=g["tea_line"])
    assert [s["step"] for s in trail["steps"]] == ["Agreed", "Received", "Billed", "Debit Note"]
    assert [x["rate"] for x in trail["last"]] == ["240.00"]


def test_a_typed_rate_and_a_saved_draft_note(buyer, above, alpha):
    g = above
    with use_tenant(alpha):
        tea = PurchaseInvoiceLine.objects.get(pk=g["tea_line"])
        PurchaseOrderLine.objects.filter(pk=tea.receipt_line.order_line_id).update(rate_source="")
        draft = DebitNote.objects.create(
            company=tea.invoice.company, supplier=tea.invoice.supplier,
            branch=tea.invoice.branch, invoice=tea.invoice, note_date=TODAY, reason="rate",
        )  # fmt: skip
    data = report(buyer, g)
    row = data["results"][0]
    assert (row["locked"], row["source"], row["draft"]) == (False, "Typed", draft.pk)
    assert data["summary"]["typed"] == 1
    assert report(buyer, g, locked=1)["count"] == 0


def test_the_print_and_who_may_see_it(buyer, above, alpha):
    g = above
    for extra in ("", "&by=item", "&compare=last&show=open", "&by=purchaser&tol=0"):
        got = call(buyer, "get", f"companies/{g['company']}/rate-variance/pdf/?x=1{extra}")
        assert got.status_code == 200
        assert got.content.startswith(b"%PDF")
    bad = call(buyer, "get", f"companies/{g['company']}/rate-variance/?by=x")
    assert bad.status_code == 400
    sales = client_for(alpha, "sales@x.in", "sales")
    assert call(sales, "get", f"companies/{g['company']}/rate-variance/").status_code == 403
