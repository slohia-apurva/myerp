"""The government e-invoice and e-way bill portals, reached through our GSP,
Sandbox by Quicko (sandbox.co.in; Sidharth, 2026-12-01, preview
mockups/eway-einvoice-api/1).

Two logins are involved:
* MyERP's own account with Sandbox: SANDBOX_API_KEY and SANDBOX_API_SECRET in
  the server's environment (Secret Manager), never in the database;
* each GSTIN's portal API user (core.GstPortalLogin, Admin › GST Portal
  Access), which the taxpayer makes on the portal with Sandbox as the GSP.

The keys also serve the GSTIN lookup (core.sandbox_gstin). Making e-invoices
and e-way bills has a switch of its own, MYERP_EINVOICE_API (Sidharth,
2026-12-07): with it off, the keys fetch party names and addresses only, and
nothing signs in to a taxpayer's portal login.

The portal's API gives data only (IRN, signed invoice and QR, e-way bill
numbers); the PDFs are drawn by Sandbox from that data and fetched here so they
can be kept with the entry. Sandbox wraps the portal's answer in its own
envelope; a portal refusal comes back as HTTP 200 with Status 0 and the
portal's error codes, turned here into a `PortalError` the person can read.
"""

from __future__ import annotations

import datetime
import logging
import os
import time
from contextvars import ContextVar
from zoneinfo import ZoneInfo

import requests
from django.core.cache import cache

from core import secrets
from core.models import GstApiCall, GstPortalLogin
from tenancy.context import current_tenant

log = logging.getLogger(__name__)

LIVE_URL = "https://api.sandbox.co.in"
TEST_URL = "https://test-api.sandbox.co.in"
TIMEOUT = 40  # seconds; the portal can be slow
IST = ZoneInfo("Asia/Kolkata")
PROVIDER = "GST Portal"  # shown as "Added By" on the PDFs kept as attachments
# The entry the calls are for (e.g. an invoice number), written on each counted call.
_record: ContextVar[str] = ContextVar("gst_portal_record", default="")


def for_record(name: str) -> None:
    """Names the entry the next calls are for, in the call log."""
    _record.set(name)


class PortalError(Exception):
    """A refusal or failure to show the person as it is."""


class NotSetUp(PortalError):
    pass


def _base() -> str:
    """Sandbox's test server for a test key ("key_test_..."), else the live one."""
    if url := os.environ.get("SANDBOX_API_URL"):
        return url
    return TEST_URL if os.environ.get("SANDBOX_API_KEY", "").startswith("key_test") else LIVE_URL


def einvoice_on() -> bool:
    """Whether e-invoices and e-way bills may be made through Sandbox: the
    MYERP_EINVOICE_API switch is on and the server has the keys."""
    switch = os.environ.get("MYERP_EINVOICE_API", "").strip().lower()
    return switch in ("1", "true", "yes", "on") and bool(
        os.environ.get("SANDBOX_API_KEY") and os.environ.get("SANDBOX_API_SECRET")
    )


def _einvoice_allowed() -> None:
    if not einvoice_on():
        raise NotSetUp(
            "Making e-invoices and e-way bills through the GST portal is not turned on "
            "on the server yet. Use the JSON download meanwhile, or ask your MyERP admin."
        )


def _keys() -> tuple[str, str]:
    key, secret = os.environ.get("SANDBOX_API_KEY", ""), os.environ.get("SANDBOX_API_SECRET", "")
    if not key or not secret:
        raise NotSetUp(
            "The GST portal connection is not set up on the server yet. Ask your MyERP admin."
        )
    return key, secret


def login_for(gstin: str) -> GstPortalLogin:
    found = GstPortalLogin.objects.filter(gstin=gstin).first()
    if found is None:
        raise NotSetUp(
            f"No GST portal login is saved for GSTIN {gstin}. The Owner adds it under "
            "Admin › GST Portal Access."
        )
    return found


