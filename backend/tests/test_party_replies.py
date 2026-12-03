"""Returned party verification files: read, checked, applied (Sidharth, 2026-12-03)."""

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import load_workbook

from core.models import Ledger, PartyDocument, PartyVerification
from tenancy.context import use_tenant
from tenancy.models import PinCode, State
from tests.test_parties import accountant, call, company, gstin  # noqa: F401
from tests.test_party_verification import _supplier, owner, parties  # noqa: F401

pytestmark = pytest.mark.django_db(databases="__all__")
PV = PartyVerification
HOST = "alpha.localhost"


def _sheet(client, company, party):  # noqa: F811
    path = f"/api/v1/companies/{company}/party-verification/{party}/sheet/"
    got = client.get(path, HTTP_HOST=HOST)
    assert got.status_code == 200
    return load_workbook(io.BytesIO(got.content))


def _fill(wb, **fixes):
    ws = wb["Your Details"]
    for r in range(5, 40):
        key = ws.cell(row=r, column=4).value
        if key in fixes:
            ws.cell(row=r, column=3).value = fixes[key]
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _upload(client, company, *files):  # noqa: F811
    sent = [SimpleUploadedFile(name, data) for name, data in files]
    got = client.post(
        f"/api/v1/companies/{company}/party-verification/replies/", {"files": sent},
        HTTP_HOST=HOST,
    )  # fmt: skip
    assert got.status_code == 200, got.json()
    return got.json()["results"]


def test_a_file_with_no_changes_verifies_at_once(accountant, company, parties, alpha):  # noqa: F811
    wb = _sheet(accountant, company, parties["tea"])
    data = _fill(wb, checked_by="Anil", all_checked="Yes, checked")
    [r] = _upload(accountant, company, ("renamed by party.xlsx", data))
    assert (r["party"], r["outcome"]) == ("Darjeeling Leaf Co", "verified")
    with use_tenant(alpha):
        v = PV.objects.get(party_id=parties["tea"])
        assert v.status == PV.VERIFIED and v.replied_at and "no changes" in v.last_note
    # The same file again is skipped; a stranger's file too.
    again = _upload(accountant, company, ("a.xlsx", data), ("b.xlsx", b"not excel"))
    assert [x["why"] for x in again] == ["already verified", "not an Excel file"]


def test_changes_are_checked_then_applied(accountant, company, parties, alpha):  # noqa: F811
    PinCode.objects.create(pin="411001", city="Pune City", state=State.objects.get(code="27"))
    wb = _sheet(accountant, company, parties["tea"])
    others = wb["Other Contacts"]
    others.cell(row=2, column=3).value = "9830099999"  # the owner's phone, edited
    others.cell(row=3, column=1).value = "Priya"  # a new contact
    others.cell(row=3, column=4).value = "priya@darjleaf.in"
    data = _fill(
        wb,
        name="Darjeeling Leaf Company Pvt Ltd",
        pincode="411001",
        udyam="UDYAM-WB-10-0012345",
        gstin=gstin("27", entity="2"),
        bank_name="State Bank of India",
        ifsc="SBIN0001234",
        contact_email="ap@darjleaf.in",
        checked_by="Anil",
        all_checked="Yes, checked",
    )
    [r] = _upload(accountant, company, ("tea.xlsx", data))
    assert r["outcome"] == "to_check" and r["changes"] == 9
    url = f"companies/{company}/party-verification/{parties['tea']}/reply/"
    got = call(accountant, "get", url).json()
    assert got["status"] == "replied" and got["checked_by"] == "Anil"
    by = {c["field"] if c["area"] == "detail" else c["key"]: c for c in got["changes"]}
    assert by["pincode"]["check"] == "PIN 411001 is Pune City, Maharashtra."
    assert by["pincode"]["use"]
    assert by["bank_name"]["tone"] == "warn" and not by["bank_name"]["use"]
    assert by["gstin"]["use"]  # not in use yet, so it may change
    contact_keys = [k for k in by if k.startswith("contact-")]
    assert sorted(k.split("-")[1] for k in contact_keys) == ["edit", "new"]

    use = [c["key"] for c in got["changes"] if c["use"]]
    done = call(accountant, "post", url, {"use": use})
    assert done.status_code == 200, done.json()
    with use_tenant(alpha):
        v = PV.objects.get(party_id=parties["tea"])
        assert v.status == PV.VERIFIED
        p = v.party
        assert p.name == "Darjeeling Leaf Company Pvt Ltd" and p.gstin == gstin("27", entity="2")
        assert Ledger.objects.get(party=p).name == "Darjeeling Leaf Company Pvt Ltd"
        billing = p.addresses.get(is_billing=True)
        assert (billing.pincode, billing.city, billing.label) == ("411001", "Pune City", "Office")
        emails = sorted(c.email for c in p.contacts.all())
        assert emails == ["ap@darjleaf.in", "owner@darjleaf.in", "priya@darjleaf.in"]
        assert p.contacts.get(email="owner@darjleaf.in").phone == "9830099999"
        assert PartyDocument.objects.get(party=p, kind="udyam").number == "UDYAM-WB-10-0012345"
        assert Ledger.objects.get(party=p).bank_name == ""  # left unticked
    # Nothing left to check.
    assert call(accountant, "get", url).status_code == 404


def test_blocked_changes_cannot_be_applied(accountant, company, parties, alpha):  # noqa: F811
    wb = _sheet(accountant, company, parties["tea"])
    data = _fill(wb, ifsc="BAD", pincode="999999", all_checked="Yes, checked")
    _upload(accountant, company, ("tea.xlsx", data))
    url = f"companies/{company}/party-verification/{parties['tea']}/reply/"
    got = call(accountant, "get", url).json()
    assert all(c["blocked"] for c in got["changes"])
    refused = call(accountant, "post", url, {"use": [c["key"] for c in got["changes"]]})
    assert refused.status_code == 400
    # Verifying without those changes is still possible.
    assert call(accountant, "post", url, {"use": []}).status_code == 200
    with use_tenant(alpha):
        assert PV.objects.get(party_id=parties["tea"]).status == PV.VERIFIED


def test_unconfirmed_file_goes_to_check_and_file_is_kept(accountant, company, parties):  # noqa: F811
    wb = _sheet(accountant, company, parties["tea"])
    [r] = _upload(accountant, company, ("tea.xlsx", _fill(wb)))
    assert r["outcome"] == "to_check" and "not picked" in r["why"]
    back = accountant.get(
        f"/api/v1/companies/{company}/party-verification/{parties['tea']}/reply/file/",
        HTTP_HOST=HOST,
    )
    assert back.status_code == 200 and back["Content-Disposition"].endswith('tea.xlsx"')
