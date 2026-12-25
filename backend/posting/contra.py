"""Contra Entry: money moved between our own bank and cash ledgers (Sidharth,
2026-12-25, previews mockups/accounts-layout/6 and 8, approved).

Entry › Accounts › Contra Entry. Cash put into the bank ("Cash Deposit"), cash
drawn from it ("Cash Withdrawal"), or money from one bank account to another
("Bank Transfer", "Cheque"). Only ledgers under Cash-in-Hand, Bank Accounts or
Bank OD are offered, and From and To must differ. Submit posts Dr To, Cr From
and gives the number from the "contra" series (CV). Cash going out may not take
the cash ledger below zero on the entry's date.

Anyone with accounts rights saves drafts; Submit and Cancel are the Owner's
(critical entries are admin-only, Sidharth 2026-12-01). A submitted entry is
cancelled (its entries reversed), never changed. The only print is our office
"Contra Voucher" (posting/contra_pdf.py).
"""

from __future__ import annotations

from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import attachments, numbering, paging
from core.api import Signed, _company
from core.companies import visible_companies
from core.models import Branch, Company, Ledger
from posting import api as posting_api
from posting import service
from posting.models import ContraEntry
from posting.service import GLLine, Voucher, gl_balance
from tenancy.context import tenant_atomic

KIND = "contra"
VIEW, CREATE = "accounts.view", "accounts.create"
MODE_LABELS = dict(ContraEntry.MODES)


def _check(request, code: str) -> None:
    if not (request.user.is_owner or request.user.can(code)):
        raise PermissionDenied("Your role does not allow this.")


def _owner(request, what: str) -> None:
    if not request.user.is_owner:
        raise PermissionDenied(f"Only the Owner may {what} a contra entry.")


def _money(v) -> str:
    return f"{Decimal(str(v or 0)).quantize(Decimal('0.01')):f}"


def _dmy(day) -> str:
    return day.strftime("%d-%m-%Y") if day else ""


def _cash_ledgers(company: Company):
    """Ledgers under Cash-in-Hand, Bank Accounts or Bank OD, as Payment offers."""
    from buying.payments import cash_ledgers

    return cash_ledgers(company)


def _is_cash(ledger: Ledger) -> bool:
    return ledger.group.is_under(("cash_in_hand",))


def _ledger(company: Company, pk, field: str) -> Ledger:
    ledger = (
        _cash_ledgers(company).filter(pk=pk).select_related("group__parent").first() if pk else None
    )
    if ledger is None:
        raise ValidationError({field: ["Pick one of the bank or cash ledgers."]})
    return ledger


class ContraSerializer(serializers.Serializer):
    entry_date = serializers.DateField()
    mode = serializers.ChoiceField(choices=ContraEntry.MODES)
    from_ledger = serializers.IntegerField()
    to_ledger = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=18, decimal_places=2)
    reference = serializers.CharField(max_length=40, required=False, allow_blank=True)
    narration = serializers.CharField(required=False, allow_blank=True)
    submit = serializers.BooleanField(required=False, default=False)


def _save(c: ContraEntry, data: dict) -> None:
    company = c.company
    c.entry_date = data["entry_date"]
    c.mode = data["mode"]
    c.from_ledger = _ledger(company, data["from_ledger"], "from_ledger")
    c.to_ledger = _ledger(company, data["to_ledger"], "to_ledger")
    if c.from_ledger.pk == c.to_ledger.pk:
        raise ValidationError({"to_ledger": ["From and To must be different ledgers."]})
    if data["amount"] <= 0:
        raise ValidationError({"amount": ["The amount must be more than 0."]})
    c.amount = data["amount"]
    c.reference = data.get("reference", "").strip()
    c.narration = data.get("narration", "").strip()
    if c.branch_id is None:
        branch = Branch.objects.filter(company=company).order_by("pk").first()
        if branch is None:
            raise ValidationError({"detail": "The company has no branch."})
        c.branch = branch
    c.save()


