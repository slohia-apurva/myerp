"""Opening Stock (Entry > Stock > Opening Stock): the stock a company holds on
the day its books begin (Sidharth, 2026-12-01, preview
mockups/opening-stock/1-opening-stock-entry-preview.png).

Draft   one store (branch) per entry; each line is one batch in one bin or area,
        in the item's stock unit, at its own rate ("batch wise bin wise rate
        and amount"). Lines can be typed or read from an Excel sheet.
Submit  gives the number (series "opening_stock") and posts each line as a
        receipt (voucher "opening_stock") dated the company's "Books Beginning
        From", one FIFO lot per line, so each batch goes out later at its own
        rate (posting/service._lot_order). New batches join the Batches master.
        No GL entry: the Stock-in-Hand ledgers already carry their opening
        balances on the ledger (decision 0013); "Check Against Opening
        Balances" compares the two per stock ledger (decision 0017).
Cancel  a draft is set aside; a submitted one takes the stock out again, only
        while none of it has been used.

A customer's own goods ("Customer Provided" items) go in as quantity only, held
for the item's customer. Only an Owner may make, submit or cancel opening stock
(Sidharth, 2026-12-01: "critical entries ... with admin only"); anyone with
stock.view may see it."""

from __future__ import annotations

import datetime
import io
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.db.models import Count
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _plain
from core import attachments, numbering, paging
from core.api import Signed
from core.batches import save_batch
from core.companies import visible_companies
from core.items import picked
from core.models import Batch, Company, Item, ItemGroupAccount, Ledger, WarehouseLocation
from posting import accounts, service
from posting.service import StockLine, Voucher, money
from stock.customer import customer_goods
from stock.models import OpeningStock, OpeningStockLine
from stock.transfers import TRANSIT, _branch, _company, _unit_name, may
from tenancy.context import tenant_atomic

KIND = "opening_stock"  # the voucher type, the attachments' record type and the series
ZERO = Decimal("0")
MAX_LINES = 1000
OWNER_ONLY = "Only an Owner can make, submit or cancel opening stock."
# The columns of the Excel sheet, in order (Download Blank Sheet, Import Lines).
SHEET = ["Item No", "Item Name", "Batch No", "Mfg Date", "Expiry Date", "Bin", "Qty", "Rate"]


def _see(request) -> None:
    if not may(request.user, "view"):
        raise PermissionDenied("Your role may not see stock entries.")


def _owner(request) -> None:
    if not request.user.is_owner:
        raise PermissionDenied(OWNER_ONLY)


# Reading ---------------------------------------------------------------------


def _entries(company):
    return OpeningStock.objects.filter(company=company).select_related(
        "company", "branch", "created_by", "submitted_by"
    )


def _line_out(ln: OpeningStockLine) -> dict:
    owner = ln.item.customer if customer_goods(ln.item) else None
    return {
        "id": ln.pk,
        "position": ln.position,
        "item": ln.item_id,
        "item_name": ln.item.name,
        "item_number": ln.item.item_number,
        "hsn": ln.item.hsn,
        "unit_name": _unit_name(ln.item.stock_unit),
        "location": ln.location_id,
        "location_name": ln.location.name,
        "batch": ln.batch_id,
        "batch_number": ln.batch.number if ln.batch else ln.batch_number,
        "new_batch": ln.batch_id is None and bool(ln.batch_number),
        "mfg_date": ln.batch.mfg_date if ln.batch else ln.mfg_date,
        "expiry_date": ln.batch.expiry_date if ln.batch else ln.expiry_date,
        "qty": _plain(ln.qty),
        "rate": _plain(ln.rate),
        "amount": str(ln.amount),
        "customer_name": owner.name if owner else "",
    }


