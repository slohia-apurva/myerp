"""Lower TDS certificates (Sidharth, 2026-12-02, previews mockups/lower-tds/1-2).

A supplier may hold a certificate from the Income-tax department (section 197
of the 1961 Act, section 395 of the 2025 Act, applied for on Form 13, now
Form 128) letting one deductor take TDS at a lower rate, or none, under one
section, from one date to another, on amounts up to a limit. It is kept on
the supplier (its party) for one of our companies, and covers every supplier
ledger of that company whose party has the same PAN.

* A bill dated inside the certificate's dates, in its section, takes its rate
  on what TDS is worked out on, until the limit is used; the line where the
  limit runs out is split: the certificate's rate on the part within the
  limit, the normal rate on the rest (buying/tds.py `refresh`).
* What is used: the certificate's part of every submitted bill, less what
  debit notes on those bills take back, in proportion.
* The TDS Check works the year out again the same way; the TDS Register gives
  such lines reason "A" with the certificate number.
* Reports › Purchase › Lower TDS Certificates lists a company's certificates
  with what is used and left (`ReportView`), and the hourly scheduled run
  rings the bell for the purchasers and Owners once when less than 10% of a
  certificate is left, and once 15 days before it ends (`remind`).
* Only an Owner adds or changes a certificate. Once a submitted bill has used
  it, its company, supplier, number, section, rate, dates and limit stay as
  they are (notes stay open), and it cannot be removed.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.db.models import Sum
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.models import DebitNote, PurchaseInvoice, PurchaseInvoiceTds, TdsCertificate
from core.api import Signed
from core.companies import visible_companies
from core.models import Ledger, Party, fiscal_year_start
from core.tds_sections import check_section, section_on, shown
from tenancy.context import tenant_atomic

ZERO = Decimal("0")
OWNER_ONLY = "Only an Owner can add, change or remove a lower TDS certificate."
KEY_FIELDS = ["company", "party", "number", "section", "rate", "valid_from", "valid_to", "limit"]


# Which certificate, and how much is left ---------------------------------------


def for_bill(company, supplier: Ledger, code: str, day: datetime.date) -> TdsCertificate | None:
    """The certificate covering a bill of this supplier ledger in the section on
    the day: the company's, for the supplier's PAN (or its party, without one)."""
    if not code or supplier.party_id is None:
        return None
    pan = (supplier.party.pan or "").strip().upper()
    found = TdsCertificate.objects.filter(
        company=company, section=code, valid_from__lte=day, valid_to__gte=day
    )
    if len(pan) == 10:
        found = found.filter(party__pan__iexact=pan)
    else:
        found = found.filter(party_id=supplier.party_id)
    return found.order_by("valid_from", "pk").first()


def parts(r: PurchaseInvoiceTds) -> list[tuple[Decimal, Decimal, Decimal, TdsCertificate | None]]:
    """A bill line's TDS as (on, rate, TDS, certificate): one part, or two when
    a certificate covers only some of it (its part first)."""
    if r.certificate_id and r.certificate_base:
        out = [(r.certificate_base, r.certificate_rate, r.certificate_amount, r.certificate)]
        rest = r.base - r.certificate_base
        if rest:
            out.append((rest, r.rate, r.amount - r.certificate_amount, None))
        return out
    return [(r.base, r.rate, r.amount, None)]


def note_parts(note: DebitNote) -> list[tuple[str, TdsCertificate | None, Decimal, Decimal]]:
    """What a debit note takes back, part by part: (section, certificate, on,
    rate). Each note line takes its share of its bill line's TDS, in proportion
    to the amount debited."""
    inv = note.invoice
    if inv is None:
        return []
    rows = {
        (r.line_kind, r.line_position): r
        for r in inv.tds_rows.select_related("certificate")
        if r.base and r.section
    }
    out = []
    for ln in note.lines.select_related("invoice_line", "expense_line"):
        if ln.expense_line_id:
            # A bill without goods receipt (2026-12-11): its line's own TDS.
            r = rows.get(("expense", ln.expense_line.position))
        elif ln.invoice_line_id is None:
            continue
        else:
            r = rows.get(("line", ln.invoice_line.position))
        if r is None or not r.taxable:
            continue
        share = min(r.base, r.taxable) / r.taxable
        for on, rate, _, cert in parts(r):
            out.append((r.section, cert, ln.taxable * share * on / r.base, rate))
    if note.reason == "charges":
        # Charges claimed back (2026-12-04): each takes back its share of the
        # TDS its bill charge bore.
        for c in note.charges.select_related("bill_charge"):
            r = rows.get(("charge", c.bill_charge.position)) if c.bill_charge_id else None
            if r is None or not r.taxable:
                continue
            share = min(r.base, r.taxable) / r.taxable
            for on, rate, _, cert in parts(r):
                out.append((r.section, cert, c.amount * share * on / r.base, rate))
    return out


def used(
    cert: TdsCertificate, exclude_invoice: int | None = None, before: datetime.date | None = None
) -> Decimal:
    """The amount of the certificate's limit used: its part of submitted bills,
    less what submitted debit notes on them take back."""
    rows = PurchaseInvoiceTds.objects.filter(
        certificate=cert, invoice__status=PurchaseInvoice.SUBMITTED
    )
    if exclude_invoice:
        rows = rows.exclude(invoice_id=exclude_invoice)
    if before:
        rows = rows.filter(invoice__posting_date__lt=before)
    total = rows.aggregate(s=Sum("certificate_base"))["s"] or ZERO
    notes = DebitNote.objects.filter(
        status=DebitNote.SUBMITTED, invoice_id__in=rows.values("invoice_id")
    ).select_related("invoice")
    if before:
        notes = notes.filter(note_date__lt=before)
    for note in notes:
        total -= sum((on for _, c, on, _ in note_parts(note) if c and c.pk == cert.pk), ZERO)
    return max(total, ZERO)


def split(bases: list[Decimal], left: Decimal) -> list[Decimal]:
    """The certificate's part of each line's base, in line order, until `left` runs out."""
    out = []
    for b in bases:
        part = min(b, left) if b > 0 and left > 0 else ZERO
        left -= part
        out.append(part)
    return out


def tds_on(part: Decimal, cert_rate: Decimal, rest: Decimal, rate: Decimal) -> Decimal:
    """TDS on a line split between a certificate and the normal rate, each part
    rounded to the rupee (as the bill shows them)."""
    from buying.tds import rupees

    out = ZERO
    if part:
        out += rupees(part * cert_rate / 100)
    if rest:
        out += rupees(rest * rate / 100)
    return out


def rate_text(rate: Decimal) -> str:
    return f"{Decimal(rate).normalize():f}"


# The screen --------------------------------------------------------------------


def _money(value) -> str:
    return f"{Decimal(value):.2f}"


def _dmy(day: datetime.date) -> str:
    return day.strftime("%d-%m-%Y")


def status(cert: TdsCertificate, left: Decimal, today: datetime.date) -> str:
    if today > cert.valid_to:
        return "Expired"
    if today < cert.valid_from:
        return "Not Yet Valid"
    if left <= 0:
        return "Used Up"
    return "Valid"


def out(cert: TdsCertificate, today: datetime.date | None = None) -> dict:
    today = today or datetime.date.today()
    spent = used(cert)
    left = max(cert.limit - spent, ZERO)
    bills = (
        PurchaseInvoiceTds.objects.filter(
            certificate=cert, invoice__status=PurchaseInvoice.SUBMITTED
        )
        .values("invoice_id")
        .distinct()
        .count()
    )
    sec = section_on(cert.section, cert.valid_from)
    return {
        "id": cert.pk,
        "company": cert.company_id,
        "company_name": cert.company.name,
        "party": cert.party_id,
        "number": cert.number,
        "section": cert.section,
        "section_shown": shown(cert.section, cert.valid_from),
        "section_name": sec.name if sec else "",
        "normal_rate": rate_text(sec.rate_other) if sec else "",
        "rate": rate_text(cert.rate),
        "valid_from": cert.valid_from,
        "valid_to": cert.valid_to,
        "limit": _money(cert.limit),
        "notes": cert.notes,
        "used": _money(spent),
        "left": _money(left),
        "bills": bills,
        "in_use": bills > 0,
        "status": status(cert, left, today),
    }


class CertificateSerializer(serializers.Serializer):
    company = serializers.IntegerField()
    number = serializers.CharField(max_length=30)
    section = serializers.CharField(max_length=12)
    rate = serializers.DecimalField(max_digits=6, decimal_places=3, min_value=ZERO)
    valid_from = serializers.DateField()
    valid_to = serializers.DateField()
    limit = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0.01"))
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


def _owner(request) -> None:
    if not request.user.is_owner:
        raise PermissionDenied(OWNER_ONLY)


def _party(pk: int) -> Party:
    party = Party.objects.filter(pk=pk).first()
    if party is None:
        raise NotFound("No such supplier.")
    return party


def _certificate(request, pk: int, lock: bool = False) -> TdsCertificate:
    qs = TdsCertificate.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        qs = qs.select_for_update()
    cert = qs.select_related("company", "party").first()
    if cert is None:
        raise NotFound("No such certificate.")
    return cert


def in_use(cert: TdsCertificate) -> bool:
    return (
        cert.pk is not None
        and PurchaseInvoiceTds.objects.filter(
            certificate=cert, invoice__status=PurchaseInvoice.SUBMITTED
        ).exists()
    )


def save(request, cert: TdsCertificate, data: dict) -> TdsCertificate:
    """Check and save a certificate; the key fields stay once a bill used it."""
    company = visible_companies(request.user).filter(pk=data["company"]).first()
    if company is None:
        raise ValidationError({"company": ["Pick one of your companies."]})
    party = cert.party
    pan = (party.pan or "").strip()
    if len(pan) != 10:
        raise ValidationError(
            {"detail": "Enter the supplier's PAN first: a certificate is issued against a PAN."}
        )
    code = check_section(data["section"], "section")
    if not code:
        raise ValidationError({"section": ["Pick the TDS section."]})
    number = data["number"].strip().upper()
    if not number:
        raise ValidationError({"number": ["Enter the certificate number."]})
    start, end = data["valid_from"], data["valid_to"]
    if end < start:
        raise ValidationError({"valid_to": ["Valid To is before Valid From."]})
    year = fiscal_year_start(start, company.fiscal_year_start_month)
    if fiscal_year_start(end, company.fiscal_year_start_month) != year:
        raise ValidationError(
            {"valid_to": ["A certificate is for one financial year: end it by its last day."]}
        )
    sec = section_on(code, start)
    if sec is None:
        missing = f"{code} is not in the TDS sections list on {_dmy(start)}."
        raise ValidationError({"section": [missing]})
    if data["rate"] >= max(sec.rate_other, sec.rate_individual):
        raise ValidationError(
            {"rate": [f"Lower than the section's normal rate ({rate_text(sec.rate_other)}%)."]}
        )
    clash = (
        TdsCertificate.objects.filter(company=company, number__iexact=number)
        .exclude(pk=cert.pk)
        .select_related("party")
        .first()
    )
    if clash is not None:
        raise ValidationError(
            {"number": [f"{company.name} already has {clash.number} ({clash.party.name})."]}
        )
    overlap = (
        TdsCertificate.objects.filter(
            company=company,
            party__pan__iexact=pan,
            section=code,
            valid_from__lte=end,
            valid_to__gte=start,
        )
        .exclude(pk=cert.pk)
        .first()
    )
    if overlap is not None:
        raise ValidationError(
            {
                "valid_from": [
                    f"Certificate {overlap.number} already covers {code} for this PAN from "
                    f"{_dmy(overlap.valid_from)} to {_dmy(overlap.valid_to)}."
                ]
            }
        )
    new = {
        "company": company,
        "number": number,
        "section": code,
        "rate": data["rate"],
        "valid_from": start,
        "valid_to": end,
        "limit": data["limit"],
    }
    if in_use(cert):
        before = {f: getattr(cert, f) for f in new if f != "company"}
        before["company"] = cert.company if cert.company_id else None
        if any(before[f] != v for f, v in new.items()):
            raise ValidationError(
                {
                    "detail": "A bill has used this certificate, so only its notes can change. "
                    "For a new or revised certificate, add it as another line."
                }
            )
    for f, v in new.items():
        setattr(cert, f, v)
    cert.notes = (data.get("notes") or "").strip()
    cert.save()
    return cert


def for_party(request, party: Party) -> list[dict]:
    """The party's certificates, and those of parties with the same PAN."""
    certs = TdsCertificate.objects.filter(company__in=visible_companies(request.user))
    pan = (party.pan or "").strip()
    certs = certs.filter(party__pan__iexact=pan) if len(pan) == 10 else certs.filter(party=party)
    today = datetime.date.today()
    rows = certs.select_related("company").order_by("-valid_to", "number")
    return [out(c, today) for c in rows]


