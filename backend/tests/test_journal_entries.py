# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Journal Entry (Sidharth, 2026-12-25, previews mockups/accounts-layout/5 and 7):
lines of one ledger each, Dr and Cr equal to Submit; no bank, cash or stock
ledgers; a party line against one of its open bills, else On Account; Accounts
Payable counts the lines; the Owner submits and cancels."""

import datetime
from decimal import Decimal as D

import pytest

from buying import payables
from core.models import Company, Ledger, LedgerGroup, LedgerOpeningBill
from posting.models import GLEntry
from posting.service import gl_balance
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_payments import billed  # noqa: F401
from tests.test_purchase_invoices import _body, _inv_url, g_company, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def accountant(alpha):
    return client_for(alpha, "accounts@x.in", "accountant")


@pytest.fixture
def books(world, alpha):
    """An income ledger, a bank ledger, and a ₹1,000 bill of the supplier from
    the old books."""
    with use_tenant(alpha):
        company = world["company"]
        income = Ledger.objects.create(
            company_id=company,
            group=LedgerGroup.objects.get(company_id=company, code="indirect_incomes"),
            name="Discount Received",
        )
        bank = Ledger.objects.create(
            company_id=company,
            group=LedgerGroup.objects.get(company_id=company, code="bank_accounts"),
            name="HDFC CA 5951",
        )
        bill = LedgerOpeningBill.objects.create(
            ledger_id=world["local"], ref="OLD-77", side="cr", amount=D("1000"),
            bill_date=TODAY - datetime.timedelta(days=30),
        )  # fmt: skip
    return {**world, "income": income.pk, "bank": bank.pk, "bill": bill.pk}


def _body_for(b, lines, submit=False, **more):
    return {
        "entry_date": TODAY.isoformat(),
        "branch": b["branch"],
        "reference": "Letter 22-12",
        "narration": "Discount allowed by the supplier",
        "lines": lines,
        "submit": submit,
        **more,
    }


def _make(client, b, lines, **kw):
    path = f"companies/{b['company']}/journal-entries/"
    return call(client, "post", path, _body_for(b, lines, **kw))


def _discount(b, amount="300.00", against=None):
    return [
        {"ledger": b["local"], "debit": amount, "against": against or f"ob-{b['bill']}"},
        {"ledger": b["income"], "credit": amount, "note": "Settlement discount"},
    ]


def _bills(alpha, b) -> list:
    with use_tenant(alpha):
        company = Company.objects.get(pk=b["company"])
        return payables.every_bill(company, TODAY, supplier=b["local"])


def _left(alpha, b, key) -> D | None:
    return next((x.balance for x in _bills(alpha, b) if x.key == key), None)


def test_line_against_a_bill_lowers_it_and_cancel_reverses(books, owner, alpha):
    b = books
    path = f"companies/{b['company']}/journal-entries/bills/?ledger={b['local']}"
    assert [x["key"] for x in call(owner, "get", path).json()] == [f"ob-{b['bill']}"]
    made = _make(owner, b, _discount(b), submit=True)
    assert made.status_code == 201, made.json()
    e = made.json()
    assert e["status"] == "submitted" and e["number"] and e["total"] == "300.00"
    assert e["lines"][0]["against_label"].startswith("OLD-77 of")
    assert _left(alpha, b, f"ob-{b['bill']}") == D("700")
    with use_tenant(alpha):
        assert gl_balance(Ledger.objects.get(pk=b["income"])) == D("-300")
    # More than is left on the bill is refused.
    over = _make(owner, b, _discount(b, amount="700.01"), submit=True)
    assert over.status_code == 400 and "left on the bill" in str(over.json())
    # Never changed after Submit; Cancel reverses and opens the bill again.
    edit = call(owner, "patch", f"journal-entries/{e['id']}/", _body_for(b, _discount(b)))
    assert edit.status_code == 400
    done = call(owner, "post", f"journal-entries/{e['id']}/cancel/", {"reason": "Wrong amount"})
    assert done.status_code == 200 and done.json()["status"] == "cancelled"
    assert _left(alpha, b, f"ob-{b['bill']}") == D("1000")


def test_on_account_line_shows_on_accounts_payable(books, owner, alpha):
    b = books
    lines = [
        {"ledger": b["local"], "debit": "250.00"},
        {"ledger": b["income"], "credit": "250.00"},
    ]
    e = _make(owner, b, lines, submit=True).json()
    assert e["lines"][0]["against_label"] == "On Account"
    with use_tenant(alpha):
        assert GLEntry.objects.filter(voucher_type="journal", voucher_id=e["id"]).count() == 2
    lines_shown = {x.our_no: x.balance for x in _bills(alpha, b)}
    assert lines_shown["Journal"] == D("-250")


def test_dr_and_cr_must_be_equal_to_submit_but_a_draft_may_wait(books, owner):
    b = books
    lines = [
        {"ledger": b["local"], "debit": "300.00"},
        {"ledger": b["income"], "credit": "200.00"},
    ]
    draft = _make(owner, b, lines)
    assert draft.status_code == 201 and draft.json()["status"] == "draft"
    path = f"journal-entries/{draft.json()['id']}/"
    refused = call(owner, "patch", path, _body_for(b, lines, submit=True))
    assert refused.status_code == 400 and "must be equal" in str(refused.json())


def test_refused_ledgers_and_lines(books, owner):
    b = books
    income = {"ledger": b["income"], "credit": "5"}
    bank = _make(owner, b, [{"ledger": b["bank"], "debit": "5"}, income])
    assert bank.status_code == 400 and "Bank and cash" in str(bank.json())
    both = _make(owner, b, [{"ledger": b["local"], "debit": "5", "credit": "5"}, income])
    assert both.status_code == 400 and "not both" in str(both.json())
    one = _make(owner, b, [income])
    assert one.status_code == 400 and "two lines" in str(one.json())
    # "Against" only a bill of the line's own party.
    wrong = _make(
        owner,
        b,
        [
            {"ledger": b["income"], "debit": "5", "against": f"ob-{b['bill']}"},
            {"ledger": b["local"], "credit": "5"},
        ],
    )
    assert wrong.status_code == 400 and "open bills" in str(wrong.json())


def test_accountant_drafts_owner_submits_setup_print_connections(books, owner, accountant):
    b = books
    draft = _make(accountant, b, _discount(b))
    assert draft.status_code == 201, draft.json()
    pk = draft.json()["id"]
    body = _body_for(b, _discount(b), submit=True)
    assert call(accountant, "patch", f"journal-entries/{pk}/", body).status_code == 403
    done = call(owner, "patch", f"journal-entries/{pk}/", body)
    assert done.status_code == 200, done.json()
    gone = call(accountant, "post", f"journal-entries/{pk}/cancel/", {"reason": "x"})
    assert gone.status_code == 403
    setup = f"companies/{b['company']}/journal-entries/setup/?search=1&q="
    names = [x["name"] for x in call(owner, "get", setup + "Discount").json()["ledgers"]]
    assert "Discount Received" in names
    assert call(owner, "get", setup + "HDFC").json()["ledgers"] == []
    listed = call(owner, "get", f"companies/{b['company']}/journal-entries/?view=all&page=1")
    row = listed.json()["results"][0]
    assert row["id"] == pk and "Discount Received" in row["ledgers"]
    pdf = call(owner, "get", f"journal-entries/{pk}/pdf/")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    conn = call(owner, "get", f"companies/{b['company']}/connections/journal/{pk}/")
    assert conn.status_code == 200, conn.json()


def test_bill_cannot_be_cancelled_while_a_journal_is_against_it(billed, owner, alpha):
    g = billed
    inv = g["inv"]
    with use_tenant(alpha):
        income = Ledger.objects.create(
            company_id=g["company"],
            group=LedgerGroup.objects.get(company_id=g["company"], code="indirect_incomes"),
            name="Discount Received",
        )
        branch = Company.objects.get(pk=g["company"]).branches.get(is_head_office=True)
    body = _body_for(
        {"branch": branch.pk},
        [
            {"ledger": g["local"], "debit": "100.00", "against": f"pi-{inv['id']}"},
            {"ledger": income.pk, "credit": "100.00"},
        ],
        submit=True,
    )
    made = call(owner, "post", f"companies/{g['company']}/journal-entries/", body)
    assert made.status_code == 201, made.json()
    gone = call(owner, "post", f"purchase-invoices/{inv['id']}/cancel/", {"reason": "x"})
    assert gone.status_code == 400 and "Journal entry" in str(gone.json())
    conn = call(owner, "get", f"companies/{g['company']}/connections/journal/{made.json()['id']}/")
    kinds = [k for grp in conn.json()["groups"] for k in grp["kinds"]]
    assert any(k["type"] == "purchase_invoice" and k["count"] == 1 for k in kinds)
