"""Suppliers' bank accounts: bank and branch only from the IFSC, in import and
export, listed as missing on Party Verification, filled by a verification
reply (Sidharth, 2026-12-08, preview mockups/supplier-bank/3)."""

import io

import pytest
from openpyxl import load_workbook

from core.models import PartyBankAccount
from tenancy.context import use_tenant
from tests.test_parties import accountant, add_ledger, call, company, gstin  # noqa: F401
from tests.test_party_replies import _fill, _sheet, _upload
from tests.test_party_verification import owner, parties  # noqa: F401

pytestmark = pytest.mark.django_db(databases="__all__")
HOST = "alpha.localhost"

HDFC = {"holder_name": "Shree Packaging", "account_number": "50200012345678", "ifsc": "hdfc0001234"}
SBI = {"holder_name": "Shree Packaging", "account_number": "38291045566", "ifsc": "SBIN0000152"}


def _supplier(client, company, accounts):  # noqa: F811
    number = gstin("27", pan="AABCS1234F")
    party = {"gst_type": "regular", "gstin": number, "bank_accounts": accounts}
    return add_ledger(client, company, "Sundry Creditors", name="Shree Packaging", party=party)


def test_bank_and_branch_come_from_the_ifsc(accountant, company, _ifsc_list_offline):  # noqa: F811
    typed = {**HDFC, "bank_name": "Typed Bank", "branch": "Typed branch"}
    got = _supplier(accountant, company, [typed, SBI])
    assert got.status_code == 201, got.json()
    first, second = got.json()["party"]["bank_accounts"]
    assert (first["bank_name"], first["branch"]) == ("HDFC Bank", "Howrah, Howrah, West Bengal")
    assert first["ifsc"] == "HDFC0001234" and second["bank_name"] == "State Bank of India"
    # None ticked Main: the first is.
    assert (first["is_main"], second["is_main"]) == (True, False)
    # Saving again with the same accounts does not ask the IFSC list again.
    asked = len(_ifsc_list_offline)
    ledger = got.json()["id"]
    party = {**got.json()["party"], "bank_accounts": [HDFC, {**SBI, "is_main": True}]}
    again = call(accountant, "patch", f"ledgers/{ledger}/", {"party": party})
    assert again.status_code == 200, again.json()
    assert len(_ifsc_list_offline) == asked
    assert [a["is_main"] for a in again.json()["party"]["bank_accounts"]] == [False, True]


def test_bank_account_checks(accountant, company):  # noqa: F811
    unknown = _supplier(accountant, company, [{**HDFC, "ifsc": "ZZZZ0001234"}])
    assert unknown.status_code == 400
    assert "No bank branch has the IFSC ZZZZ0001234" in str(unknown.json())
    bad = _supplier(accountant, company, [{**HDFC, "ifsc": "HDFC1234"}])
    assert bad.status_code == 400 and "11 characters" in str(bad.json())
    twice = _supplier(accountant, company, [HDFC, {**HDFC, "ifsc": "SBIN0000152"}])
    assert twice.status_code == 400 and "listed twice" in str(twice.json())
    two_main = _supplier(accountant, company, [{**HDFC, "is_main": True}, {**SBI, "is_main": True}])
    assert two_main.status_code == 400 and "only one main" in str(two_main.json())
    # The holder's name may be left empty: it takes the supplier's.
    ok = _supplier(accountant, company, [{**HDFC, "holder_name": ""}])
    assert ok.status_code == 201, ok.json()
    assert ok.json()["party"]["bank_accounts"][0]["holder_name"] == "Shree Packaging"


def test_the_ifsc_lookup_for_the_form(accountant):  # noqa: F811
    got = call(accountant, "get", "ifsc/sbin0000152/")
    assert got.status_code == 200
    assert got.json()["bank"] == "State Bank of India"
    assert call(accountant, "get", "ifsc/ZZZZ0000152/").status_code == 400


