"""TDS Payment: the month's TDS paid to the government (Sidharth, 2026-12-12,
preview mockups/tds-payments/1, "ok for tds").

Entry › Accounts › TDS Payment. One voucher for a month: each TDS section with
what was deducted in that month (straight from its "TDS Payable <section>"
ledger: bills, debit notes and TDS Adjustments dated in the month), less what
earlier TDS Payments of the month paid, and "Pay Now". Interest for late
payment is typed if any. Submit posts Dr TDS Payable per section (and Dr
"Interest on Late TDS"), Cr the bank. Submit and Cancel are the Owner's.

No API makes or pays a challan: the person makes it on the income tax portal
(e-Pay Tax, the figures this screen shows) and pays it from the bank. Each
section's challan (BSR code, date, serial number) is filled in afterwards,
typed or matched from the downloaded challans; it is not needed to Submit.

TDS is due by the 7th of the next month (30 April for March); a bell on the
3rd tells the Owners of TDS still unpaid for the month before.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _company
from buying.invoices import _text
from buying.models import TdsChallan, TdsPayment, TdsPaymentLine
from buying.payments import _is_cash, cash_ledgers
from core import attachments, numbering, paging, tds_sections
from core.api import Signed
from core.companies import visible_companies
from core.models import Branch, Company, Ledger
from posting import api as posting_api
from posting import service
from posting.models import GLEntry
from posting.service import GLLine, Voucher
from tenancy.context import tenant_atomic

KIND = "tds_payment"
ZERO = Decimal("0")
VIEW, CREATE = "accounts.view", "accounts.create"
PREFIX = "TDS Payable "
INTEREST = "Interest on Late TDS"


def _check(request, code: str) -> None:
    if not (request.user.is_owner or request.user.can(code)):
        raise PermissionDenied("Your role does not allow this.")


def _owner(request, what: str) -> None:
    if not request.user.is_owner:
        raise PermissionDenied(f"Only the Owner may {what} a TDS payment.")


def money(v) -> str:
    return str((v or ZERO).quantize(Decimal("0.01")))


def _dmy(d: datetime.date | None) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def first_of(day: datetime.date) -> datetime.date:
    return day.replace(day=1)


def month_end(month: datetime.date) -> datetime.date:
    nxt = (month.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    return nxt - datetime.timedelta(days=1)


def due_date(month: datetime.date) -> datetime.date:
    """The 7th of the next month; 30 April for March."""
    nxt = month_end(month) + datetime.timedelta(days=1)
    return nxt.replace(day=30) if month.month == 3 else nxt.replace(day=7)


def _major_head(company: Company) -> str:
    """For the portal, by who deducts: 0020 when the company is a company,
    0021 for an LLP, firm or anyone else."""
    if company.entity_type in (Company.PRIVATE, Company.PUBLIC, Company.OPC):
        return "0020 (Corporation Tax)"
    return "0021 (Income Tax other than companies)"


def _section_text(code: str, day: datetime.date) -> tuple[str, str]:
    """The section's name as the bills show it, and the challan's payment code
    (both codes where the Act gives one for individuals)."""
    sec = tds_sections.section_on(code, day)
    if sec is None:
        return code, ""
    pay = sec.payment_code
    if sec.payment_code_individual and sec.payment_code_individual != pay:
        pay = f"{pay or '?'} (companies, firms) / {sec.payment_code_individual} (individuals, HUF)"
    return tds_sections.label(sec, with_code=False), pay


def tds_ledgers(company: Company) -> dict[str, Ledger]:
    """The company's TDS Payable ledgers, by section (buying/tds.tds_ledger)."""
    out = {}
    for led in Ledger.objects.filter(company=company, system_code__startswith="tds_"):
        name = led.name
        code = name[len(PREFIX) :] if name.lower().startswith(PREFIX.lower()) else ""
        out[code or led.system_code[4:].upper()] = led
    return out


