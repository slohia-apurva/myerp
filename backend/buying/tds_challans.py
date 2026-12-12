"""Download Challans (Sidharth, 2026-12-12, preview mockups/tds-payments/1 part B,
"ok for tds").

The challans the government holds for the company's TAN come from a Challan
Status Inquiry (CSI) file. On the TDS Payment list, "Download Challans" asks for
the period and the mobile number registered for the TAN; Sandbox
(POST /tds/compliance/csi/otp) has an OTP sent to it, the person types it, and
Sandbox (POST /tds/compliance/csi/otp/verify) gives the file's link. A CSI file
downloaded by hand from the bank or TIN site can be uploaded instead (no
Sandbox charge). No API makes or pays a challan; this only reads them back.

Each challan (BSR code, deposit date, serial number, amount) is saved once and
matched to a submitted TDS Payment section without a challan: same amount (or
the payment's only section plus its interest), paid within 10 days before or
after. The match fills that section's challan details, as "Set Challan" does.
A challan with nothing to match shows "Not in books" with "Make TDS Payment".

The CSI file is plain text, one challan a line, fields split by "^". Its layout
is not published, so each line is read by what its fields look like: the
7-digit BSR code, the deposit date, the 5-digit serial number and the amount
(the last money figure). Lines that do not read are listed, never guessed.
"""

from __future__ import annotations

import datetime
import logging
import re
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

import requests
from django.core.cache import cache
from django.db.models import Q
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _company
from buying.invoices import _text
from buying.models import TdsChallan, TdsChallanDownload, TdsPayment, TdsPaymentLine
from buying.tds_payments import ZERO, _check, money
from core import gst_portal
from core.api import Signed
from core.models import Company
from tenancy.context import tenant_atomic

log = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")
VIEW, CREATE = "accounts.view", "accounts.create"
REASON = "Download the challan status file to match TDS payments in the books"
NEAR = 10  # days between the payment's date and the challan's deposit date
MONTHS = {m: n for n, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
)}  # fmt: skip


class CsiError(ValidationError):
    pass


# Reading the file -----------------------------------------------------------------------


def _date(text: str) -> datetime.date | None:
    t = text.strip()
    for pattern, order in (
        (r"(\d{2})[/-](\d{2})[/-](\d{4})", "dmy"),
        (r"(\d{4})-(\d{2})-(\d{2})", "ymd"),
        (r"(\d{2})(\d{2})(\d{4})", "dmy"),
    ):
        if m := re.fullmatch(pattern, t):
            a, b, c = (int(x) for x in m.groups())
            d, mo, y = (a, b, c) if order == "dmy" else (c, b, a)
            try:
                return datetime.date(y, mo, d)
            except ValueError:
                return None
    if m := re.fullmatch(r"(\d{1,2})[- ]([A-Za-z]{3})[- ](\d{4})", t):
        mo = MONTHS.get(m.group(2).lower())
        try:
            return datetime.date(int(m.group(3)), mo, int(m.group(1))) if mo else None
        except ValueError:
            return None
    return None


def _money(text: str) -> Decimal | None:
    t = text.strip().replace(",", "")
    if not re.fullmatch(r"\d+(\.\d{1,2})?", t):
        return None
    try:
        return Decimal(t)
    except InvalidOperation:
        return None


def read_line(line: str) -> dict | None:
    """A challan from one line of the file, or None when it is not one."""
    fields = [f.strip() for f in line.split("^")]
    bsr = next((f for f in fields if re.fullmatch(r"\d{7}", f)), None)
    if bsr is None:
        return None
    after = fields[fields.index(bsr) + 1 :]
    day = next((d for f in after if (d := _date(f))), None)
    serial = next((f for f in after if re.fullmatch(r"\d{5}", f)), None)
    if day is None or serial is None:
        return None
    heads = [f for f in after if re.fullmatch(r"00\d{2}", f)]
    minors = [f for f in after if f in ("200", "400")]
    # The amount: the last money figure with a decimal point, else the last
    # number that is none of the above.
    used = {bsr, serial, *heads, *minors}
    pairs = [
        (f, a)
        for f in after
        if f not in used and not _date(f) and (a := _money(f)) is not None and a > 0
    ]
    with_point = [a for f, a in pairs if "." in f]
    amount = (with_point or [a for _, a in pairs] or [None])[-1]
    if amount is None:
        return None
    return {
        "bsr_code": bsr,
        "challan_date": day,
        "challan_serial": serial,
        "amount": amount.quantize(Decimal("0.01")),
        "major_head": heads[0] if heads else "",
        "minor_head": minors[0] if minors else "",
        "raw": line[:300],
    }


