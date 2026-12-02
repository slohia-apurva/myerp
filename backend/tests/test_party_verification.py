"""Party Verification: each party is mailed its own details in Excel, reminded,
called, and put on hold until verified (Sidharth, 2026-12-03)."""

import datetime
import io

import pytest
from django.core import mail as outbox
from django.utils import timezone

from core import party_verification
from core.models import MailAccount, PartyVerification, VerificationSettings
from tenancy.context import use_tenant
from tenancy.models import PinCode, State
from tests.test_parties import accountant, add_ledger, call, company, gstin  # noqa: F401
from tests.test_purchase_orders import client_for
from tests.test_supplier_mail import _mailbox, _secrets_key  # noqa: F401

pytestmark = pytest.mark.django_db(databases="__all__")
PV = PartyVerification


@pytest.fixture
def owner(alpha):
    return client_for(alpha, "owner@x.in", "owner")


def _supplier(client, company, name, contacts, **party):  # noqa: F811
    body = {"gst_type": "regular", "gstin": gstin("27"), "contacts": contacts, **party}
    got = add_ledger(client, company, "Sundry Creditors", name=name, party=body)
    assert got.status_code == 201, got.json()
    return got.json()["party"]["id"]


@pytest.fixture
def parties(accountant, company):  # noqa: F811
    PinCode.objects.create(pin="411028", city="Pune", state=State.objects.get(code="27"))
    tea = _supplier(
        accountant, company, "Darjeeling Leaf Co",
        [
            {"name": "Mr Rai", "phone": "9832011111", "is_primary": True,
             "email": "owner@darjleaf.in"},
            {"name": "Anil", "email": "accounts@darjleaf.in", "kinds": ["accounts"]},
        ],
        addresses=[{"label": "Office", "address": "12 Hill Cart Road", "pincode": "411028",
                    "is_billing": True}],
    )  # fmt: skip
    walkin = add_ledger(accountant, company, "Sundry Debtors", name="Rahul Sharma", party={})
    assert walkin.status_code == 201, walkin.json()
    return {"tea": tea, "walkin": walkin.json()["party"]["id"]}


def _at(days: int, hour: int = 11):
    d = timezone.localdate() + datetime.timedelta(days=days)
    return timezone.make_aware(datetime.datetime(d.year, d.month, d.day, hour))


def test_list_send_and_the_excel_file(accountant, company, parties, alpha):  # noqa: F811
    base = f"companies/{company}/party-verification/"
    got = call(accountant, "get", base).json()
    assert got["counts"]["not_sent"] == 2 and got["counts"]["all"] == 2
    tea = next(r for r in got["results"] if r["id"] == parties["tea"])
    # The contact ticked "Accounting" gets the mail, not the primary one.
    assert tea["send_to"] == ["accounts@darjleaf.in"] and tea["type"] == "Supplier"

    # No mailbox: refused with words to act on.
    refused = call(accountant, "post", f"{base}send/", {"parties": [parties["tea"]]})
    assert refused.status_code == 400 and "Mail Account" in refused.json()["detail"]

    _mailbox(alpha, company)
    sent = call(accountant, "post", f"{base}send/", {"all_not_sent": True}).json()
    assert sent["sent"] == 1 and sent["failed"] == [
        {"party": "Rahul Sharma", "why": "no contact with an email address"}
    ]
    m = outbox.outbox[-1]
    assert m.to == ["accounts@darjleaf.in"]
    assert m.subject == "Please confirm your details with Apurvam Organics LLP"
    name, body, kind = m.attachments[0]
    assert name.startswith("Darjeeling-Leaf-Co-VEND-") and name.endswith("-details.xlsx")

    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(body))
    assert wb.sheetnames == ["Your Details", "Other Addresses", "Other Contacts", "MyERP"]
    ws = wb["Your Details"]
    lines = {ws.cell(row=r, column=4).value: ws.cell(row=r, column=2).value for r in range(5, 40)}
    assert lines["name"] == "Darjeeling Leaf Co" and lines["address"] == "12 Hill Cart Road"
    assert lines["contact_email"] == "accounts@darjleaf.in" and lines["gstin"] == gstin("27")
    assert ws.protection.sheet and wb["MyERP"].sheet_state == "veryHidden"
    others = wb["Other Contacts"]
    assert others.cell(row=2, column=4).value == "owner@darjleaf.in"
    with use_tenant(alpha):
        v = PV.objects.get(party_id=parties["tea"])
        assert wb["MyERP"]["B1"].value == v.token and v.status == PV.SENT
        assert PV.objects.get(party_id=parties["walkin"]).status == PV.TO_CALL

    got = call(accountant, "get", base).json()
    assert got["counts"]["sent"] == 1 and got["counts"]["to_call"] == 1
    only = call(accountant, "get", f"{base}?show=to_call").json()["results"]
    assert [r["name"] for r in only] == ["Rahul Sharma"]
    found = call(accountant, "get", f"{base}?show=sent&party=leaf").json()["results"]
    assert [r["name"] for r in found] == ["Darjeeling Leaf Co"]

    sheet = call(accountant, "get", f"{base}{parties['tea']}/sheet/")
    assert sheet.status_code == 200 and sheet["Content-Type"].startswith("application/vnd")


