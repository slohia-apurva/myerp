"""Bills of entry (Entry > Purchase > Bill of Entry; Sidharth, 2026-12-03/04,
previews mockups/bill-of-entry/1-2): the customs bill of entry for imported
goods, made from a goods receipt in a foreign currency.

Draft   the bill of entry's number, date, port, customs exchange rate and who
        paid the duty (us by ICEGATE challan, or our CHA); one line per
        receipt line cleared, with the assessable value in rupees (starting at
        the value at the customs rate), BCD %, SWS (10% of BCD), other duty
        (anti-dumping, safeguard, cess) and IGST % on assessable + duties. The
        amounts can be corrected to the paise as assessed.
Submit  gives the number (series "bill_of_entry"); posts (voucher
        "bill_of_entry"): Dr the item's stock ledger for the duty on what of
        the receipt is still on hand (its lots are revalued), Dr "Purchase
        Price Difference" for the duty on what is used; Dr "Input IGST"; Cr
        "Customs Duty Payable" (we pay) or the CHA's ledger. No stock moves.
Cancel  reverses it (refused once the revalued stock has been used since).

A receipt line may be cleared over several bills of entry; together they
never clear more than was received. Into-bond and ex-bond come later.
Who may do what: the purchase rights."""

from __future__ import annotations

from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import CANCEL, CREATE, SUBMIT, VIEW, _check, _company, _plain
from buying.invoices import rate_split
from buying.models import BillOfEntry, BillOfEntryLine, GoodsReceipt, GoodsReceiptLine
from core import attachments, numbering, paging
from core.api import Signed
from core.companies import visible_companies
from core.models import Ledger
from posting import accounts, service
from posting import api as posting_api
from posting.service import GLLine, Voucher, money
from tenancy.context import tenant_atomic

KIND = "bill_of_entry"  # the voucher type, the attachments' record type and the series
ZERO = Decimal("0")
SWS_SHARE = Decimal("0.10")  # Social Welfare Surcharge: 10% of BCD


