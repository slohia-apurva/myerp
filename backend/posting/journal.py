"""Journal Entry: an adjustment between ledgers (Sidharth, 2026-12-25, previews
mockups/accounts-layout/5 and 7, approved).

Entry › Accounts › Journal Entry. Date, Ref No, Branch, Narration, then lines:
each one ledger with a Dr or a Cr and a Line Note. "Submit" needs the Dr and
Cr totals equal and posts each line to its ledger, with the number from the
"journal" series (JV). No GST and no stock: those come only from their own
entries. Bank and cash ledgers are not offered (Payment, Receipt and Contra
move money), nor stock ledgers (only stock entries move stock).

A customer or supplier line may be set "Against" one of the party's open bills
(a purchase invoice, a sales invoice or a bill from the old books); otherwise
it is "On Account". Accounts Payable and Accounts Receivable count the
submitted lines (`bill_lines`, called from buying/payables.py and
selling/receivables.py): a line against a bill changes what is left on it, and
an On Account line shows as a line of its own, so they agree with the ledger.
A line may not take more off a bill than is left on it.

Anyone with accounts rights saves drafts; Submit and Cancel are the Owner's
(critical entries are admin-only, Sidharth 2026-12-01). A submitted entry is
cancelled (its entries reversed), never changed. The only print is our office
"Journal Voucher" (posting/journal_pdf.py).
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import attachments, numbering, paging
from core.api import Signed, _company
from core.companies import visible_companies
from core.models import Branch, Company, Ledger, LedgerGroup, LedgerOpeningBill
from core.parties import picked_ledgers
from posting import api as posting_api
from posting import service
from posting.models import GLEntry, JournalEntry, JournalLine
from posting.service import GLLine, Voucher
from tenancy.context import tenant_atomic

KIND = "journal"
ZERO = Decimal("0")
VIEW, CREATE = "accounts.view", "accounts.create"
# Ledgers a journal may not touch: money moves by Payment, Receipt and Contra,
# stock by stock entries.
BLOCKED = ("cash_in_hand", "bank_accounts", "bank_od", "stock_in_hand")


def _check(request, code: str) -> None:
    if not (request.user.is_owner or request.user.can(code)):
        raise PermissionDenied("Your role does not allow this.")


def _owner(request, what: str) -> None:
    if not request.user.is_owner:
        raise PermissionDenied(f"Only the Owner may {what} a journal entry.")


def _money(v) -> str:
    return f"{Decimal(str(v or 0)).quantize(Decimal('0.01')):f}"


def _dmy(day) -> str:
    return day.strftime("%d-%m-%Y") if day else ""


def _as_on(day: datetime.date | None) -> datetime.date:
    today = timezone.localdate()
    return max(day, today) if day else today


def _date(raw) -> datetime.date | None:
    if not raw:
        return None
    try:
        return serializers.DateField().to_internal_value(raw)
    except ValidationError:
        return None


def ledgers_offered(company: Company):
    blocked = [
        g.pk
        for g in LedgerGroup.objects.filter(company=company).select_related("parent")
        if g.is_under(BLOCKED)
    ]
    return Ledger.objects.filter(company=company).exclude(group_id__in=blocked)


# Bills -----------------------------------------------------------------------


def line_key(ln: JournalLine) -> str:
    if ln.purchase_invoice_id:
        return f"pi-{ln.purchase_invoice_id}"
    if ln.sales_invoice_id:
        return f"si-{ln.sales_invoice_id}"
    if ln.opening_bill_id:
        return f"ob-{ln.opening_bill_id}"
    return ""


def _open_bills(company: Company, ledger: Ledger, day) -> list:
    """The party's bills with something left (invoices and old-book bills)."""
    if ledger.party_side == "supplier":
        from buying.payments import supplier_bills

        return supplier_bills(company, ledger, day)
    if ledger.party_side == "customer":
        from selling.receivables import customer_bills

        bills = customer_bills(company, ledger.pk, _as_on(day))
        return [b for b in bills if b.balance > 0 and (b.invoice_id or b.opening_id)]
    return []


def against_bill(**where) -> str:
    """The numbers of submitted journal entries set against a bill (its cancel
    is refused until they are cancelled)."""
    rows = JournalLine.objects.filter(entry__status=JournalEntry.SUBMITTED, **where)
    return ", ".join(sorted(set(rows.values_list("entry__number", flat=True))))