def _paid(company, month, section: str, but: TdsPayment | None = None) -> Decimal:
    rows = TdsPaymentLine.objects.filter(
        payment__company=company,
        payment__month=month,
        payment__status=TdsPayment.SUBMITTED,
        section=section,
    )
    if but is not None and but.pk:
        rows = rows.exclude(payment=but)
    return rows.aggregate(s=Sum("amount"))["s"] or ZERO


def sections_due(company: Company, month: datetime.date, but: TdsPayment | None = None):
    """Each section with TDS deducted in the month: deducted (credits less
    debits to its TDS Payable ledger, TDS payments left out), paid earlier, left."""
    out = []
    for code, led in sorted(tds_ledgers(company).items()):
        sums = (
            GLEntry.objects.filter(ledger=led, date__gte=month, date__lte=month_end(month))
            .exclude(voucher_type=KIND)
            .aggregate(d=Sum("debit"), c=Sum("credit"))
        )
        deducted = (sums["c"] or ZERO) - (sums["d"] or ZERO)
        paid = _paid(company, month, code, but)
        if not deducted and not paid:
            continue
        shown, pay = _section_text(code, month_end(month))
        out.append(
            {
                "section": code,
                "shown": shown,
                "payment_code": pay,
                "ledger": led.pk,
                "deducted": money(deducted),
                "paid": money(paid),
                "left": money(deducted - paid),
            }
        )
    return out


# Saving ----------------------------------------------------------------------


class LineSerializer(serializers.Serializer):
    section = serializers.CharField(max_length=12)
    amount = serializers.DecimalField(max_digits=18, decimal_places=2)
    bsr_code = serializers.CharField(max_length=7, required=False, allow_blank=True, default="")
    challan_date = serializers.DateField(required=False, allow_null=True, default=None)
    challan_serial = serializers.CharField(
        max_length=5, required=False, allow_blank=True, default=""
    )


class PaymentSerializer(serializers.Serializer):
    month = serializers.DateField()
    pay_date = serializers.DateField()
    paid_from = serializers.IntegerField()
    interest = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, default=ZERO
    )
    narration = serializers.CharField(required=False, allow_blank=True, default="")
    lines = LineSerializer(many=True)
    submit = serializers.BooleanField(required=False, default=False)


def _challan(n: int, row: dict) -> tuple[str, datetime.date | None, str]:
    bsr = (row.get("bsr_code") or "").strip()
    serial = (row.get("challan_serial") or "").strip()
    if bsr and not (bsr.isdigit() and len(bsr) == 7):
        raise ValidationError({"lines": [f"Line {n}: the BSR code has 7 digits."]})
    if serial and not (serial.isdigit() and len(serial) <= 5):
        raise ValidationError({"lines": [f"Line {n}: the challan serial number is digits."]})
    return bsr, row.get("challan_date"), serial.zfill(5) if serial else ""


def _save(p: TdsPayment, data: dict) -> None:
    company = p.company
    p.month = first_of(data["month"])
    p.pay_date = data["pay_date"]
    found = cash_ledgers(company).filter(pk=data["paid_from"]).first()
    if found is None or _is_cash(found):
        raise ValidationError({"paid_from": ["Pick the bank the TDS is paid from."]})
    p.paid_from = found
    p.interest = data.get("interest") or ZERO
    if p.interest < 0:
        raise ValidationError({"interest": ["Interest cannot be less than 0."]})
    p.narration = data.get("narration", "").strip()
    due = {r["section"]: r for r in sections_due(company, p.month, p)}
    lines, seen = [], set()
    for n, row in enumerate(data.get("lines") or [], start=1):
        code, amount = row["section"], row["amount"]
        if code in seen:
            raise ValidationError({"lines": [f"Section {code} is ticked twice."]})
        seen.add(code)
        if code not in due:
            raise ValidationError(
                {"lines": [f"No TDS under {code} was deducted in {p.month:%B %Y}."]}
            )
        if amount <= 0:
            raise ValidationError({"lines": [f"{code}: Pay Now must be more than 0."]})
        left = Decimal(due[code]["left"])
        if amount > left:
            raise ValidationError(
                {"lines": [f"{code}: Pay Now {money(amount)} is more than the {money(left)} left."]}
            )
        bsr, day, serial = _challan(n, row)
        lines.append(
            TdsPaymentLine(
                payment=p,
                position=n,
                section=code,
                amount=amount,
                bsr_code=bsr,
                challan_date=day,
                challan_serial=serial,
            )
        )
    if not lines:
        raise ValidationError({"lines": ["Tick a section to pay."]})
    p.total = sum((ln.amount for ln in lines), ZERO) + p.interest
    if p.branch_id is None:
        branch = Branch.objects.filter(company=company).order_by("pk").first()
        if branch is None:
            raise ValidationError({"detail": "The company has no branch."})
        p.branch = branch
    p.save()
    p.lines.all().delete()
    for ln in lines:
        ln.payment = p
    TdsPaymentLine.objects.bulk_create(lines)