def _text(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _text(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_text(v) for v in value]
    return value


def cleared(rl: GoodsReceiptLine, but: BillOfEntry | None = None) -> Decimal:
    """What of a receipt line submitted bills of entry (and drafts other than
    `but`, so two drafts never clear the same goods) already cleared."""
    rows = BillOfEntryLine.objects.filter(receipt_line=rl).exclude(
        entry__status=BillOfEntry.CANCELLED
    )
    if but is not None and but.pk:
        rows = rows.exclude(entry=but)
    return rows.aggregate(n=Sum("qty"))["n"] or ZERO


def to_clear(rl: GoodsReceiptLine, but: BillOfEntry | None = None) -> Decimal:
    return max(rl.accepted_qty - cleared(rl, but), ZERO)


def _fc_rate(rl: GoodsReceiptLine) -> Decimal:
    ol = rl.order_line
    return ol.taxable / ol.qty if ol.qty else ZERO


# Reading ---------------------------------------------------------------------


def _entries(company):
    return BillOfEntry.objects.filter(company=company).select_related(
        "company", "branch", "supplier", "cha", "created_by", "submitted_by"
    )


def _line_out(e: BillOfEntry, ln: BillOfEntryLine) -> dict:
    rl = ln.receipt_line
    return {
        "id": ln.pk,
        "position": ln.position,
        "receipt_line": rl.pk,
        "receipt": rl.receipt_id,
        "receipt_number": rl.receipt.number,
        "item": ln.item_id,
        "item_name": ln.item.name,
        "item_number": ln.item.item_number,
        "hsn": ln.item.hsn,
        "unit_name": ln.unit.short_name or ln.unit.name,
        "to_clear": _plain(to_clear(rl, e) if e.status == BillOfEntry.DRAFT else ln.qty),
        "qty": _plain(ln.qty),
        "fc_value": ln.fc_value,
        "assessable": ln.assessable,
        "bcd_rate": _plain(ln.bcd_rate),
        "bcd": ln.bcd,
        "sws": ln.sws,
        "other_duty": ln.other_duty,
        "igst_rate": _plain(ln.igst_rate),
        "igst": ln.igst,
        "stock_difference": ln.stock_difference,
        "price_difference": ln.price_difference,
    }


def entry_out(e: BillOfEntry, lines: bool = True) -> dict:
    receipts = list(e.receipts.all())
    data = {
        "id": e.pk,
        "company": e.company_id,
        "number": e.number,
        "status": e.status,
        "status_label": e.get_status_display(),
        "branch": e.branch_id,
        "branch_name": e.branch.name,
        "supplier": e.supplier_id,
        "supplier_name": e.supplier.name,
        "boe_no": e.boe_no,
        "boe_date": e.boe_date,
        "port_code": e.port_code,
        "boe_type": e.boe_type,
        "boe_type_label": e.get_boe_type_display(),
        "currency": e.currency,
        "customs_rate": _plain(e.customs_rate) if e.customs_rate is not None else None,
        "paid_by": e.paid_by,
        "paid_by_label": e.get_paid_by_display(),
        "cha": e.cha_id,
        "cha_name": e.cha.name if e.cha_id else "",
        "challan_no": e.challan_no,
        "challan_date": e.challan_date,
        "notes": e.notes,
        "assessable_total": e.assessable_total,
        "duty_total": e.duty_total,
        "igst_total": e.igst_total,
        "total": e.total,
        "receipts": [{"id": r.pk, "number": r.number} for r in receipts],
        "cancel_reason": e.cancel_reason,
        "created_by_name": e.created_by.display_name if e.created_by else "",
        "created_at": e.created_at,
        "submitted_at": e.submitted_at,
        "submitted_by_name": e.submitted_by.display_name if e.submitted_by else "",
    }
    if lines:
        rows = e.lines.select_related("item", "unit", "receipt_line__receipt")
        data["lines"] = [_line_out(e, ln) for ln in rows]
    return _text(data)


def _fresh(e: BillOfEntry) -> dict:
    return entry_out(_entries(e.company).get(pk=e.pk))


def _draft_from(company, receipt: GoodsReceipt) -> dict:
    """A new bill of entry for what of the receipt is not yet cleared: the
    value at the receipt's rate (the customs rate is typed), the duty rates
    empty, IGST at the order line's rate or the item's."""
    if receipt.currency == "INR":
        raise ValidationError(
            {"detail": "A bill of entry is for an import: this receipt is in rupees."}
        )
    rows = []
    for rl in receipt.lines.select_related("item", "unit", "order_line").order_by("position"):
        left = to_clear(rl)
        if left <= 0 or rl.accepted_qty <= 0:
            continue
        rows.append(
            {
                "receipt_line": rl.pk,
                "receipt": receipt.pk,
                "receipt_number": receipt.number,
                "item": rl.item_id,
                "item_name": rl.item.name,
                "item_number": rl.item.item_number,
                "hsn": rl.item.hsn,
                "unit_name": rl.unit.short_name or rl.unit.name,
                "to_clear": _plain(left),
                "qty": _plain(left),
                "fc_rate": _plain(_fc_rate(rl).quantize(Decimal("0.000001"))),
                "fc_value": str(money(_fc_rate(rl) * left)),
                "bcd_rate": "",
                "other_duty": "0",
                "igst_rate": _plain(_igst_rate(rl)),
            }
        )
    if not rows:
        raise ValidationError(
            {"detail": "Everything on this receipt is already on a bill of entry."}
        )
    return {
        "supplier": receipt.supplier_id,
        "supplier_name": receipt.supplier.name,
        "branch": receipt.branch_id,
        "branch_name": receipt.branch.name,
        "currency": receipt.currency,
        "receipt_rate": _plain(receipt.exchange_rate),
        "lines": rows,
    }


def _igst_rate(rl: GoodsReceiptLine) -> Decimal:
    """The GST rate of the item on the receipt date (an import order carries none)."""
    if rl.order_line.gst_rate:
        return rl.order_line.gst_rate
    found = rl.item.gst_rates.filter(valid_from__lte=rl.receipt.receipt_date).order_by(
        "-valid_from"
    )
    first = found.first()
    return first.rate if first else ZERO


# Saving a draft ----------------------------------------------------------------


class LineSerializer(serializers.Serializer):
    receipt_line = serializers.IntegerField()
    qty = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0"))
    assessable = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True
    )
    bcd_rate = serializers.DecimalField(
        max_digits=6, decimal_places=2, min_value=Decimal("0"), required=False, default=ZERO
    )
    other_duty = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, default=ZERO
    )
    igst_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("100"),
        required=False, default=ZERO,
    )  # fmt: skip
    # Amounts as assessed, when they differ from the worked-out ones by paise.
    bcd = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True
    )
    sws = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True
    )
    igst = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True
    )