def _bill_label(b) -> str:
    return f"{b.bill_no} of {_dmy(b.bill_date)} · ₹{_money(b.balance)} left"


def _reduces(ledger: Ledger, ln) -> Decimal:
    """What a line takes off a bill: a Dr on a supplier, a Cr on a customer."""
    if ledger.party_side == "supplier":
        return ln.debit - ln.credit
    return ln.credit - ln.debit


def bill_lines(company, as_on, out: list, ledgers, branch: int | None, side: str) -> None:
    """Submitted journal lines on Accounts Payable (`side` "supplier") or
    Receivable ("customer"): a line against a bill counts as paid (or received)
    on it, an On Account line is a Bill of its own ("jl-<line>")."""
    from buying.payables import Bill

    rows = list(
        JournalLine.objects.filter(
            entry__company=company,
            entry__status=JournalEntry.SUBMITTED,
            entry__entry_date__lte=as_on,
            ledger__party_side=side,
        )
        .select_related("entry", "ledger__party__credit_term", "ledger__salesman")
        .order_by("entry__entry_date", "entry_id", "position")
    )
    by_key = {b.key: b for b in out}
    on_account = [ln for ln in rows if not line_key(ln)]
    allowed = set(
        ledgers.filter(pk__in={ln.ledger_id for ln in on_account}).values_list("pk", flat=True)
    )
    for ln in rows:
        key = line_key(ln)
        reduce = _reduces(ln.ledger, ln)
        if key:
            b = by_key.get(key)
            if b is not None:
                b.paid += reduce
                b.paid_notes.append(ln.entry.number)
            continue
        if (branch and ln.entry.branch_id != branch) or ln.ledger_id not in allowed:
            continue
        out.append(
            Bill(
                key=f"jl-{ln.pk}",
                supplier=ln.ledger,
                invoice_id=None,
                bill_no=ln.entry.number,
                our_no="Journal",
                bill_date=ln.entry.entry_date,
                amount=-reduce,
                parts=[[ln.entry.entry_date, -reduce]],
                branch_id=ln.entry.branch_id,
            )
        )


# Saving ----------------------------------------------------------------------


class LineSerializer(serializers.Serializer):
    ledger = serializers.IntegerField()
    debit = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, allow_null=True
    )
    credit = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, allow_null=True
    )
    note = serializers.CharField(max_length=200, required=False, allow_blank=True)
    against = serializers.CharField(required=False, allow_blank=True)


class JournalSerializer(serializers.Serializer):
    entry_date = serializers.DateField()
    branch = serializers.IntegerField()
    reference = serializers.CharField(max_length=60, required=False, allow_blank=True)
    narration = serializers.CharField(required=False, allow_blank=True)
    lines = LineSerializer(many=True)
    submit = serializers.BooleanField(required=False, default=False)


def _against(company: Company, ledger: Ledger, key: str, n: int) -> dict:
    """The bill a line names, checked to be the line's party's own."""
    fields = {"purchase_invoice": None, "sales_invoice": None, "opening_bill": None}
    if not key:
        return fields
    refused = ValidationError({"lines": [f"Line {n}: pick one of {ledger.name}'s open bills."]})
    kind, _, raw = key.partition("-")
    if not raw.isdigit() or not ledger.party_side:
        raise refused
    pk = int(raw)
    bill = None
    if kind == "pi" and ledger.party_side == "supplier":
        from buying.models import PurchaseInvoice

        bill = PurchaseInvoice.objects.filter(
            pk=pk, company=company, supplier=ledger, status=PurchaseInvoice.SUBMITTED
        ).first()
        fields["purchase_invoice"] = bill
    elif kind == "si" and ledger.party_side == "customer":
        from selling.models import SalesInvoice

        bill = SalesInvoice.objects.filter(
            pk=pk, company=company, customer=ledger, status=SalesInvoice.SUBMITTED
        ).first()
        fields["sales_invoice"] = bill
    elif kind == "ob":
        bill = LedgerOpeningBill.objects.filter(pk=pk, ledger=ledger).first()
        fields["opening_bill"] = bill
    if bill is None:
        raise refused
    return fields