def _interest_ledger(company: Company) -> Ledger:
    from core.models import LedgerGroup

    found = Ledger.objects.filter(company=company, name__iexact=INTEREST).first()
    if found is None:
        group = LedgerGroup.objects.get(company=company, code="finance_costs")
        found = Ledger.objects.create(company=company, group=group, name=INTEREST)
    return found


def _plan(p: TdsPayment) -> list[GLLine]:
    ledgers = tds_ledgers(p.company)
    month = f"{p.month:%B %Y}"
    gl = []
    for ln in p.lines.all():
        led = ledgers.get(ln.section)
        if led is None:
            raise ValidationError({"lines": [f"There is no TDS Payable {ln.section} ledger."]})
        gl.append(GLLine(led, debit=ln.amount, remarks=f"TDS of {month} paid"))
    if p.interest:
        gl.append(
            GLLine(_interest_ledger(p.company), debit=p.interest, remarks=f"On TDS of {month}")
        )
    gl.append(GLLine(p.paid_from, credit=p.total, remarks=f"TDS of {month}"))
    return gl


def _submit(p: TdsPayment, user) -> None:
    attachments.require_file(p, KIND)
    # What is left again, as it stands now: another payment may have paid it.
    _save(
        p,
        {
            "month": p.month,
            "pay_date": p.pay_date,
            "paid_from": p.paid_from_id,
            "interest": p.interest,
            "narration": p.narration,
            "lines": [
                {
                    "section": ln.section,
                    "amount": ln.amount,
                    "bsr_code": ln.bsr_code,
                    "challan_date": ln.challan_date,
                    "challan_serial": ln.challan_serial,
                }
                for ln in p.lines.all()
            ],
        },
    )
    p.number = numbering.next_document_number(p.company, KIND, p.pay_date, p.branch, doc=p)
    p.save()
    voucher = Voucher(p.company, p.branch, p.pay_date, KIND, p.pk, p.number, user)
    service.post(voucher, gl=_plan(p))
    p.status = TdsPayment.SUBMITTED
    p.submitted_at = timezone.now()
    p.submitted_by = user
    p.save()


# Out -------------------------------------------------------------------------


def _out(p: TdsPayment, lines: bool = True) -> dict:
    rows = list(p.lines.all())
    data = {
        "id": p.pk,
        "company": p.company_id,
        "number": p.number,
        "status": p.status,
        "status_label": p.get_status_display(),
        "month": p.month,
        "month_label": f"{p.month:%B %Y}",
        "due_date": due_date(p.month),
        "pay_date": p.pay_date,
        "paid_from": p.paid_from_id,
        "paid_from_name": p.paid_from.name,
        "interest": p.interest,
        "total": p.total,
        "narration": p.narration,
        "sections": ", ".join(ln.section for ln in rows),
        "challan_in": bool(rows) and all(ln.bsr_code and ln.challan_serial for ln in rows),
        "cancel_reason": p.cancel_reason,
        "created_by_name": p.created_by.display_name if p.created_by else "",
        "submitted_at": p.submitted_at,
        "submitted_by_name": p.submitted_by.display_name if p.submitted_by else "",
    }
    if lines:
        texts = {ln.section: _section_text(ln.section, month_end(p.month)) for ln in rows}
        data["lines"] = [
            {
                "id": ln.pk,
                "section": ln.section,
                "shown": texts[ln.section][0],
                "payment_code": texts[ln.section][1],
                "amount": ln.amount,
                "bsr_code": ln.bsr_code,
                "challan_date": ln.challan_date,
                "challan_serial": ln.challan_serial,
            }
            for ln in rows
        ]
        data["portal"] = {
            "tan": p.company.tan,
            "major_head": _major_head(p.company),
            "minor_head": "200 (TDS payable by taxpayer)",
        }
    return _text(data)