def _plan(c: ContraEntry) -> list[GLLine]:
    how = " ".join(x for x in [MODE_LABELS.get(c.mode, ""), c.reference] if x)
    return [
        GLLine(c.to_ledger, debit=c.amount, remarks=f"{how} from {c.from_ledger.name}"),
        GLLine(c.from_ledger, credit=c.amount, remarks=f"{how} to {c.to_ledger.name}"),
    ]


def _submit(c: ContraEntry, user) -> None:
    attachments.require_file(c, KIND)
    if _is_cash(c.from_ledger):
        has = gl_balance(c.from_ledger, c.entry_date)
        if has - c.amount < 0:
            raise ValidationError(
                {
                    "amount": [
                        f"{c.from_ledger.name} has only ₹{_money(has)} on "
                        f"{_dmy(c.entry_date)}: cash cannot go below zero."
                    ]
                }
            )
    c.number = numbering.next_document_number(c.company, KIND, c.entry_date, c.branch, doc=c)
    c.save()
    voucher = Voucher(c.company, c.branch, c.entry_date, KIND, c.pk, c.number, user)
    service.post(voucher, gl=_plan(c))
    c.status = ContraEntry.SUBMITTED
    c.submitted_at = timezone.now()
    c.submitted_by = user
    c.save()


def _cancel(c: ContraEntry, user, reason: str) -> None:
    if c.status == ContraEntry.SUBMITTED:
        service.cancel(KIND, c.pk, user)
    c.status = ContraEntry.CANCELLED
    c.cancel_reason = reason[:200]
    c.save()


# Out -------------------------------------------------------------------------


def _entries(company: Company):
    return ContraEntry.objects.filter(company=company).select_related(
        "company", "branch", "from_ledger", "to_ledger", "created_by", "submitted_by"
    )


def bank_of(ledger: Ledger) -> str:
    """ "HDFC Bank · …5951 · HDFC0001234" for a bank ledger with its details."""
    if not ledger.account_number:
        return ""
    return " · ".join(
        x for x in [ledger.bank_name, f"…{ledger.account_number[-4:]}", ledger.ifsc] if x
    )


def _out(c: ContraEntry) -> dict:
    return {
        "id": c.pk,
        "company": c.company_id,
        "number": c.number,
        "status": c.status,
        "status_label": c.get_status_display(),
        "entry_date": c.entry_date,
        "mode": c.mode,
        "mode_label": c.get_mode_display(),
        "from_ledger": c.from_ledger_id,
        "from_name": c.from_ledger.name,
        "to_ledger": c.to_ledger_id,
        "to_name": c.to_ledger.name,
        "bank": bank_of(c.to_ledger) or bank_of(c.from_ledger),
        "amount": _money(c.amount),
        "reference": c.reference,
        "narration": c.narration,
        "branch_name": c.branch.name,
        "cancel_reason": c.cancel_reason,
        "created_by_name": c.created_by.display_name if c.created_by else "",
        "created_at": c.created_at,
        "submitted_at": c.submitted_at,
        "submitted_by_name": c.submitted_by.display_name if c.submitted_by else "",
    }


def _entry(request, pk: int, lock: bool = False) -> ContraEntry:
    rows = ContraEntry.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    c = rows.select_related("company", "from_ledger__group", "to_ledger__group").first()
    if c is None:
        raise NotFound("No such contra entry.")
    return c


def _fresh(c: ContraEntry) -> dict:
    return _out(_entries(c.company).get(pk=c.pk))


def _apply(request, c: ContraEntry):
    serializer = ContraSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = dict(serializer.validated_data)
    _save(c, data)
    if data.get("submit"):
        _owner(request, "submit")
        if refused := attachments.refuse_submit(c, KIND):
            return refused
        _submit(c, request.user)
    return None


# Views -----------------------------------------------------------------------