def _save(e: JournalEntry, data: dict) -> None:
    company = e.company
    e.entry_date = data["entry_date"]
    e.branch = Branch.objects.filter(company=company, pk=data["branch"]).first()
    if e.branch is None:
        raise ValidationError({"branch": ["Pick one of the company's branches."]})
    e.reference = data.get("reference", "").strip()
    e.narration = data.get("narration", "").strip()
    offered = ledgers_offered(company)
    lines = []
    for n, raw in enumerate(data["lines"], 1):
        debit = raw.get("debit") or ZERO
        credit = raw.get("credit") or ZERO
        if debit < 0 or credit < 0:
            raise ValidationError({"lines": [f"Line {n}: amounts cannot be less than 0."]})
        if (debit > 0) == (credit > 0):
            raise ValidationError(
                {"lines": [f"Line {n}: put the amount in Dr or in Cr, not both."]}
            )
        ledger = offered.filter(pk=raw["ledger"]).select_related("group").first()
        if ledger is None:
            raise ValidationError(
                {
                    "lines": [
                        f"Line {n}: pick a ledger. Bank and cash ledgers go through Payment, "
                        "Receipt or Contra, and stock ledgers only through stock entries."
                    ]
                }
            )
        lines.append(
            JournalLine(
                position=n,
                ledger=ledger,
                debit=debit,
                credit=credit,
                note=raw.get("note", "").strip(),
                **_against(company, ledger, raw.get("against", ""), n),
            )
        )
    if len(lines) < 2:
        raise ValidationError({"lines": ["A journal entry needs at least two lines."]})
    e.total = sum((ln.debit for ln in lines), ZERO)
    e.save()
    e.lines.all().delete()
    for ln in lines:
        ln.entry = e
    JournalLine.objects.bulk_create(lines)


def _remarks(e: JournalEntry, ln: JournalLine) -> str:
    against = ""
    if ln.purchase_invoice_id:
        against = ln.purchase_invoice.bill_no or ln.purchase_invoice.number
    elif ln.sales_invoice_id:
        against = ln.sales_invoice.number
    elif ln.opening_bill_id:
        against = ln.opening_bill.ref
    words = [ln.note or e.narration[:120]]
    if against:
        words.append(f"against {against}")
    return " ".join(w for w in words if w)


def _plan(e: JournalEntry) -> list[GLLine]:
    rows = e.lines.select_related("ledger", "purchase_invoice", "sales_invoice", "opening_bill")
    return [
        GLLine(ln.ledger, debit=ln.debit, credit=ln.credit, remarks=_remarks(e, ln)) for ln in rows
    ]


def _submit(e: JournalEntry, user) -> None:
    attachments.require_file(e, KIND)
    lines = list(e.lines.select_related("ledger"))
    dr = sum((ln.debit for ln in lines), ZERO)
    cr = sum((ln.credit for ln in lines), ZERO)
    if dr != cr:
        raise ValidationError(
            {"lines": [f"Dr ₹{_money(dr)} and Cr ₹{_money(cr)} must be equal to Submit."]}
        )
    # A line may not take more off a bill than is left on it now.
    taken: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    for ln in lines:
        if key := line_key(ln):
            taken[(ln.ledger_id, key)] += _reduces(ln.ledger, ln)
    for (ledger_id, key), amount in taken.items():
        if amount <= 0:
            continue
        ledger = next(ln.ledger for ln in lines if ln.ledger_id == ledger_id)
        bills = _open_bills(e.company, ledger, e.entry_date)
        left = next((b.balance for b in bills if b.key == key), ZERO)
        if amount > left:
            raise ValidationError(
                {
                    "lines": [
                        f"{ledger.name}: ₹{_money(amount)} is more than the ₹{_money(left)} "
                        "left on the bill picked under Against."
                    ]
                }
            )
    e.number = numbering.next_document_number(e.company, KIND, e.entry_date, e.branch, doc=e)
    e.save()
    voucher = Voucher(e.company, e.branch, e.entry_date, KIND, e.pk, e.number, user)
    service.post(voucher, gl=_plan(e))
    e.status = JournalEntry.SUBMITTED
    e.submitted_at = timezone.now()
    e.submitted_by = user
    e.save()


def _cancel(e: JournalEntry, user, reason: str) -> None:
    if e.status == JournalEntry.SUBMITTED:
        service.cancel(KIND, e.pk, user)
    e.status = JournalEntry.CANCELLED
    e.cancel_reason = reason[:200]
    e.save()


# Out -------------------------------------------------------------------------


def _entries(company: Company):
    return JournalEntry.objects.filter(company=company).select_related(
        "company", "branch", "created_by", "submitted_by"
    )