def _payments(company: Company):
    return TdsPayment.objects.filter(company=company).select_related(
        "company", "paid_from", "created_by", "submitted_by"
    )


def _fresh(p: TdsPayment) -> dict:
    return _out(_payments(p.company).get(pk=p.pk))


def _payment(request, pk: int, lock: bool = False) -> TdsPayment:
    rows = TdsPayment.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    p = rows.select_related("company", "paid_from").first()
    if p is None:
        raise NotFound("No such TDS payment.")
    return p


def _apply(request, p: TdsPayment):
    serializer = PaymentSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = dict(serializer.validated_data)
    _save(p, data)
    if data.get("submit"):
        _owner(request, "submit")
        if refused := attachments.refuse_submit(p, KIND):
            return refused
        _submit(p, request.user)
    return None


SEARCHES = {
    "number": ["number", paging.draft_number],
    "month": [paging.date_search("month")],
    "date": [paging.date_search("pay_date")],
    "paid_from": ["paid_from__name"],
    "sections": ["lines__section"],
    "total": [paging.amount_search("total")],
    "status": [paging.choice_search("status", TdsPayment.STATUSES)],
}
SORTS = {
    "number": "number",
    "month": "month",
    "date": "pay_date",
    "paid_from": "paid_from__name",
    "total": "total",
    "status": "status",
}


class TdsPaymentListView(APIView):
    """GET ?view=submitted|draft|cancelled|no_challan|all (paged with ?page=).
    POST makes a draft (with "submit": true, the Owner also submits it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = _payments(company)
        view = request.query_params.get("view", "submitted")
        if view in (TdsPayment.DRAFT, TdsPayment.SUBMITTED, TdsPayment.CANCELLED):
            rows = rows.filter(status=view)
        elif view == "no_challan":
            rows = rows.filter(status=TdsPayment.SUBMITTED, lines__bsr_code="").distinct()
        if "page" in request.query_params:
            return Response(
                paging.entry_page(
                    rows.distinct(),
                    request.query_params,
                    lambda shown: [_out(x, lines=False) for x in shown],
                    searches=SEARCHES,
                    sorts=SORTS,
                    then=("-month", "-pk"),
                    totals={"total": "total"},
                )
            )
        return Response([_out(x, lines=False) for x in rows[:1000]])

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        p = TdsPayment(company=company, created_by=request.user)
        if refused := _apply(request, p):
            return refused
        return Response(_fresh(p), status=status.HTTP_201_CREATED)


class TdsPaymentDetailView(APIView):
    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(_fresh(_payment(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        p = _payment(request, pk, lock=True)
        if p.status != TdsPayment.DRAFT:
            raise ValidationError({"detail": "Only a draft can be changed."})
        if refused := _apply(request, p):
            return refused
        return Response(_fresh(p))


class TdsPaymentCancelView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, VIEW)
        p = _payment(request, pk, lock=True)
        if p.status == TdsPayment.DRAFT:
            _check(request, CREATE)
        else:
            _owner(request, "cancel")
        if p.status == TdsPayment.CANCELLED:
            raise ValidationError({"detail": "This TDS payment is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        if p.status == TdsPayment.SUBMITTED:
            service.cancel(KIND, p.pk, request.user)
            # Its challans downloaded from the government match a new payment.
            TdsChallan.objects.filter(line__payment=p).update(line=None)
        p.status = TdsPayment.CANCELLED
        p.cancel_reason = reason[:200]
        p.save()
        return Response(_fresh(p))


class TdsPaymentChallanView(APIView):
    """POST {lines: [{id, bsr_code, challan_date, challan_serial}]}: the challans,
    filled in once paid; also on a submitted payment (it posts nothing)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        p = _payment(request, pk, lock=True)
        if p.status == TdsPayment.CANCELLED:
            raise ValidationError({"detail": "This TDS payment is cancelled."})
        by_id = {ln.pk: ln for ln in p.lines.all()}
        for n, row in enumerate(request.data.get("lines") or [], start=1):
            ln = by_id.get(int(row.get("id") or 0))
            if ln is None:
                raise ValidationError({"lines": [f"Line {n} is not a line of this payment."]})
            if row.get("challan_date"):
                row = {
                    **row,
                    "challan_date": serializers.DateField().to_internal_value(row["challan_date"]),
                }
            ln.bsr_code, ln.challan_date, ln.challan_serial = _challan(n, row)
            ln.save(update_fields=["bsr_code", "challan_date", "challan_serial"])
        p.save(update_fields=["narration"])  # its Activity entry
        return Response(_fresh(p))