def read_file(text: str, tan: str) -> tuple[list[dict], list[str]]:
    """The challans in a CSI file, and the lines that could not be read. A
    file for another TAN, or the portal's "no record" message, is refused."""
    lines = [ln for ln in (text or "").replace("\r", "").split("\n") if ln.strip()]
    if not lines or "^" not in text:
        said = (text or "").strip()[:120] or "an empty file"
        raise CsiError({"detail": f"This is not a challan status (CSI) file: it says {said}"})
    if tan and tan.upper() not in text.upper():
        raise CsiError({"detail": f"This file is not for the company's TAN {tan}."})
    found, unread = [], []
    for ln in lines:
        got = read_line(ln)
        if got:
            found.append(got)
        elif any(re.fullmatch(r"\d{7}", f.strip()) for f in ln.split("^")):
            unread.append(ln[:200])
    return found, unread


# Saving and matching --------------------------------------------------------------------


def _open_lines(company: Company):
    return TdsPaymentLine.objects.filter(
        payment__company=company, payment__status=TdsPayment.SUBMITTED
    ).select_related("payment")


def match(challan: TdsChallan) -> TdsPaymentLine | None:
    """The submitted TDS Payment section this challan pays, its challan details
    filled in. A section already holding this challan's details matches it."""
    if challan.line_id:
        return challan.line
    rows = _open_lines(challan.company)
    same = rows.filter(
        bsr_code=challan.bsr_code,
        challan_serial=challan.challan_serial,
        challan_date=challan.challan_date,
    ).first()
    if same is None:
        near = (
            challan.challan_date - datetime.timedelta(days=NEAR),
            challan.challan_date + datetime.timedelta(days=NEAR),
        )
        taken = TdsChallan.objects.exclude(line=None).values("line")
        candidates = [
            ln
            for ln in rows.filter(bsr_code="", payment__pay_date__range=near).exclude(pk__in=taken)
            if ln.amount == challan.amount
            or (
                ln.payment.lines.count() == 1
                and ln.amount + (ln.payment.interest or ZERO) == challan.amount
            )
        ]
        candidates.sort(key=lambda ln: abs((ln.payment.pay_date - challan.challan_date).days))
        same = candidates[0] if candidates else None
    if same is None:
        return None
    same.bsr_code, same.challan_date = challan.bsr_code, challan.challan_date
    same.challan_serial = challan.challan_serial
    same.save(update_fields=["bsr_code", "challan_date", "challan_serial"])
    challan.line = same
    challan.save(update_fields=["line"])
    return same


def take_in(company: Company, download: TdsChallanDownload, found: list[dict]) -> dict:
    """Saves the challans not seen before and matches every unmatched one."""
    new = 0
    for row in found:
        challan, made = TdsChallan.objects.get_or_create(
            company=company,
            bsr_code=row["bsr_code"],
            challan_date=row["challan_date"],
            challan_serial=row["challan_serial"],
            defaults={**row, "download": download},
        )
        new += made
    matched = 0
    for challan in TdsChallan.objects.filter(company=company, line=None).select_related("company"):
        matched += match(challan) is not None
    return {"read": len(found), "new": new, "matched": matched}


# Sandbox ----------------------------------------------------------------------------------


def _epoch(day: datetime.date) -> int:
    return int(datetime.datetime(day.year, day.month, day.day, tzinfo=IST).timestamp() * 1000)


