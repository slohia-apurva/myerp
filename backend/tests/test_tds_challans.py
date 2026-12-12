"""Download Challans: CSI file read, saved and matched to TDS payments (preview
mockups/tds-payments/1 part B, Sidharth 2026-12-12)."""

# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)

import datetime
from decimal import Decimal as D

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from buying import tds_challans
from core.models import Company
from tenancy.context import use_tenant
from tests.test_direct_bills import office  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401
from tests.test_tds_payments import _due, _pay, accounts, deducted  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]
TAN = "MUMA12345B"


def _csi(rows):
    head = f"FH^{TAN}^01/04/2026^31/03/2027"
    lines = [f"CD^{n}^{bsr}^{day:%d/%m/%Y}^{serial}^0020^200^{amount}^0.00^0.00"
             for n, (bsr, day, serial, amount) in enumerate(rows, start=1)]  # fmt: skip
    return "\n".join([head, *lines]) + "\n"


def test_a_csi_line_is_read_by_what_its_fields_look_like():
    got = tds_challans.read_line("CD^1^0510308^05/12/2026^00412^0020^200^18420.00^0.00")
    assert (got["bsr_code"], got["challan_date"], got["challan_serial"], got["amount"]) == (
        "0510308", datetime.date(2026, 12, 5), "00412", D("18420.00"),
    )  # fmt: skip
    assert (got["major_head"], got["minor_head"]) == ("0020", "200")
    other = tds_challans.read_line("0510308^05-Dec-2026^00412^18,420")
    assert other["challan_date"] == datetime.date(2026, 12, 5) and other["amount"] == D("18420")
    assert tds_challans.read_line("FH^MUMA12345B^01/04/2026") is None
    with pytest.raises(tds_challans.CsiError):
        tds_challans.read_file("No Record Found", TAN)
    with pytest.raises(tds_challans.CsiError):
        tds_challans.read_file(_csi([]), "DELA99999Z")


def _upload(client, o, text):
    f = SimpleUploadedFile("MUMA12345B.csi", text.encode(), content_type="text/plain")
    return client.post(f"/api/v1/companies/{o['company']}/tds-challans/upload/",
                       {"file": f}, HTTP_HOST="alpha.localhost")  # fmt: skip


def test_an_uploaded_csi_file_matches_the_payment_and_fills_its_challan(
    deducted, accounts, owner, alpha
):
    o = deducted
    with use_tenant(alpha):
        Company.objects.filter(pk=o["company"]).update(tan=TAN)
    (row,) = _due(accounts, o)["sections"]
    amount = D(row["left"])
    p = _pay(owner, o, str(amount), submit=True).json()
    assert p["status"] == "submitted" and not p["challan_in"]
    text = _csi([("0510308", TODAY, "00412", amount), ("0510308", TODAY, "00413", D("999.00"))])
    got = _upload(accounts, o, text)
    assert got.status_code == 200, got.json()
    assert got.json() == {"read": 2, "new": 2, "matched": 1, "unread": []}
    shown = call(accounts, "get", f"tds-payments/{p['id']}/").json()
    assert shown["challan_in"] and shown["lines"][0]["bsr_code"] == "0510308"
    assert shown["lines"][0]["challan_serial"] == "00412"
    listed = call(accounts, "get", f"companies/{o['company']}/tds-challans/").json()["challans"]
    by_serial = {c["challan_serial"]: c for c in listed}
    assert by_serial["00412"]["payment_number"] == p["number"]
    assert by_serial["00413"]["payment"] is None
    assert by_serial["00412"]["cin"] == f"0510308{TODAY:%d%m%Y}00412"
    # The same file again adds nothing.
    assert _upload(accounts, o, text).json()["new"] == 0

    # Cancelling the payment lets the challan go to match a new one.
    call(owner, "post", f"tds-payments/{p['id']}/cancel/", {"reason": "Wrong bank"})
    again = _pay(owner, o, str(amount), submit=True).json()
    assert _upload(accounts, o, text).json()["matched"] == 1
    assert call(accounts, "get", f"tds-payments/{again['id']}/").json()["challan_in"]


class _Reply:
    def __init__(self, data, status=200, content=b""):
        self.status_code, self._data, self.content = status, data, content

    def json(self):
        return self._data

    def raise_for_status(self):
        pass


def test_the_csi_is_downloaded_with_the_otp(deducted, accounts, owner, alpha, monkeypatch):
    o = deducted
    with use_tenant(alpha):
        Company.objects.filter(pk=o["company"]).update(tan=TAN)
    (row,) = _due(accounts, o)["sections"]
    amount = D(row["left"])
    _pay(owner, o, str(amount), submit=True)
    monkeypatch.setenv("SANDBOX_API_KEY", "key_test_x")
    monkeypatch.setenv("SANDBOX_API_SECRET", "secret_test_x")
    monkeypatch.setattr(tds_challans.gst_portal, "_platform_token", lambda: "tok")
    sent = []

    def post(url, json=None, headers=None, timeout=None):
        sent.append((url, json))
        if url.endswith("/csi/otp"):
            return _Reply({"code": 200, "data": {"reference_id": "FOS1", "message": "OTP sent"}})
        if json["otp"] != "834201":
            return _Reply(
                {"code": 200, "data": {"message": "The OTP you have entered is incorrect."}}
            )
        return _Reply({"code": 200, "data": {"csi_url": "https://files.example/x.csi"}})

    text = _csi([("0510308", TODAY, "00412", amount)])
    monkeypatch.setattr(tds_challans.requests, "post", post)
    monkeypatch.setattr(
        tds_challans.requests, "get", lambda url, timeout=None: _Reply({}, content=text.encode())
    )
    base = f"companies/{o['company']}/tds-challans/"
    period = {"date_from": TODAY.replace(day=1).isoformat(), "date_to": TODAY.isoformat()}
    assert call(accounts, "post", base + "otp/", {**period, "mobile": "123"}).status_code == 400
    asked = call(accounts, "post", base + "otp/", {**period, "mobile": "9876543210"})
    assert asked.status_code == 200, asked.json()
    assert sent[0][1]["tan"] == TAN and sent[0][1]["consent"] == "Y"
    wrong = call(accounts, "post", base + "verify/", {"reference_id": "FOS1", "otp": "111111"})
    assert wrong.status_code == 400 and "incorrect" in str(wrong.json())
    got = call(accounts, "post", base + "verify/", {"reference_id": "FOS1", "otp": "834201"})
    assert got.status_code == 200, got.json()
    assert got.json()["matched"] == 1
    assert call(accounts, "get", base).json()["mobile"] == "9876543210"