def entry_out(e: OpeningStock, lines: bool = True) -> dict:
    data = {
        "id": e.pk,
        "company": e.company_id,
        "number": e.number,
        "status": e.status,
        "status_label": e.get_status_display(),
        "branch": e.branch_id,
        "branch_name": e.branch.name,
        "entry_date": e.entry_date,
        "notes": e.notes,
        "value": str(e.value),
        "cancel_reason": e.cancel_reason,
        "created_by_name": e.created_by.display_name if e.created_by else "",
        "created_at": e.created_at,
        "submitted_at": e.submitted_at,
        "submitted_by_name": e.submitted_by.display_name if e.submitted_by else "",
    }
    if lines:
        rows = e.lines.select_related(
            "item__stock_unit", "item__customer", "location", "batch"
        ).order_by("position", "id")
        data["lines"] = [_line_out(ln) for ln in rows]
        data["check"] = stock_check(e.company, e)
    else:
        data["line_count"] = getattr(e, "line_count", None)
    return data


def _fresh(e: OpeningStock) -> dict:
    return entry_out(_entries(e.company).get(pk=e.pk))


# Check against opening balances ----------------------------------------------------


def _ledger_key(company: Company, item: Item, cache: dict):
    """The stock ledger an item's value sits in, or a note when its main item
    group has none for the company."""
    if item.pk not in cache:
        try:
            cache[item.pk] = accounts.stock_ledger(company, item)
        except ValidationError:
            group = accounts.main_group(item)
            cache[item.pk] = f'Stock Ledger of item group "{group}" not set'
    return cache[item.pk]


def stock_check(company: Company, entry: OpeningStock | None = None) -> dict:
    """Per stock ledger: its opening balance in the books, this entry's value,
    every submitted opening stock entry's value (plus this one while it is a
    draft), and the difference. Rows for every ledger an item group posts
    stock to, and any other a line falls in."""
    cache: dict = {}
    total: dict = defaultdict(lambda: ZERO)
    here: dict = defaultdict(lambda: ZERO)
    lines = OpeningStockLine.objects.filter(
        entry__company=company, entry__status=OpeningStock.SUBMITTED
    ).select_related("item__item_group")
    if entry is not None and entry.status == OpeningStock.DRAFT:
        lines = lines | OpeningStockLine.objects.filter(entry=entry).select_related(
            "item__item_group"
        )
    for ln in lines:
        if customer_goods(ln.item):
            continue
        key = _ledger_key(company, ln.item, cache)
        total[key] += ln.amount
        if entry is not None and ln.entry_id == entry.pk:
            here[key] += ln.amount
    ledgers = {
        x.stock_ledger
        for x in ItemGroupAccount.objects.filter(company=company)
        .exclude(stock_ledger=None)
        .select_related("stock_ledger")
    }
    ledgers |= {k for k in total if isinstance(k, Ledger)}
    rows = []
    for ledger in sorted(ledgers, key=lambda x: x.name.lower()):
        books = ledger.opening_signed
        rows.append(
            {
                "ledger": ledger.pk,
                "name": ledger.name,
                "books": str(books),
                "entry": str(here[ledger]),
                "all": str(total[ledger]),
                "difference": str(books - total[ledger]),
            }
        )
    for key in sorted(k for k in total if not isinstance(k, Ledger)):
        rows.append(
            {
                "ledger": None,
                "name": key,
                "books": "0.00",
                "entry": str(here[key]),
                "all": str(total[key]),
                "difference": str(-total[key]),
            }
        )
    difference = sum((Decimal(r["difference"]) for r in rows), ZERO)
    return {
        "rows": rows,
        "balanced": all(Decimal(r["difference"]) == 0 for r in rows),
        "difference": str(difference),
    }


# Saving a draft ----------------------------------------------------------------


class LineSerializer(serializers.Serializer):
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
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    lines = LineSerializer(many=True)
    submit = serializers.BooleanField(required=False, default=False)


def _places(branch) -> dict[int, WarehouseLocation]:
    """The bins and areas of the store stock can be put in."""
    return {
        p.pk: p
        for p in WarehouseLocation.objects.filter(branch=branch, is_active=True)
        .exclude(kind=WarehouseLocation.RACK)
        .exclude(purpose=TRANSIT)
    }