# Messages for the portal's commonest error codes, in plain words.
PLAIN = {
    "1005": "The portal session ran out. Try again.",
    "1015": "The portal login is wrong (user name). Check it under Admin › GST Portal Access.",
    "1017": "The portal login is wrong (GSTIN). Check it under Admin › GST Portal Access.",
    "1019": "The portal password is wrong. Check it under Admin › GST Portal Access.",
    "108": "The e-way bill portal login is wrong. Check it under Admin › GST Portal Access.",
    "2148": "The portal has no e-invoice for this IRN.",
    "2154": "The portal has no e-invoice for this invoice number and date.",
    "2283": "The portal gives back e-invoices only for 2 days after they are made.",
    "4005": "The portal has no e-way bill for this e-invoice.",
    "357": "The portal has no e-way bill with this number for this GSTIN.",
    "222": "The portal does not know this transporter's GSTIN / Transporter ID.",
    "382": "The portal extends an e-way bill only in the 8 hours before or after it runs out.",
    "312": "This e-way bill is cancelled already, or was not made by this GSTIN.",
    "2270": "The portal cancels an e-invoice only within 24 hours. Make a Credit Note.",
    "2230": "Cancel the e-way bill first; then the e-invoice can be cancelled.",
    "9999": "This e-invoice is not active on the portal (cancelled already?).",
}


def _refusal(data: dict) -> str:
    """The portal's error text from Sandbox's answer, or "" when there is none."""
    details = data.get("ErrorDetails") or []
    if details:
        parts = []
        for d in details:
            code = str(d.get("ErrorCode") or "")
            parts.append(PLAIN.get(code) or f"{d.get('ErrorMessage') or 'Refused'} ({code})")
        return " ".join(dict.fromkeys(parts))
    error = data.get("error")
    if isinstance(error, dict):
        codes = str(error.get("errorCodes") or error.get("error_cd") or "").strip(",")
        if error.get("message"):
            return str(error["message"])
        texts = [PLAIN.get(c.strip(), f"Portal error {c.strip()}") for c in codes.split(",") if c]
        return " ".join(texts) or "The portal refused it."
    return ""


def _count(
    kind: str, login: GstPortalLogin | None, ok: bool, message: str = "", gstin: str = ""
) -> None:
    """Every call to the GSP is kept (core.GstApiCall) to track usage: in the
    tenant's books, so a call made outside a tenant (the Owner console's
    GSTIN lookup) is not kept."""
    if current_tenant() is None:
        return
    GstApiCall.objects.create(
        company_id=login.company_id if login else None,
        gstin=login.gstin if login else gstin,
        kind=kind,
        ok=ok,
        message=message[:300],
        record=_record.get()[:60],
    )


def _call(kind: str, method: str, path: str, *, login, token: str, **more) -> dict:
    """`_send`, counted."""
    try:
        data = _send(method, path, token=token, **more)
    except PortalError as exc:
        _count(kind, login, False, str(exc))
        raise
    refused = str(data.get("Status", data.get("status"))) == "0"
    _count(kind, login, not refused, _refusal(data) if refused else "")
    return data


