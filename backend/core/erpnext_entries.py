"""ERPNext entries in MyERP, as they were posted (Sidharth chose "faithful
copies" on 2026-12-02; preview mockups/erpnext-entries/2 approved 2026-12-03).

Every submitted ERPNext entry since the books began comes across as one
read-only ErpnextEntry: ERPNext's own number and date, the party and bill, the
item lines as ERPNext showed them, and exactly the ledger (GL) and stock lines
ERPNext posted, values included. So the books and stock match ERPNext to the
rupee, and payments, journals, production and repacks need no MyERP screen of
their own to come across.

They post through the posting engine (voucher type "erpnext_entry"), so the
date must be in an open month, the GL must balance and stock may never go below
zero, as for any entry; issues go out at ERPNext's value (posting StockLine.value).
Stock lines in a store of another branch than the entry's (a transfer between
branches) post as a second voucher, "erpnext_entry_in". An entry is never
changed; the month import cancels it to take a month out again.

`make_entry` is what the month import (core.erpnext_months) calls; this
module also serves the list and the read-only view (Admin › Migration Tools › ERPNext Entries).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from django.db.models import Count, Q
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import attachments, locks, paging
from core.api import Signed, _company
from core.companies import visible_companies
from core.models import (
    Batch,
    Branch,
    Company,
    ErpnextEntry,
    ErpnextEntryItem,
    ErpnextEntryLedgerLine,
    ErpnextEntryStockLine,
    Item,
    Ledger,
    Party,
    WarehouseLocation,
)
from posting import service
from posting.service import GLLine, StockLine, Voucher
from tenancy.context import tenant_atomic

KIND = "erpnext_entry"
KIND_IN = "erpnext_entry_in"  # stock lines in a second branch
SEE_BOOKS = "accounts.view"


@dataclass
class ItemLine:
    item: Item | None
    item_code: str = ""
    item_name: str = ""
    batch: Batch | None = None
    qty: Decimal = Decimal("0")
    unit: str = ""
    rate: Decimal = Decimal("0")
    amount: Decimal = Decimal("0")
    tax_amount: Decimal = Decimal("0")


@dataclass
class LedgerLine:
    ledger: Ledger
    debit: Decimal = Decimal("0")
    credit: Decimal = Decimal("0")
    remarks: str = ""
    against: str = ""
    account: str = ""  # ERPNext's account name


@dataclass
class StockRow:
    item: Item
    location: WarehouseLocation
    qty: Decimal  # signed: + in, - out
    value: Decimal  # signed, as ERPNext's stock value difference
    batch: Batch | None = None


@dataclass
class EntryData:
    doctype: str
    number: str
    posting_date: date
    branch: Branch
    purpose: str = ""
    party: Party | None = None
    party_name: str = ""
    bill_no: str = ""
    bill_date: date | None = None
    due_date: date | None = None
    grand_total: Decimal = Decimal("0")
    remarks: str = ""
    items: list[ItemLine] = field(default_factory=list)
    gl: list[LedgerLine] = field(default_factory=list)
    stock: list[StockRow] = field(default_factory=list)


def make_entry(company: Company, data: EntryData, user=None, month=None) -> ErpnextEntry:
    """Save one ERPNext entry and post it. Refused (ValidationError) like any
    entry: a closed month, unbalanced lines, stock going below zero."""
    with tenant_atomic():
        if ErpnextEntry.objects.filter(
            company=company, doctype=data.doctype, number=data.number, status=ErpnextEntry.POSTED
        ).exists():
            raise ValidationError(
                {"detail": [f"{data.doctype} {data.number} is already in MyERP."]}
            )
        if data.branch.company_id != company.pk:
            raise ValidationError({"detail": [f"{data.branch} is not a branch of {company}."]})
        e = ErpnextEntry.objects.create(
            company=company,
            branch=data.branch,
            doctype=data.doctype[:60],
            purpose=data.purpose[:60],
            number=data.number[:140],
            posting_date=data.posting_date,
            party=data.party,
            party_name=(data.party_name or (data.party.name if data.party else ""))[:150],
            bill_no=data.bill_no[:140],
            bill_date=data.bill_date,
            due_date=data.due_date,
            grand_total=data.grand_total,
            remarks=data.remarks,
            imported_by=user,
            month=month,
        )
        ErpnextEntryItem.objects.bulk_create(
            [
                ErpnextEntryItem(
                    entry=e,
                    item=x.item,
                    item_code=x.item_code[:140],
                    item_name=x.item_name[:200],
                    batch=x.batch,
                    qty=x.qty,
                    unit=x.unit[:40],
                    rate=x.rate,
                    amount=x.amount,
                    tax_amount=x.tax_amount,
                )
                for x in data.items
            ]
        )
        ErpnextEntryLedgerLine.objects.bulk_create(
            [
                ErpnextEntryLedgerLine(
                    entry=e,
                    ledger=x.ledger,
                    debit=x.debit,
                    credit=x.credit,
                    remarks=x.remarks[:250],
                    against=x.against[:140],
                    account=x.account[:140],
                )
                for x in data.gl
            ]
        )
        ErpnextEntryStockLine.objects.bulk_create(
            [
                ErpnextEntryStockLine(
                    entry=e,
                    item=x.item,
                    location=x.location,
                    batch=x.batch,
                    qty=x.qty,
                    value=x.value,
                )
                for x in data.stock
            ]
        )
        _post(e, user)
        return e


def _stock_line(row: ErpnextEntryStockLine) -> StockLine:
    if row.qty > 0:
        return StockLine(row.item, row.location, row.qty, batch=row.batch, value=row.value)
    return StockLine(row.item, row.location, row.qty, batch=row.batch, value=-row.value)


def _post(e: ErpnextEntry, user) -> None:
    rows = list(e.stock_lines.select_related("item", "location__branch", "batch"))
    branches = {r.location.branch_id for r in rows} - {e.branch_id}
    if len(branches) > 1:
        raise ValidationError(
            {
                "detail": [
                    f"{e.number} moves stock in more than two branches; MyERP posts at most two."
                ]
            }
        )
    here = [_stock_line(r) for r in rows if r.location.branch_id == e.branch_id]
    there = [r for r in rows if r.location.branch_id != e.branch_id]
    gl = [
        GLLine(x.ledger, x.debit, x.credit, x.remarks) for x in e.gl_lines.select_related("ledger")
    ]
    if here or gl:
        service.post(
            Voucher(e.company, e.branch, e.posting_date, KIND, e.pk, e.number, user), here, gl
        )
    if there:
        branch = there[0].location.branch
        service.post(
            Voucher(e.company, branch, e.posting_date, KIND_IN, e.pk, e.number, user),
            [_stock_line(r) for r in there],
        )


def cancel_entry(e: ErpnextEntry, user=None, reason: str = "") -> None:
    """Take the entry out of the books again (the month import's "Remove This
    Month"): its postings are reversed on its own date and it shows Cancelled."""
    with tenant_atomic():
        if e.status == ErpnextEntry.CANCELLED:
            raise ValidationError({"detail": [f"{e.number} has already been cancelled."]})
        if service.is_posted(KIND, e.pk):
            service.cancel(KIND, e.pk, user)
        if service.is_posted(KIND_IN, e.pk):
            service.cancel(KIND_IN, e.pk, user)
        e.status = ErpnextEntry.CANCELLED
        e.cancel_reason = reason[:200]
        e.save(update_fields=["status", "cancel_reason"])


# In use: a master an ERPNext entry names keeps its key fields (core.locks).


def _entries(rows) -> str:
    return locks._count(rows, "ERPNext entry")


locks.register("ledger", lambda ledger: _entries(ErpnextEntry.objects.filter(
    pk__in=ErpnextEntryLedgerLine.objects.filter(ledger=ledger).values("entry"))))  # fmt: skip
locks.register("item", lambda item: _entries(ErpnextEntry.objects.filter(
    Q(pk__in=ErpnextEntryStockLine.objects.filter(item=item).values("entry"))
    | Q(pk__in=ErpnextEntryItem.objects.filter(item=item).values("entry")))))  # fmt: skip
locks.register("party", lambda party: _entries(ErpnextEntry.objects.filter(party=party)))
locks.register("branch", lambda branch: _entries(ErpnextEntry.objects.filter(branch=branch)))


# Reading ------------------------------------------------------------------------


def _see(request) -> None:
    if not request.user.can(SEE_BOOKS):
        raise PermissionDenied("Your role may not see the books.")


def _entry(request, pk: int) -> ErpnextEntry:
    e = (
        ErpnextEntry.objects.filter(pk=pk, company__in=visible_companies(request.user))
        .select_related("company", "branch", "party", "imported_by")
        .first()
    )
    if e is None:
        raise NotFound("No such ERPNext entry.")
    return e


def _num(value) -> str:
    return f"{value:f}" if isinstance(value, Decimal) else str(value)


def entry_out(e: ErpnextEntry, lines: bool = True) -> dict:
    out = {
        "id": e.id,
        "company": e.company_id,
        "doctype": e.doctype,
        "purpose": e.purpose,
        "number": e.number,
        "posting_date": e.posting_date,
        "branch": e.branch_id,
        "branch_name": e.branch.name,
        "party": e.party_id,
        "party_name": e.party_name,
        "bill_no": e.bill_no,
        "bill_date": e.bill_date,
        "due_date": e.due_date,
        "grand_total": str(e.grand_total),
        "remarks": e.remarks,
        "status": e.status,
        "status_label": e.get_status_display(),
        "cancel_reason": e.cancel_reason,
        "imported_at": e.imported_at,
        "imported_by": e.imported_by.full_name if e.imported_by else "",
    }
    if not lines:
        return out
    party_ledger = None
    if e.party_id:
        party_ledger = (
            Ledger.objects.filter(company=e.company, party_id=e.party_id)
            .order_by("party_side")
            .values_list("pk", flat=True)
            .first()
        )
    out["party_ledger"] = party_ledger
    out["items"] = [
        {
            "item": x.item_id,
            "item_number": x.item.item_number if x.item else x.item_code,
            "item_name": x.item.name if x.item else x.item_name,
            "hsn": x.item.hsn if x.item else "",
            "batch": x.batch_id,
            "batch_number": x.batch.number if x.batch else "",
            "qty": _num(x.qty),
            "unit": x.unit,
            "rate": _num(x.rate),
            "amount": str(x.amount),
            "tax_amount": str(x.tax_amount),
        }
        for x in e.items.select_related("item", "batch")
    ]
    out["gl"] = [
        {
            "ledger": x.ledger_id,
            "ledger_name": x.ledger.name,
            "debit": str(x.debit),
            "credit": str(x.credit),
            "remarks": x.remarks,
            "against": x.against,
        }
        for x in e.gl_lines.select_related("ledger")
    ]
    out["stock"] = [
        {
            "item": x.item_id,
            "item_number": x.item.item_number,
            "item_name": x.item.name,
            "unit": x.item.stock_unit.short_name if x.item.stock_unit_id else "",
            "location": x.location_id,
            "location_name": str(x.location),
            "branch_name": x.location.branch.name,
            "batch": x.batch_id,
            "batch_number": x.batch.number if x.batch else "",
            "qty": _num(x.qty),
            "value": str(x.value),
        }
        for x in e.stock_lines.select_related("item__stock_unit", "location__branch", "batch")
    ]
    return out


SEARCHES = {
    "number": ["number"],
    "doctype": ["doctype", "purpose"],
    "date": [paging.date_search("posting_date")],
    "party": ["party_name"],
    "bill_no": ["bill_no"],
    "total": [paging.amount_search("grand_total")],
    "status": [paging.choice_search("status", ErpnextEntry.STATUSES)],
}
SORTS = {
    "number": "number",
    "doctype": "doctype",
    "date": "posting_date",
    "party": "party_name",
    "bill_no": "bill_no",
    "total": "grand_total",
    "status": "status",
}


class ErpnextEntryListView(APIView):
    """GET ?page=N: the company's ERPNext entries, newest first; the column
    searches as on every entry list."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see(request)
        company = _company(request, pk)
        rows = ErpnextEntry.objects.filter(company=company).select_related(
            "company", "branch", "imported_by"
        )
        page = paging.entry_page(
            rows,
            request.query_params,
            lambda shown: [entry_out(e, lines=False) for e in shown],
            searches=SEARCHES,
            sorts=SORTS,
            then=("-posting_date", "-pk"),
            totals={"total": "grand_total"},
        )
        page["doctypes"] = list(
            ErpnextEntry.objects.filter(company=company)
            .values("doctype")
            .annotate(n=Count("pk"))
            .order_by("doctype")
            .values_list("doctype", "n")
        )
        return Response(page)


class ErpnextEntryDetailView(APIView):
    """GET one ERPNext entry with its item, ledger and stock lines."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see(request)
        return Response(entry_out(_entry(request, pk)))


def _find(request, pk: int) -> attachments.Found:
    if not request.user.can(SEE_BOOKS):
        raise attachments.NotFound("No such ERPNext entry.")
    e = ErpnextEntry.objects.filter(pk=pk, company__in=visible_companies(request.user)).first()
    if e is None:
        raise attachments.NotFound("No such ERPNext entry.")
    return attachments.Found(e, request.user.is_owner)


attachments.register(KIND, _find, "ERPNext Entry", entry=False)