def check_line(k: int, row: dict, places: dict) -> tuple[list[str], dict | None]:
    """The checks for one line, shared by Save and Import Lines. Returns its
    errors, or the fields to save."""
    errors = []
    item = Item.objects.filter(pk=row.get("item") or 0, is_active=True).first()
    if item is None:
        return [f"Line {k}: pick an item from the list."], None
    if not item.maintain_stock:
        return [f"Line {k}: {item.name} does not keep stock."], None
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
        else:
            errors.append(f"Line {k}: {item.name} keeps batches: give the Batch No.")
    elif row.get("batch") or number:
        errors.append(f"Line {k}: {item.name} does not keep batches: leave Batch No blank.")
    mfg, expiry = row.get("mfg_date"), row.get("expiry_date")
    if batch is None and mfg and expiry and expiry < mfg:
        errors.append(f"Line {k}: the Expiry Date of {item.name} is before its Mfg Date.")
    rate = row.get("rate")
    if customer_goods(item):
        if item.customer_id is None:
            errors.append(
                f'Line {k}: {item.name} is "Customer Provided" but names no customer '
                "(Masters › Items)."
            )
        if rate:
            errors.append(f"Line {k}: {item.name} is a customer's own goods: quantity only.")
        rate = ZERO
    elif rate is None or rate < 0:
        errors.append(f"Line {k}: give the rate of {item.name}.")
    if errors:
        return errors, None
    return [], {
        "item": item,
        "location": place,
        "batch": batch,
        "batch_number": "" if batch else number,
        "mfg_date": None if batch else mfg,
        "expiry_date": None if batch else expiry,
        "qty": qty,
        "rate": rate,
        "amount": money(qty * rate),
    }


def _save(e: OpeningStock, data: dict) -> None:
    company = e.company
    e.branch = _branch(company, data["branch"], "branch")
    e.entry_date = company.books_start
    e.notes = data.get("notes", "").strip()
    places = _places(e.branch)
    errors, rows = [], []
    if not data["lines"]:
        errors.append("Add at least one line.")
    if len(data["lines"]) > MAX_LINES:
        errors.append(
            f"One entry takes at most {MAX_LINES:,} lines; make another entry for the rest."
        )
    for k, row in enumerate(data["lines"][:MAX_LINES], start=1):
        found, fields = check_line(k, row, places)
        errors += found
        if fields:
            rows.append((k, fields))
    if errors:
        raise ValidationError({"lines": errors[:50]})
    e.save()
    e.lines.all().delete()
    OpeningStockLine.objects.bulk_create(
        [OpeningStockLine(entry=e, position=k, **fields) for k, fields in rows]
    )
    e.value = sum((f["amount"] for _, f in rows), ZERO)
    e.save(update_fields=["value"])


# Submit and Cancel -------------------------------------------------------------


def _new_batch(ln: OpeningStockLine) -> Batch:
    found = Batch.objects.filter(item=ln.item, number__iexact=ln.batch_number).first()
    if found is not None:
        return found
    return save_batch(
        Batch(),
        {
            "item": ln.item,
            "number": ln.batch_number,
            "mfg_date": ln.mfg_date,
            "expiry_date": ln.expiry_date,
            "status": Batch.RELEASED,
            "notes": "Made by opening stock",
        },
    )


def _submit(e: OpeningStock, user) -> None:
    attachments.require_file(e, KIND)
    lines = list(e.lines.select_related("item__customer", "item__item_group", "location", "batch"))
    if not lines:
        raise ValidationError({"detail": "Add at least one line."})
    e.number = numbering.next_document_number(e.company, KIND, e.entry_date, e.branch)
    stock = []
    for ln in lines:
        if ln.item.batch_tracked and ln.batch_id is None:
            ln.batch = _new_batch(ln)
            ln.batch_number, ln.mfg_date, ln.expiry_date = "", None, None
            ln.save(update_fields=["batch", "batch_number", "mfg_date", "expiry_date"])
        owner = ln.item.customer if customer_goods(ln.item) else None
        stock.append(
            StockLine(
                ln.item,
                ln.location,
                ln.qty,
                ln.rate if owner is None else None,
                batch=ln.batch,
                valued=owner is None,
                value=ln.amount if owner is None else None,
                owner=owner,
            )
        )
    service.post(Voucher(e.company, e.branch, e.entry_date, KIND, e.pk, e.number, user), stock)
    e.status = OpeningStock.SUBMITTED
    e.submitted_at = timezone.now()
    e.submitted_by = user
    e.save()