def _sandbox(company: Company, kind: str, path: str, body: dict) -> dict:
    """Sandbox's `data`, each call counted (Admin › GST Portal Access usage)."""
    key, _ = gst_portal._keys()
    token = gst_portal._platform_token()
    try:
        reply = requests.post(
            gst_portal._base() + path,
            json=body,
            headers={"x-api-key": key, "authorization": token, "x-api-version": "1.0"},
            timeout=gst_portal.TIMEOUT,
        )
        payload = reply.json()
    except (requests.RequestException, ValueError) as exc:
        log.warning("CSI call %s failed: %s", path, exc)
        gst_portal._count(kind, None, False, str(exc), gstin=company.tan)
        raise CsiError(
            {"detail": "The income tax download is not answering. Try again soon."}
        ) from exc
    data = payload.get("data") if isinstance(payload, dict) else None
    if reply.status_code >= 400 or not isinstance(data, dict):
        why = (payload or {}).get("message") if isinstance(payload, dict) else ""
        gst_portal._count(kind, None, False, f"{reply.status_code} {why or ''}", gstin=company.tan)
        raise CsiError({"detail": why or f"The download was refused ({reply.status_code})."})
    gst_portal._count(kind, None, True, data.get("message") or "", gstin=company.tan)
    return data


def _file(url: str) -> str:
    try:
        reply = requests.get(url, timeout=gst_portal.TIMEOUT)
        reply.raise_for_status()
    except requests.RequestException as exc:
        raise CsiError({"detail": "The challan file could not be fetched. Try again."}) from exc
    return reply.content.decode("utf-8", errors="replace")


# Views ------------------------------------------------------------------------------------


def _tan(company: Company) -> str:
    if not company.tan:
        raise ValidationError({"detail": "Set the company's TAN first (Admin › Companies)."})
    return company.tan.upper()


class PeriodSerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    mobile = serializers.RegexField(
        r"^[6-9]\d{9}$",
        error_messages={"invalid": "Give the 10-digit mobile number registered for the TAN."},
    )

    def validate(self, data):
        if data["date_to"] < data["date_from"]:
            raise ValidationError({"date_to": ["The end comes before the start."]})
        if (data["date_to"] - data["date_from"]).days > 366:
            raise ValidationError({"date_to": ["Download at most a year at a time."]})
        return data


def _otp_key(company: Company, reference: str) -> str:
    return f"csi-otp-{company.pk}-{reference}"


class ChallanOtpView(APIView):
    """POST {date_from, date_to, mobile}: Sandbox has an OTP sent to the mobile."""

    permission_classes = [Signed]

    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        tan = _tan(company)
        s = PeriodSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        data = _sandbox(
            company,
            "csi_otp",
            "/tds/compliance/csi/otp",
            {
                "@entity": "in.co.sandbox.tds.compliance.deductors.otp.request",
                "tan": tan,
                "mobile_number": d["mobile"],
                "from": _epoch(d["date_from"]),
                "to": _epoch(d["date_to"]),
                "consent": "Y",
                "reason": REASON,
            },
        )
        reference = data.get("reference_id")
        if not reference:
            raise CsiError({"detail": data.get("message") or "The OTP could not be sent."})
        cache.set(
            _otp_key(company, reference),
            {
                "from": d["date_from"].isoformat(),
                "to": d["date_to"].isoformat(),
                "mobile": d["mobile"],
            },
            60 * 30,
        )
        return Response({"reference_id": reference, "message": data.get("message") or ""})


