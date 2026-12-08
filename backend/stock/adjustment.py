"""Stock Adjustment (Entry > Stock > Stock Adjustment): our own goods counted
more or less than the books show, a physical count, a bag found or lost, a
wrong entry put right (Sidharth, 2026-12-08, preview
mockups/stock-adjustment/2-stock-adjustment-gains-and-shortages-preview.png).

Draft   one store (branch) per entry; each line is one batch in one bin or
        area, in the item's stock unit, a Gain or a Shortage. A gain has its own
        rate (filled from the batch's own cost, else the item's latest cost in
        the store; the Owner may change it) and may name a new batch. A
        shortage names a batch that is there; its cost is shown at today's lots.
Submit  gives the number (series "stock_adjustment") and posts the lines
        (voucher "stock_adjustment") on the entry's date: a gain comes in as a
        FIFO lot at its rate, a shortage goes out at the batch's own cost, then
        FIFO (posting/service._lot_order). In the books, per stock ledger, gains
        less shortages: Dr the item group's Stock Ledger, Cr the company's
        "Stock Adjustment" ledger (the other way for a net shortage).
Cancel  a draft is set aside; a submitted one reverses the goods and the books,
        refused while gained goods have been used since.

Only our own goods: "Customer Provided" items are refused (their quantity is
set on Stock Receipt). Only an Owner may make, submit or cancel an adjustment
(Sidharth, 2026-12-01: "critical entries ... with admin only"); anyone with
stock.view may see it."""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _plain
from core import attachments, numbering, paging
from core.api import Signed
from core.companies import visible_companies
from core.items import picked
from core.models import Batch, Item, Ledger, WarehouseLocation
from posting import accounts, service
from posting import api as posting_api
from posting.models import StockLot
from posting.service import GLLine, StockLine, Voucher, money
from stock.customer import customer_goods
from stock.models import StockAdjustment, StockAdjustmentLine
from stock.opening import _new_batch, _places
from stock.transfers import _branch, _company, _unit_name, may
from tenancy.context import tenant_atomic

KIND = "stock_adjustment"  # the voucher type, the attachments' record type and the series
ZERO = Decimal("0")
RATE = Decimal("0.000001")
MAX_LINES = 500
GAIN, SHORT = StockAdjustmentLine.GAIN, StockAdjustmentLine.SHORT
OWNER_ONLY = "Only an Owner can make, submit or cancel a stock adjustment."
# Offered in the Reason box; any other words may be typed.
REASONS = ["Physical Count", "Found in Store", "Damaged", "Wrong Entry Put Right"]


def _see(request) -> None:
    if not may(request.user, "view"):
        raise PermissionDenied("Your role may not see stock entries.")


def _owner(request) -> None:
    if not request.user.is_owner:
        raise PermissionDenied(OWNER_ONLY)


# Rates and quantities --------------------------------------------------------------


def in_books(item: Item, place: WarehouseLocation, batch: Batch | None, on) -> Decimal:
    """What the bin holds of this item and batch on the day (our own goods)."""
    held, _, _ = service.available(item, place, batch, on)
    return held


def gain_rate(company, branch, item: Item, batch: Batch | None) -> tuple[Decimal | None, str]:
    """The rate of a gain (Sidharth, 2026-12-08). An existing batch: its own
    cost, the rate it came in at (in this store, else in any store of the
    company). A new batch: the cost of the item's last batch, as a start the
    Owner may change. An item without batches: its latest cost in this store.
    None when nothing has come in to go by."""
    lots = StockLot.objects.filter(company=company, item=item).order_by("-date", "-id")
    if batch is not None:
        lot = lots.filter(move__batch=batch, branch=branch).first() or (
            lots.filter(move__batch=batch).first()
        )
        return (lot.rate, "batch's own cost") if lot else (None, "")
    if item.batch_tracked:
        lot = lots.exclude(move__batch=None).first()
        return (lot.rate, "last batch's cost") if lot else (None, "")
    lot = lots.filter(branch=branch).first()
    return (lot.rate, "latest cost in store") if lot else (None, "")


def rate_fixed(item: Item, batch: Batch | None, rate: Decimal | None) -> bool:
    """A gain's rate is taken as it is (greyed out) when it comes from the stock
    itself: an existing batch's own cost, or an unbatched item's latest cost.
    Only a new batch's rate (or one with nothing to go by) is typed."""
    return rate is not None and (batch is not None or not item.batch_tracked)


