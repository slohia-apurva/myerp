"""Form 131 certificates from TRACES through Sandbox (preview mockups/tds-payments/1
part C, Sidharth 2026-12-12)."""

# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)

import datetime
import io
import zipfile
from decimal import Decimal as D

import pytest
from reportlab.pdfgen import canvas

from buying import form131
from buying.models import Form131
from core.models import Company, Ledger, PartyContact
from tenancy.context import use_tenant
from tests.test_direct_bills import office  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401
from tests.test_tds_payments import accounts, deducted  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]
TAN = "MUMA12345B"


def test_quarters_and_reading_a_certificate():
    assert form131.quarter_of(datetime.date(2026, 12, 12)) == datetime.date(2026, 10, 1)
    assert form131.quarter_of(datetime.date(2027, 2, 1)) == datetime.date(2027, 1, 1)
    assert form131.quarter_end(datetime.date(2026, 10, 1)) == datetime.date(2026, 12, 31)
    assert form131.quarter_end(datetime.date(2027, 1, 1)) == datetime.date(2027, 3, 31)
    assert form131.quarter_label(datetime.date(2027, 1, 1)) == ("Q4", "TY 2026-27")
    assert form131.quarter_label(datetime.date(2026, 7, 1)) == ("Q2", "TY 2026-27")
    text = ("PAN of the Deductor AAAFA1234B PAN of the Deductee BBBPB5678C "
            "Summary of tax deducted at source in respect of deductee Quarter Q2 "
            "Total (Rs.) 800.00 800.00")  # fmt: skip
    assert form131.pan_of("cert.pdf", text, {"AAAFA1234B"}) == "BBBPB5678C"
    assert form131.pan_of("CCCPC1111D_Q2_2026-27.pdf", text, set()) == "CCCPC1111D"
    assert form131.amount_of(text) == D("800.00")
    assert form131.amount_of("no table here") is None


def _pdf(lines):
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for n, line in enumerate(lines):
        c.drawString(40, 800 - 14 * n, line)
    c.save()
    return buf.getvalue()


def _zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files:
            z.writestr(name, data)
    return buf.getvalue()


class _Reply:
    def __init__(self, data, status=200, content=b"x"):
        self.status_code, self._data, self.content = status, data, content

    def json(self):
        return self._data

    def raise_for_status(self):
        pass


def test_certificates_come_in_by_pan_and_are_mailed(deducted, accounts, owner, alpha, monkeypatch):
    o = deducted
    pan = "BBBPB5678C"
    with use_tenant(alpha):
        Company.objects.filter(pk=o["company"]).update(tan=TAN)
        supplier = Ledger.objects.select_related("party").get(pk=o["local"])
        supplier.party.pan = pan
        supplier.party.save(update_fields=["pan"])
        PartyContact.objects.create(party=supplier.party, name="Ravi", email="ravi@supplier.in")
    start = form131.quarter_of(TODAY)
    q, ty = form131.quarter_label(start)
    later = form131.quarter_end(start) + datetime.timedelta(days=20)
    monkeypatch.setattr(form131.timezone, "localdate", lambda *a: later)
    monkeypatch.setenv("SANDBOX_API_KEY", "key_test_x")
    monkeypatch.setenv("SANDBOX_API_SECRET", "secret_test_x")
    monkeypatch.setattr(form131.gst_portal, "_platform_token", lambda: "tok")
    base = f"companies/{o['company']}/form-131/"
    quarter = {"quarter": start.isoformat()}

    # No TRACES login yet; only the Owner saves it.
    assert call(accounts, "post", base + "ask/", quarter).status_code == 400
    assert call(accounts, "post", base + "login/", {"password": "x"}).status_code == 403
    sent = []
    status = {"now": "queued"}

    def request(method, url, json=None, params=None, headers=None, timeout=None):
        sent.append((method, url, json, params))
        if url.endswith("/credential"):
            return _Reply({"code": 200})
        if url.endswith("/certificates/131"):
            return _Reply({"code": 200, "data": {"job_id": "J1", "status": "created"}})
        data = {"job_id": "J1", "status": status["now"]}
        if status["now"] == "succeeded":
            data["certificate_pdf_zip_urls"] = ["https://files.example/131.zip"]
        return _Reply({"code": 200, "data": data})

    books = D(
        call(accounts, "get", base + f"?quarter={start.isoformat()}").json()["rows"][0]["books"]
    )
    pdf = _pdf(["FORM 131", "PAN of the Deductor AAAFA1234B", f"PAN of the Deductee {pan}",
                "Summary of tax deducted at source in respect of deductee",
                f"Total (Rs.) {books + 1:.2f} {books + 1:.2f}"])  # fmt: skip
    zipped = _zip([(f"{pan}_{q}_2026-27.pdf", pdf)])
    monkeypatch.setattr(form131.requests, "request", request)
    monkeypatch.setattr(
        form131.requests, "get", lambda url, timeout=None: _Reply({}, content=zipped)
    )
    assert call(owner, "post", base + "login/", {"password": "secret"}).status_code == 200
    assert sent[0][2]["tan"] == TAN
    asked = call(accounts, "post", base + "ask/", quarter)
    assert asked.status_code == 200, asked.json()
    assert sent[-1][2] == {"@entity": "in.co.sandbox.tds.compliance.certificate.job.request",
                           "quarter": q, "tax_year": ty, "tan": TAN}  # fmt: skip
    assert call(accounts, "post", base + "check/", quarter).json()["taken_in"] is False
    status["now"] = "succeeded"
    with use_tenant(alpha):
        assert form131.run_jobs(None) == 1
    listed = call(accounts, "get", base + f"?quarter={start.isoformat()}").json()
    (row,) = listed["rows"]
    assert row["pan"] == pan and row["certificate"] and row["emails"] == ["ravi@supplier.in"]
    assert row["on_certificate"] == f"{books + 1:.2f}" and row["difference"] == "1.00"
    pdf_reply = accounts.get(
        f"/api/v1/form-131/{row['certificate']}/pdf/", HTTP_HOST="alpha.localhost"
    )
    assert pdf_reply.content[:4] == b"%PDF"

    mails = []
    monkeypatch.setattr("core.mail.send", lambda company, **kw: mails.append(kw))
    refused = call(accounts, "post", base + "mail/", {**quarter, "pans": [pan]})
    assert refused.status_code == 400 and "differs" in str(refused.json())
    got = call(accounts, "post", base + "mail/", {**quarter, "pans": [pan], "anyway": True})
    assert got.status_code == 200, got.json()
    assert mails[0]["to"] == ["ravi@supplier.in"] and mails[0]["files"][0][2] == "application/pdf"
    with use_tenant(alpha):
        assert Form131.objects.get(pan=pan).mailed_to == "ravi@supplier.in"
