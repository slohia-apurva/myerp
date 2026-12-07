"""The e-invoice and e-way bill through the GST portal's API, by our GSP
(Sidharth, 2026-12-01, preview mockups/eway-einvoice-api/1): Admin › GST
Portal Access keeps each GSTIN's login (password locked, never sent back);
"Make e-Invoice and e-Way Bill" and "Fetch from Portal" on a submitted Sales
Invoice keep the portal's numbers and its PDFs as attachments by "GST Portal";
every call to the GSP is counted. The GSP is faked here."""

import pytest

from core import gst_portal
from core.models import Attachment, Company, GstApiCall, GstPortalLogin
from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_invoices import sales_ledger, sent_note
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

GSTIN = "27AAACA1234A1Z5"
IRN = "a5c12dca80e743ba2c7a5d2b1f7e49d3" * 2
PDF = b"%PDF-1.4 portal copy"


class Reply:
    def __init__(self, payload=None, status=200, content=b""):
        self.payload, self.status_code, self.content = payload, status, content

    def json(self):
        if self.payload is None:
            raise ValueError("no json")
        return self.payload


def ok(data):
    return Reply({"code": 200, "data": data})


MADE = {
    "Status": 1,
    "Data": {
        "Irn": IRN.upper(),
        "AckNo": 182621700012345,
        "AckDt": "2026-12-01 20:42:00",
        "SignedInvoice": "signed.invoice.jwt",
        "SignedQRCode": "signed.qr.jwt",
        "EwbNo": 341012345678,
        "EwbDt": "2026-12-01 20:42:00",
        "EwbValidTill": "2026-12-11 23:59:00",
        "Status": "ACT",
    },
}


class FakeGsp:
    """Answers like Sandbox; `routes` maps (method, path end) to a Reply."""

    RequestException = gst_portal.requests.RequestException

    def __init__(self):
        self.sent = []
        self.routes = {
            ("POST", "/authenticate"): Reply({"code": 200, "data": {"access_token": "gsp"}}),
            ("POST", "/e-invoice/tax-payer/authenticate"): ok(
                {"Status": 1, "access_token": "irp", "expiry": 9999999999999}
            ),
            ("POST", "/e-invoice/tax-payer/invoice"): ok(MADE),
            ("GET", "/e-way-bill/tax-payer/bill/341012345678/pdf/generate"): ok(
                {"e-way-bill_pdf_url": "https://files/ewb.pdf"}
            ),
            ("POST", "/e-invoice/pdf/generate"): ok({"e-invoice_pdf_url": "https://files/ei.pdf"}),
            ("GET", "/e-way-bill/tax-payer/bill/341012345678"): ok(
                {
                    "status": "1",
                    "data": {
                        "ewbNo": 341012345678,
                        "ewayBillDate": "01/12/2026 08:42:00 PM",
                        "validUpto": "12/12/2026 11:59:00 PM",
                        "status": "ACT",
                    },
                }
            ),
        }

    def _answer(self, method, url, **kw):
        self.sent.append((method, url, kw))
        if url.startswith("https://files/"):
            return Reply(content=PDF)
        path = url.split("?")[0]
        for (m, end), reply in sorted(self.routes.items(), key=lambda r: -len(r[0][1])):
            if m == method and path.endswith(end):
                return reply
        return Reply({"code": 404, "message": "No route"}, status=404)

    def request(self, method, url, **kw):
        return self._answer(method, url, **kw)

    def post(self, url, **kw):
        return self._answer("POST", url, **kw)

    def get(self, url, **kw):
        return self._answer("GET", url, **kw)


@pytest.fixture
def gsp(monkeypatch, settings):
    from cryptography.fernet import Fernet
    from django.core.cache import cache

    settings.MYERP_SECRETS_KEY = Fernet.generate_key().decode()
    cache.clear()
    fake = FakeGsp()
    monkeypatch.setattr(gst_portal, "requests", fake)
    monkeypatch.setenv("SANDBOX_API_KEY", "key_test_1")
    monkeypatch.setenv("SANDBOX_API_SECRET", "secret_test_1")
    monkeypatch.setenv("MYERP_EINVOICE_API", "1")
    return fake


def with_gstin(w):
    with use_tenant(w["tenant"]):
        Company.objects.filter(pk=w["company"]).update(gstin=GSTIN)
        company = Company.objects.get(pk=w["company"])
        company.branches.update(gstin="")