class PartyCertificatesView(APIView):
    """GET a supplier's certificates (with those of other parties sharing its
    PAN); POST adds one (Owner only)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        party = _party(pk)
        return Response({"rows": for_party(request, party), "can_edit": request.user.is_owner})

    @tenant_atomic()
    def post(self, request, pk: int):
        _owner(request)
        party = _party(pk)
        serializer = CertificateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cert = save(request, TdsCertificate(party=party), serializer.validated_data)
        return Response(out(cert), status=201)


class CertificateView(APIView):
    """PUT changes a certificate; DELETE removes one no bill has used (Owner only)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        return Response(out(_certificate(request, pk)))

    @tenant_atomic()
    def put(self, request, pk: int):
        _owner(request)
        cert = _certificate(request, pk, lock=True)
        serializer = CertificateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(out(save(request, cert, serializer.validated_data)))

    @tenant_atomic()
    def delete(self, request, pk: int):
        _owner(request)
        cert = _certificate(request, pk, lock=True)
        if in_use(cert):
            raise ValidationError({"detail": "A bill has used this certificate, so it stays."})
        cert.delete()
        return Response(status=204)


def _files(request, pk: int):
    from core import attachments

    cert = TdsCertificate.objects.filter(pk=pk, company__in=visible_companies(request.user)).first()
    if cert is None:
        raise attachments.NotFound("No such certificate.")
    return attachments.Found(cert, request.user.is_owner)


