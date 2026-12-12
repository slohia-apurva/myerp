"""Form 131 certificates (earlier Form 16A): Reports › Purchase › Form 131
Certificates (Sidharth, 2026-12-12, preview mockups/tds-payments/1 part C,
"ok for tds").

Each quarter, after the TDS return is processed, TRACES makes one certificate
per supplier. Here:

* The Owner saves the company's TRACES login once ("TRACES Login"). It goes to
  Sandbox, which keeps the password and signs in to TRACES for the jobs; MyERP
  keeps only that it was saved, when and by whom.
* "Get From TRACES" for a quarter asks Sandbox for a Form 131 job
  (POST /tds/compliance/enriched/traces/deductor/certificates/131). TRACES takes
  minutes to hours; the job is checked by "Check Now" and every hour
  (run_scheduled), and a bell tells the person who asked when it is in.
* The ZIP files that come back hold one PDF per supplier. Each is saved by PAN
  (from its file name, else its text), tied to the supplier with that PAN, with
  the TDS amount read from it where the PDF shows one.
* The list puts each supplier's TDS in our books for the quarter (as the TDS
  Register has it) beside the certificate's, flags a difference, and "Email
  Ticked Suppliers" sends each its certificate from the company's mail account.

Form 131 exists from tax year 2026-27 (Income-tax Act 2025); earlier years'
Form 16A are not asked for here.
"""

from __future__ import annotations

import datetime
import html
import io
import logging
import re
import zipfile
from decimal import Decimal, InvalidOperation

import requests
from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _company
from buying.invoices import _text
from buying.models import CertificateJob, Form131, TracesLogin
from buying.tds_payments import ZERO, money
from core import gst_portal
from core.api import Signed
from core.companies import visible_companies
from core.models import Company, Ledger
from tenancy.context import tenant_atomic

log = logging.getLogger(__name__)

VIEW = "purchase.view"
FIRST_YEAR = 2026  # Form 131 from tax year 2026-27
PAN = re.compile(r"[A-Z]{5}[0-9]{4}[A-Z]")
JOB_PATH = "/tds/compliance/enriched/traces/deductor/certificates/131"


def _check(request, code: str = VIEW) -> None:
    user = request.user
    if not (user.is_owner or user.can(code) or user.can("accounts.view")):
        raise PermissionDenied("Your role does not allow this.")


def _may_mail(user) -> bool:
    return user.is_owner or user.can("accounts.create") or user.can("purchase.create")


# Quarters ---------------------------------------------------------------------------------