def party_code(ledger: Ledger) -> str:
    if not ledger.party_id:
        return ""
    party = ledger.party
    return party.customer_number if ledger.party_side == "customer" else party.vendor_number


def against_label(ln: JournalLine) -> str:
    if ln.purchase_invoice_id:
        inv = ln.purchase_invoice
        return f"{inv.bill_no or inv.number} of {_dmy(inv.bill_date or inv.posting_date)}"
    if ln.sales_invoice_id:
        return f"{ln.sales_invoice.number} of {_dmy(ln.sales_invoice.invoice_date)}"
    if ln.opening_bill_id:
        return f"{ln.opening_bill.ref} of {_dmy(ln.opening_bill.bill_date)}"
    return "On Account" if ln.ledger.party_side else ""


def journal_lines(e: JournalEntry):
    return e.lines.select_related(
        "ledger__group", "ledger__party", "purchase_invoice", "sales_invoice", "opening_bill"
    )


def lines_out(e: JournalEntry) -> list[dict]:
    return [
        {
            "ledger": ln.ledger_id,
            "ledger_name": ln.ledger.name,
            "group_name": ln.ledger.group.name,
            "party_side": ln.ledger.party_side,
            "code": party_code(ln.ledger),
            "debit": _money(ln.debit) if ln.debit else "",
            "credit": _money(ln.credit) if ln.credit else "",
            "note": ln.note,
            "against": line_key(ln),
            "against_label": against_label(ln),
        }
        for ln in journal_lines(e)
    ]


def _out(e: JournalEntry, lines: bool = True) -> dict:
    data = {
        "id": e.pk,
        "company": e.company_id,
        "number": e.number,
        "status": e.status,
        "status_label": e.get_status_display(),
        "entry_date": e.entry_date,
        "branch": e.branch_id,
        "branch_name": e.branch.name,
        "reference": e.reference,
        "narration": e.narration,
        "total": _money(e.total),
        "cancel_reason": e.cancel_reason,
        "created_by_name": e.created_by.display_name if e.created_by else "",
        "created_at": e.created_at,
        "submitted_at": e.submitted_at,
        "submitted_by_name": e.submitted_by.display_name if e.submitted_by else "",
    }
    if lines:
        data["lines"] = lines_out(e)
    return data


def _entry(request, pk: int, lock: bool = False) -> JournalEntry:
    rows = JournalEntry.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    e = rows.select_related("company", "branch", "created_by").first()
    if e is None:
        raise NotFound("No such journal entry.")
    return e


def _fresh(e: JournalEntry) -> dict:
    return _out(_entries(e.company).get(pk=e.pk))


def _apply(request, e: JournalEntry):
    serializer = JournalSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = dict(serializer.validated_data)
    _save(e, data)
    if data.get("submit"):
        _owner(request, "submit")
        if refused := attachments.refuse_submit(e, KIND):
            return refused
        _submit(e, request.user)
    return None


# Views -----------------------------------------------------------------------

SEARCHES = {
    "number": ["number", paging.draft_number],
    "date": [paging.date_search("entry_date")],
    "reference": ["reference"],
    "ledgers": ["lines__ledger__name"],
    "narration": ["narration"],
    "total": [paging.amount_search("total")],
    "status": [paging.choice_search("status", JournalEntry.STATUSES)],
}
SORTS = {
    "number": "number",
    "date": "entry_date",
    "reference": "reference",
    "narration": "narration",
    "total": "total",
    "status": "status",
}


def _list_out(rows) -> list[dict]:
    names: dict[int, list[str]] = defaultdict(list)
    for entry_id, name in (
        JournalLine.objects.filter(entry__in=[e.pk for e in rows])
        .order_by("entry_id", "position")
        .values_list("entry_id", "ledger__name")
    ):
        if name not in names[entry_id]:
            names[entry_id].append(name)
    return [{**_out(e, lines=False), "ledgers": ", ".join(names[e.pk])} for e in rows]