def _register_files() -> None:
    from core import attachments

    attachments.register("tds_certificate", _files, "Lower TDS Certificate", entry=False)


_register_files()


# Reports › Purchase › Lower TDS Certificates ------------------------------------

SHOWS = {"current": "Current", "used_up": "Used Up", "expired": "Expired", "all": "All"}
REPORT_SEARCH = ("supplier", "pan", "number", "section")


def _report_rows(company, today: datetime.date) -> list[dict]:
    rows = []
    for cert in (
        TdsCertificate.objects.filter(company=company)
        .select_related("company", "party")
        .order_by("valid_to", "number")
    ):
        row = out(cert, today)
        row["supplier"] = cert.party.name
        row["pan"] = cert.party.pan
        row["days_left"] = (cert.valid_to - today).days
        rows.append(row)
    return rows


def _shown(row: dict, show: str) -> bool:
    if show == "all":
        return True
    if show == "used_up":
        return row["status"] == "Used Up"
    if show == "expired":
        return row["status"] == "Expired"
    return row["status"] in ("Valid", "Not Yet Valid")


class ReportView(APIView):
    """GET a company's lower TDS certificates: ?show=current|used_up|expired|all,
    ?q= (supplier, PAN, number or section), ?page=, ?all=1 for every row."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from buying.api import VIEW, _check, _company
        from core.paging import PAGE_SIZE

        _check(request, VIEW)
        company = _company(request, pk)
        show = request.query_params.get("show", "current")
        if show not in SHOWS:
            raise ValidationError({"show": [f"Pick one of: {', '.join(SHOWS)}."]})
        words = request.query_params.get("q", "").lower().split()
        today = datetime.date.today()
        every = _report_rows(company, today)
        rows = [
            r
            for r in every
            if _shown(r, show)
            and all(any(w in str(r[k]).lower() for k in REPORT_SEARCH) for w in words)
        ]
        totals = {
            "certificates": len(rows),
            "limit": _money(sum((Decimal(r["limit"]) for r in rows), ZERO)),
            "used": _money(sum((Decimal(r["used"]) for r in rows), ZERO)),
            "left": _money(sum((Decimal(r["left"]) for r in rows), ZERO)),
        }
        count = len(rows)
        pages = max(1, -(-count // PAGE_SIZE))
        if request.query_params.get("all") == "1":
            page, results = 1, rows
        else:
            try:
                page = min(max(1, int(request.query_params.get("page", 1))), pages)
            except ValueError:
                page = 1
            results = rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        return Response(
            {
                "company_name": company.name,
                "count": count,
                "page": page,
                "pages": pages,
                "page_size": PAGE_SIZE,
                "results": results,
                "totals": totals,
            }
        )


# The bell --------------------------------------------------------------------------

LOW_SHARE = Decimal("0.10")  # less than 10% of the limit left
ENDING_DAYS = 15


def remind(now) -> int:
    """Ring the bell once for each certificate nearly used up, and once for each
    ending within 15 days with some of its limit left, for the company's
    purchasers and Owners. Run every hour (run_scheduled)."""
    from django.db.models import Q
    from django.utils import timezone

    from core.notifications import notify, people_with_roles

    today = timezone.localdate(now)
    sent = 0
    certs = TdsCertificate.objects.filter(
        Q(low_reminded_at__isnull=True) | Q(ending_reminded_at__isnull=True),
        valid_from__lte=today,
        valid_to__gte=today,
    ).select_related("company", "party")
    for cert in certs:
        left = max(cert.limit - used(cert), ZERO)
        if left <= 0:
            continue
        link = f"#/companies/{cert.company_id}/tds-certificates"
        people = None
        if cert.low_reminded_at is None and left < cert.limit * LOW_SHARE:
            people = people_with_roles(cert.company, "purchase", "owner")
            notify(
                people,
                cert.company,
                f"Lower TDS certificate {cert.number} of {cert.party.name} nearly used up",
                f"Only ₹{_plain(left)} of its limit of ₹{_plain(cert.limit)} is left "
                f"({cert.section} at {rate_text(cert.rate)}%). After that, bills deduct "
                "TDS at the normal rate. Ask the supplier whether a new certificate is coming.",
                link,
            )
            cert.low_reminded_at = now
            sent += 1
        days = (cert.valid_to - today).days
        if cert.ending_reminded_at is None and days <= ENDING_DAYS:
            people = people or people_with_roles(cert.company, "purchase", "owner")
            notify(
                people,
                cert.company,
                f"Lower TDS certificate {cert.number} of {cert.party.name} ends on "
                f"{_dmy(cert.valid_to)}",
                f"₹{_plain(left)} of its limit is left. Bills after {_dmy(cert.valid_to)} "
                "deduct TDS at the normal rate unless the supplier gives a new certificate.",
                link,
            )
            cert.ending_reminded_at = now
            sent += 1
        if people is not None:
            cert.save(update_fields=["low_reminded_at", "ending_reminded_at"])
    return sent


def _plain(value) -> str:
    from buying.tds import _plain as plain

    return plain(value)