def short_cost(e: StockAdjustment, ln: StockAdjustmentLine) -> Decimal:
    """What a draft shortage will cost: its quantity at the lots the posting
    engine would take today (this batch in this bin, then this batch, then
    FIFO). The exact cost is fixed on Submit."""
    probe = StockLine(ln.item, ln.location, -ln.qty, batch=ln.batch)
    lots = list(
        StockLot.objects.filter(
            company=e.company,
            branch=e.branch,
            item=ln.item,
            qty_left__gt=0,
            date__lte=e.entry_date,
        ).select_related("move")
    )
    lots.sort(key=lambda lot: (service._lot_order(lot, probe), lot.date, lot.pk))
    need, total = ln.qty, ZERO
    for lot in lots:
        if need <= 0:
            break
        take = min(need, lot.qty_left)
        total += lot.value_left if take == lot.qty_left else money(take * lot.rate)
        need -= take
    return total


# Reading ---------------------------------------------------------------------


def _entries(company):
    return StockAdjustment.objects.filter(company=company).select_related(
        "company", "branch", "created_by", "submitted_by"
    )


def _line_out(e: StockAdjustment, ln: StockAdjustmentLine) -> dict:
    return {
        "id": ln.pk,
        "position": ln.position,
        "direction": ln.direction,
        "item": ln.item_id,
        "item_name": ln.item.name,
        "item_number": ln.item.item_number,
        "hsn": ln.item.hsn,
        "batch_tracked": ln.item.batch_tracked,
        "unit_name": _unit_name(ln.item.stock_unit),
        "location": ln.location_id,
        "location_name": ln.location.name,
        "batch": ln.batch_id,
        "batch_number": ln.batch.number if ln.batch else ln.batch_number,
        "new_batch": ln.batch_id is None and bool(ln.batch_number),
        "mfg_date": ln.batch.mfg_date if ln.batch else ln.mfg_date,
        "expiry_date": ln.batch.expiry_date if ln.batch else ln.expiry_date,
        "in_books": _plain(in_books(ln.item, ln.location, ln.batch, e.entry_date))
        if e.status == StockAdjustment.DRAFT and (ln.batch or not ln.item.batch_tracked)
        else None,
        "qty": _plain(ln.qty),
        "rate": _plain(ln.rate),
        "amount": str(ln.amount),
    }


def entry_out(e: StockAdjustment, lines: bool = True) -> dict:
    data = {
        "id": e.pk,
        "company": e.company_id,
        "number": e.number,
        "status": e.status,
        "status_label": e.get_status_display(),
        "branch": e.branch_id,
        "branch_name": e.branch.name,
        "entry_date": e.entry_date,
        "reason": e.reason,
        "notes": e.notes,
        "value": str(e.value),
        "cancel_reason": e.cancel_reason,
        "created_by_name": e.created_by.display_name if e.created_by else "",
        "created_at": e.created_at,
        "submitted_at": e.submitted_at,
        "submitted_by_name": e.submitted_by.display_name if e.submitted_by else "",
    }
    if lines:
        rows = e.lines.select_related("item__stock_unit", "location", "batch").order_by(
            "position", "id"
        )
        data["lines"] = [_line_out(e, ln) for ln in rows]
        data["gain"] = str(sum((ln.amount for ln in rows if ln.direction == GAIN), ZERO))
        data["short"] = str(sum((ln.amount for ln in rows if ln.direction == SHORT), ZERO))
    else:
        data["line_count"] = getattr(e, "line_count", None)
    return data


def _fresh(e: StockAdjustment) -> dict:
    return entry_out(_entries(e.company).get(pk=e.pk))


# Saving a draft ----------------------------------------------------------------


class LineSerializer(serializers.Serializer):
    direction = serializers.ChoiceField(choices=[GAIN, SHORT], default=GAIN)
    item = serializers.IntegerField()
    location = serializers.IntegerField(required=False, allow_null=True)
    batch = serializers.IntegerField(required=False, allow_null=True)
    batch_number = serializers.CharField(
        max_length=60, required=False, allow_blank=True, default=""
    )
    mfg_date = serializers.DateField(required=False, allow_null=True)
    expiry_date = serializers.DateField(required=False, allow_null=True)
    qty = serializers.DecimalField(max_digits=18, decimal_places=6)
    rate = serializers.DecimalField(
        max_digits=18, decimal_places=6, required=False, allow_null=True
    )