class EntrySerializer(serializers.Serializer):
    supplier = serializers.IntegerField()
    branch = serializers.IntegerField()
    boe_no = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    boe_date = serializers.DateField(required=False, allow_null=True)
    port_code = serializers.CharField(max_length=10, required=False, allow_blank=True, default="")
    boe_type = serializers.ChoiceField(choices=BillOfEntry.TYPES, default=BillOfEntry.HOME)
    customs_rate = serializers.DecimalField(
        max_digits=18, decimal_places=9, min_value=Decimal("0"), required=False, allow_null=True
    )
    paid_by = serializers.ChoiceField(choices=BillOfEntry.PAID_BY, default=BillOfEntry.US)
    cha = serializers.IntegerField(required=False, allow_null=True)
    challan_no = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    challan_date = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    lines = LineSerializer(many=True, required=False, default=list)
    submit = serializers.BooleanField(required=False, default=False)


def duties(assessable: Decimal, bcd_rate: Decimal, other: Decimal, igst_rate: Decimal, given: dict):
    """(BCD, SWS, IGST): worked out, unless the amount as assessed is given."""
    bcd = given.get("bcd")
    if bcd is None:
        bcd = money(assessable * bcd_rate / 100)
    sws = given.get("sws")
    if sws is None:
        sws = money(bcd * SWS_SHARE)
    igst = given.get("igst")
    if igst is None:
        igst = money((assessable + bcd + sws + other) * igst_rate / 100)
    return bcd, sws, igst