class ChallanVerifyView(APIView):
    """POST {reference_id, otp}: the CSI file, read, saved and matched."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        tan = _tan(company)
        reference = str(request.data.get("reference_id", "")).strip()
        otp = str(request.data.get("otp", "")).strip()
        asked = cache.get(_otp_key(company, reference)) if reference else None
        if asked is None:
            raise ValidationError({"detail": "The OTP request has run out. Ask for a new OTP."})
        if not re.fullmatch(r"\d{4,8}", otp):
            raise ValidationError({"otp": ["Type the OTP sent to the mobile."]})
        data = _sandbox(
            company,
            "csi_download",
            "/tds/compliance/csi/otp/verify",
            {
                "@entity": "in.co.sandbox.tds.compliance.deductors.csi.request",
                "reference_id": reference,
                "otp": otp,
            },
        )
        if not data.get("csi_url"):
            raise CsiError({"detail": data.get("message") or "No challan file came back."})
        text = _file(data["csi_url"])
        found, unread = read_file(text, tan)
        download = TdsChallanDownload.objects.create(
            company=company,
            source=TdsChallanDownload.SANDBOX,
            date_from=datetime.date.fromisoformat(asked["from"]),
            date_to=datetime.date.fromisoformat(asked["to"]),
            mobile=asked["mobile"],
            text=text,
            made_by=request.user,
        )
        cache.delete(_otp_key(company, reference))
        return Response({**take_in(company, download, found), "unread": unread})


class ChallanUploadView(APIView):
    """POST a CSI file (multipart "file"), downloaded by hand: read, saved, matched."""

    permission_classes = [Signed]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        tan = _tan(company)
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": ["Choose the CSI file."]})
        if upload.size > 2 * 1024 * 1024:
            raise ValidationError({"file": ["A CSI file is small; this one is over 2 MB."]})
        text = upload.read().decode("utf-8", errors="replace")
        found, unread = read_file(text, tan)
        days = [r["challan_date"] for r in found] or [datetime.date.today()]
        download = TdsChallanDownload.objects.create(
            company=company,
            source=TdsChallanDownload.UPLOAD,
            date_from=min(days),
            date_to=max(days),
            text=text,
            made_by=request.user,
        )
        return Response({**take_in(company, download, found), "unread": unread})


def _challan_out(c: TdsChallan) -> dict:
    p = c.line.payment if c.line_id else None
    return {
        "id": c.pk,
        "bsr_code": c.bsr_code,
        "challan_date": c.challan_date,
        "challan_serial": c.challan_serial,
        "cin": f"{c.bsr_code}{c.challan_date:%d%m%Y}{c.challan_serial}",
        "amount": money(c.amount),
        "major_head": c.major_head,
        "minor_head": c.minor_head,
        "section": c.line.section if c.line_id else "",
        "payment": p.pk if p else None,
        "payment_number": p.number if p else "",
        "month": p.month if p else c.challan_date.replace(day=1),
    }


class ChallanListView(APIView):
    """GET ?from=&to=: the challans saved for the company (deposit date in the
    period, the last 3 months when not given), matched or not, and the last
    mobile number used."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = TdsChallan.objects.filter(company=company).select_related("line__payment")
        try:
            start = datetime.date.fromisoformat(request.query_params.get("from", ""))
        except ValueError:
            start = datetime.date.today() - datetime.timedelta(days=92)
        try:
            end = datetime.date.fromisoformat(request.query_params.get("to", ""))
        except ValueError:
            end = datetime.date.today()
        rows = rows.filter(challan_date__range=(start, end))
        if request.query_params.get("unmatched"):
            rows = rows.filter(line=None)
        last = (
            TdsChallanDownload.objects.filter(company=company)
            .filter(~Q(mobile=""))
            .values_list("mobile", flat=True)
            .first()
        )
        return Response(
            _text(
                {
                    "tan": company.tan,
                    "sandbox": gst_portal_ready(),
                    "mobile": last or "",
                    "from": start,
                    "to": end,
                    "challans": [_challan_out(c) for c in rows[:1000]],
                }
            )
        )


class ChallanForgetView(APIView):
    """POST: unmatch a challan matched to the wrong section (its details are
    taken off that section); the Owner only."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        if not request.user.is_owner:
            raise PermissionDenied("Only the Owner may undo a challan match.")
        c = TdsChallan.objects.filter(pk=pk, company__in=_visible(request)).first()
        if c is None:
            raise ValidationError({"detail": "No such challan."})
        if c.line_id:
            ln = c.line
            ln.bsr_code, ln.challan_date, ln.challan_serial = "", None, ""
            ln.save(update_fields=["bsr_code", "challan_date", "challan_serial"])
            c.line = None
            c.save(update_fields=["line"])
        return Response(_text(_challan_out(c)))


def _visible(request):
    from core.companies import visible_companies

    return visible_companies(request.user)


def gst_portal_ready() -> bool:
    import os

    return bool(os.environ.get("SANDBOX_API_KEY") and os.environ.get("SANDBOX_API_SECRET"))