def submitted_invoice(seller, w):  # noqa: F811
    note = sent_note(seller, w)
    inv = call(seller, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    sales_ledger(w)
    done = call(seller, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    return done.json()


def test_owner_keeps_the_portal_login(owner, seller, books, gsp):  # noqa: F811
    w = books
    with_gstin(w)
    url = f"companies/{w['company']}/gst-portal/"
    assert call(seller, "get", url).status_code == 403
    listed = call(owner, "get", url).json()
    assert [r["gstin"] for r in listed["rows"]] == [GSTIN] and listed["connected"] is True
    assert "password" in call(owner, "put", url, {"gstin": GSTIN, "username": "api_aol"}).json()
    other = call(owner, "put", url, {"gstin": "29AAACA1234A1Z1", "username": "x", "password": "y"})
    assert "is not a GSTIN of" in str(other.json())
    saved = call(owner, "put", url, {"gstin": GSTIN, "username": "api_aol", "password": "Secret1"})
    assert saved.status_code == 200, saved.json()
    row = saved.json()["rows"][0]
    assert row["username"] == "api_aol" and row["has_password"] is True
    assert "Secret1" not in str(saved.json())
    with use_tenant(w["tenant"]):
        assert GstPortalLogin.objects.get(gstin=GSTIN).password != "Secret1"  # locked
    # A blank password keeps the saved one.
    kept = call(owner, "put", url, {"gstin": GSTIN, "username": "api_aol2", "password": ""})
    assert kept.status_code == 200

    tested = call(owner, "post", f"{url}test/", {"gstin": GSTIN})
    assert tested.status_code == 200, tested.json()
    assert tested.json()["rows"][0]["last_test_ok_at"]
    sign_in = next(kw for m, u, kw in gsp.sent if u.endswith("/tax-payer/authenticate"))
    assert sign_in["json"] == {"username": "api_aol2", "password": "Secret1", "gstin": GSTIN}

    gsp.routes[("POST", "/e-invoice/tax-payer/authenticate")] = ok(
        {"Status": 0, "ErrorDetails": [{"ErrorCode": "1019", "ErrorMessage": "Incorrect Password"}]}
    )
    wrong = call(owner, "post", f"{url}test/", {"gstin": GSTIN})
    assert "password is wrong" in str(wrong.json()), wrong.json()
    usage = call(owner, "get", url).json()["usage"][0]
    kinds = {k["kind"]: (k["calls"], k["failed"]) for k in usage["kinds"]}
    assert kinds["portal_sign_in"] == (2, 1) and kinds["gsp_sign_in"] == (1, 0)


def test_make_einvoice_and_eway_bill_keeps_numbers_and_pdfs(owner, seller, books, gsp):  # noqa: F811
    w = books
    with_gstin(w)
    inv = submitted_invoice(seller, w)
    assert inv["portal_ready"] is False
    make = f"sales-invoices/{inv['id']}/portal/make/"
    assert "Admin › GST Portal Access" in call(seller, "post", make, {}).json()["detail"]
    url = f"companies/{w['company']}/gst-portal/"
    call(owner, "put", url, {"gstin": GSTIN, "username": "api_aol", "password": "Secret1"})
    assert call(seller, "get", f"sales-invoices/{inv['id']}/").json()["portal_ready"] is True

    made = call(seller, "post", make, {"with_eway": True})
    assert made.status_code == 200, made.json()
    got = made.json()
    assert (got["irn"], got["ack_no"], got["eway_bill_no"]) == (
        IRN,
        "182621700012345",
        "341012345678",
    )
    assert got["has_signed_qr"] is True and got["portal_note"] == ""
    assert got["eway_valid_until"].startswith("2026-12-11T18:29:00")
    sent = next(kw for m, u, kw in gsp.sent if m == "POST" and u.endswith("/tax-payer/invoice"))
    assert sent["json"]["DocDtls"]["No"] == inv["number"] and "EwbDtls" in sent["json"]
    with use_tenant(w["tenant"]):
        files = Attachment.objects.filter(record_type="sales_invoice", record_id=inv["id"])
        assert sorted((a.kind, a.source) for a in files) == [
            ("einvoice", "GST Portal"),
            ("eway", "GST Portal"),
        ]
        assert files.get(kind="eway").filename == "EWB-341012345678.pdf"
        assert set(GstApiCall.objects.values_list("record", flat=True)) >= {inv["number"]}
    listed = call(seller, "get", f"attachments/?type=sales_invoice&id={inv['id']}").json()
    assert {r["added_by_name"] for r in listed["rows"]} == {"GST Portal"}

    again = call(seller, "post", make, {})
    assert "made already" in again.json()["detail"]

    # Refresh from Portal: the e-way bill's validity, and its PDF replaced, not doubled.
    fetched = call(seller, "post", f"sales-invoices/{inv['id']}/portal/fetch/", {})
    assert fetched.status_code == 200, fetched.json()
    assert fetched.json()["eway_valid_until"].startswith("2026-12-12T18:29:00")
    with use_tenant(w["tenant"]):
        assert (
            Attachment.objects.filter(record_type="sales_invoice", record_id=inv["id"]).count() == 2
        )


def test_portal_refusal_is_shown_and_counted(owner, seller, books, gsp):  # noqa: F811
    w = books
    with_gstin(w)
    inv = submitted_invoice(seller, w)
    url = f"companies/{w['company']}/gst-portal/"
    call(owner, "put", url, {"gstin": GSTIN, "username": "api_aol", "password": "Secret1"})
    gsp.routes[("POST", "/e-invoice/tax-payer/invoice")] = ok(
        {"Status": 0, "ErrorDetails": [{"ErrorCode": "2172", "ErrorMessage": "Invalid HSN"}]}
    )
    refused = call(seller, "post", f"sales-invoices/{inv['id']}/portal/make/", {})
    assert refused.status_code == 400 and "Invalid HSN (2172)" in refused.json()["detail"]
    with use_tenant(w["tenant"]):
        made = GstApiCall.objects.get(kind="make_einvoice")
        assert made.ok is False and "Invalid HSN" in made.message
        assert made.record == inv["number"]

    # Duplicate: the portal already has it (made on the portal), so it is read back.
    gsp.routes[("POST", "/e-invoice/tax-payer/invoice")] = ok(
        {
            "Status": 0,
            "ErrorDetails": [{"ErrorCode": "2150", "ErrorMessage": "Duplicate IRN"}],
            "InfoDtls": [{"InfCd": "DUPIRN", "Desc": {"Irn": IRN, "AckNo": 1, "AckDt": ""}}],
        }
    )
    gsp.routes[("GET", f"/e-invoice/tax-payer/invoice/{IRN}")] = ok(MADE)
    read_back = call(seller, "post", f"sales-invoices/{inv['id']}/portal/make/", {})
    assert read_back.status_code == 200, read_back.json()
    assert read_back.json()["irn"] == IRN


def test_fetch_from_portal_and_a_pdf_failure_is_a_note(owner, seller, books, gsp):  # noqa: F811
    w = books
    with_gstin(w)
    inv = submitted_invoice(seller, w)
    url = f"companies/{w['company']}/gst-portal/"
    call(owner, "put", url, {"gstin": GSTIN, "username": "api_aol", "password": "Secret1"})
    fetch = f"sales-invoices/{inv['id']}/portal/fetch/"
    gsp.routes[("GET", "/e-invoice/tax-payer/invoice")] = ok(
        {"Status": 0, "ErrorDetails": [{"ErrorCode": "2154", "ErrorMessage": "Not found"}]}
    )
    nothing = call(seller, "post", fetch, {})
    assert nothing.status_code == 400 and "invoice number and date" in nothing.json()["detail"]

    gsp.routes[("GET", "/e-invoice/tax-payer/invoice")] = ok(MADE)
    gsp.routes[("POST", "/e-invoice/pdf/generate")] = Reply(
        {"code": 422, "message": "Invalid signed QR code"}, status=422
    )
    got = call(seller, "post", fetch, {})
    assert got.status_code == 200, got.json()
    assert got.json()["irn"] == IRN and got.json()["eway_bill_no"] == "341012345678"
    assert "e-invoice PDF could not be had" in got.json()["portal_note"]
    by_doc = next(kw for m, u, kw in gsp.sent if m == "GET" and u.endswith("/tax-payer/invoice"))
    assert by_doc["params"]["document_number"] == inv["number"]
    with use_tenant(w["tenant"]):
        kinds = set(
            Attachment.objects.filter(record_type="sales_invoice", record_id=inv["id"]).values_list(
                "kind", flat=True
            )
        )
        assert kinds == {"eway"}


def made_invoice(owner, seller, w):  # noqa: F811
    with_gstin(w)
    inv = submitted_invoice(seller, w)
    url = f"companies/{w['company']}/gst-portal/"
    call(owner, "put", url, {"gstin": GSTIN, "username": "api_aol", "password": "Secret1"})
    made = call(seller, "post", f"sales-invoices/{inv['id']}/portal/make/", {"with_eway": True})
    assert made.status_code == 200, made.json()
    return made.json()


def test_new_vehicle_and_more_days_go_to_the_portal(owner, seller, books, gsp):  # noqa: F811
    from tenancy.models import PinCode, State

    w = books
    inv = made_invoice(owner, seller, w)
    gsp.routes[("PUT", "/consignor/bill/341012345678/vehicle")] = ok(
        {"status": "1", "data": {"validUpto": "13/12/2026 11:59:00 PM", "vehUpdDate": "x"}}
    )
    moved = call(
        seller,
        "post",
        f"sales-invoices/{inv['id']}/transport/",
        {"mode": "road", "vehicle_no": "MH12AB1234", "distance_km": 150, "lr_no": "L-9"},
    )
    assert moved.status_code == 200
    vehicle = f"sales-invoices/{inv['id']}/portal/vehicle/"
    assert "reason" in str(call(seller, "post", vehicle, {"remark": "x"}).json())
    sent = call(
        seller,
        "post",
        vehicle,
        {"reason_code": "1", "remark": "Truck broke down", "from_place": "Nashik"},
    )
    assert sent.status_code == 200, sent.json()
    assert sent.json()["eway_valid_until"].startswith("2026-12-13T18:29:00")
    body = next(kw for m, u, kw in gsp.sent if m == "PUT")["json"]
    assert body["ewbNo"] == 341012345678 and body["vehicleNo"] == "MH12AB1234"
    assert (body["reasonCode"], body["transMode"], body["transDocNo"]) == ("1", "1", "L-9")
    with use_tenant(w["tenant"]):
        names = sorted(
            Attachment.objects.filter(
                record_type="sales_invoice", record_id=inv["id"], kind="eway"
            ).values_list("filename", flat=True)
        )
        assert len(names) == 2 and "EWB-341012345678.pdf" in names  # the first copy stays

    state, _ = State.objects.get_or_create(code="27", defaults={"name": "Maharashtra"})
    PinCode.objects.get_or_create(pin="422001", defaults={"city": "Nashik", "state": state})
    gsp.routes[("POST", "/consignor/bill/341012345678/extend")] = ok(
        {"status": "1", "data": {"validUpto": "15/12/2026 23:59:00 PM"}}
    )
    extend = f"sales-invoices/{inv['id']}/portal/extend/"
    asked = {"reason_code": 5, "remark": "Accident", "from_place": "Nashik", "remaining_km": 90}
    assert "PIN code" in str(call(seller, "post", extend, asked).json())
    longer = call(seller, "post", extend, {**asked, "from_pincode": "422001"})
    assert longer.status_code == 200, longer.json()
    assert longer.json()["eway_valid_until"].startswith("2026-12-15T18:29:00")
    body = next(kw for m, u, kw in gsp.sent if u.endswith("/extend"))["json"]
    assert (body["fromState"], body["fromPincode"], body["consignmentStatus"]) == (27, 422001, "M")
    with use_tenant(w["tenant"]):
        kinds = set(GstApiCall.objects.values_list("kind", flat=True))
        assert {"update_eway", "extend_eway"} <= kinds


def test_cancel_eway_bill_then_einvoice(owner, seller, books, gsp):  # noqa: F811
    w = books
    inv = made_invoice(owner, seller, w)
    cancel = f"sales-invoices/{inv['id']}/portal/cancel/"
    gsp.routes[("POST", f"/tax-payer/invoice/{IRN}/cancel")] = ok(
        {"Status": 0, "ErrorDetails": [{"ErrorCode": "2230", "ErrorMessage": "EWB active"}]}
    )
    first = call(seller, "post", cancel, {"what": "einvoice", "reason_code": "2", "remark": "x"})
    assert first.status_code == 400 and "Cancel the e-way bill first" in first.json()["detail"]
    gsp.routes[("POST", "/consignor/bill/341012345678/cancel")] = ok(
        {"status": "1", "data": {"cancelDate": "01/12/2026 09:30:00 PM"}}
    )
    gone = call(seller, "post", cancel, {"what": "eway", "reason_code": "3", "remark": "Wrong"})
    assert gone.status_code == 200, gone.json()
    assert gone.json()["eway_cancelled_at"].startswith("2026-12-01T16:00:00")
    again = call(seller, "post", cancel, {"what": "eway", "reason_code": "3", "remark": "Wrong"})
    assert "cancelled" in str(again.json())
    gsp.routes[("POST", f"/tax-payer/invoice/{IRN}/cancel")] = ok(
        {"Status": 1, "Data": {"Irn": IRN, "CancelDate": "2026-12-01 21:31:00"}}
    )
    done = call(seller, "post", cancel, {"what": "einvoice", "reason_code": "2", "remark": "x"})
    assert done.status_code == 200, done.json()
    assert done.json()["irn_cancelled_at"].startswith("2026-12-01T16:01:00")
    body = next(kw for m, u, kw in gsp.sent if u.endswith(f"{IRN}/cancel"))["json"]
    assert body == {"Irn": IRN, "CnlRsn": "2", "CnlRem": "x"}


def test_new_transporter_goes_to_the_eway_bill_after_part_b(owner, seller, books, gsp):  # noqa: F811
    from shipping.models import CourierAccount

    w = books
    inv = made_invoice(owner, seller, w)
    with use_tenant(w["tenant"]):
        trucks = CourierAccount.objects.create(
            company_id=w["company"], name="Fast Trucks", gstin="29AAACW6874H1ZS", state_code="29"
        )
        bare = CourierAccount.objects.create(company_id=w["company"], name="Local Tempo")
    vehicle = f"sales-invoices/{inv['id']}/portal/vehicle/"
    shipment = {"mode": "road", "vehicle_no": "MH12AB1234", "distance_km": 150}
    call(
        seller,
        "post",
        f"sales-invoices/{inv['id']}/transport/",
        {**shipment, "transporter": bare.id},
    )
    no_id = call(seller, "post", vehicle, {"vehicle": False, "transporter": True})
    assert "transporter's GSTIN" in str(no_id.json())

    call(
        seller,
        "post",
        f"sales-invoices/{inv['id']}/transport/",
        {**shipment, "transporter": trucks.id},
    )
    gsp.routes[("PUT", "/consignor/bill/341012345678/vehicle")] = ok(
        {"status": "1", "data": {"validUpto": "13/12/2026 11:59:00 PM"}}
    )
    gsp.routes[("PUT", "/consignor/bill/341012345678/transporter")] = ok(
        {"status": "1", "data": {"transporterId": "29AAACW6874H1ZS"}}
    )
    both = {
        "vehicle": True,
        "transporter": True,
        "reason_code": "3",
        "remark": "New transporter",
        "from_place": "Pune",
    }
    sent = call(seller, "post", vehicle, both)
    assert sent.status_code == 200, sent.json()
    puts = [u.rsplit("/", 1)[-1] for m, u, kw in gsp.sent if m == "PUT"]
    assert puts == ["vehicle", "transporter"]  # Part B first
    body = next(kw for m, u, kw in gsp.sent if u.endswith("/transporter"))["json"]
    assert body == {"ewbNo": 341012345678, "transporterId": "29AAACW6874H1ZS"}
    with use_tenant(w["tenant"]):
        assert GstApiCall.objects.filter(kind="update_transporter", ok=True).count() == 1
        copies = Attachment.objects.filter(
            record_type="sales_invoice", record_id=inv["id"], kind="eway"
        )
        assert copies.count() == 2  # the first PDF and one new copy for both changes

    gsp.routes[("PUT", "/consignor/bill/341012345678/transporter")] = ok(
        {"status": "0", "error": {"errorCodes": "222,"}}
    )
    bad = call(seller, "post", vehicle, {"vehicle": False, "transporter": True})
    assert bad.status_code == 400 and "does not know this transporter" in bad.json()["detail"]


def test_keys_without_the_einvoice_switch_make_nothing(owner, seller, books, gsp, monkeypatch):  # noqa: F811
    """Sidharth, 2026-12-07: the Sandbox keys may serve the GSTIN lookup alone;
    e-invoices and e-way bills wait for MYERP_EINVOICE_API."""
    monkeypatch.delenv("MYERP_EINVOICE_API")
    w = books
    with_gstin(w)
    url = f"companies/{w['company']}/gst-portal/"
    call(owner, "put", url, {"gstin": GSTIN, "username": "api_aol", "password": "Secret1"})
    assert call(owner, "get", url).json()["connected"] is False
    inv = submitted_invoice(seller, w)
    assert inv["portal_ready"] is False
    made = call(seller, "post", f"sales-invoices/{inv['id']}/portal/make/", {"with_eway": True})
    assert "not turned on" in made.json()["detail"]
    assert not [u for m, u, kw in gsp.sent if "/tax-payer/" in u]