def _save(e: BillOfEntry, data: dict) -> None:
    company = e.company
    supplier = Ledger.objects.filter(
        pk=data["supplier"], company=company, party_side="supplier", party__isnull=False
    ).first()
    if supplier is None:
        raise ValidationError({"supplier": ["Pick a supplier of this company."]})
    branch = company.branches.filter(pk=data["branch"]).first()
    if branch is None:
        raise ValidationError({"branch": ["Pick a branch of this company."]})
    cha = None
    if data["paid_by"] == BillOfEntry.CHA:
        if data.get("cha"):
            cha = Ledger.objects.filter(pk=data["cha"], company=company, is_active=True).first()
            if cha is None:
                raise ValidationError({"cha": ["Pick the CHA's ledger from the list."]})
    rate = data.get("customs_rate")
    rows, errors, seen, currency = [], [], set(), None
    for n, line in enumerate(data.get("lines") or [], start=1):
        rl = (
            GoodsReceiptLine.objects.select_related("receipt", "item", "unit", "order_line")
            .filter(
                pk=line["receipt_line"],
                receipt__company=company,
                receipt__status=GoodsReceipt.SUBMITTED,
            )
            .exclude(receipt__currency="INR")
            .first()
        )
        if rl is None:
            errors.append(f"Line {n}: pick a line of a submitted import goods receipt.")
            continue
        if rl.receipt.supplier_id != supplier.pk or rl.receipt.branch_id != branch.pk:
            errors.append(f"Line {n}: {rl.receipt.number} is of another supplier or branch.")
            continue
        if rl.pk in seen:
            errors.append(f"Line {n}: {rl.item.name} of {rl.receipt.number} is there twice.")
            continue
        seen.add(rl.pk)
        currency = currency or rl.receipt.currency
        if line["qty"] <= 0:
            errors.append(f"Line {n}: give the quantity cleared.")
            continue
        left = to_clear(rl, e)
        if line["qty"] > left:
            errors.append(
                f"Line {n}: only {_plain(left)} {rl.unit.short_name} of {rl.item.name} on "
                f"{rl.receipt.number} is still to be cleared."
            )
            continue
        fc_value = money(_fc_rate(rl) * line["qty"])
        assessable = line.get("assessable")
        if assessable is None:
            assessable = money(fc_value * rate) if rate else ZERO
        bcd, sws, igst = duties(
            assessable, line["bcd_rate"], line["other_duty"], line["igst_rate"], line
        )
        rows.append(
            BillOfEntryLine(
                position=n,
                receipt_line=rl,
                item=rl.item,
                unit=rl.unit,
                qty=line["qty"],
                fc_value=fc_value,
                assessable=assessable,
                bcd_rate=line["bcd_rate"],
                bcd=bcd,
                sws=sws,
                other_duty=line["other_duty"],
                igst_rate=line["igst_rate"],
                igst=igst,
            )
        )
    if errors:
        raise ValidationError({"lines": errors})

    e.supplier, e.branch, e.cha = supplier, branch, cha
    e.boe_no = data.get("boe_no", "").strip()
    e.boe_date = data.get("boe_date")
    e.port_code = data.get("port_code", "").strip().upper()
    e.boe_type = data["boe_type"]
    e.currency = currency or e.currency
    e.customs_rate = rate
    e.paid_by = data["paid_by"]
    e.challan_no = data.get("challan_no", "").strip()
    e.challan_date = data.get("challan_date")
    e.notes = data.get("notes", "").strip()
    _same_boe(e, drafts=True)
    e.assessable_total = sum((r.assessable for r in rows), ZERO)
    e.duty_total = sum((r.duty for r in rows), ZERO)
    e.igst_total = sum((r.igst for r in rows), ZERO)
    e.total = e.duty_total + e.igst_total
    e.save()
    e.lines.all().delete()
    for r in rows:
        r.entry = e
    BillOfEntryLine.objects.bulk_create(rows)
    e.receipts.set({r.receipt_line.receipt_id for r in rows})


def _same_boe(e: BillOfEntry, drafts: bool = False) -> None:
    """A bill of entry number is entered once per port and date (customs
    number them per port)."""
    if not e.boe_no:
        return
    statuses = [BillOfEntry.SUBMITTED] + ([BillOfEntry.DRAFT] if drafts else [])
    clash = (
        BillOfEntry.objects.filter(
            company_id=e.company_id,
            boe_no__iexact=e.boe_no,
            port_code__iexact=e.port_code,
            status__in=statuses,
        )
        .exclude(pk=e.pk)
        .first()
    )
    if clash is not None:
        where = f"as {clash.number}" if clash.number else "in a saved draft"
        raise ValidationError(
            {
                "boe_no": [
                    f"Bill of entry {e.boe_no} of port {e.port_code or '?'} "
                    f"is already entered {where}."
                ]
            }
        )


# Posting ---------------------------------------------------------------------