class JournalListView(APIView):
    """GET ?view=submitted|draft|cancelled|all&page=. POST makes a draft (with
    "submit": true, the Owner also submits it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = _entries(company)
        view = request.query_params.get("view", "submitted")
        if view in (JournalEntry.DRAFT, JournalEntry.SUBMITTED, JournalEntry.CANCELLED):
            rows = rows.filter(status=view)
        return Response(
            paging.entry_page(
                rows,
                request.query_params,
                lambda shown: _list_out(list(shown)),
                searches=SEARCHES,
                sorts=SORTS,
                then=("-entry_date", "-pk"),
                totals={"total": "total"},
            )
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        e = JournalEntry(company=company, created_by=request.user)
        if refused := _apply(request, e):
            return refused
        return Response(_fresh(e), status=status.HTTP_201_CREATED)


class JournalDetailView(APIView):
    """GET one entry; PATCH a draft (with "submit": true, the Owner submits it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(_fresh(_entry(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        e = _entry(request, pk, lock=True)
        if e.status != JournalEntry.DRAFT:
            raise ValidationError(
                {"detail": "A submitted journal entry cannot be changed. Cancel it instead."}
            )
        if refused := _apply(request, e):
            return refused
        return Response(_fresh(e))


class JournalCancelView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, VIEW)
        e = _entry(request, pk, lock=True)
        if e.status == JournalEntry.DRAFT:
            _check(request, CREATE)  # a draft is dropped by whoever may make one
        else:
            _owner(request, "cancel")
        if e.status == JournalEntry.CANCELLED:
            raise ValidationError({"detail": "This journal entry is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(e, request.user, reason)
        return Response(_fresh(e))


class JournalPostingView(APIView):
    """GET: the "Ledger Posting" section."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        e = _entry(request, pk)
        if e.status != JournalEntry.DRAFT:
            return Response(posting_api.posted(KIND, e.pk))
        rows = [posting_api.ledger_row(g.ledger, g.debit, g.credit) for g in _plan(e)]
        return Response(posting_api.preview(rows))


def _balances(ledgers: list[Ledger], day) -> dict[int, Decimal]:
    sums = dict(
        GLEntry.objects.filter(ledger__in=ledgers, date__lte=day)
        .values("ledger")
        .annotate(n=Sum("debit") - Sum("credit"))
        .values_list("ledger", "n")
    )
    return {x.pk: x.opening_signed + (sums.get(x.pk) or ZERO) for x in ledgers}


class JournalSetupView(APIView):
    """GET: the branches; with ?search=1&q=&ids= the ledgers a line may take
    (core.parties.picked_ledgers: the first 50 found plus those named), each
    with its group, party side, code and balance on ?date= (today when none)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        if request.query_params.get("search") == "1":
            day = _date(request.query_params.get("date")) or timezone.localdate()
            ledgers = list(
                picked_ledgers(ledgers_offered(company), request.query_params)
                .select_related("group", "party")
                .order_by("name")
            )
            balances = _balances(ledgers, day)
            return Response(
                {
                    "ledgers": [
                        {
                            "id": x.pk,
                            "name": x.name,
                            "is_active": x.is_active,
                            "group_name": x.group.name,
                            "party_side": x.party_side,
                            "code": party_code(x),
                            "balance": _money(balances[x.pk]),
                        }
                        for x in ledgers
                    ]
                }
            )
        branches = Branch.objects.filter(company=company).order_by("-is_head_office", "pk")
        return Response({"branches": [{"value": str(b.pk), "label": b.name} for b in branches]})


class JournalBillsView(APIView):
    """GET ?ledger=&date=: the customer's or supplier's open bills, for "Against"."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        raw = request.query_params.get("ledger", "")
        ledger = Ledger.objects.filter(company=company, pk=int(raw) if raw.isdigit() else 0).first()
        if ledger is None:
            raise NotFound("No such ledger.")
        bills = _open_bills(company, ledger, _date(request.query_params.get("date")))
        return Response(
            [{"key": b.key, "label": _bill_label(b), "balance": _money(b.balance)} for b in bills]
        )


class JournalPdfView(APIView):
    """GET (&download=1): the Journal Voucher (posting/journal_pdf.py)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from buying.purchase_prints import _respond
        from posting.journal_pdf import journal_pdf

        _check(request, VIEW)
        e = _entry(request, pk)
        return _respond(journal_pdf(e), e.number, "draft-journal-voucher", request)


def _attachment(request, pk: int) -> attachments.Found:
    user = request.user
    if not (user.is_owner or user.can(VIEW)):
        raise NotFound("No such journal entry.")
    return attachments.Found(_entry(request, pk), user.is_owner or user.can(CREATE))


attachments.register(KIND, _attachment, "Journal Entry")