def test_bank_accounts_go_out_and_come_in_by_excel(accountant, owner, company, alpha):  # noqa: F811
    assert _supplier(accountant, company, [HDFC]).status_code == 201
    got = accountant.get(f"/api/v1/exchange/ledgers/?company={company}", HTTP_HOST=HOST)
    assert got.status_code == 200
    wb = load_workbook(io.BytesIO(got.content))
    sheet = wb["Bank accounts"]
    head = [c.value for c in sheet[1]]
    assert "IFSC" in head and "Bank (from IFSC)" in head
    row = [c.value for c in sheet[2]]
    assert row[head.index("Bank (from IFSC)")] == "HDFC Bank"
    # A new account typed in the sheet, with a made-up bank name, comes in with the IFSC's.
    sheet.append(
        [row[0], "Shree Packaging", "38291045566", "SBIN0000152", "Wrong", "Wrong", False][
            : len(head)
        ]
    )
    out = io.BytesIO()
    wb.save(out)
    from django.core.files.uploadedfile import SimpleUploadedFile

    sent = owner.post(
        f"/api/v1/exchange/ledgers/import/?company={company}",
        {"file": SimpleUploadedFile("l.xlsx", out.getvalue()), "commit": "1"},
        HTTP_HOST=HOST,
    )
    assert sent.status_code == 200, sent.json()
    with use_tenant(alpha):
        banks = sorted(PartyBankAccount.objects.values_list("bank_name", flat=True))
    assert banks == ["HDFC Bank", "State Bank of India"]


def test_verification_lists_missing_email_and_bank(accountant, company, parties):  # noqa: F811
    base = f"companies/{company}/party-verification/"
    rows = {r["name"]: r for r in call(accountant, "get", base).json()["results"]}
    tea, walkin = rows["Darjeeling Leaf Co"], rows["Rahul Sharma"]
    assert (tea["has_email"], tea["has_bank"]) == (True, False)
    assert (walkin["has_email"], walkin["has_bank"]) == (False, None)  # a customer: no bank needed
    assert _supplier(accountant, company, [HDFC]).status_code == 201  # no contacts at all
    missing = call(accountant, "get", base + "?missing=1").json()["results"]
    assert sorted(r["name"] for r in missing) == [
        "Darjeeling Leaf Co", "Rahul Sharma", "Shree Packaging",
    ]  # fmt: skip


def test_a_reply_fills_the_main_bank_account(accountant, company, parties, alpha):  # noqa: F811
    wb = _sheet(accountant, company, parties["tea"])
    data = _fill(
        wb, bank_name="Anything", account_number="50200099998888", ifsc="HDFC0001234",
        checked_by="Anil", all_checked="Yes, checked",
    )  # fmt: skip
    _upload(accountant, company, ("tea.xlsx", data))
    url = f"companies/{company}/party-verification/{parties['tea']}/reply/"
    changes = call(accountant, "get", url).json()["changes"]
    by = {c["field"]: c for c in changes if c["area"] == "detail"}
    assert by["ifsc"]["check"].startswith("HDFC Bank, Howrah")
    assert not by["ifsc"]["use"]  # bank changes wait for a phone check
    done = call(accountant, "post", url, {"use": [c["key"] for c in changes]})
    assert done.status_code == 200, done.json()
    with use_tenant(alpha):
        [account] = PartyBankAccount.objects.filter(party_id=parties["tea"])
    assert (account.account_number, account.bank_name, account.is_main) == (
        "50200099998888", "HDFC Bank", True,
    )  # fmt: skip
    assert account.holder_name == "Darjeeling Leaf Co"
    # The next file sent shows it.
    sheet = _sheet(accountant, company, parties["tea"])["Your Details"]
    values = {
        sheet.cell(row=r, column=4).value: sheet.cell(row=r, column=2).value for r in range(5, 40)
    }
    assert values["account_number"] == "50200099998888" and values["bank_name"] == "HDFC Bank"