def _plan(e: BillOfEntry, preview: bool = False):
    """The GL lines and lot revaluations Submit posts, and each line's split."""
    company = e.company
    lines = list(e.lines.select_related("item", "receipt_line__receipt"))
    gl: list[GLLine] = []
    revalue = []
    per_line = {}
    stock_by_ledger: dict[int, list] = {}
    used = ZERO
    for ln in lines:
        on_hand, rest, rv = rate_split(ln, ln.qty, ln.duty) if ln.duty else (ZERO, ZERO, [])
        revalue += rv
        used += rest
        per_line[ln.pk] = (on_hand, rest)
        if on_hand:
            led = accounts.stock_ledger(company, ln.item)
            stock_by_ledger.setdefault(led.pk, [led, ZERO])[1] += on_hand

    def ledger(code):
        if preview:
            found = Ledger.objects.filter(company=company, system_code=code).first()
            return found or Ledger(company=company, name=accounts.SYSTEM_LEDGERS[code][0])
        return accounts.system_ledger(company, code)

    what = f"Bill of entry {e.boe_no}".strip()
    for led, value in stock_by_ledger.values():
        gl.append(GLLine(led, debit=value, remarks=f"{what}: customs duty on stock on hand"))
    if used:
        gl.append(
            GLLine(
                ledger(accounts.PRICE_DIFFERENCE),
                debit=used,
                remarks=f"{what}: customs duty on goods already used",
            )
        )
    if e.igst_total:
        gl.append(
            GLLine(
                ledger(accounts.INPUT_IGST), debit=e.igst_total, remarks=f"{what}: IGST on import"
            )
        )
    if e.paid_by == BillOfEntry.CHA and e.cha_id:
        payee = e.cha
    else:
        payee = ledger(accounts.CUSTOMS_DUTY_PAYABLE)
    gl.append(
        GLLine(
            payee,
            credit=e.total,
            remarks=f"{what} of {e.boe_date:%d-%m-%Y}" if e.boe_date else what,
        )
    )
    return gl, revalue, per_line


def refused(e: BillOfEntry, user) -> Response | None:
    if found := attachments.refuse_submit(e, KIND):
        return found
    return None


def _submit(e: BillOfEntry, user) -> None:
    attachments.require_file(e, KIND)
    errors = {}
    if not e.boe_no:
        errors["boe_no"] = ["Give the bill of entry number."]
    if e.boe_date is None:
        errors["boe_date"] = ["Give the bill of entry date."]
    if not e.port_code:
        errors["port_code"] = ["Give the port code (e.g. INCCU1)."]
    if not e.customs_rate:
        errors["customs_rate"] = [f"Give the customs exchange rate: rupees per {e.currency}."]
    if e.paid_by == BillOfEntry.CHA and not e.cha_id:
        errors["cha"] = ["Pick the CHA who paid the duty."]
    lines = list(e.lines.select_related("receipt_line", "item"))
    if not lines:
        errors["lines"] = ["Add the goods cleared."]
    elif not e.total:
        errors["lines"] = ["Give the duties: nothing is paid on this bill of entry."]
    if errors:
        raise ValidationError(errors)
    _same_boe(e)
    for ln in lines:
        rl = GoodsReceiptLine.objects.select_for_update().get(pk=ln.receipt_line_id)
        if ln.qty > to_clear(rl, e):
            raise ValidationError(
                {
                    "lines": [
                        f"{ln.item.name}: only {_plain(to_clear(rl, e))} is still to be cleared."
                    ]
                }
            )
    stock_needs = [(ln.position, ln.item) for ln in lines]
    accounts.require_accounts(e.company, user, stock_needs, needs=(accounts.STOCK,))
    e.number = numbering.next_document_number(e.company, KIND, e.boe_date, e.branch)
    e.save(update_fields=["number"])
    gl, revalue, per_line = _plan(e)
    service.post(
        Voucher(e.company, e.branch, e.boe_date, KIND, e.pk, e.number, user),
        gl=gl,
        revalue=revalue,
    )
    for ln in lines:
        ln.stock_difference, ln.price_difference = per_line[ln.pk]
        ln.save(update_fields=["stock_difference", "price_difference"])
    e.status = BillOfEntry.SUBMITTED
    e.submitted_at = timezone.now()
    e.submitted_by = user
    e.save()


