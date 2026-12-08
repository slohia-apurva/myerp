"""Reports › Sales › Accounts Receivable (Sidharth, 2026-11-28, previews
mockups/accounts-receivable/1 to 4): open customer invoices, aged, with the
customer's credit limit."""

import datetime
from decimal import Decimal as D

import pytest

from core.models import DR, Ledger, LedgerOpeningBill
from posting.service import gl_balance
from tenancy.context import use_tenant
from tests.test_credit_notes import billed, body
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _report(client, w, **params):
    params.setdefault("as_on", TODAY.isoformat())
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/accounts-receivable/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def _credit_note(client, inv):
    note = call(
        client, "post", f"sales-invoices/{inv['id']}/credit-note/", {"kind": "goods_kept"}
    ).json()
    [line] = note["lines"]
    kept = body(note, reason="destroyed", lines=[{"id": line["id"], "qty": "1"}], submit=True)
    done = call(client, "patch", f"credit-notes/{note['id']}/", kept)
    assert done.status_code == 200, done.json()
    return done.json()


def test_an_invoice_less_its_credit_note_is_what_the_customer_ledger_owes(seller, books):  # noqa: F811
    w = books
    inv = billed(seller, w)
    note = _credit_note(seller, inv)

    bills = _report(seller, w, view="bills")
    assert bills["count"] == 1 and bills["labels"][0] == "Not Due"
    # The Salesman column search is text, apart from the Salesman filter (an id).
    assert _report(seller, w, salesman_text="nobody-like-this")["count"] == 0
    row = bills["results"][0]
    assert row["invoice_no"] == inv["number"] and row["invoice"] == inv["id"]
    assert row["amount"] == inv["total"]
    assert row["cn"] == note["total"] and row["cn_note"] == note["number"]
    assert row["received"] == "0.00"
    with use_tenant(w["tenant"]):
        owed = gl_balance(Ledger.objects.get(pk=row["customer_id"]))
    # The invoice less its credit note = the customer's ledger.
    assert D(row["balance"]) == owed == D(inv["total"]) - D(note["total"])
    assert bills["groups"][str(row["customer_id"])]["balance"] == row["balance"]

    cust = _report(seller, w)["results"]
    assert len(cust) == 1 and D(cust[0]["due"]) == owed and cust[0]["bills"] == 1

    # As on the day before the invoice, nothing was owed.
    before = (TODAY - datetime.timedelta(days=1)).isoformat()
    assert _report(seller, w, as_on=before)["results"] == []


def test_opening_bills_ageing_and_credit_limit(seller, books):  # noqa: F811
    w = books
    inv = billed(seller, w)
    bills = _report(seller, w, view="bills")["results"]
    cid = bills[0]["customer_id"]
    old = TODAY - datetime.timedelta(days=100)
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=cid)
        LedgerOpeningBill.objects.create(
            ledger=ledger, ref="OLD/1", bill_date=old, due_date=old, amount=D("5000"), side=DR
        )
        ledger.credit_limit = D(inv["total"])  # the opening bill takes it over
        ledger.save(update_fields=["credit_limit"])

    rows = _report(seller, w, view="bills")["results"]
    opening = next(r for r in rows if r["invoice_no"] == "OLD/1")
    assert opening["opening"] and opening["late"] == 100 and opening["age"] == "Over 90"
    assert opening["invoice"] is None and opening["balance"] == "5000.00"

    [c] = _report(seller, w)["results"]
    assert c["bills"] == 2 and c["b"][4] == "5000.00" and c["oldest"] == 100
    assert c["limit"] == inv["total"] and c["over_limit"] and c["over_by"] == "5000.00"
    assert _report(seller, w, over_limit=1)["totals"]["customers"] == 1
    # Overdue Only keeps the opening bill alone.
    assert [r["invoice_no"] for r in _report(seller, w, view="bills", overdue=1)["results"]] == [
        "OLD/1"
    ]
    # Aged by invoice date, the new invoice is 0-30.
    by_bill = _report(seller, w, view="bills", age_by="bill")["results"]
    assert {r["age"] for r in by_bill} == {"0-30", "91-180"}

    # Within the limit, the tick leaves the customer out.
    with use_tenant(w["tenant"]):
        Ledger.objects.filter(pk=cid).update(credit_limit=D("10000000"))
    assert _report(seller, w, over_limit=1)["results"] == []
    assert not _report(seller, w)["results"][0]["over_limit"]


def test_prints_and_the_statement_are_pdfs(seller, books):  # noqa: F811
    w = books
    inv = billed(seller, w)
    _credit_note(seller, inv)
    base = f"companies/{w['company']}/accounts-receivable/"
    for layout in ("summary", "bills"):
        got = call(seller, "get", f"{base}pdf/?as_on={TODAY.isoformat()}&layout={layout}")
        assert got.status_code == 200 and got["Content-Type"] == "application/pdf"
        assert got.content[:4] == b"%PDF"
    cid = _report(seller, w)["results"][0]["id"]
    got = call(seller, "get", f"{base}customers/{cid}/pdf/?as_on={TODAY.isoformat()}")
    assert got.status_code == 200 and got.content[:4] == b"%PDF"
    draft = call(seller, "get", f"{base}customers/{cid}/mail/")
    assert draft.status_code == 200 and draft.json()["attachment"].endswith(".pdf")
    assert call(seller, "get", f"{base}customers/999999/pdf/").status_code == 404


def test_group_filter_on_customers(seller, books):  # noqa: F811
    """Sidharth, 2026-11-30: the same "Group" picker as Accounts Payable, over
    Sundry Debtors and the groups under it."""
    from core.models import LedgerGroup

    w = books
    inv = billed(seller, w)
    with use_tenant(w["tenant"]):
        top = LedgerGroup.objects.get(company_id=w["company"], code="sundry_debtors")
        export = LedgerGroup.objects.create(
            company_id=w["company"], name="Sundry Debtors - Export", parent=top, nature=top.nature
        )
        local = LedgerGroup.objects.create(
            company_id=w["company"], name="Sundry Debtors - Local", parent=top, nature=top.nature
        )
        Ledger.objects.filter(pk=inv["customer"]).update(group=local)
        creditors = LedgerGroup.objects.get(company_id=w["company"], code="sundry_creditors")

    whole = _report(seller, w)
    assert [x["name"] for x in whole["account_groups"]][0] == "Sundry Debtors"
    assert _report(seller, w, group=top.pk)["totals"]["due"] == whole["totals"]["due"]
    assert _report(seller, w, view="bills", group=local.pk)["count"] == 1
    assert _report(seller, w, view="bills", group=export.pk)["count"] == 0
    bad = call(seller, "get", f"companies/{w['company']}/accounts-receivable/?group={creditors.pk}")
    assert bad.status_code == 400