def quarter_of(day: datetime.date) -> datetime.date:
    """The first day of the quarter holding the day (tax-year quarters start in
    April, July, October and January, as calendar quarters do)."""
    return datetime.date(day.year, (day.month - 1) // 3 * 3 + 1, 1)


def quarter_end(start: datetime.date) -> datetime.date:
    nxt = datetime.date(start.year + (start.month + 3 > 12), (start.month + 2) % 12 + 1, 1)
    return nxt - datetime.timedelta(days=1)


def quarter_label(start: datetime.date) -> tuple[str, str]:
    """("Q2", "TY 2026-27") as Sandbox asks."""
    year = start.year if start.month >= 4 else start.year - 1
    q = {4: "Q1", 7: "Q2", 10: "Q3", 1: "Q4"}[start.month]
    return q, f"TY {year}-{str(year + 1)[2:]}"


def quarter_text(start: datetime.date) -> str:
    q, ty = quarter_label(start)
    return f"{q} {start:%b}–{quarter_end(start):%b %Y} ({ty})"


def quarters(today: datetime.date) -> list[dict]:
    """The quarters to pick, newest first, from Q1 of tax year 2026-27."""
    out, q = [], quarter_of(today)
    while q >= datetime.date(FIRST_YEAR, 4, 1):
        out.append({"value": q.isoformat(), "label": quarter_text(q)})
        q = quarter_of(q - datetime.timedelta(days=1))
    return out


def _quarter(raw: str) -> datetime.date:
    try:
        start = quarter_of(datetime.date.fromisoformat((raw or "")[:10]))
    except ValueError as exc:
        raise ValidationError({"quarter": ["Pick a quarter."]}) from exc
    if start < datetime.date(FIRST_YEAR, 4, 1):
        raise ValidationError({"quarter": ["Form 131 starts from tax year 2026-27."]})
    return start


# Reading a certificate ---------------------------------------------------------------------


def pdf_text(data: bytes, passwords: list[str]) -> str:
    import pypdfium2 as pdfium

    for password in [None, *passwords]:
        try:
            pdf = pdfium.PdfDocument(data, password=password)
        except pdfium.PdfiumError:
            continue
        try:
            return "\n".join(page.get_textpage().get_text_range() for page in pdf)
        finally:
            pdf.close()
    return ""


def pan_of(name: str, text: str, own: set[str]) -> str:
    """The supplier's PAN: in the file's name (TRACES names them by PAN), else
    after "PAN of the Deductee" in the text, else the first PAN that is not ours."""
    for p in PAN.findall(name.upper()):
        if p not in own:
            return p
    if m := re.search(r"PAN\s+of\s+the\s+Deductee\W+([A-Z]{5}[0-9]{4}[A-Z])", text, re.I):
        return m.group(1).upper()
    return next((p for p in PAN.findall(text) if p not in own), "")


def _amounts(text: str) -> list[Decimal]:
    out = []
    for raw in re.findall(r"\d[\d,]*\.\d{2}", text):
        try:
            out.append(Decimal(raw.replace(",", "")))
        except InvalidOperation:
            pass
    return out


def amount_of(text: str) -> Decimal | None:
    """The TDS on the certificate: the "Total" of the summary of tax deducted
    (its first figure), when the PDF has that table as text; else None."""
    flat = " ".join(text.split())
    at = re.search(r"Summary of tax deducted", flat, re.I)
    if at is None:
        return None
    rest = flat[at.end() :]
    total = re.search(r"Total\s*\(?(?:Rs\.?|₹)?\)?", rest, re.I)
    if total is None:
        return None
    found = _amounts(rest[total.end() : total.end() + 120])
    return found[0] if found else None


def _pdfs(blob: bytes, tan: str) -> list[tuple[str, bytes]]:
    """Every PDF in a ZIP (a ZIP inside it too), trying the TAN as its password."""
    out = []
    try:
        z = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile:
        return [("certificate.pdf", blob)] if blob[:4] == b"%PDF" else []
    for info in z.infolist():
        if info.is_dir():
            continue
        data = None
        for pwd in (None, tan.encode(), tan.lower().encode()):
            try:
                data = z.read(info, pwd=pwd)
                break
            except (RuntimeError, zipfile.BadZipFile):
                continue
        if data is None:
            continue
        name = info.filename.rsplit("/", 1)[-1]
        if name.lower().endswith(".zip"):
            out.extend(_pdfs(data, tan))
        elif data[:4] == b"%PDF":
            out.append((name, data))
    return out


def _suppliers_by_pan(company: Company) -> dict[str, Ledger]:
    rows = (
        Ledger.objects.filter(company=company, party__isnull=False)
        .exclude(party__pan="")
        .select_related("party")
    )
    out: dict[str, Ledger] = {}
    for led in rows.order_by("pk"):
        out.setdefault(led.party.pan.upper(), led)
    return out


def take_in(job: CertificateJob, blobs: list[bytes]) -> int:
    """Saves each supplier's certificate from the job's ZIP files."""
    company = job.company
    tan = (company.tan or "").upper()
    own = {p for p in (company.pan.upper() if company.pan else "", tan) if p}
    by_pan = _suppliers_by_pan(company)
    saved = 0
    for blob in blobs:
        for name, data in _pdfs(blob, tan):
            text = pdf_text(data, [tan, tan.lower()])
            pan = pan_of(name, text, own)
            if not pan:
                log.warning("Form 131 without a PAN: %s", name)
                continue
            Form131.objects.update_or_create(
                company=company,
                quarter_start=job.quarter_start,
                pan=pan,
                defaults={
                    "supplier": by_pan.get(pan),
                    "job": job,
                    "file_name": name[:120],
                    "pdf": data,
                    "amount": amount_of(text),
                },
            )
            saved += 1
    job.taken_in = True
    job.save(update_fields=["taken_in"])
    return saved


# Sandbox ----------------------------------------------------------------------------------


def _sandbox(company: Company, kind: str, method: str, path: str, **more) -> tuple[int, dict]:
    key, _ = gst_portal._keys()
    try:
        reply = requests.request(
            method,
            gst_portal._base() + path,
            headers={
                "x-api-key": key,
                "authorization": gst_portal._platform_token(),
                "x-api-version": "1.0.0",
            },
            timeout=gst_portal.TIMEOUT,
            **more,
        )
        payload = reply.json() if reply.content else {}
    except (requests.RequestException, ValueError) as exc:
        log.warning("TRACES call %s failed: %s", path, exc)
        gst_portal._count(kind, None, False, str(exc), gstin=company.tan)
        raise ValidationError({"detail": "TRACES is not answering. Try again soon."}) from exc
    ok = reply.status_code < 400
    why = (payload or {}).get("message", "") if isinstance(payload, dict) else ""
    gst_portal._count(kind, None, ok, why or str(reply.status_code), gstin=company.tan)
    return reply.status_code, payload if isinstance(payload, dict) else {}


def _keys_ready() -> None:
    try:
        gst_portal._keys()
    except gst_portal.NotSetUp as exc:
        raise ValidationError({"detail": str(exc)}) from exc


def save_login(company: Company, password: str, user) -> TracesLogin:
    tan = (company.tan or "").upper()
    body = {
        "@entity": "in.co.sandbox.tds.traces.deductor.credential.request",
        "tan": tan,
        "password": password,
    }
    path = "/tds/traces/deductors/credential"
    code, payload = _sandbox(company, "traces_login", "POST", path, json=body)
    if code == 409:  # already saved there: replace it
        _sandbox(company, "traces_login", "DELETE", path, json={"tan": tan})
        code, payload = _sandbox(company, "traces_login", "POST", path, json=body)
    if code >= 400:
        raise ValidationError(
            {"detail": payload.get("message") or f"The TRACES login was refused ({code})."}
        )
    login, _ = TracesLogin.objects.update_or_create(
        company=company, defaults={"tan": tan, "saved_by": user}
    )
    return login


def ask(company: Company, start: datetime.date, user) -> CertificateJob:
    q, ty = quarter_label(start)
    body = {
        "@entity": "in.co.sandbox.tds.compliance.certificate.job.request",
        "quarter": q,
        "tax_year": ty,
        "tan": (company.tan or "").upper(),
    }
    code, payload = _sandbox(company, "form131_job", "POST", JOB_PATH, json=body)
    data = payload.get("data") or {}
    if code >= 400 or not data.get("job_id"):
        raise ValidationError(
            {"detail": data.get("message") or payload.get("message") or "TRACES refused it."}
        )
    return CertificateJob.objects.create(
        company=company,
        quarter_start=start,
        job_id=data["job_id"],
        status=data.get("status") or "created",
        message=(data.get("message") or "")[:300],
        made_by=user,
    )


def check(job: CertificateJob) -> CertificateJob:
    """Asks how the job stands; once done, takes the certificates in."""
    if job.status in CertificateJob.WAITING:
        code, payload = _sandbox(
            job.company, "form131_status", "GET", JOB_PATH + "/status",
            params={"job_id": job.job_id},
        )  # fmt: skip
        data = payload.get("data") or {}
        if code < 400 and data.get("status"):
            job.status = data["status"]
            job.message = (data.get("message") or "")[:300]
            job.urls = data.get("certificate_pdf_zip_urls") or []
        job.checked_at = timezone.now()
        job.save(update_fields=["status", "message", "checked_at"])
    if job.status == "succeeded" and not job.taken_in:
        urls = getattr(job, "urls", None)
        if urls is None:
            _, payload = _sandbox(
                job.company, "form131_status", "GET", JOB_PATH + "/status",
                params={"job_id": job.job_id},
            )  # fmt: skip
            urls = (payload.get("data") or {}).get("certificate_pdf_zip_urls") or []
        blobs = []
        for url in urls:
            try:
                got = requests.get(url, timeout=gst_portal.TIMEOUT)
                got.raise_for_status()
                blobs.append(got.content)
            except requests.RequestException as exc:
                log.warning("Form 131 ZIP not fetched: %s", exc)
                return job
        take_in(job, blobs)
    return job


def run_jobs(now) -> int:
    """Hourly: check every waiting job; tell the person who asked once it is in."""
    from core.notifications import notify

    done = 0
    rows = CertificateJob.objects.filter(
        Q(status__in=CertificateJob.WAITING) | Q(status="succeeded", taken_in=False)
    ).select_related("company", "made_by")
    for job in rows:
        try:
            check(job)
        except (ValidationError, gst_portal.PortalError) as exc:
            log.warning("Form 131 job %s not checked: %s", job.job_id, exc)
            continue
        if job.taken_in or job.status == "failed":
            done += 1
            if job.made_by:
                title = f"Form 131 for {quarter_text(job.quarter_start)}"
                body = (
                    "The certificates are in."
                    if job.taken_in
                    else f"TRACES could not make them: {job.message or 'no reason given'}"
                )
                notify(
                    [job.made_by],
                    job.company,
                    title,
                    body,
                    f"#/companies/{job.company_id}/form-131?quarter={job.quarter_start.isoformat()}",
                )
    return done


# The list ---------------------------------------------------------------------------------


def books(company: Company, start: datetime.date) -> dict[str, dict]:
    """TDS in our books for the quarter by PAN (the TDS Register's lines)."""
    from buying import tds_register

    every, _ = tds_register.lines_for(
        company, {"from": start.isoformat(), "to": quarter_end(start).isoformat()}
    )
    out: dict[str, dict] = {}
    for x in every:
        key = (x["pan"] or f"no-pan-{x['supplier_id']}").upper()
        row = out.setdefault(
            key,
            {"pan": x["pan"], "supplier_id": x["supplier_id"], "supplier": x["supplier"],
             "books": ZERO},
        )  # fmt: skip
        row["books"] += x["tds"] or ZERO
    return out


def _emails(supplier: Ledger | None) -> list[str]:
    if supplier is None or not supplier.party_id:
        return []
    people = list(supplier.party.contacts.exclude(email="").order_by("-is_primary", "name"))
    people.sort(key=lambda c: "accounts" not in (c.kinds or []))
    return [c.email for c in people]


def rows_for(company: Company, start: datetime.date) -> list[dict]:
    mine = books(company, start)
    certs = {
        c.pan.upper(): c
        for c in Form131.objects.filter(company=company, quarter_start=start)
        .select_related("supplier__party", "mailed_by")
        .defer("pdf")
    }
    out = []
    for pan in sorted(set(mine) | set(certs), key=lambda p: (mine.get(p) or {}).get("supplier", p)):
        b, c = mine.get(pan), certs.get(pan)
        supplier = c.supplier if c and c.supplier_id else None
        if supplier is None and b:
            supplier = Ledger.objects.filter(pk=b["supplier_id"]).select_related("party").first()
        in_books = b["books"] if b else ZERO
        on_cert = c.amount if c else None
        out.append(
            {
                "pan": (b or {}).get("pan") or (c.pan if c else ""),
                "supplier_id": supplier.pk if supplier else None,
                "supplier": supplier.name if supplier else "Not a supplier in the books",
                "books": money(in_books),
                "certificate": c.pk if c else None,
                "on_certificate": money(on_cert) if on_cert is not None else "",
                "difference": money(on_cert - in_books)
                if on_cert is not None and on_cert != in_books
                else "",
                "emails": _emails(supplier),
                "mailed_at": c.mailed_at if c else None,
                "mailed_to": c.mailed_to if c else "",
            }
        )
    return out


class Form131ListView(APIView):
    """GET ?quarter=YYYY-MM-DD: the quarter's suppliers, books vs certificate,
    the last job for the quarter and whether the TRACES login is saved."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request)
        company = _company(request, pk)
        today = timezone.localdate()
        picks = quarters(today)
        raw = request.query_params.get("quarter") or ""
        if not raw:
            # The last quarter whose certificates TRACES can have.
            last = quarter_of(quarter_of(today) - datetime.timedelta(days=1))
            raw = (
                last if last >= datetime.date(FIRST_YEAR, 4, 1) else quarter_of(today)
            ).isoformat()
        start = _quarter(raw)
        job = CertificateJob.objects.filter(company=company, quarter_start=start).first()
        login = TracesLogin.objects.filter(company=company).select_related("saved_by").first()
        return Response(
            _text(
                {
                    "quarter": start,
                    "quarter_label": quarter_text(start),
                    "quarters": picks,
                    "tan": company.tan,
                    "login": {
                        "saved_at": login.saved_at,
                        "saved_by": login.saved_by.display_name if login.saved_by else "",
                    }
                    if login
                    else None,
                    "job": {
                        "status": job.status,
                        "message": job.message,
                        "made_at": job.made_at,
                        "checked_at": job.checked_at,
                        "taken_in": job.taken_in,
                    }
                    if job
                    else None,
                    "may_mail": _may_mail(request.user),
                    "rows": rows_for(company, start),
                }
            )
        )


class TracesLoginView(APIView):
    """POST {password}: the Owner saves the TRACES login with Sandbox."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        if not request.user.is_owner:
            raise PermissionDenied("Only the Owner may save the TRACES login.")
        company = _company(request, pk)
        if not company.tan:
            raise ValidationError({"detail": "Set the company's TAN first (Admin › Companies)."})
        password = str(request.data.get("password") or "")
        if not password.strip():
            raise ValidationError({"password": ["Type the TRACES password."]})
        _keys_ready()
        login = save_login(company, password, request.user)
        return Response(_text({"saved_at": login.saved_at}))


class Form131AskView(APIView):
    """POST {quarter}: ask TRACES for the quarter's certificates."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request)
        if not _may_mail(request.user):
            raise PermissionDenied("Your role does not allow this.")
        company = _company(request, pk)
        start = _quarter(str(request.data.get("quarter") or ""))
        if not TracesLogin.objects.filter(company=company).exists():
            raise ValidationError(
                {"detail": 'The Owner saves the TRACES login first ("TRACES Login").'}
            )
        if quarter_end(start) >= timezone.localdate():
            raise ValidationError({"detail": "The quarter is not over yet."})
        _keys_ready()
        waiting = CertificateJob.objects.filter(
            company=company, quarter_start=start, status__in=CertificateJob.WAITING
        ).first()
        job = waiting or ask(company, start, request.user)
        return Response(_text({"status": job.status, "message": job.message}))


class Form131CheckView(APIView):
    """POST {quarter}: check the quarter's job now."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request)
        company = _company(request, pk)
        start = _quarter(str(request.data.get("quarter") or ""))
        job = CertificateJob.objects.filter(company=company, quarter_start=start).first()
        if job is None:
            raise ValidationError({"detail": 'Click "Get From TRACES" first.'})
        _keys_ready()
        check(job)
        return Response(
            _text({"status": job.status, "message": job.message, "taken_in": job.taken_in})
        )


def _cert(request, pk: int) -> Form131:
    found = Form131.objects.filter(pk=pk, company__in=visible_companies(request.user)).first()
    if found is None:
        raise NotFound("No such certificate.")
    return found


class Form131PdfView(APIView):
    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request)
        c = _cert(request, pk)
        reply = HttpResponse(bytes(c.pdf), content_type="application/pdf")
        how = "attachment" if request.query_params.get("download") else "inline"
        reply["Content-Disposition"] = f'{how}; filename="{c.file_name}"'
        return reply