def _cancel(e: BillOfEntry, user, reason: str) -> None:
    if e.status == BillOfEntry.SUBMITTED:
        service.cancel(KIND, e.pk, user)
    e.status = BillOfEntry.CANCELLED
    e.cancel_reason = reason[:200]
    e.save()


def ledger_posting(e: BillOfEntry) -> dict:
    if e.status != BillOfEntry.DRAFT:
        return posting_api.posted(KIND, e.pk)
    if not e.lines.exists():
        return posting_api.preview([])
    try:
        gl, _, _ = _plan(e, preview=True)
    except ValidationError:
        return posting_api.preview([], "Set the item's stock ledger to see the entries. ")
    by: dict = {}
    for g in gl:
        key = g.ledger.pk or g.ledger.name
        row = by.setdefault(key, [g.ledger, ZERO, ZERO])
        row[1] += g.debit
        row[2] += g.credit
    rows = [
        posting_api.ledger_row(led, d, c)
        if led.pk
        else posting_api.ledger_row(None, d, c, missing=f"{led.name} (made on Submit)")
        for led, d, c in by.values()
    ]
    return posting_api.preview(rows, "The duty on stock on hand is worked out again on Submit. ")


# Views -----------------------------------------------------------------------


def _entry(request, pk: int, lock: bool = False) -> BillOfEntry:
    rows = BillOfEntry.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    e = rows.select_related("company", "branch", "supplier", "cha").first()
    if e is None or "purchase" not in e.company.modules:
        raise NotFound("No such bill of entry.")
    return e


SEARCHES = {
    "number": ["number", paging.draft_number],
    "boe_no": ["boe_no"],
    "date": [paging.date_search("boe_date")],
    "port": ["port_code"],
    "supplier": ["supplier__name"],
    "receipts": ["receipts__number"],
    "duty": [paging.amount_search("duty_total")],
    "igst": [paging.amount_search("igst_total")],
    "total": [paging.amount_search("total")],
    "status": [paging.choice_search("status", BillOfEntry.STATUSES)],
}
SORTS = {
    "number": "number",
    "boe_no": "boe_no",
    "date": "boe_date",
    "port": "port_code",
    "supplier": "supplier__name",
    "duty": "duty_total",
    "igst": "igst_total",
    "total": "total",
    "status": "status",
}