class EntrySerializer(serializers.Serializer):
    branch = serializers.IntegerField()
    entry_date = serializers.DateField()
    reason = serializers.CharField(max_length=200, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    lines = LineSerializer(many=True)
    submit = serializers.BooleanField(required=False, default=False)


def check_line(
    k: int, row: dict, places: dict, e: StockAdjustment
) -> tuple[list[str], dict | None]:
    """The checks for one line. Returns its errors, or the fields to save."""
    errors, on = [], e.entry_date
    item = Item.objects.filter(pk=row.get("item") or 0, is_active=True).first()
    if item is None:
        return [f"Line {k}: pick an item from the list."], None
    if not item.maintain_stock:
        return [f"Line {k}: {item.name} does not keep stock."], None
    if customer_goods(item):
        return [
            f"Line {k}: {item.name} is a customer's own goods; its quantity is set on "
            "Stock Receipt or Stock Delivery."
        ], None
    short = row.get("direction") == SHORT
    place = places.get(row.get("location") or 0)
    if place is None:
        errors.append(f"Line {k}: pick the bin or area of {item.name} in this store.")
    qty = row.get("qty")
    if qty is None or qty <= 0:
        errors.append(f"Line {k}: give the quantity of {item.name}.")
    batch, number = None, (row.get("batch_number") or "").strip()
    if item.batch_tracked:
        if row.get("batch"):
            batch = Batch.objects.filter(pk=row["batch"], item=item).first()
            if batch is None:
                errors.append(f"Line {k}: pick a batch of {item.name}.")
        elif number:
            batch = Batch.objects.filter(item=item, number__iexact=number).first()
            if batch is None and short:
                errors.append(f"Line {k}: a shortage is taken from a batch that is there.")
        else:
            errors.append(f"Line {k}: {item.name} keeps batches: give the Batch No.")
    elif row.get("batch") or number:
        errors.append(f"Line {k}: {item.name} does not keep batches: leave Batch No blank.")
    mfg, expiry = row.get("mfg_date"), row.get("expiry_date")
    if batch is None and mfg and expiry and expiry < mfg:
        errors.append(f"Line {k}: the Expiry Date of {item.name} is before its Mfg Date.")
    rate = row.get("rate")
    if short:
        rate = ZERO  # its cost comes from the stock itself
        if place is not None and qty and qty > 0 and (batch or not item.batch_tracked):
            held, can, _ = service.available(item, place, batch, on)
            if can < qty:
                where = place.name + (f", batch {batch.number}" if batch else "")
                errors.append(
                    f"Line {k}: only {_plain(max(can, ZERO))} of {item.name} can leave "
                    f"{where} on {on:%d-%m-%Y}; {_plain(qty)} is short."
                )
    else:
        found, _ = gain_rate(e.company, e.branch, item, batch)
        if rate_fixed(item, batch, found):
            rate = found  # the stock's own cost, never typed over
        elif rate is None or rate < 0:
            errors.append(f"Line {k}: give the rate of {item.name}.")
    if errors:
        return errors, None
    return [], {
        "direction": SHORT if short else GAIN,
        "item": item,
        "location": place,
        "batch": batch,
        "batch_number": "" if batch else number,
        "mfg_date": None if batch or short else mfg,
        "expiry_date": None if batch or short else expiry,
        "qty": qty,
        "rate": rate,
        "amount": ZERO if short else money(qty * rate),
    }


def _save(e: StockAdjustment, data: dict) -> None:
    company = e.company
    e.branch = _branch(company, data["branch"], "branch")
    e.entry_date = data["entry_date"]
    e.reason = data["reason"].strip()
    e.notes = data.get("notes", "").strip()
    errors, rows = [], []
    if not e.reason:
        errors.append("Give the reason for the adjustment.")
    if company.books_start and e.entry_date < company.books_start:
        errors.append(
            f"The date is before the books begin ({company.books_start:%d-%m-%Y}): "
            "use Opening Stock for that."
        )
    if not data["lines"]:
        errors.append("Add at least one line.")
    if len(data["lines"]) > MAX_LINES:
        errors.append(f"One entry takes at most {MAX_LINES} lines; make another for the rest.")
    places = _places(e.branch)
    for k, row in enumerate(data["lines"][:MAX_LINES], start=1):
        found, fields = check_line(k, row, places, e)
        errors += found
        if fields:
            rows.append((k, fields))
    if errors:
        raise ValidationError({"lines": errors[:50]})
    e.save()
    e.lines.all().delete()
    made = StockAdjustmentLine.objects.bulk_create(
        [StockAdjustmentLine(entry=e, position=k, **fields) for k, fields in rows]
    )
    for ln in made:
        if ln.direction == SHORT:
            ln.amount = short_cost(e, ln)
            ln.rate = (ln.amount / ln.qty).quantize(RATE)
    StockAdjustmentLine.objects.bulk_update(
        [x for x in made if x.direction == SHORT], ["amount", "rate"]
    )
    e.value = sum((x.amount if x.direction == GAIN else -x.amount for x in made), ZERO)
    e.save(update_fields=["value"])


# Submit and Cancel -------------------------------------------------------------


def _lines(e: StockAdjustment) -> list[StockAdjustmentLine]:
    return list(e.lines.select_related("item__item_group", "item__stock_unit", "location", "batch"))


def _stock_needs(lines) -> list[tuple[int, Item]]:
    return [(ln.position, ln.item) for ln in lines]


def refused(e: StockAdjustment, user) -> Response | None:
    """Submit's ledger check, answered without raising so a draft just saved is kept."""
    if found := accounts.accounts_refusal(
        e.company, user, _stock_needs(_lines(e)), needs=(accounts.STOCK,)
    ):
        return Response({**found, "id": e.pk}, status=400)
    return None


def _submit(e: StockAdjustment, user) -> None:
    attachments.require_file(e, KIND)
    lines = _lines(e)
    if not lines:
        raise ValidationError({"detail": "Add at least one line."})
    accounts.require_accounts(e.company, user, _stock_needs(lines), needs=(accounts.STOCK,))
    e.number = numbering.next_document_number(e.company, KIND, e.entry_date, e.branch)
    stock = []
    for ln in lines:
        if ln.direction == GAIN and ln.item.batch_tracked and ln.batch_id is None:
            ln.batch = _new_batch(ln)
            ln.batch_number, ln.mfg_date, ln.expiry_date = "", None, None
            ln.save(update_fields=["batch", "batch_number", "mfg_date", "expiry_date"])
        if ln.direction == GAIN:
            stock.append(
                StockLine(ln.item, ln.location, ln.qty, ln.rate, batch=ln.batch, value=ln.amount)
            )
        else:
            stock.append(StockLine(ln.item, ln.location, -ln.qty, batch=ln.batch))
    note = f"Stock adjustment {e.number}: {e.reason}"

    def gl(values):
        net: dict[int, Decimal] = defaultdict(lambda: ZERO)
        ledgers = {}
        for ln, value in zip(lines, values, strict=True):
            led = accounts.stock_ledger(e.company, ln.item)
            ledgers[led.pk] = led
            net[led.pk] += value  # signed: + in, - out
        total = sum(net.values(), ZERO)
        adj = accounts.system_ledger(e.company, accounts.STOCK_ADJUSTMENT)
        out = [
            GLLine(ledgers[k], debit=v, remarks=note)
            if v > 0
            else GLLine(ledgers[k], credit=-v, remarks=note)
            for k, v in net.items()
            if v
        ]
        if total > 0:
            out.append(GLLine(adj, credit=total, remarks=note))
        elif total < 0:
            out.append(GLLine(adj, debit=-total, remarks=note))
        return out

    posted = service.post(
        Voucher(e.company, e.branch, e.entry_date, KIND, e.pk, e.number, user), stock, gl=gl
    )
    for ln, value in zip(lines, posted.stock_values, strict=True):
        if ln.direction == SHORT:
            ln.amount = -value
            ln.rate = (ln.amount / ln.qty).quantize(RATE)
            ln.save(update_fields=["amount", "rate"])
    e.value = sum((v for v in posted.stock_values), ZERO)
    e.status = StockAdjustment.SUBMITTED
    e.submitted_at = timezone.now()
    e.submitted_by = user
    e.save()


def _cancel(e: StockAdjustment, user, reason: str) -> None:
    if e.status == StockAdjustment.SUBMITTED:
        service.cancel(KIND, e.pk, user)
    e.status = StockAdjustment.CANCELLED
    e.cancel_reason = reason[:200]
    e.save()


# The "Ledger Posting" section ---------------------------------------------------


def ledger_posting(e: StockAdjustment) -> dict:
    if e.status != StockAdjustment.DRAFT:
        return posting_api.posted(KIND, e.pk)
    net: dict = defaultdict(lambda: ZERO)
    names: dict = {}
    for ln in _lines(e):
        value = ln.amount if ln.direction == GAIN else -ln.amount
        try:
            led = accounts.stock_ledger(e.company, ln.item)
            key = led.pk
            names[key] = led
        except ValidationError:
            group = accounts.main_group(ln.item)
            key = f"s{group.pk if group else ln.position}"
            names[key] = f"Stock Ledger of {group} not set"
        net[key] += value

    def row(key, debit=ZERO, credit=ZERO):
        x = names[key]
        if isinstance(x, Ledger):
            return posting_api.ledger_row(x, debit, credit)
        return posting_api.ledger_row(None, debit, credit, missing=x)

    rows = [row(k, debit=v) if v > 0 else row(k, credit=-v) for k, v in net.items() if v]
    total = sum(net.values(), ZERO)
    adj = Ledger.objects.filter(company=e.company, system_code=accounts.STOCK_ADJUSTMENT).first()
    if total:
        debit, credit = (ZERO, total) if total > 0 else (-total, ZERO)
        if adj is not None:
            rows.append(posting_api.ledger_row(adj, debit, credit))
        else:  # the company's system ledger, made on Submit
            made = posting_api.ledger_row(None, debit, credit, missing="Stock Adjustment")
            rows.append({**made, "missing": False})
    rows.sort(key=lambda r: r["debit"] == "0.00")
    note = (
        "Shortages at today's cost; the exact cost is fixed on Submit. "
        if any(ln.direction == SHORT for ln in _lines(e))
        else ""
    )
    return posting_api.preview(rows, note)


# Views -----------------------------------------------------------------------


def _entry(request, pk: int, lock: bool = False) -> StockAdjustment:
    rows = StockAdjustment.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    e = rows.select_related("company", "branch__company").first()
    if e is None or "stock" not in e.company.modules:
        raise NotFound("No such stock adjustment.")
    return e


SEARCHES = {
    "number": ["number", paging.draft_number],
    "branch": ["branch__name"],
    "reason": ["reason", "notes"],
    "value": [paging.amount_search("value")],
    "status": [paging.choice_search("status", StockAdjustment.STATUSES)],
}
SORTS = {
    "number": "number",
    "entry_date": "entry_date",
    "branch": "branch__name",
    "reason": "reason",
    "value": "value",
    "status": "status",
}


def _save_and_maybe_submit(request, e: StockAdjustment, status_code: int) -> Response:
    serializer = EntrySerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = dict(serializer.validated_data)
    _save(e, data)
    if data.get("submit"):
        if answer := attachments.refuse_submit(e, KIND):
            return answer
        if answer := refused(e, request.user):
            return answer
        _submit(e, request.user)
    return Response(_fresh(e), status=status_code)


class StockAdjustmentListView(APIView):
    """GET ?page=N&view=draft|submitted|cancelled|all: the entries. POST: a new
    draft (with "submit": true, submitted at once). Owner only to make."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see(request)
        company = _company(request, pk)
        rows = _entries(company)
        view = request.query_params.get("view", "all")
        if view in dict(StockAdjustment.STATUSES):
            rows = rows.filter(status=view)
        rows = rows.annotate(line_count=Count("lines"))
        return Response(
            paging.entry_page(
                rows,
                request.query_params,
                lambda shown: [entry_out(e, lines=False) for e in shown],
                searches=SEARCHES,
                sorts=SORTS,
                then=("-entry_date", "-pk"),
                totals={"value": "value"},
            )
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        _see(request)
        _owner(request)
        company = _company(request, pk)
        e = StockAdjustment(company=company, created_by=request.user)
        return _save_and_maybe_submit(request, e, status.HTTP_201_CREATED)


class StockAdjustmentDetailView(APIView):
    """GET one entry; PATCH a draft (with "submit": true, also submit it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see(request)
        return Response(_fresh(_entry(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _see(request)
        _owner(request)
        e = _entry(request, pk, lock=True)
        if e.status != StockAdjustment.DRAFT:
            raise ValidationError(
                {"detail": "A submitted entry cannot be changed. Cancel it and make a new one."}
            )
        return _save_and_maybe_submit(request, e, status.HTTP_200_OK)


class StockAdjustmentSubmitView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _see(request)
        _owner(request)
        e = _entry(request, pk, lock=True)
        if e.status != StockAdjustment.DRAFT:
            raise ValidationError({"detail": "This entry is not a draft."})
        if answer := refused(e, request.user):
            return answer
        _submit(e, request.user)
        return Response(_fresh(e))


class StockAdjustmentCancelView(APIView):
    """POST {reason}: a draft is set aside; a submitted one reverses its goods
    and books (refused once gained goods have been used)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _see(request)
        _owner(request)
        e = _entry(request, pk, lock=True)
        if e.status == StockAdjustment.CANCELLED:
            raise ValidationError({"detail": "This entry is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(e, request.user, reason)
        return Response(_fresh(e))


class StockAdjustmentPostingView(APIView):
    """GET: the "Ledger Posting" section."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see(request)
        return Response(ledger_posting(_entry(request, pk)))


class StockAdjustmentFormView(APIView):
    """GET ?q=...&ids=...: the stores with their bins and areas, the reasons
    offered, and our own stock items as the person types."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see(request)
        company = _company(request, pk)
        branches = list(company.branches.filter(no_stock=False).order_by("name"))
        places = {b.pk: _places(b) for b in branches}
        items = (
            picked(
                Item.objects.filter(is_active=True, maintain_stock=True).exclude(
                    default_request_type=Item.CUSTOMER_PROVIDED
                ),
                request.query_params,
            )
            .select_related("stock_unit")
            .order_by("name")
        )
        return Response(
            {
                "books_start": company.books_start,
                "reasons": REASONS,
                "branches": [
                    {
                        "id": b.pk,
                        "name": b.name,
                        "is_active": b.is_active,
                        "places": [
                            {"id": p.pk, "name": p.name, "kind": p.kind}
                            for p in sorted(places[b.pk].values(), key=lambda p: (p.kind, p.name))
                        ],
                    }
                    for b in branches
                ],
                "items": [
                    {
                        "id": i.pk,
                        "name": i.name,
                        "item_number": i.item_number,
                        "hsn": i.hsn,
                        "stock_unit_name": _unit_name(i.stock_unit),
                        "batch_tracked": i.batch_tracked,
                    }
                    for i in items[:1000]
                    if not customer_goods(i)
                ],
            }
        )


class StockAdjustmentLookView(APIView):
    """GET ?branch=&item=&location=&batch=&date=: what the bin holds of that
    batch on the day ("In Books") and the rate a gain fills in."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see(request)
        company = _company(request, pk)
        params = request.query_params
        branch = _branch(company, params.get("branch"), "branch")
        item = Item.objects.filter(pk=params.get("item") or 0).first()
        if item is None:
            raise ValidationError({"item": ["Pick an item."]})
        place = _places(branch).get(int(params.get("location") or 0))
        batch = None
        if params.get("batch"):
            batch = Batch.objects.filter(pk=params["batch"], item=item).first()
        try:
            on = datetime.date.fromisoformat(params.get("date") or "")
        except ValueError:
            on = timezone.localdate()
        rate, source = gain_rate(company, branch, item, batch)
        held = None
        if place is not None and (batch is not None or not item.batch_tracked):
            held = _plain(in_books(item, place, batch, on))
        return Response(
            {
                "in_books": held,
                "rate": _plain(rate) if rate is not None else None,
                "rate_from": source,
                "rate_fixed": rate_fixed(item, batch, rate),
            }
        )


class StockAdjustmentPdfView(APIView):
    """GET (&download=1): the adjustment sheet: each line, gain or shortage, at
    its rate, and the net."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from core import printout

        _see(request)
        e = _entry(request, pk)
        data = _fresh(e)
        scope = " · ".join(
            x
            for x in [
                e.company.name,
                data["branch_name"],
                f"{data['entry_date']:%d-%m-%Y}",
                data["reason"],
                data["notes"],
            ]
            if x
        )
        rows = [
            [
                str(ln["position"]),
                f"{ln['item_name']} ({ln['item_number']})",
                ln["batch_number"],
                ln["location_name"],
                "Gain" if ln["direction"] == GAIN else "Shortage",
                f"{'' if ln['direction'] == GAIN else '-'}{ln['qty']} {ln['unit_name']}",
                ln["rate"],
                ("" if ln["direction"] == GAIN else "-") + ln["amount"],
            ]
            for ln in data["lines"]
        ]
        rows.append(["", "Net", "", "", "", "", "", data["value"]])
        sheet = {
            "title": "",
            "columns": [
                "#",
                "Item",
                "Batch No",
                "Bin",
                "Gain / Short",
                "Qty",
                "Rate ₹",
                "Amount ₹",
            ],
            "rows": rows,
        }
        title = f"Stock Adjustment {data['number'] or 'Draft'}"
        response = printout.pdf_response(title, scope, [sheet], data["number"] or KIND)
        if request.query_params.get("download") != "1":
            response["Content-Disposition"] = response["Content-Disposition"].replace(
                "attachment", "inline"
            )
        return response