def test_reminders_call_list_and_hold(accountant, company, parties, alpha):  # noqa: F811
    _mailbox(alpha, company)
    base = f"companies/{company}/party-verification/"
    call(accountant, "post", f"{base}send/", {"parties": [parties["tea"]]})
    with use_tenant(alpha):
        PV.objects.filter(party_id=parties["tea"]).update(sent_at=_at(0, 10), last_mail_at=None)
        count = len(outbox.outbox)
        assert party_verification.run(_at(3))["reminded"] == 0
        assert party_verification.run(_at(8))["reminded"] == 1
        assert outbox.outbox[-1].subject.startswith("Reminder: Please confirm")
        assert party_verification.run(_at(8, 12))["reminded"] == 0  # once a day
        assert party_verification.run(_at(14))["reminded"] == 1
        assert len(outbox.outbox) == count + 2
        assert party_verification.run(_at(16))["to_call"] == 1
        assert party_verification.run(_at(23))["held"] == 1
        v = PV.objects.get(party_id=parties["tea"])
        assert v.status == PV.ON_HOLD and v.reminders == 2
        assert "no reply in 21 days" in v.last_note


def test_hold_is_optional(accountant, company, parties, alpha):  # noqa: F811
    _mailbox(alpha, company)
    base = f"companies/{company}/party-verification/"
    call(accountant, "post", f"{base}send/", {"parties": [parties["tea"]]})
    with use_tenant(alpha):
        s = VerificationSettings.current()
        s.auto_hold = False
        s.save()
        PV.objects.filter(party_id=parties["tea"]).update(sent_at=_at(0))
        party_verification.run(_at(40, 20))
        assert PV.objects.get(party_id=parties["tea"]).status == PV.TO_CALL


def test_calls_notes_and_who_may_hold(accountant, owner, company, parties, alpha):  # noqa: F811
    url = f"companies/{company}/party-verification/{parties['walkin']}/"
    missing = call(accountant, "post", url, {"kind": "call", "text": "Asked for email"})
    assert missing.status_code == 400 and "spoke_to" in missing.json()
    noted = call(
        accountant, "post", url,
        {"kind": "call", "spoke_to": "Rahul", "phone": "9811122334", "text": "Will mail details"},
    )  # fmt: skip
    assert noted.status_code == 200, noted.json()
    assert noted.json()["notes"][0]["text"] == "Call with Rahul, 9811122334: Will mail details"
    assert noted.json()["status"] == "not_sent"
    assert call(accountant, "post", url, {"kind": "note", "mark": "on_hold"}).status_code == 403
    held = call(owner, "post", url, {"kind": "note", "mark": "on_hold", "text": "No details"})
    assert held.json()["status"] == "on_hold" and held.json()["last_note"].startswith("On Hold.")
    # Only an Owner takes it off hold, even by verifying.
    assert call(accountant, "post", url, {"kind": "note", "mark": "verified"}).status_code == 403
    done = call(
        owner, "post", url,
        {"kind": "call", "spoke_to": "Rahul", "mark": "verified", "text": "All right"},
    )  # fmt: skip
    assert done.json()["status"] == "verified"
    assert done.json()["notes"][0]["text"] == "Call with Rahul: Verified. All right"
    with use_tenant(alpha):
        v = PV.objects.get(party_id=parties["walkin"])
        assert v.verified_at is not None
        # Asked again once the months run out.
        party_verification.run(v.verified_at + datetime.timedelta(days=370))
        assert PV.objects.get(pk=v.pk).status == PV.NOT_SENT


def test_many_parties_are_queued_for_the_hourly_run(accountant, company, alpha, monkeypatch):  # noqa: F811
    monkeypatch.setattr(party_verification, "SEND_NOW", 1)
    ids = [
        _supplier(accountant, company, f"Supplier {n}",
                  [{"name": f"S{n}", "email": f"s{n}@x.in"}], gstin=gstin("27", entity=str(n)))
        for n in range(1, 4)
    ]  # fmt: skip
    _mailbox(alpha, company)
    base = f"companies/{company}/party-verification/"
    sent = call(accountant, "post", f"{base}send/", {"parties": ids}).json()
    assert (sent["sent"], sent["queued"]) == (1, 2)
    with use_tenant(alpha):
        s = VerificationSettings.current()
        s.per_hour = 1
        s.save()
        assert party_verification.run(_at(0, 22))["sent"] == 1
        assert party_verification.run(_at(0, 23))["sent"] == 1
        assert PV.objects.filter(party_id__in=ids, status=PV.SENT).count() == 3
        assert MailAccount.objects.filter(company_id=company).exists()


def test_settings_are_for_owners_and_in_order(accountant, owner):  # noqa: F811
    path = "party-verification-settings/"
    assert call(accountant, "put", path, {"hold_days": 30}).status_code == 403
    bad = call(owner, "put", path, {"to_call_days": 10})
    assert bad.status_code == 400 and "to_call_days" in bad.json()
    ok = call(owner, "put", path, {"hold_days": 30, "auto_hold": False})
    assert ok.status_code == 200 and ok.json()["hold_days"] == 30