class ListView(APIView):
    """GET ?view=draft|submitted|cancelled|all&page=N. POST: a new draft
    (with "submit": true, submitted at once)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = _entries(company).prefetch_related("receipts")
        view = request.query_params.get("view", "all")
        if view in dict(BillOfEntry.STATUSES):
            rows = rows.filter(status=view)
        if receipt := request.query_params.get("receipt"):
            rows = rows.filter(receipts=receipt) if receipt.isdigit() else rows.none()
        return Response(
            paging.entry_page(
                rows,
                request.query_params,
                lambda shown: [entry_out(e, lines=False) for e in shown],
                searches=SEARCHES,
                sorts=SORTS,
                then=("-boe_date", "-pk"),
                totals={"duty": "duty_total", "igst": "igst_total", "total": "total"},
                searched_many=bool(request.query_params.get("receipts")),
            )
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        serializer = EntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        e = BillOfEntry(company=company, created_by=request.user)
        _save(e, data)
        if data.get("submit"):
            _check(request, SUBMIT)
            if answer := refused(e, request.user):
                return answer
            _submit(e, request.user)
        return Response(_fresh(e), status=status.HTTP_201_CREATED)


class DetailView(APIView):
    """GET one bill of entry; PATCH a draft (with "submit": true, also submit it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(_fresh(_entry(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        e = _entry(request, pk, lock=True)
        if e.status != BillOfEntry.DRAFT:
            raise ValidationError(
                {
                    "detail": "A submitted bill of entry cannot be changed. "
                    "Cancel it and make a new one."
                }
            )
        serializer = EntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        _save(e, data)
        if data.get("submit"):
            _check(request, SUBMIT)
            if answer := refused(e, request.user):
                return answer
            _submit(e, request.user)
        return Response(_fresh(e))


class CancelView(APIView):
    """POST {reason}: a draft is set aside; a submitted one is reversed."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CANCEL)
        e = _entry(request, pk, lock=True)
        if e.status == BillOfEntry.CANCELLED:
            raise ValidationError({"detail": "This bill of entry is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(e, request.user, reason)
        return Response(_fresh(e))


class PostingView(APIView):
    """GET: the "Ledger Posting" section."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(ledger_posting(_entry(request, pk)))


class DraftFromView(APIView):
    """GET ?receipt=ID: a new bill of entry's form filled from an import receipt."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rid = request.query_params.get("receipt", "")
        r = (
            GoodsReceipt.objects.filter(pk=int(rid), company=company, status=GoodsReceipt.SUBMITTED)
            .select_related("supplier", "branch")
            .first()
            if rid.isdigit()
            else None
        )
        if r is None:
            raise ValidationError(
                {"detail": "Open a bill of entry from a submitted goods receipt."}
            )
        return Response(_text(_draft_from(company, r)))


class SetupView(APIView):
    """GET: the ledgers a CHA may be (suppliers of the company)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        chas = Ledger.objects.filter(
            company=company, is_active=True, party_side="supplier", party__isnull=False
        ).order_by("name")
        q = request.query_params.get("q", "").strip()
        ids = [int(x) for x in request.query_params.get("ids", "").split(",") if x.isdigit()]
        found = chas.filter(Q(name__icontains=q)) if q else chas
        rows = list(found[:50]) + list(chas.filter(pk__in=ids))
        return Response(
            {"chas": [{"id": x.pk, "name": x.name} for x in {r.pk: r for r in rows}.values()]}
        )


class PdfView(APIView):
    """GET (&download=1): the bill of entry as entered, with its duties."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from core import printout

        _check(request, VIEW)
        e = _entry(request, pk)
        data = _fresh(e)
        scope = " · ".join(
            x
            for x in [
                data["supplier_name"],
                f"BE {data['boe_no']}" if data["boe_no"] else "",
                data["boe_date"].strftime("%d-%m-%Y") if data["boe_date"] else "",
                data["port_code"],
                f"Customs rate {data['customs_rate']}" if data["customs_rate"] else "",
                data["paid_by_label"] + (f" ({data['cha_name']})" if data["cha_name"] else ""),
            ]
            if x
        )
        rows = [
            [
                str(ln["position"]),
                f"{ln['item_name']} · CTH {ln['hsn']}",
                f"{ln['qty']} {ln['unit_name']}",
                ln["fc_value"],
                ln["assessable"],
                ln["bcd"],
                ln["sws"],
                ln["other_duty"],
                ln["igst"],
            ]
            for ln in data["lines"]
        ]
        rows.append(
            [
                "",
                "Total",
                "",
                "",
                data["assessable_total"],
                "",
                "",
                data["duty_total"],
                data["igst_total"],
            ]
        )
        sheet = {
            "title": "",
            "columns": [
                "#", "Item", "Qty", f"Value {data['currency']}", "Assessable ₹", "BCD ₹", "SWS ₹",
                "Other ₹", "IGST ₹",
            ],
            "rows": rows,
        }  # fmt: skip
        title = f"Bill of Entry {data['number'] or 'Draft'}"
        response = printout.pdf_response(title, scope, [sheet], data["number"] or KIND)
        if request.query_params.get("download") != "1":
            response["Content-Disposition"] = response["Content-Disposition"].replace(
                "attachment", "inline"
            )
        return response


def receipt_cleared(r: GoodsReceipt) -> str:
    """Why a receipt cannot be cancelled: the bills of entry against it."""
    return ", ".join(
        BillOfEntry.objects.filter(receipts=r, status=BillOfEntry.SUBMITTED)
        .values_list("number", flat=True)
        .distinct()
    )