class Form131MailView(APIView):
    """POST {quarter, pans: [...], anyway}: mail each ticked supplier its
    certificate. A difference with the books stops the mail unless "anyway"."""

    permission_classes = [Signed]

    def post(self, request, pk: int):
        from core import mail

        _check(request)
        if not _may_mail(request.user):
            raise PermissionDenied("Your role does not allow this.")
        company = _company(request, pk)
        start = _quarter(str(request.data.get("quarter") or ""))
        pans = {str(p).upper() for p in request.data.get("pans") or []}
        if not pans:
            raise ValidationError({"detail": "Tick the suppliers to mail."})
        rows = {r["pan"].upper(): r for r in rows_for(company, start) if r["pan"]}
        problems = []
        for pan in sorted(pans):
            r = rows.get(pan)
            if r is None or not r["certificate"]:
                problems.append(f"{pan}: no certificate")
            elif not r["emails"]:
                problems.append(f"{r['supplier']}: no email on the supplier")
            elif r["difference"] and not request.data.get("anyway"):
                problems.append(
                    f"{r['supplier']}: certificate differs from the books by ₹{r['difference']}"
                )
        if problems:
            raise ValidationError({"detail": "Not mailed: " + "; ".join(problems) + "."})
        sent = []
        q = quarter_text(start)
        signature = f"{request.user.display_name}\n{company.name}"
        for pan in sorted(pans):
            r = rows[pan]
            c = Form131.objects.get(pk=r["certificate"])
            message = (
                f"Please find attached the TDS certificate (Form 131) for {q}, for the TDS "
                f"deducted on your bills and paid to the government against PAN {r['pan']}.\n\n"
                "The certificate is as issued by TRACES. Please check it with your Form 26AS / "
                "Annual Information Statement and tell us of any difference."
            )
            text = f"Dear Sir/Madam,\n\n{message}\n\nRegards,\n{signature}\n"
            body = (
                '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#1f2933">'
                + "".join(
                    '<p style="margin:0 0 10px">{}</p>'.format(html.escape(x).replace("\n", "<br>"))
                    for x in ["Dear Sir/Madam,", *message.split("\n\n"), f"Regards,\n{signature}"]
                )
                + "</div>"
            )
            to = r["emails"][:1]
            try:
                mail.send(
                    company,
                    to=to,
                    cc=[request.user.email] if request.user.email else [],
                    subject=f"TDS certificate (Form 131) {q} – {company.name}",
                    text=text,
                    html=body,
                    reply_to=[request.user.email] if request.user.email else [],
                    files=[(c.file_name, bytes(c.pdf), "application/pdf")],
                )
            except mail.NotSetUp as exc:
                raise ValidationError({"detail": str(exc)}) from exc
            c.mailed_at, c.mailed_to, c.mailed_by = timezone.now(), ", ".join(to), request.user
            c.save(update_fields=["mailed_at", "mailed_to", "mailed_by"])
            sent.append(r["supplier"])
        return Response({"sent": sent})
