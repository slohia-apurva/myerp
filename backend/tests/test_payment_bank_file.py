# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Bank upload file, Set UTR and Email Supplier (Sidharth, 2026-12-10, preview
mockups/payment-voucher/4): submitted payments go to the bank as a CSV in its
own 28-column layout, each marked "Sent to bank"; each payment then gets its
own UTR and the supplier is mailed the Payment Advice."""

import csv
import io

import pytest
from django.core import mail as outbox

from audit.models import AuditEntry
from buying.bank_file import HEADINGS
from core.models import Ledger, PartyBankAccount, PartyContact
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_payments import _pay, _url, accountant, billed  # noqa: F401
from tests.test_purchase_invoices import _body, _inv_url, g_company, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401
from tests.test_supplier_mail import _mailbox, _secrets_key  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _submitted(owner, g, key, amount, mode="neft"):
    done = _pay(owner, g, [{"key": key, "amount": amount}], submit=True, mode=mode)
    assert done.status_code == 201, done.json()
    return done.json()


def _rows(data: bytes):
    return list(csv.reader(io.StringIO(data.decode("ascii"))))


def test_bank_file_in_the_banks_layout_and_never_twice(billed, owner, accountant, alpha):
    g = billed
    key = f"pi-{g['inv']['id']}"
    p = _submitted(owner, g, key, "1000.00")
    link = f"{_url(g)}bank-file/"

    got = call(accountant, "get", link).json()
    assert [b["id"] for b in got["banks"]] == [g["bank"]]
    waiting = call(accountant, "get", f"{link}?paid_from={g['bank']}").json()["payments"]
    assert [(r["id"], r["type"], r["problem"]) for r in waiting] == [(p["id"], "N", "")]

    made = call(
        accountant,
        "post",
        link,
        {"paid_from": g["bank"], "date": "2026-12-10", "payments": [p["id"]]},
    )
    assert made.status_code == 200 and made["Content-Type"] == "text/csv"
    rows = _rows(made.content)
    assert rows[0] == HEADINGS and len(rows[0]) == 28
    line = dict(zip(HEADINGS, rows[1], strict=True))
    assert line["Transaction Type"] == "N"
    assert line["Beneficiary Account Number"] == "320100994417"
    assert line["Instrument Amount"] == "1000.00"
    assert line["Beneficiary Name"] == "Darjeeling Tea Traders"
    assert (
        line["Instruction Reference Number"]
        == line["Customer Reference Number"]
        == ("320100994417")
    )
    assert line["Payment details 1"] == p["number"].replace("/", "")
    assert line["Chq / Trn Date"] == "10/12/2026"
    assert line["IFC Code"] == "SBIN0000154"
    assert "-" not in line["Beneficiary Code"] and line["Beneficiary Code"]

    # Marked sent: not offered again unless "Show already sent".
    assert call(accountant, "get", f"{link}?paid_from={g['bank']}").json()["payments"] == []
    again = call(accountant, "get", f"{link}?paid_from={g['bank']}&sent=1").json()["payments"]
    assert again[0]["id"] == p["id"] and again[0]["sent_at"]
    assert call(accountant, "get", f"payments/{p['id']}/").json()["bank_file_at"]

    # Once its own UTR is in, it is paid and off the list.
    call(accountant, "post", f"payments/{p['id']}/reference/", {"reference": "HDFCN52026"})
    assert call(accountant, "get", f"{link}?paid_from={g['bank']}&sent=1").json()["payments"] == []
    late = call(
        accountant,
        "post",
        link,
        {"paid_from": g["bank"], "date": "2026-12-10", "payments": [p["id"]]},
    )
    assert late.status_code == 400


def test_type_on_file_and_missing_account(billed, owner, accountant, alpha):
    g = billed
    key = f"pi-{g['inv']['id']}"
    p = _submitted(owner, g, key, "100.00", mode="rtgs")
    link = f"{_url(g)}bank-file/?paid_from={g['bank']}"
    # RTGS under ₹2,00,000 goes as NEFT.
    assert call(accountant, "get", link).json()["payments"][0]["type"] == "N"
    with use_tenant(alpha):
        a = PartyBankAccount.objects.get(pk=g["account"])
        a.ifsc = "HDFC0008128"
        a.save()
    assert call(accountant, "get", link).json()["payments"][0]["type"] == "I"
    with use_tenant(alpha):
        PartyBankAccount.objects.filter(pk=g["account"]).delete()
    row = call(accountant, "get", link).json()["payments"][0]
    assert row["problem"] == "Pick the account first"
    refused = call(
        accountant,
        "post",
        f"{_url(g)}bank-file/",
        {"paid_from": g["bank"], "date": "2026-12-10", "payments": [p["id"]]},
    )
    assert refused.status_code == 400 and "Pick the account first" in str(refused.json())


def test_email_supplier_sends_the_payment_advice_with_the_utr(billed, owner, accountant, alpha):
    g = billed
    p = _submitted(owner, g, f"pi-{g['inv']['id']}", "1000.00")
    call(accountant, "post", f"payments/{p['id']}/reference/", {"reference": "HDFCN52026"})
    with use_tenant(alpha):
        party = Ledger.objects.get(pk=g["local"]).party_id
        PartyContact.objects.create(
            party_id=party, name="Rina Accounts", email="accounts@dtt.in", kinds=["accounts"]
        )
    _mailbox(alpha, g["company"])
    link = f"payments/{p['id']}/mail/"
    draft = call(accountant, "get", link).json()
    assert draft["mail_ready"] and draft["to"][0]["email"] == "accounts@dtt.in"
    assert "UTR HDFCN52026" in draft["subject"] and p["number"] in draft["subject"]
    assert "HDFCN52026" in draft["message"]
    sent = call(
        accountant,
        "post",
        link,
        {"to": ["accounts@dtt.in"], "subject": draft["subject"], "message": draft["message"]},
    )
    assert sent.status_code == 200, sent.json()
    m = outbox.outbox[-1]
    assert m.to == ["accounts@dtt.in"] and m.attachments[0][1].startswith(b"%PDF")
    with use_tenant(alpha):
        logged = AuditEntry.objects.filter(record_type="payment", record_id=p["id"])
        assert any(c["field"] == "payment_mail" for e in logged for c in e.changes)

    # A draft is not mailed.
    d = _pay(accountant, g, [{"key": f"pi-{g['inv']['id']}", "amount": "10.00"}])
    assert call(accountant, "get", f"payments/{d.json()['id']}/mail/").status_code == 400