def _send(
    method: str, path: str, *, token: str, body=None, params=None, refusals: bool = False
) -> dict:
    """Sandbox's `data` for a call, or PortalError. With `refusals`, a portal
    refusal (Status 0) comes back as data too, for the caller to read."""
    key, _ = _keys()
    try:
        reply = requests.request(
            method,
            _base() + path,
            json=body,
            params=params,
            headers={"x-api-key": key, "authorization": token, "x-api-version": "1.0.0"},
            timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        log.warning("GST portal call %s failed: %s", path, exc)
        raise PortalError("The GST portal is not answering. Try again in a little while.") from exc
    try:
        payload = reply.json()
    except ValueError:
        payload = {}
    if reply.status_code >= 400:
        message = (
            payload.get("message") or f"The GST portal refused the request ({reply.status_code})."
        )
        if reply.status_code in (401, 403):
            message = "The GST portal connection is refused. Ask your MyERP admin to check it."
        raise PortalError(message)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise PortalError("The GST portal gave an answer MyERP cannot read.")
    status = data.get("Status", data.get("status"))
    if str(status) == "0" and not refusals:
        raise PortalError(_refusal(data) or "The portal refused it.")
    return data


def _platform_token() -> str:
    token = cache.get("sandbox-token")
    if token:
        return token
    key, secret = _keys()
    try:
        reply = requests.post(
            _base() + "/authenticate",
            headers={"x-api-key": key, "x-api-secret": secret, "x-api-version": "1.0"},
            timeout=TIMEOUT,
        )
        answer = reply.json()
        token = (answer.get("data") or {}).get("access_token", "")
    except (requests.RequestException, ValueError) as exc:
        _count("gsp_sign_in", None, False, str(exc))
        raise PortalError("The GST portal is not answering. Try again in a little while.") from exc
    signed_in = bool(token) and reply.status_code < 400
    # Sandbox's own reason (e.g. "Invalid API key"), never the key, kept for the admin.
    why = "" if signed_in else f"{reply.status_code} {answer.get('message') or ''}".strip()
    if why:
        log.warning("Sandbox sign-in refused: %s (server %s)", why, _base())
    _count("gsp_sign_in", None, signed_in, why)
    if not signed_in:
        raise NotSetUp("The GST portal connection is refused. Ask your MyERP admin to check it.")
    cache.set("sandbox-token", token, 60 * 60 * 12)  # Sandbox tokens last 24 hours
    return token


def _session(login: GstPortalLogin, fresh: bool = False) -> str:
    """The portal's access token for this GSTIN (good for both portals)."""
    _einvoice_allowed()
    name = f"gst-portal-{login.gstin}"
    if not fresh and (token := cache.get(name)):
        return token
    try:
        password = secrets.unlock(login.password)
    except secrets.SecretsNotSetUp as exc:
        raise NotSetUp(str(exc)) from exc
    data = _call(
        "portal_sign_in",
        "POST",
        "/gst/compliance/e-invoice/tax-payer/authenticate",
        login=login,
        token=_platform_token(),
        body={"username": login.username, "password": password, "gstin": login.gstin},
        params={"force": "true" if fresh else "false"},
    )
    token = data.get("access_token") or ""
    if not token:
        raise PortalError("The GST portal gave no session. Try again.")
    expiry = data.get("expiry")
    seconds = 60 * 50
    if expiry:  # Unix milliseconds; stop using it 10 minutes early
        seconds = max(60, int(expiry / 1000 - time.time()) - 600)
    cache.set(name, token, seconds)
    return token


def check_login(login: GstPortalLogin) -> None:
    """Signs in afresh, or raises PortalError saying why it cannot."""
    _session(login, fresh=True)


# What the portal gives back ---------------------------------------------------


def portal_time(value) -> datetime.datetime | None:
    """A portal date and time ("2026-11-20 22:12:00" or "20/11/2026 10:12:00 PM")
    as an aware time in India."""
    if not value:
        return None
    text = str(value).strip()
    for pattern in (
        "%Y-%m-%d %H:%M:%S",
        "%d/%m/%Y %I:%M:%S %p",
        "%d/%m/%Y %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
    ):
        try:
            return datetime.datetime.strptime(text, pattern).replace(tzinfo=IST)
        except ValueError:
            continue
    if text[-3:] in (" AM", " PM"):  # "21/05/2024 23:59:00 PM": a 24-hour time marked PM
        return portal_time(text[:-3])
    return None


def _einvoice_facts(found: dict) -> dict:
    ewb = found.get("EwbNo")
    return {
        "irn": (found.get("Irn") or "").lower(),
        "ack_no": str(found.get("AckNo") or ""),
        "ack_date": portal_time(found.get("AckDt")),
        "signed_invoice": found.get("SignedInvoice") or "",
        "signed_qr": found.get("SignedQRCode") or "",
        "eway_bill_no": str(ewb) if ewb else "",
        "eway_bill_date": portal_time(found.get("EwbDt")),
        "eway_valid_until": portal_time(found.get("EwbValidTill")),
        "cancelled": found.get("Status") == "CNL",
    }


def make_einvoice(login: GstPortalLogin, doc: dict) -> dict:
    """Makes the e-invoice (and the e-way bill when `doc` has EwbDtls). An
    invoice the portal already has (made earlier, or on the portal itself)
    is read back instead of failing as a duplicate."""
    data = _call(
        "make_einvoice",
        "POST",
        "/gst/compliance/e-invoice/tax-payer/invoice",
        login=login,
        token=_session(login),
        body=doc,
        refusals=True,
    )
    if str(data.get("Status")) != "0":
        return _einvoice_facts(data.get("Data") or {})
    # 2150 "Duplicate IRN": the portal names the e-invoice it already has.
    for info in data.get("InfoDtls") or []:
        desc = info.get("Desc") if isinstance(info, dict) else None
        if isinstance(desc, dict) and desc.get("Irn"):
            return einvoice_by_irn(login, desc["Irn"])
    raise PortalError(_refusal(data) or "The portal refused it.")


def einvoice_by_irn(login: GstPortalLogin, irn: str) -> dict:
    data = _call(
        "get_einvoice",
        "GET",
        f"/gst/compliance/e-invoice/tax-payer/invoice/{irn}",
        login=login,
        token=_session(login),
    )
    return _einvoice_facts(data.get("Data") or {})


def einvoice_by_document(login: GstPortalLogin, number: str, date: datetime.date) -> dict:
    """The e-invoice made for this invoice number and date (the portal gives it
    back for about 2 days after it was made)."""
    data = _call(
        "get_einvoice",
        "GET",
        "/gst/compliance/e-invoice/tax-payer/invoice",
        login=login,
        token=_session(login),
        params={
            "document_type": "INV",
            "document_number": number,
            "document_date": date.strftime("%d/%m/%Y"),
        },
    )
    return _einvoice_facts(data.get("Data") or {})


def eway_by_irn(login: GstPortalLogin, irn: str) -> dict:
    data = _call(
        "get_eway",
        "GET",
        f"/gst/compliance/e-invoice/tax-payer/invoice/{irn}/e-way-bill",
        login=login,
        token=_session(login),
    )
    found = data.get("Data") or {}
    ewb = found.get("EwbNo")
    return {
        "eway_bill_no": str(ewb) if ewb else "",
        "eway_bill_date": portal_time(found.get("EwbDt")),
        "eway_valid_until": portal_time(found.get("EwbValidTill")),
    }


def eway_bill(login: GstPortalLogin, number: str) -> dict:
    """An e-way bill by its number (any time, not only after it was made)."""
    data = _call(
        "get_eway",
        "GET",
        f"/gst/compliance/e-way-bill/tax-payer/bill/{number}",
        login=login,
        token=_session(login),
    )
    found = data.get("data") or {}
    return {
        "eway_bill_no": str(found.get("ewbNo") or number),
        "eway_bill_date": portal_time(found.get("ewayBillDate")),
        "eway_valid_until": portal_time(found.get("validUpto")),
        "cancelled": found.get("status") == "CNL",
    }


def make_eway(login: GstPortalLogin, body: dict) -> dict:
    """Makes an e-way bill on its own (not through an e-invoice): a job-work
    challan, whose invoice is for a service (selling/job_work_eway.py)."""
    data = _call(
        "make_eway",
        "POST",
        "/gst/compliance/e-way-bill/consignor/bill",
        login=login,
        token=_eway_session(login),
        body=body,
    )
    found = data.get("data") if isinstance(data.get("data"), dict) else data
    if str(found.get("status", "")) == "0" or not found.get("ewayBillNo"):
        raise PortalError(_refusal(found) or "The portal refused it.")
    return {
        "eway_bill_no": str(found["ewayBillNo"]),
        "eway_bill_date": portal_time(found.get("ewayBillDate")),
        "eway_valid_until": portal_time(found.get("validUpto")),
    }


def _download(url: str) -> bytes:
    try:
        reply = requests.get(url, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise PortalError("The PDF could not be downloaded. Try again.") from exc
    if reply.status_code >= 400 or not reply.content.startswith(b"%PDF"):
        raise PortalError("The PDF could not be downloaded. Try again.")
    return reply.content


def eway_pdf(login: GstPortalLogin, number: str) -> bytes:
    data = _call(
        "eway_pdf",
        "GET",
        f"/gst/compliance/e-way-bill/tax-payer/bill/{number}/pdf/generate",
        login=login,
        token=_session(login),
    )
    url = data.get("e-way-bill_pdf_url")
    if not url:
        raise PortalError("The portal gave no e-way bill PDF.")
    return _download(url)


def einvoice_pdf(login: GstPortalLogin, irn: str, signed_invoice: str, signed_qr: str) -> bytes:
    data = _call(
        "einvoice_pdf",
        "POST",
        "/gst/compliance/e-invoice/pdf/generate",
        login=login,
        token=_platform_token(),
        body={
            "@entity": "in.co.sandbox.gst.compliance.e-invoice.pdf.request",
            "irn": irn,
            "signed_invoice": signed_invoice,
            "signed_qr_code": signed_qr,
        },
    )
    url = data.get("e-invoice_pdf_url")
    if not url:
        raise PortalError("The portal gave no e-invoice PDF.")
    return _download(url)


# Changing and cancelling (PR 2) ----------------------------------------------


def _eway_session(login: GstPortalLogin) -> str:
    """The token for the e-way bill portal: its own login where one is saved,
    else the e-invoice one (Sandbox: one token serves both portals)."""
    _einvoice_allowed()
    if not login.eway_username:
        return _session(login)
    name = f"gst-portal-ewb-{login.gstin}"
    if token := cache.get(name):
        return token
    try:
        password = secrets.unlock(login.eway_password)
    except secrets.SecretsNotSetUp as exc:
        raise NotSetUp(str(exc)) from exc
    data = _call(
        "portal_sign_in",
        "POST",
        "/gst/compliance/e-way-bill/tax-payer/authenticate",
        login=login,
        token=_platform_token(),
        body={"username": login.eway_username, "password": password, "gstin": login.gstin},
    )
    token = data.get("access_token") or ""
    if not token:
        raise PortalError("The e-way bill portal gave no session. Try again.")
    expiry = data.get("expiry")
    seconds = max(60, int(expiry / 1000 - time.time()) - 600) if expiry else 60 * 50
    cache.set(name, token, seconds)
    return token


# The portal's reason codes, as its screens list them.
VEHICLE_REASONS = {
    "1": "Due to Break Down",
    "2": "Due to Transshipment",
    "3": "Others",
    "4": "First Time",
}
EXTEND_REASONS = {
    1: "Natural Calamity",
    2: "Law and Order Situation",
    4: "Transshipment",
    5: "Accident",
    99: "Others",
}
EWAY_CANCEL_REASONS = {1: "Duplicate", 2: "Order Cancelled", 3: "Data Entry Mistake", 4: "Others"}
# The e-invoice portal numbers its reasons in another order.
EINVOICE_CANCEL_REASONS = {
    "1": "Duplicate",
    "2": "Data Entry Mistake",
    "3": "Order Cancelled",
    "4": "Others",
}


def update_vehicle(login: GstPortalLogin, number: str, body: dict) -> dict:
    """Part B: the new vehicle (or transport document) of a live e-way bill."""
    data = _call(
        "update_eway",
        "PUT",
        f"/gst/compliance/e-way-bill/consignor/bill/{number}/vehicle",
        login=login,
        token=_eway_session(login),
        body={"ewbNo": int(number), **body},
    )
    found = data.get("data") or {}
    return {"eway_valid_until": portal_time(found.get("validUpto"))}


def update_transporter(login: GstPortalLogin, number: str, transporter_id: str) -> None:
    """The e-way bill's Transporter ID (the transporter's GSTIN or TRANSIN). Only
    the generator may set it while none is assigned, and only the assigned
    transporter after that."""
    _call(
        "update_transporter",
        "PUT",
        f"/gst/compliance/e-way-bill/consignor/bill/{number}/transporter",
        login=login,
        token=_eway_session(login),
        body={"ewbNo": int(number), "transporterId": transporter_id},
    )


def extend_eway(login: GstPortalLogin, number: str, body: dict) -> dict:
    """More days for an e-way bill, allowed in the 8 hours around its expiry."""
    data = _call(
        "extend_eway",
        "POST",
        f"/gst/compliance/e-way-bill/consignor/bill/{number}/extend",
        login=login,
        token=_eway_session(login),
        body={"ewbNo": int(number), **body},
    )
    found = data.get("data") or {}
    return {"eway_valid_until": portal_time(found.get("validUpto"))}


def cancel_eway(login: GstPortalLogin, number: str, reason: int, remark: str) -> datetime.datetime:
    data = _call(
        "cancel_eway",
        "POST",
        f"/gst/compliance/e-way-bill/consignor/bill/{number}/cancel",
        login=login,
        token=_eway_session(login),
        body={"ewbNo": int(number), "cancelRsnCode": reason, "cancelRmrk": remark[:50]},
    )
    found = data.get("data") or {}
    return portal_time(found.get("cancelDate")) or datetime.datetime.now(IST)


def cancel_einvoice(login: GstPortalLogin, irn: str, reason: str, remark: str) -> datetime.datetime:
    data = _call(
        "cancel_einvoice",
        "POST",
        f"/gst/compliance/e-invoice/tax-payer/invoice/{irn}/cancel",
        login=login,
        token=_session(login),
        body={"Irn": irn, "CnlRsn": reason, "CnlRem": remark[:100]},
    )
    found = data.get("Data") or {}
    return portal_time(found.get("CancelDate")) or datetime.datetime.now(IST)


# GSTIN search (the portal's public Search Taxpayer) --------------------------


def search_gstin(gstin: str) -> dict:
    """The portal's record of a GSTIN (Search Taxpayer: lgnm, tradeNam, sts,
    dty, pradr, adadr ...), or {} when the portal has no such registration.
    Needs only MyERP's own Sandbox login, no taxpayer login."""
    try:
        data = _send(
            "POST",
            "/gst/compliance/public/gstin/search",
            token=_platform_token(),
            body={"gstin": gstin},
            refusals=True,
        )
    except PortalError as exc:
        _count("gstin_lookup", None, False, str(exc), gstin=gstin)
        raise
    found = data.get("data")
    if str(data.get("status_cd", "1")) == "0" or not isinstance(found, dict):
        error = data.get("error") if isinstance(data.get("error"), dict) else {}
        message = str(error.get("message") or data.get("message") or "")
        _count("gstin_lookup", None, False, message or "Not found", gstin=gstin)
        if "invalid" in message.lower() or "no record" in message.lower() or not message:
            return {}
        raise PortalError(message)
    _count("gstin_lookup", None, True, gstin=gstin)
    return found


# Bank account check (penny drop) ----------------------------------------------


def verify_bank_account(ifsc: str, account_number: str, company_id: int | None = None) -> dict:
    """Sandbox sends ₹1 to the account and gives back the name the bank holds
    for it: {"account_exists", "name_at_bank", "message", ...}. Paid per call,
    so it runs only when someone presses "Verify Account". Needs only MyERP's
    own Sandbox login."""
    try:
        data = _send(
            "GET", f"/bank/{ifsc}/accounts/{account_number}/verify", token=_platform_token()
        )
    except PortalError as exc:
        _count_bank(company_id, False, str(exc))
        raise
    ok = bool(data.get("account_exists")) and bool(str(data.get("name_at_bank") or "").strip())
    _count_bank(company_id, ok, "" if ok else str(data.get("message") or "Not found"))
    return data


def _count_bank(company_id: int | None, ok: bool, message: str) -> None:
    if current_tenant() is None:
        return
    GstApiCall.objects.create(
        company_id=company_id, kind="bank_verify", ok=ok, message=message[:300],
        record=_record.get()[:60],
    )  # fmt: skip
