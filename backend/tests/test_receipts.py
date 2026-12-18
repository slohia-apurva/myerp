# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Receipt voucher (Sidharth, 2026-12-18, preview mockups/receipt-voucher/1):
money received from one customer against its open invoices, with the TDS the
customer deducted; Dr bank, Dr TDS Receivable, Cr customer."""

import datetime
from decimal import Decimal as D

import pytest

from core.models import DR, Ledger, LedgerGroup, LedgerOpeningBill
from posting import accounts
from posting.service import gl_balance
from tenancy.context import use_tenant
from tests.test_credit_notes import billed
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_purchase_orders import client_for
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def accountant(alpha):
    return client_for(alpha, "accounts@x.in", "accountant")


@pytest.fixture
def sold(seller, books):
    """A submitted invoice, a bank ledger and the Cash ledger."""
    w = books
    inv = billed(seller, w)
    with use_tenant(w["tenant"]):
        company = w["company"]
        bank = Ledger.objects.create(
            company_id=company,
            group=LedgerGroup.objects.get(company_id=company, code="bank_accounts"),
            name="HDFC Bank CA 5020",
        )
        cash, _ = Ledger.objects.get_or_create(
            company_id=company,
            name="Cash",
            defaults={"group": LedgerGroup.objects.get(company_id=company, code="cash_in_hand")},
        )
        from selling.models import SalesInvoice

        customer = SalesInvoice.objects.get(pk=inv["id"]).customer_id
    return {**w, "inv": inv, "bank": bank.pk, "cash": cash.pk, "customer": customer}


def _url(w):
    return f"companies/{w['company']}/receipts/"


def _owed(w) -> D:
    with use_tenant(w["tenant"]):
        return gl_balance(Ledger.objects.get(pk=w["customer"]))


def _receive(client, w, lines, submit=False, **more):
    body = {
        "customer": w["customer"],
        "received_in": w["bank"],
        "receipt_date": TODAY.isoformat(),
        "mode": "neft",
        "reference": "SBIN426352187340",
        "lines": lines,
        "submit": submit,
        **more,
    }
    return call(client, "post", _url(w), body)


def _ar_row(client, w, key):
    got = call(client, "get", f"companies/{w['company']}/accounts-receivable/?view=bills&all=1")
    assert got.status_code == 200, got.json()
    return next((r for r in got.json()["results"] if r["id"] == key), None)


def test_part_receipt_with_tds_posts_and_shows_on_accounts_receivable(
    sold, accountant, owner, seller
):
    w = sold
    inv = w["inv"]
    key = f"si-{inv['id']}"
    owed = _owed(w)
    bills = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    row = next(b for b in bills["bills"] if b["key"] == key)
    assert D(row["balance"]) == owed == D(inv["total"])
    assert row["taxable"] == inv["taxable_total"]
    setup = call(accountant, "get", f"{_url(w)}setup/").json()
    assert any(s["value"] == "194Q" for s in setup["sections"])
    assert setup["cash_limit"] == "200000.00"

    # TDS needs its section.
    no_section = _receive(accountant, w, [{"key": key, "amount": "1000.00", "tds": "22.80"}])
    assert no_section.status_code == 400 and "section" in str(no_section.json())
    # Received + TDS cannot pass the balance.
    over = _receive(accountant, w, [{"key": key, "amount": str(owed), "tds": "1.00",
                                      "tds_section": "194Q"}])  # fmt: skip
    assert over.status_code == 400 and "more than its balance" in str(over.json())

    draft = _receive(
        accountant,
        w,
        [{"key": key, "amount": "1000.00", "tds": "22.80", "tds_section": "194Q"}],
        on_account="500.00",
    )
    assert draft.status_code == 201, draft.json()
    r = draft.json()
    assert r["status"] == "draft" and r["number"] == ""
    assert (r["total"], r["tds_total"], r["settled"]) == ("1500.00", "22.80", "1522.80")
    preview = call(accountant, "get", f"receipts/{r['id']}/ledger-posting/").json()
    assert [(x["debit"], x["credit"]) for x in preview["rows"]] == [
        ("1500.00", "0.00"),
        ("22.80", "0.00"),
        ("0.00", "1522.80"),
    ]
    # In a draft the bill says so; nothing is received yet.
    again = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    assert next(b for b in again["bills"] if b["key"] == key)["in_draft"][0]["id"] == r["id"]
    assert _ar_row(accountant, w, key)["received"] == "0.00"

    # The Accounts role submits.
    done = call(accountant, "patch", f"receipts/{r['id']}/", {**_body_of(w, r), "submit": True})
    assert done.status_code == 200, done.json()
    r = done.json()
    assert r["status"] == "submitted" and r["number"]
    assert _owed(w) == owed - D("1522.80")
    with use_tenant(w["tenant"]):
        assert gl_balance(Ledger.objects.get(pk=w["bank"])) == D("1500")
        from core.models import Company

        tds = accounts.system_ledger(Company.objects.get(pk=w["company"]), accounts.TDS_RECEIVABLE)
        assert tds.name == "TDS Receivable" and gl_balance(tds) == D("22.80")

    ar = _ar_row(accountant, w, key)
    assert ar["received"] == "1022.80" and r["number"] in ar["received_note"]
    assert "194Q" in ar["received_note"]
    assert D(ar["balance"]) == owed - D("1022.80")
    advance = _ar_row(accountant, w, f"rv-{r['id']}")
    assert advance["balance"] == "-500.00"

    line = r["lines"][0]
    assert line["received_earlier"] == "0.00" and line["received_now"] == "1000.00"
    assert line["tds"] == "22.80" and line["tds_section"] == "194Q"
    assert D(line["still_due"]) == owed - D("1022.80")

    for layout in ("", "&layout=voucher"):
        pdf = call(accountant, "get", f"receipts/{r['id']}/pdf/?download=1{layout}")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    where = f"companies/{w['company']}/connections/sales_invoice/{inv['id']}/"
    conn = call(accountant, "get", where)
    kinds = [k for grp in conn.json()["groups"] for k in grp["kinds"]]
    assert any(k["type"] == "receipt" and k["count"] == 1 for k in kinds)

    # The invoice cannot be cancelled while a receipt is against it.
    gone = call(owner, "post", f"sales-invoices/{inv['id']}/cancel/", {"reason": "x"})
    assert gone.status_code == 400 and "Receipt" in str(gone.json())

    # Only the Owner cancels a submitted receipt; the bill opens again.
    refused = call(accountant, "post", f"receipts/{r['id']}/cancel/", {"reason": "wrong"})
    assert refused.status_code == 403
    back = call(owner, "post", f"receipts/{r['id']}/cancel/", {"reason": "wrong customer"})
    assert back.status_code == 200 and back.json()["status"] == "cancelled"
    assert _owed(w) == owed
    assert _ar_row(accountant, w, key)["received"] == "0.00"


def _body_of(w, r):
    return {
        "customer": w["customer"],
        "received_in": r["received_in"],
        "receipt_date": r["receipt_date"],
        "mode": r["mode"],
        "reference": r["reference"],
        "on_account": r["on_account"],
        "lines": [
            {
                "key": ln["key"],
                "amount": ln["received_now"],
                "tds": ln["tds"],
                "tds_section": ln["tds_section"],
            }
            for ln in r["lines"]
        ],  # fmt: skip
    }


def test_a_bill_is_never_settled_twice(sold, accountant):
    w = sold
    key = f"si-{w['inv']['id']}"
    full = str(_owed(w))
    one = _receive(accountant, w, [{"key": key, "amount": full}]).json()
    two = _receive(accountant, w, [{"key": key, "amount": full}], submit=True)
    assert two.status_code == 201 and two.json()["status"] == "submitted"
    # The advice still shows the bill it settled in full.
    [line] = two.json()["lines"]
    assert line["amount"] == full and line["balance"] == full and line["still_due"] == "0.00"
    # The first draft's Submit finds the bill already settled.
    late = call(accountant, "patch", f"receipts/{one['id']}/", {**_body_of(w, one), "submit": True})
    assert late.status_code == 400 and "not an open bill" in str(late.json())


def test_utr_is_needed_but_not_for_cash_and_cash_over_the_limit_is_refused(sold, accountant):
    w = sold
    key = f"si-{w['inv']['id']}"
    no_utr = _receive(accountant, w, [{"key": key, "amount": "100.00"}], submit=True, reference="")
    assert no_utr.status_code == 400 and "UTR" in str(no_utr.json())
    # Cash goes to a cash ledger.
    wrong = _receive(accountant, w, [{"key": key, "amount": "100.00"}], mode="cash")
    assert wrong.status_code == 400 and "cash ledger" in str(wrong.json())
    cash = _receive(
        accountant, w, [{"key": key, "amount": "100.00"}], mode="cash", received_in=w["cash"],
        reference="", submit=True,
    )  # fmt: skip
    assert cash.status_code == 201, cash.json()
    # ₹2,00,000 or more in cash from one customer in a day is refused.
    big = _receive(
        accountant, w, [], mode="cash", received_in=w["cash"], on_account="199900.00",
        submit=True,
    )  # fmt: skip
    assert big.status_code == 400 and "269ST" in str(big.json())


def test_opening_bill_and_make_receipt_from_accounts_receivable(sold, accountant):
    w = sold
    old = TODAY - datetime.timedelta(days=60)
    with use_tenant(w["tenant"]):
        ob = LedgerOpeningBill.objects.create(
            ledger_id=w["customer"], ref="SO/0412", bill_date=old, due_date=old,
            amount=D("56640"), side=DR,
        )  # fmt: skip
    keys = [f"ob-{ob.pk}", f"si-{w['inv']['id']}"]
    made = call(accountant, "post", f"{_url(w)}make/", {"bills": keys})
    assert made.status_code == 201, made.json()
    r = call(accountant, "get", f"receipts/{made.json()['id']}/").json()
    assert {ln["key"] for ln in r["lines"]} == set(keys)
    assert r["lines"][0]["bill_no"] in ("SO/0412", w["inv"]["number"])
    # Again: the saved draft is opened, never a second one.
    again = call(accountant, "post", f"{_url(w)}make/", {"bills": keys[:1]})
    assert again.status_code == 200 and again.json() == {"id": r["id"], "saved_draft": True}