def _cancel(e: OpeningStock, user, reason: str) -> None:
    if e.status == OpeningStock.SUBMITTED:
        service.cancel(KIND, e.pk, user)
    e.status = OpeningStock.CANCELLED
    e.cancel_reason = reason[:200]
    e.save()


# Excel ----------------------------------------------------------------------


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _cell_date(value) -> datetime.date | None | str:
    if value in (None, ""):
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    text = str(value).strip()
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return text  # not a date: reported by the caller


def _cell_number(value) -> Decimal | None | str:
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        return str(value)


def read_sheet(branch, upload) -> dict:
    """The lines of an Excel sheet with the SHEET columns, checked as the form
    checks them, for the form to show before Save. Items are found by Item No
    (else by name), bins and areas by name within the store, batches by number
    (a number not yet in the Batches master is a new batch)."""
    from openpyxl import load_workbook

    try:
        book = load_workbook(io.BytesIO(upload.read()), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - any unreadable file is the same answer
        raise ValidationError({"file": ["This is not an Excel (.xlsx) file."]}) from exc
    rows = list(book.worksheets[0].iter_rows(values_only=True))
    if not rows:
        raise ValidationError({"file": ["The sheet is empty."]})
    heads = [_cell_text(x).lower() for x in rows[0]]
    col = {name: heads.index(name.lower()) for name in SHEET if name.lower() in heads}
    if "Qty" not in col or ("Item No" not in col and "Item Name" not in col) or "Bin" not in col:
        raise ValidationError(
            {"file": [f"The first row must hold the column headings: {', '.join(SHEET)}."]}
        )
    body = [r for r in rows[1:] if any(_cell_text(x) for x in r)]
    if len(body) > MAX_LINES:
        raise ValidationError(
            {"file": [f"A sheet takes at most {MAX_LINES:,} lines; split it into more files."]}
        )
    places = _places(branch)
    by_name: dict[str, list[WarehouseLocation]] = defaultdict(list)
    for p in places.values():
        by_name[p.name.lower()].append(p)
    lines, errors = [], []
    for n, r in enumerate(body, start=2):

        def get(name, r=r):
            return r[col[name]] if name in col and col[name] < len(r) else None

        code, name = _cell_text(get("Item No")), _cell_text(get("Item Name"))
        item = None
        if code:
            item = Item.objects.filter(item_number__iexact=code, is_active=True).first()
        if item is None and name:
            item = Item.objects.filter(name__iexact=name, is_active=True).first()
        if item is None:
            errors.append(f"Row {n}: no item {code or name!r}.")
            continue
        bin_name = _cell_text(get("Bin")).lower()
        found = sorted(by_name.get(bin_name, []), key=lambda p: p.kind != WarehouseLocation.BIN)
        if not found:
            errors.append(f"Row {n}: no bin or area {_cell_text(get('Bin'))!r} in {branch.name}.")
            continue
        qty, rate = _cell_number(get("Qty")), _cell_number(get("Rate"))
        mfg, expiry = _cell_date(get("Mfg Date")), _cell_date(get("Expiry Date"))
        bad = [
            label
            for label, v in (("Qty", qty), ("Rate", rate), ("Mfg Date", mfg), ("Expiry", expiry))
            if isinstance(v, str)
        ]
        if bad:
            errors.append(f"Row {n}: {', '.join(bad)} cannot be read.")
            continue
        row = {
            "item": item.pk,
            "location": found[0].pk,
            "batch_number": _cell_text(get("Batch No")),
            "mfg_date": mfg,
            "expiry_date": expiry,
            "qty": qty,
            "rate": rate,
        }
        problems, fields = check_line(n, row, places)
        if problems:
            errors += [p.replace(f"Line {n}:", f"Row {n}:", 1) for p in problems]
            continue
        batch = fields["batch"]
        lines.append(
            {
                "item": item.pk,
                "item_name": item.name,
                "item_number": item.item_number,
                "location": found[0].pk,
                "batch": batch.pk if batch else None,
                "batch_number": batch.number if batch else fields["batch_number"],
                "mfg_date": batch.mfg_date if batch else fields["mfg_date"],
                "expiry_date": batch.expiry_date if batch else fields["expiry_date"],
                "qty": _plain(fields["qty"]),
                "rate": _plain(fields["rate"]),
            }
        )
    return {"lines": lines, "errors": errors[:100], "error_count": len(errors)}


def blank_sheet() -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    book = Workbook()
    sheet = book.active
    sheet.title = "Opening Stock"
    sheet.append(SHEET)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for letter, width in zip("ABCDEFGH", (14, 32, 16, 13, 13, 14, 12, 12), strict=True):
        sheet.column_dimensions[letter].width = width
    notes = book.create_sheet("How to fill")
    for line in (
        ["One row per batch per bin, in the item's stock unit."],
        ["Item No: the item's number (IT-005579); else give the Item Name exactly."],
        ["Batch No: blank for items without batches. A new batch number is added on Submit."],
        ["Mfg Date, Expiry Date (DD-MM-YYYY): only for a new batch; blank Expiry = worked out."],
        ["Bin: the bin or area name as in Masters › Warehouses, in this store."],
        ["Rate: per stock unit, in rupees. Blank for a customer's own goods."],
    ):
        notes.append(line)
    notes.column_dimensions["A"].width = 100
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# Views -----------------------------------------------------------------------


def _entry(request, pk: int, lock: bool = False) -> OpeningStock:
    rows = OpeningStock.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    e = rows.select_related("company", "branch__company").first()
    if e is None or "stock" not in e.company.modules:
        raise NotFound("No such opening stock entry.")
    return e


SEARCHES = {
    "number": ["number", paging.draft_number],
    "branch": ["branch__name"],
    "notes": ["notes"],
    "value": [paging.amount_search("value")],
    "status": [paging.choice_search("status", OpeningStock.STATUSES)],
}
SORTS = {
    "number": "number",
    "branch": "branch__name",
    "value": "value",
    "status": "status",
}


class OpeningStockListView(APIView):
    """GET ?page=N&view=draft|submitted|cancelled|all: the entries, with the
    company's check against opening balances. POST: a new draft (with
    "submit": true, submitted at once). Owner only."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see(request)
        company = _company(request, pk)
        rows = _entries(company)
        view = request.query_params.get("view", "all")
        if view in dict(OpeningStock.STATUSES):
            rows = rows.filter(status=view)
        rows = rows.annotate(line_count=Count("lines"))
        page = paging.entry_page(
            rows,
            request.query_params,
            lambda shown: [entry_out(e, lines=False) for e in shown],
            searches=SEARCHES,
            sorts=SORTS,
            then=("-pk",),
            totals={"value": "value"},
        )
        page["check"] = stock_check(company)
        page["books_start"] = company.books_start
        return Response(page)

    @tenant_atomic()
    def post(self, request, pk: int):
        _see(request)
        _owner(request)
        company = _company(request, pk)
        serializer = EntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        e = OpeningStock(company=company, created_by=request.user)
        _save(e, data)
        if data.get("submit"):
            if answer := attachments.refuse_submit(e, KIND):
                return answer
            _submit(e, request.user)
        return Response(_fresh(e), status=status.HTTP_201_CREATED)


class OpeningStockDetailView(APIView):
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
        if e.status != OpeningStock.DRAFT:
            raise ValidationError(
                {"detail": "A submitted entry cannot be changed. Cancel it and make a new one."}
            )
        serializer = EntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        _save(e, data)
        if data.get("submit"):
            if answer := attachments.refuse_submit(e, KIND):
                return answer
            _submit(e, request.user)
        return Response(_fresh(e))


class OpeningStockSubmitView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _see(request)
        _owner(request)
        e = _entry(request, pk, lock=True)
        if e.status != OpeningStock.DRAFT:
            raise ValidationError({"detail": "This entry is not a draft."})
        _submit(e, request.user)
        return Response(_fresh(e))


class OpeningStockCancelView(APIView):
    """POST {reason}: a draft is set aside; a submitted one takes its stock out
    again (refused once any of it has been used)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _see(request)
        _owner(request)
        e = _entry(request, pk, lock=True)
        if e.status == OpeningStock.CANCELLED:
            raise ValidationError({"detail": "This entry is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(e, request.user, reason)
        return Response(_fresh(e))


class OpeningStockFormView(APIView):
    """GET ?search=1&q=...&ids=...: the stores with their bins and areas, the
    company's Books Beginning From, and our stock items as the person types."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see(request)
        company = _company(request, pk)
        branches = list(company.branches.filter(no_stock=False).order_by("name"))
        places = (
            WarehouseLocation.objects.filter(branch__in=branches, is_active=True)
            .exclude(kind=WarehouseLocation.RACK)
            .exclude(purpose=TRANSIT)
            .order_by("kind", "name")
        )
        items = (
            picked(Item.objects.filter(is_active=True, maintain_stock=True), request.query_params)
            .select_related("stock_unit", "customer")
            .order_by("name")
        )
        return Response(
            {
                "books_start": company.books_start,
                "branches": [
                    {
                        "id": b.pk,
                        "name": b.name,
                        "is_active": b.is_active,
                        "places": [
                            {"id": p.pk, "name": p.name, "kind": p.kind}
                            for p in places
                            if p.branch_id == b.pk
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
                        "customer_name": i.customer.name
                        if customer_goods(i) and i.customer_id
                        else "",
                        "customer_goods": customer_goods(i),
                    }
                    for i in items[:1000]
                ],
            }
        )


class OpeningStockImportView(APIView):
    """POST a file and ?branch=ID: the sheet's lines, checked, for the form to
    add (nothing is saved until Save). Owner only."""

    permission_classes = [Signed]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request, pk: int):
        _see(request)
        _owner(request)
        company = _company(request, pk)
        branch = _branch(company, request.data.get("branch"), "branch")
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": ["Choose the Excel file."]})
        return Response(read_sheet(branch, upload))


class OpeningStockSheetView(APIView):
    """GET: the blank Excel sheet with the columns Import Lines reads."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see(request)
        _company(request, pk)
        response = HttpResponse(
            blank_sheet(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Disposition"] = 'attachment; filename="opening-stock.xlsx"'
        return response


class OpeningStockPdfView(APIView):
    """GET (&download=1): the Opening Stock sheet: each batch in each bin at its
    rate, and the total."""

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
                f"As on {data['entry_date']:%d-%m-%Y}",
                data["notes"],
            ]
            if x
        )

        def day(d):
            return d.strftime("%d-%m-%Y") if d else ""

        rows = [
            [
                str(ln["position"]),
                f"{ln['item_name']} ({ln['item_number']})",
                ln["batch_number"],
                day(ln["mfg_date"]),
                day(ln["expiry_date"]),
                ln["location_name"],
                f"{ln['qty']} {ln['unit_name']}",
                ln["rate"],
                ln["amount"],
            ]
            for ln in data["lines"]
        ]
        rows.append(["", "Total", "", "", "", "", "", "", data["value"]])
        sheet = {
            "title": "",
            "columns": [
                "#",
                "Item",
                "Batch No",
                "Mfg Date",
                "Expiry Date",
                "Bin",
                "Qty",
                "Rate ₹",
                "Amount ₹",
            ],
            "rows": rows,
        }
        title = f"Opening Stock {data['number'] or 'Draft'}"
        response = printout.pdf_response(title, scope, [sheet], data["number"] or KIND)
        if request.query_params.get("download") != "1":
            response["Content-Disposition"] = response["Content-Disposition"].replace(
                "attachment", "inline"
            )
        return response