SEARCHES = {
    "number": ["number", paging.draft_number],
    "date": [paging.date_search("entry_date")],
    "mode": [paging.choice_search("mode", ContraEntry.MODES)],
    "from": ["from_ledger__name"],
    "to": ["to_ledger__name"],
    "reference": ["reference"],
    "amount": [paging.amount_search("amount")],
    "status": [paging.choice_search("status", ContraEntry.STATUSES)],
}
SORTS = {
    "number": "number",
    "date": "entry_date",
    "mode": "mode",
    "from": "from_ledger__name",
    "to": "to_ledger__name",
    "reference": "reference",
    "amount": "amount",
    "status": "status",
}


class ContraListView(APIView):
    """GET ?view=submitted|draft|cancelled|all&page=. POST makes a draft (with
    "submit": true, the Owner also submits it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = _entries(company)
        view = request.query_params.get("view", "submitted")
        if view in (ContraEntry.DRAFT, ContraEntry.SUBMITTED, ContraEntry.CANCELLED):
            rows = rows.filter(status=view)
        return Response(
            paging.entry_page(
                rows,
                request.query_params,
                lambda shown: [_out(x) for x in shown],
                searches=SEARCHES,
                sorts=SORTS,
                then=("-entry_date", "-pk"),
                totals={"amount": "amount"},
            )
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        c = ContraEntry(company=company, created_by=request.user)
        if refused := _apply(request, c):
            return refused
        return Response(_fresh(c), status=status.HTTP_201_CREATED)


class ContraDetailView(APIView):
    """GET one entry; PATCH a draft (with "submit": true, the Owner submits it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(_fresh(_entry(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        c = _entry(request, pk, lock=True)
        if c.status != ContraEntry.DRAFT:
            raise ValidationError(
                {"detail": "A submitted contra entry cannot be changed. Cancel it instead."}
            )
        if refused := _apply(request, c):
            return refused
        return Response(_fresh(c))


class ContraCancelView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, VIEW)
        c = _entry(request, pk, lock=True)
        if c.status == ContraEntry.DRAFT:
            _check(request, CREATE)  # a draft is dropped by whoever may make one
        else:
            _owner(request, "cancel")
        if c.status == ContraEntry.CANCELLED:
            raise ValidationError({"detail": "This contra entry is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(c, request.user, reason)
        return Response(_fresh(c))


class ContraPostingView(APIView):
    """GET: the "Ledger Posting" section."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        c = _entry(request, pk)
        if c.status != ContraEntry.DRAFT:
            return Response(posting_api.posted(KIND, c.pk))
        rows = [posting_api.ledger_row(g.ledger, g.debit, g.credit) for g in _plan(c)]
        return Response(posting_api.preview(rows))


class ContraSetupView(APIView):
    """GET ?date=: the bank and cash ledgers with their balances on that date
    (today when none), and the modes."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        day = timezone.localdate()
        if raw := request.query_params.get("date"):
            try:
                day = serializers.DateField().to_internal_value(raw)
            except ValidationError:
                pass
        ledgers = [
            {
                "id": x.pk,
                "name": x.name,
                "cash": _is_cash(x),
                "bank": bank_of(x),
                "balance": _money(gl_balance(x, day)),
            }
            for x in _cash_ledgers(company)
            .filter(is_active=True)
            .select_related("group__parent")
            .order_by("name")
        ]
        modes = [{"value": v, "label": label} for v, label in ContraEntry.MODES]
        return Response({"ledgers": ledgers, "modes": modes})


class ContraPdfView(APIView):
    """GET (&download=1): the Contra Voucher (posting/contra_pdf.py)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from buying.purchase_prints import _respond
        from posting.contra_pdf import contra_pdf

        _check(request, VIEW)
        c = _entry(request, pk)
        return _respond(contra_pdf(c), c.number, "draft-contra-voucher", request)


def _attachment(request, pk: int) -> attachments.Found:
    user = request.user
    if not (user.is_owner or user.can(VIEW)):
        raise NotFound("No such contra entry.")
    return attachments.Found(_entry(request, pk), user.is_owner or user.can(CREATE))


attachments.register(KIND, _attachment, "Contra Entry")