class TdsPaymentPostingView(APIView):
    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        p = _payment(request, pk)
        if p.status != TdsPayment.DRAFT:
            return Response(posting_api.posted(KIND, p.pk))
        rows = [posting_api.ledger_row(g.ledger, g.debit, g.credit) for g in _plan(p)]
        return Response(posting_api.preview(rows))


class TdsDueView(APIView):
    """GET ?month=YYYY-MM-DD&payment=ID: the sections to pay for the month, the
    due date, what the portal asks, and the bank ledgers."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        raw = request.query_params.get("month") or ""
        try:
            month = first_of(datetime.date.fromisoformat(raw[:10]))
        except ValueError:
            month = first_of(timezone.localdate()).replace(day=1)
            month = first_of(month - datetime.timedelta(days=1))
        but = None
        if (pid := request.query_params.get("payment", "")).isdigit():
            but = TdsPayment.objects.filter(pk=int(pid), company=company).first()
        banks = [
            {"id": x.pk, "name": x.name}
            for x in cash_ledgers(company).filter(is_active=True).select_related("group")
            if not _is_cash(x)
        ]
        return Response(
            _text(
                {
                    "month": month,
                    "month_label": f"{month:%B %Y}",
                    "due_date": due_date(month),
                    "sections": sections_due(company, month, but),
                    "tan": company.tan,
                    "major_head": _major_head(company),
                    "minor_head": "200 (TDS payable by taxpayer)",
                    "banks": banks,
                }
            )
        )


# The bell --------------------------------------------------------------------

REMIND_DAY = 3


def remind(now) -> int:
    """On the 3rd (from the hour the job first runs that day), tell each
    company's Owners and accountants of TDS of last month still unpaid, once a
    month. Run every hour (run_scheduled)."""
    from core.models import Notification
    from core.notifications import notify, people_with_roles

    today = timezone.localdate(now)
    if today.day < REMIND_DAY:
        return 0
    month = first_of(first_of(today) - datetime.timedelta(days=1))
    sent = 0
    for company in Company.objects.all():
        left = [r for r in sections_due(company, month) if Decimal(r["left"]) > 0]
        if not left:
            continue
        title = f"TDS of {month:%B %Y} to pay by {_dmy(due_date(month))}"
        if Notification.objects.filter(company=company, title=title).exists():
            continue
        body = "\n".join(f"{r['section']}: ₹{r['left']}" for r in left)
        notify(
            people_with_roles(company, "accountant", "owner"),
            company,
            title,
            body,
            f"#/companies/{company.pk}/tds-payments?form=new&month={month.isoformat()}",
        )
        sent += 1
    return sent
