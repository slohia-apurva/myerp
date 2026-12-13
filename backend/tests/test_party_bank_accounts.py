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


def _verify(client, company, account, answer, monkeypatch, calls=None):  # noqa: F811
    from core import gst_portal

    def fake(ifsc, number, company_id=None):
        if calls is not None:
            calls.append((ifsc, number))
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(gst_portal, "verify_bank_account", fake)
    return call(client, "post", f"companies/{company}/bank-accounts/{account}/verify/", {})


def test_verify_account_takes_the_bank_name_and_locks_it(accountant, company, monkeypatch):  # noqa: F811
    got = _supplier(accountant, company, [HDFC, SBI])
    ledger, account = got.json()["id"], got.json()["party"]["bank_accounts"][0]["id"]
    calls = []
    answer = {"account_exists": True, "name_at_bank": "SHREE  PACKAGING IND", "message": "ok"}
    done = _verify(accountant, company, account, answer, monkeypatch, calls)
    assert done.status_code == 200, done.json()
    row = done.json()
    assert (row["holder_name"], row["typed_name"]) == ("SHREE PACKAGING IND", "Shree Packaging")
    assert row["verified_at"] and not row["name_differs"]
    # Pressing again does not pay for a second check.
    assert _verify(accountant, company, account, answer, monkeypatch, calls).status_code == 200
    assert len(calls) == 1
    # A save cannot change a verified holder name...
    party = got.json()["party"]
    rows = [{**a, "holder_name": "Someone Else"} for a in party["bank_accounts"]]
    kept = call(
        accountant, "patch", f"ledgers/{ledger}/", {"party": {**party, "bank_accounts": rows}}
    )
    first = kept.json()["party"]["bank_accounts"][0]
    assert first["holder_name"] == "SHREE PACKAGING IND" and first["verified_at"]
    # ...but a changed account number is a new, unverified account.
    rows[0] = {**rows[0], "account_number": "50200012349999", "holder_name": "Shree Packaging"}
    changed = call(
        accountant, "patch", f"ledgers/{ledger}/", {"party": {**party, "bank_accounts": rows}}
    )
    first = changed.json()["party"]["bank_accounts"][0]
    assert first["verified_at"] is None and first["holder_name"] == "Shree Packaging"


def test_verify_account_refusals_and_a_differing_name(accountant, company, monkeypatch):  # noqa: F811
    from core.gst_portal import PortalError

    got = _supplier(accountant, company, [HDFC])
    account = got.json()["party"]["bank_accounts"][0]["id"]
    gone = {"account_exists": False, "name_at_bank": "", "message": "Invalid account number"}
    refused = _verify(accountant, company, account, gone, monkeypatch)
    assert refused.status_code == 400
    assert "could not confirm this account: Invalid account number" in refused.json()["detail"]
    down = _verify(accountant, company, account, PortalError("Not answering"), monkeypatch)
    assert down.status_code == 400 and down.json()["detail"] == "Not answering"
    other = {"account_exists": True, "name_at_bank": "RAMESH KUMAR", "message": "ok"}
    differs = _verify(accountant, company, account, other, monkeypatch)
    assert differs.status_code == 200 and differs.json()["name_differs"]


def test_names_match():
    from core.parties import names_match

    assert names_match("Shree Packaging Industries Pvt Ltd", "SHREE PACKAGING IND")
    assert names_match("M/s Darjeeling Leaf Co", "DARJEELING LEAF COMPANY")
    assert not names_match("Shree Packaging Industries", "RAMESH KUMAR")


def test_the_sandbox_bank_call(monkeypatch, alpha):
    from core import gst_portal
    from core.models import GstApiCall

    seen = {}

    def send(method, path, *, token, **more):
        seen.update(method=method, path=path)
        return {"account_exists": True, "name_at_bank": "JOHN DOE", "amount_deposited": 1}

    monkeypatch.setattr(gst_portal, "_send", send)
    monkeypatch.setattr(gst_portal, "_platform_token", lambda: "t")
    with use_tenant(alpha):
        found = gst_portal.verify_bank_account("HDFC0001234", "50200012345678")
        assert found["name_at_bank"] == "JOHN DOE"
        assert seen == {"method": "GET", "path": "/bank/HDFC0001234/accounts/50200012345678/verify"}
        assert GstApiCall.objects.filter(kind="bank_verify", ok=True).count() == 1


def test_verify_account_before_the_save(accountant, company, monkeypatch):  # noqa: F811
    """'Verify Account' works once IFSC and number are typed; the save keeps it
    (Sidharth, 2026-12-13)."""
    from core import gst_portal

    answer = {"account_exists": True, "name_at_bank": "SHREE PACKAGING IND", "message": "ok"}
    monkeypatch.setattr(gst_portal, "verify_bank_account", lambda ifsc, number, cid=None: answer)
    body = {"ifsc": "HDFC0001234", "account_number": "50200012345678"}
    body["party_name"] = "Shree Packaging"
    done = call(accountant, "post", f"companies/{company}/bank-accounts/verify/", body)
    assert done.status_code == 200, done.json()
    check = done.json()
    assert check["holder_name"] == "SHREE PACKAGING IND" and not check["name_differs"]
    # A token for another account, or a forged one, verifies nothing.
    other = {**SBI, "verify_token": check["verify_token"]}
    forged = {**HDFC, "account_number": "50200012340000", "verify_token": "x:y:z"}
    good = {**HDFC, "ifsc": "HDFC0001234", "verify_token": check["verify_token"]}
    saved = _supplier(accountant, company, [good, other, forged])
    rows = saved.json()["party"]["bank_accounts"]
    assert rows[0]["holder_name"] == "SHREE PACKAGING IND"
    assert rows[0]["typed_name"] == "Shree Packaging"
    assert rows[0]["verified_at"] and "verify_token" not in rows[0]
    assert rows[1]["verified_at"] is None and rows[2]["verified_at"] is None
    bad = call(accountant, "post", f"companies/{company}/bank-accounts/verify/", {"ifsc": "x"})
    assert bad.status_code == 400
