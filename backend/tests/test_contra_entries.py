# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Contra Entry (Sidharth, 2026-12-25, previews mockups/accounts-layout/6 and 8):
money between our own bank and cash ledgers, Dr To, Cr From; the Owner submits
and cancels; cash may not go below zero."""

from decimal import Decimal as D

import pytest

from core.models import Ledger, LedgerGroup
from posting.models import GLEntry
from posting.service import gl_balance
from tenancy.context import use_tenant
from tests.test_purchase_orders import TODAY, call, client_for, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def accountant(alpha):
    return client_for(alpha, "accounts@x.in", "accountant")


@pytest.fixture
def books(world, alpha):
    """A cash ledger with ₹10,000 opening and a bank ledger."""
    with use_tenant(alpha):
        company = world["company"]
        cash_group = LedgerGroup.objects.get(company_id=company, code="cash_in_hand")
        bank_group = LedgerGroup.objects.get(company_id=company, code="bank_accounts")
        cash = Ledger.objects.create(
            company_id=company, group=cash_group, name="Cash Till",
            opening_amount=D("10000"), opening_side="dr",
        )  # fmt: skip
        bank = Ledger.objects.create(
            company_id=company, group=bank_group, name="HDFC CA 5951",
            bank_name="HDFC Bank", account_number="59209831025951", ifsc="HDFC0001234",
        )  # fmt: skip
    return {"company": company, "cash": cash.pk, "bank": bank.pk, "supplier": world["local"]}


def _body(b, amount="4000.00", submit=False, **more):
    return {
        "entry_date": TODAY.isoformat(),
        "mode": "deposit",
        "from_ledger": b["cash"],
        "to_ledger": b["bank"],
        "amount": amount,
        "reference": "Slip 004417",
        "narration": "Cash sales deposited",
        "submit": submit,
        **more,
    }


def _make(client, b, **kw):
    return call(client, "post", f"companies/{b['company']}/contra-entries/", _body(b, **kw))


def _balance(alpha, pk) -> D:
    with use_tenant(alpha):
        return gl_balance(Ledger.objects.get(pk=pk))


def test_cash_deposit_posts_dr_bank_cr_cash_and_cancel_reverses(books, owner, alpha):
    b = books
    made = _make(owner, b, submit=True)
    assert made.status_code == 201, made.json()
    c = made.json()
    assert c["status"] == "submitted" and c["number"]
    assert c["bank"] == "HDFC Bank · …5951 · HDFC0001234"
    assert _balance(alpha, b["bank"]) == D("4000")
    assert _balance(alpha, b["cash"]) == D("6000")
    # Submitted: never changed, only cancelled.
    edit = call(owner, "patch", f"contra-entries/{c['id']}/", _body(b, amount="1.00"))
    assert edit.status_code == 400
    posting = call(owner, "get", f"contra-entries/{c['id']}/ledger-posting/").json()
    assert len(posting["rows"]) == 2
    done = call(owner, "post", f"contra-entries/{c['id']}/cancel/", {"reason": "Wrong day"})
    assert done.status_code == 200, done.json()
    assert done.json()["status"] == "cancelled"
    assert _balance(alpha, b["bank"]) == 0 and _balance(alpha, b["cash"]) == D("10000")


def test_cash_cannot_go_below_zero(books, owner, alpha):
    got = _make(owner, books, amount="10000.01", submit=True)
    assert got.status_code == 400
    assert "cannot go below zero" in str(got.json())
    with use_tenant(alpha):
        assert not GLEntry.objects.filter(voucher_type="contra").exists()


def test_only_bank_or_cash_ledgers_and_from_to_differ(books, owner):
    b = books
    other = _make(owner, b, to_ledger=b["supplier"])
    assert other.status_code == 400 and "to_ledger" in other.json()
    same = _make(owner, b, to_ledger=b["cash"])
    assert same.status_code == 400 and "different" in str(same.json())
    zero = _make(owner, b, amount="0")
    assert zero.status_code == 400


def test_accountant_saves_draft_but_only_owner_submits(books, owner, accountant, alpha):
    b = books
    draft = _make(accountant, b)
    assert draft.status_code == 201, draft.json()
    pk = draft.json()["id"]
    assert draft.json()["status"] == "draft" and not draft.json()["number"]
    refused = call(accountant, "patch", f"contra-entries/{pk}/", _body(b, submit=True))
    assert refused.status_code == 403
    assert _balance(alpha, b["bank"]) == 0
    done = call(owner, "patch", f"contra-entries/{pk}/", _body(b, submit=True))
    assert done.status_code == 200, done.json()
    refused = call(accountant, "post", f"contra-entries/{pk}/cancel/", {"reason": "x"})
    assert refused.status_code == 403


def test_list_setup_print_and_connections(books, owner):
    b = books
    pk = _make(owner, b, submit=True).json()["id"]
    setup = call(owner, "get", f"companies/{b['company']}/contra-entries/setup/").json()
    names = {x["name"]: x for x in setup["ledgers"]}
    assert names["Cash Till"]["cash"] and names["Cash Till"]["balance"] == "6000.00"
    assert not names["HDFC CA 5951"]["cash"]
    listed = call(owner, "get", f"companies/{b['company']}/contra-entries/?view=all&page=1")
    assert [r["id"] for r in listed.json()["results"]] == [pk]
    pdf = call(owner, "get", f"contra-entries/{pk}/pdf/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    conn = call(owner, "get", f"companies/{b['company']}/connections/contra/{pk}/")
    assert conn.status_code == 200, conn.json()
