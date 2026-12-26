"""Debit notes to suppliers (Sidharth, 2026-11-15, preview 75): goods sent back
on purchase returns, debited against the supplier's bill that billed them, at
that bill's rate and GST.

Submit posts (posting.service):
* Dr the supplier, against the bill: what we owe falls by the note's total;
* Cr "Goods Received but Bills not Received" for the returned goods' receipt
  value (the return put it there);
* Cr Input CGST / SGST / IGST: the input tax is reversed;
* the difference between the bill's value and the receipt value to "Purchase
  Price Difference"; the rupee rounding to Round Off.
No stock moves: the return took the goods out.

A note "Rate charged higher" (Sidharth, 2026-11-16, preview 78) takes no
return: it debits the supplier for a lower agreed rate on goods billed and
kept, reverses that much input GST, and takes the difference off the stock
still on hand, the rest to "Purchase Price Difference" (buying/rates.py).

A note "Charges claimed back" (Sidharth, 2026-12-04, charge-debit-note
previews 1-2) takes no goods: it claims all or part of the bill's charges
(freight the supplier agreed to bear). A charge the receipt put into the
goods' cost comes off the stock still on hand, the share for goods already
used to "Purchase Price Difference"; any other charge goes back to its own
expense ledger. The input GST on it is reversed.

A note "Cash discount" (Sidharth, 2026-12-26) is typed like a rate note (a
lower rate on lines billed and kept) but the goods' cost stays as it was: the
difference is income, to "Discount Received" (under Other Income), and the
input GST on it is reversed.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace

from django.db.models import F, Q, Sum
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import bill_only_notes, gst_input, rates, tds
from buying.api import CANCEL, CREATE, SUBMIT, VIEW, _check, _company, _plain
from buying.invoices import _gst, _side, _text, grni_value, system_ledger
from buying.models import (
    DebitNote,
    DebitNoteCharge,
    DebitNoteLine,
    GoodsReceiptLine,
    PurchaseInvoice,
    PurchaseInvoiceCharge,
    PurchaseInvoiceLine,
    PurchaseReturn,
    PurchaseReturnLine,
)
from core import attachments, numbering, paging
from core.api import Signed
from core.companies import visible_companies
from core.models import Item
from posting import accounts, recost, service
from posting.models import GLEntry
from posting.service import GLLine, Voucher, money
from tenancy.context import tenant_atomic

KIND = "debit_note"
ZERO = Decimal("0")
RUPEE = Decimal("1")
RATE = "rate"
CASH = "cash"
# Notes typed as a lower rate on lines billed and kept.
REPRICED = (RATE, CASH)
CHARGES = "charges"
BILL_ONLY = bill_only_notes.BILL_ONLY


# What is left to debit -------------------------------------------------------


def _debited_on(invoice_line: PurchaseInvoiceLine, exclude=None) -> Decimal:
    rows = DebitNoteLine.objects.filter(
        invoice_line=invoice_line, note__status=DebitNote.SUBMITTED, return_line__isnull=False
    )
    if exclude is not None:
        rows = rows.exclude(note=exclude)
    return rows.aggregate(q=Sum("qty"))["q"] or ZERO


def _over(rl: GoodsReceiptLine) -> Decimal:
    """Goods both billed and sent back, not yet settled by a debit note."""
    return max(rl.billed_qty + rl.returned_qty - rl.accepted_qty, ZERO) - rl.debited_qty


def _left(il: PurchaseInvoiceLine, rln: PurchaseReturnLine, note=None) -> Decimal:
    rl = il.receipt_line
    return max(
        min(rln.qty - rln.debited_qty, il.qty - _debited_on(il, note), _over(rl)),
        ZERO,
    )


# Reading ---------------------------------------------------------------------


def _notes(company):
    return DebitNote.objects.filter(company=company).select_related(
        "supplier__party", "branch", "invoice", "created_by", "submitted_by"
    )


def _line_out(ln: DebitNoteLine, note: DebitNote) -> dict:
    if ln.expense_line_id:
        return bill_only_notes.line_out(ln, note)
    if ln.return_line_id is None:
        left = rates.kept_qty(ln.invoice_line)
    else:
        left = _left(ln.invoice_line, ln.return_line, note)
        if note.status == DebitNote.SUBMITTED:
            left += ln.qty
    return {
        "id": ln.pk,
        "invoice_line": ln.invoice_line_id,
        "return_line": ln.return_line_id,
        "return_number": ln.return_line.ret.number if ln.return_line_id else "",
        "new_rate": _plain(ln.new_rate) if ln.new_rate is not None else None,
        "discount_pct": _plain(ln.discount_pct) if ln.discount_pct is not None else None,
        "in_stock": _plain(min(rates.in_stock(ln.invoice_line), left))
        if ln.return_line_id is None
        else None,
        "stock_difference": ln.stock_difference,
        "price_difference": ln.price_difference,
        "item": ln.item_id,
        "item_name": ln.item.name,
        "item_number": ln.item.item_number,
        "hsn": ln.item.hsn,
        "unit_name": ln.unit.short_name or ln.unit.name,
        "billed_qty": _plain(ln.invoice_line.qty),
        "left_qty": _plain(left),
        "qty": _plain(ln.qty),
        "rate": _plain(ln.rate),
        "taxable": ln.taxable,
        "gst_rate": _plain(ln.gst_rate),
        "cgst": ln.cgst,
        "sgst": ln.sgst,
        "igst": ln.igst,
        "amount": ln.amount,
    }


def claimed(bill_charge_id: int, note: DebitNote | None = None) -> Decimal:
    """How much of a bill's charge submitted debit notes have taken back (on
    goods-returned notes as the goods' share, or claimed outright), this
    note left out."""
    rows = DebitNoteCharge.objects.filter(
        bill_charge_id=bill_charge_id, note__status=DebitNote.SUBMITTED
    )
    if note is not None and note.pk:
        rows = rows.exclude(note=note)
    return rows.aggregate(s=Sum("amount"))["s"] or ZERO


def _charge_out(c: DebitNoteCharge) -> dict:
    return {
        "claimed_before": claimed(c.bill_charge_id, c.note) if c.bill_charge_id else None,
        "id": c.pk,
        "item": c.item_id,
        "item_name": c.item.name,
        "sac": c.item.hsn,
        "bill_charge": c.bill_charge_id,
        "bill_amount": c.bill_charge.amount if c.bill_charge_id else None,
        "amount": c.amount,
        "gst_rate": _plain(c.gst_rate),
        "cgst": c.cgst,
        "sgst": c.sgst,
        "igst": c.igst,
        "in_stock_cost": c.in_stock_cost,
    }


def charge_items() -> list[dict]:
    """Service items ticked "Use as Purchase Charge", for the Charges picker."""
    from core.items import gst_rate_on

    today = timezone.localdate()
    return [
        {
            "id": i.pk,
            "name": i.name,
            "sac": i.hsn,
            "add_to_stock": i.add_to_stock,
            "gst_rate": _plain(r) if (r := gst_rate_on(i, today)) is not None else None,
        }
        for i in Item.objects.filter(
            purchase_charge=True, item_type=Item.SERVICE, is_active=True
        ).order_by("name")
    ]


def bill_shares(inv: PurchaseInvoice, lines: list[tuple]) -> list[dict]:
    """Each of the bill's charges, its share for the goods sent back (Sidharth,
    2026-11-25, preview 106). `lines` are (invoice line, qty) pairs. A charge
    the receipt added to the goods' cost takes what the receipt spread on those
    goods (so nothing is left in "Purchase Price Difference"), split between the
    bill's stock-cost charges by their amounts; any other charge goes by value."""
    charges = list(inv.charges.select_related("item"))
    if not charges or not lines:
        return []
    spread = sum(
        (
            money(il.receipt_line.charges_value * qty / il.receipt_line.accepted_qty)
            for il, qty in lines
            if il.receipt_line.accepted_qty
        ),
        ZERO,
    )
    goods = sum((money(qty * il.rate) for il, qty in lines), ZERO)
    billed = sum((ln.taxable for ln in inv.lines.all()), ZERO)
    stock_total = sum((c.amount for c in charges if c.in_stock_cost), ZERO)
    out = []
    for c in charges:
        if c.in_stock_cost:
            share = money(spread * c.amount / stock_total) if stock_total else ZERO
        else:
            share = money(c.amount * goods / billed) if billed else ZERO
        if share <= 0:
            continue
        out.append(
            {
                "item": c.item_id,
                "item_name": c.item.name,
                "sac": c.item.hsn,
                "bill_charge": c.pk,
                "bill_amount": c.amount,
                "amount": share,
                "gst_rate": _plain(c.gst_rate),
                "in_stock_cost": c.in_stock_cost,
            }
        )
    return out


def charge_bill(inv: PurchaseInvoice | None) -> PurchaseInvoice:
    """A bill whose charges a note may claim back."""
    if inv is None or inv.status != PurchaseInvoice.SUBMITTED:
        raise ValidationError({"invoice": ["Pick a submitted purchase invoice of this company."]})
    if inv.kind == PurchaseInvoice.SUPPLEMENTARY:
        raise ValidationError(
            {"invoice": ["Pick the original purchase invoice, not a supplementary bill."]}
        )
    if inv.currency != "INR":
        raise ValidationError(
            {"invoice": ["An import bill's charges cannot be claimed back on a debit note yet."]}
        )
    return inv


def claim_lines(inv: PurchaseInvoice) -> list[dict]:
    """Each of the bill's charges at what is still unclaimed, for a new note."""
    out = []
    for c in inv.charges.select_related("item"):
        before = claimed(c.pk)
        left = c.amount - before
        if left <= 0:
            continue
        out.append(
            {
                "item": c.item_id,
                "item_name": c.item.name,
                "sac": c.item.hsn,
                "bill_charge": c.pk,
                "bill_amount": c.amount,
                "claimed_before": before,
                "amount": left,
                "gst_rate": _plain(c.gst_rate),
                "in_stock_cost": c.in_stock_cost,
            }
        )
    return out


def _dues_after(note: DebitNote) -> list[dict]:
    """The bill's due dates less its debit notes (this one included), taken
    off the latest due first."""
    inv = note.invoice
    others = (
        DebitNote.objects.filter(invoice=inv, status=DebitNote.SUBMITTED)
        .exclude(pk=note.pk)
        .aggregate(t=Sum(F("total") - F("tds_total")))["t"]
        or ZERO
    )
    if note.status == DebitNote.DRAFT:
        note.tds_total = sum(tds.note_back(note).values(), ZERO)
    mine = note.total - note.tds_total if note.status != DebitNote.CANCELLED else ZERO
    less = others + mine
    rows = [{"due_date": d.due_date, "bill": d.amount, "less": ZERO} for d in inv.dues.all()]
    for row in reversed(rows):
        take = min(row["bill"], less)
        row["less"] = take
        less -= take
    for row in rows:
        row["now_due"] = row["bill"] - row["less"]
    return rows


def _note_out(note: DebitNote, lines: bool = True) -> dict:
    inv = note.invoice
    data = {
        "id": note.pk,
        "company": note.company_id,
        "number": note.number,
        "status": note.status,
        "status_label": note.get_status_display(),
        "supplier": note.supplier_id,
        "supplier_name": note.supplier.name,
        "supplier_gstin": note.supplier.party.gstin if note.supplier.party else "",
        "branch": note.branch_id,
        "branch_name": note.branch.name,
        "invoice": inv.pk,
        "invoice_number": inv.number,
        "bill_no": inv.bill_no,
        "bill_date": inv.bill_date,
        "note_date": note.note_date,
        "reason": note.reason,
        "reason_label": note.get_reason_display(),
        "supplier_note_no": note.supplier_note_no,
        "supplier_note_date": note.supplier_note_date,
        "interstate": note.interstate,
        "taxable_total": note.taxable_total,
        "cgst_total": note.cgst_total,
        "sgst_total": note.sgst_total,
        "igst_total": note.igst_total,
        "round_off": note.round_off,
        "total": note.total,
        "notes": note.notes,
        "cancel_reason": note.cancel_reason,
        "created_by_name": note.created_by.display_name if note.created_by else "",
        "created_at": note.created_at,
        "submitted_at": note.submitted_at,
        "submitted_by_name": note.submitted_by.display_name if note.submitted_by else "",
    }
    if lines:
        rows = note.lines.select_related(
            "item",
            "unit",
            "invoice_line__receipt_line",
            "return_line__ret",
            "expense_line__item",
            "expense_line__unit",
        )
        data["lines"] = [_line_out(ln, note) for ln in rows]
        data["charges"] = [
            _charge_out(c) for c in note.charges.select_related("item", "bill_charge")
        ]
        data["charge_items"] = charge_items()
        data["returns"] = sorted({x["return_number"] for x in data["lines"]} - {""})
        data["dues_after"] = _dues_after(note)
        data["entries"] = _entries(note)
    return _text(data)


def _fresh(note: DebitNote) -> dict:
    return _note_out(_notes(note.company).get(pk=note.pk))


def _entries(note: DebitNote) -> list[dict]:
    if note.status == DebitNote.SUBMITTED:
        rows = GLEntry.objects.filter(
            voucher_type=KIND, voucher_id=note.pk, is_reversal=False
        ).select_related("ledger")
        return [
            {"ledger": e.ledger.name, "why": e.remarks, "debit": e.debit, "credit": e.credit}
            for e in rows
        ]
    if note.status != DebitNote.DRAFT:
        return []
    if not note.lines.exists() and not (note.reason == CHARGES and note.charges.exists()):
        return []
    try:
        if note.reason == BILL_ONLY:
            gl = bill_only_notes.plan(note, preview=True)
        elif note.reason == RATE:
            gl = _rate_plan(note, preview=True)[0]
        elif note.reason == CASH:
            gl = _cash_plan(note, preview=True)
        elif note.reason == CHARGES:
            gl = _charge_plan(note, preview=True)[0]
        else:
            gl = _plan(note, True)[0]
    except ValidationError as exc:
        from buying.invoices import _first_error

        return [{"ledger": "", "why": _first_error(exc), "debit": "", "credit": ""}]
    return [
        {"ledger": g.ledger.name, "why": g.remarks, "debit": g.debit, "credit": g.credit}
        for g in gl
    ]


# Saving ----------------------------------------------------------------------


class LineSerializer(serializers.Serializer):
    invoice_line = serializers.IntegerField(required=False, allow_null=True)
    expense_line = serializers.IntegerField(required=False, allow_null=True)
    return_line = serializers.IntegerField(required=False, allow_null=True)
    new_rate = serializers.DecimalField(
        max_digits=18, decimal_places=6, min_value=Decimal("0"), required=False, allow_null=True
    )
    discount_pct = serializers.DecimalField(
        max_digits=7,
        decimal_places=4,
        min_value=Decimal("0"),
        max_value=Decimal("100"),
        required=False,
        allow_null=True,
    )
    qty = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0"))


class ChargeSerializer(serializers.Serializer):
    item = serializers.IntegerField()
    bill_charge = serializers.IntegerField(required=False, allow_null=True)
    amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0"))
    gst_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("100")
    )
    in_stock_cost = serializers.BooleanField(default=False)


class NoteSerializer(serializers.Serializer):
    invoice = serializers.IntegerField()
    note_date = serializers.DateField()
    reason = serializers.ChoiceField(choices=DebitNote.REASONS, default="returned")
    supplier_note_no = serializers.CharField(
        max_length=40, required=False, allow_blank=True, default=""
    )
    supplier_note_date = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    lines = LineSerializer(many=True, required=False, default=list)
    charges = ChargeSerializer(many=True, required=False, default=list)
    submit = serializers.BooleanField(required=False, default=False)


def _charges(inv: PurchaseInvoice, data: dict) -> list[DebitNoteCharge]:
    given = [c for c in data.get("charges") or [] if c["amount"]]
    if given and data.get("reason") in REPRICED:
        raise ValidationError({"charges": ["A rate or cash discount note takes no charges."]})
    out = []
    for n, c in enumerate(given, start=1):
        item = Item.objects.filter(pk=c["item"], purchase_charge=True).first()
        if item is None:
            raise ValidationError({"charges": [f"Charge {n}: pick a charge from the list."]})
        bill_charge = None
        if c.get("bill_charge"):
            bill_charge = PurchaseInvoiceCharge.objects.filter(
                pk=c["bill_charge"], invoice=inv
            ).first()
        cgst, sgst, igst = _gst(c["amount"], c["gst_rate"], inv.interstate)
        out.append(
            DebitNoteCharge(
                position=n,
                item=item,
                bill_charge=bill_charge,
                amount=c["amount"],
                gst_rate=c["gst_rate"],
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                in_stock_cost=c["in_stock_cost"],
            )
        )
    return out


def _claims(inv: PurchaseInvoice, data: dict, note: DebitNote) -> list[DebitNoteCharge]:
    """A "Charges claimed back" note's charges: only the bill's own, each no
    more than is still unclaimed, at the bill's GST."""
    if any(ln["qty"] for ln in data.get("lines") or []):
        raise ValidationError({"lines": ["A note for charges takes no items."]})
    out, errors = [], []
    for n, c in enumerate(data.get("charges") or [], start=1):
        if not c["amount"]:
            continue
        bc = (
            PurchaseInvoiceCharge.objects.select_related("item")
            .filter(pk=c.get("bill_charge") or 0, invoice=inv)
            .first()
        )
        if bc is None:
            errors.append(f"Charge {n}: pick a charge of bill {inv.bill_no}.")
            continue
        left = bc.amount - claimed(bc.pk, note)
        if c["amount"] > left:
            errors.append(
                f"{bc.item.name}: only ₹{left:,.2f} of its ₹{bc.amount:,.2f} is left to claim."
            )
            continue
        cgst, sgst, igst = _gst(c["amount"], bc.gst_rate, inv.interstate)
        out.append(
            DebitNoteCharge(
                position=len(out) + 1,
                item=bc.item,
                bill_charge=bc,
                amount=c["amount"],
                gst_rate=bc.gst_rate,
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                in_stock_cost=bc.in_stock_cost,
            )
        )
    if errors:
        raise ValidationError({"charges": errors})
    return out


def _save(note: DebitNote, data: dict) -> None:
    company = note.company
    inv = (
        PurchaseInvoice.objects.filter(
            pk=data["invoice"], company=company, status=PurchaseInvoice.SUBMITTED
        )
        .select_related("supplier", "branch")
        .first()
    )
    if inv is not None and inv.kind == PurchaseInvoice.DIRECT:
        # A bill without goods receipt (preview service-po/2, 2026-12-11).
        bill_only_notes.check_bill(inv)
        if data.get("charges"):
            data = {**data, "charges": []}
        rows = bill_only_notes.checked_rows(inv, data.get("lines") or [], note)
        _fill(note, inv, {**data, "reason": BILL_ONLY}, rows)
        return
    if data.get("reason") == BILL_ONLY:
        raise ValidationError({"invoice": ["Pick a bill made without goods receipt."]})
    if data.get("reason") == CHARGES:
        charge_bill(inv)
        _fill(note, inv, data, [], _claims(inv, data, note))
        return
    rates.regular_bill(inv)
    if data.get("reason") == CASH:
        _fill(note, inv, data, _cash_lines(inv, data.get("lines") or []))
        return
    if data.get("reason") == RATE:
        rows = [
            DebitNoteLine(
                position=n,
                invoice_line=r["il"],
                item=r["il"].item,
                unit=r["il"].unit,
                qty=r["qty"],
                rate=r["il"].rate,
                new_rate=r["new_rate"],
                taxable=r["taxable"],
                gst_rate=r["il"].gst_rate,
                cgst=r["cgst"],
                sgst=r["sgst"],
                igst=r["igst"],
                amount=r["amount"],
            )
            for n, r in enumerate(rates.checked_lines(inv, data.get("lines") or [], rates.DOWN), 1)
        ]
        _fill(note, inv, data, rows, _charges(inv, data))
        return
    rows, errors = [], []
    for n, line in enumerate(data.get("lines") or [], start=1):
        if not line["qty"]:
            continue
        il = (
            inv.lines.select_related("receipt_line", "item", "unit")
            .filter(pk=line["invoice_line"])
            .first()
        )
        if il is None:
            errors.append(f"Line {n}: pick a line of {inv.number}.")
            continue
        if line.get("return_line") is None:
            errors.append(f"Line {n}: pick a submitted return of {il.item.name}.")
            continue
        rln = (
            PurchaseReturnLine.objects.select_related("ret")
            .filter(
                pk=line["return_line"],
                ret__status=PurchaseReturn.SUBMITTED,
                receipt_line=il.receipt_line,
            )
            .first()
        )
        if rln is None or line.get("return_line") is None:
            errors.append(f"Line {n}: pick a submitted return of {il.item.name} from that receipt.")
            continue
        left = _left(il, rln, note if note.pk else None)
        if line["qty"] > left:
            errors.append(
                f"Line {n}: only {_plain(left)} {il.unit.short_name} of {il.item.name} "
                "was sent back and is still to be debited."
            )
            continue
        taxable = money(line["qty"] * il.rate)
        cgst, sgst, igst = _gst(taxable, il.gst_rate, inv.interstate)
        rows.append(
            DebitNoteLine(
                position=len(rows) + 1,
                invoice_line=il,
                return_line=rln,
                item=il.item,
                unit=il.unit,
                qty=line["qty"],
                rate=il.rate,
                taxable=taxable,
                gst_rate=il.gst_rate,
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                amount=taxable + cgst + sgst + igst,
            )
        )
    if errors:
        raise ValidationError({"lines": errors})
    _fill(note, inv, data, rows, _charges(inv, data))


def _cash_lines(inv: PurchaseInvoice, lines: list[dict]) -> list[DebitNoteLine]:
    """A cash discount: per line the % off the bill rate on the qty kept."""
    rows, errors = [], []
    for n, line in enumerate(lines, start=1):
        qty, pct = line.get("qty") or ZERO, line.get("discount_pct") or ZERO
        if not qty or not pct:
            continue
        il = inv.lines.select_related("item", "unit").filter(pk=line["invoice_line"]).first()
        if il is None:
            errors.append(f"Line {n}: pick a line of {inv.number}.")
            continue
        kept = rates.kept_qty(il)
        if qty > kept:
            errors.append(
                f"Line {n}: only {_plain(kept)} {il.unit.short_name} of {il.item.name} "
                "was billed and kept."
            )
            continue
        taxable = money(qty * il.rate * pct / 100)
        cgst, sgst, igst = _gst(taxable, il.gst_rate, inv.interstate)
        rows.append(
            DebitNoteLine(
                position=len(rows) + 1,
                invoice_line=il,
                item=il.item,
                unit=il.unit,
                qty=qty,
                rate=il.rate,
                discount_pct=pct,
                new_rate=(il.rate * (100 - pct) / 100).quantize(Decimal("0.000001")),
                taxable=taxable,
                gst_rate=il.gst_rate,
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                amount=taxable + cgst + sgst + igst,
            )
        )
    if errors:
        raise ValidationError({"lines": errors})
    return rows


def _fill(
    note: DebitNote,
    inv: PurchaseInvoice,
    data: dict,
    rows: list[DebitNoteLine],
    charges: list[DebitNoteCharge] = (),
) -> None:
    note.invoice, note.supplier, note.branch = inv, inv.supplier, inv.branch
    note.interstate = inv.interstate
    note.note_date = data["note_date"]
    note.reason = data.get("reason") or "returned"
    note.supplier_note_no = data.get("supplier_note_no", "").strip()
    note.supplier_note_date = data.get("supplier_note_date")
    note.notes = data.get("notes", "").strip()
    both = [*rows, *charges]
    note.taxable_total = sum((r.taxable for r in rows), ZERO) + sum(
        (c.amount for c in charges), ZERO
    )
    note.cgst_total = sum((r.cgst for r in both), ZERO)
    note.sgst_total = sum((r.sgst for r in both), ZERO)
    note.igst_total = sum((r.igst for r in both), ZERO)
    exact = note.taxable_total + note.cgst_total + note.sgst_total + note.igst_total
    note.total = exact.quantize(RUPEE, rounding=ROUND_HALF_UP)
    note.round_off = note.total - exact
    note.save()
    note.lines.all().delete()
    for r in rows:
        r.note = note
    DebitNoteLine.objects.bulk_create(rows)
    note.charges.all().delete()
    for c in charges:
        c.note = note
    DebitNoteCharge.objects.bulk_create(charges)


# Posting ---------------------------------------------------------------------


def _plan(note: DebitNote, preview: bool = False, work=None):
    """The GL lines, and each line's receipt value back into "Goods Received
    but Bills not Received" (worked out in turn, so the line that settles a
    receipt line takes exactly what is left)."""
    company = note.company
    lines = list(
        note.lines.select_related("item", "invoice_line__receipt_line", "return_line__ret")
    )
    if work is None:
        work = {}
        for ln in lines:
            rl = ln.invoice_line.receipt_line
            work.setdefault(rl.pk, GoodsReceiptLine.objects.get(pk=rl.pk))
    values = {}
    for ln in lines:
        rl = work[ln.invoice_line.receipt_line_id]
        value = grni_value(rl, ln.qty, sign=1)
        values[ln.pk] = value
        rl.debited_qty += ln.qty
        rl.debited_value += value

    def ledger(code):
        if preview:
            from core.models import Ledger
            from posting.accounts import SYSTEM_LEDGERS

            found = Ledger.objects.filter(company=company, system_code=code).first()
            return found or Ledger(company=company, name=SYSTEM_LEDGERS[code][0])
        return accounts.system_ledger(company, code)

    grni = sum(values.values(), ZERO)
    returns = ", ".join(sorted({ln.return_line.ret.number for ln in lines}))
    inv = note.invoice
    back, note.tds_total = tds.note_lines(note, preview)
    gl = [
        GLLine(
            note.supplier,
            debit=note.total - note.tds_total,
            remarks=_less_tds(f"Against bill {inv.bill_no}: reduces what we owe".strip(), note),
        ),
        *back,
        GLLine(ledger(accounts.GRNI), credit=grni, remarks=f"Clears goods sent back on {returns}"),
    ]
    # Charges in the goods' stock cost clear with the goods; any other charge
    # goes back to its own expense ledger. The GST of an item not eligible for
    # GST input was part of its cost, so it comes off the cost, not Input GST.
    charges = list(note.charges.select_related("item"))
    for code, value, field in (
        (accounts.INPUT_CGST, note.cgst_total, "cgst"),
        (accounts.INPUT_SGST, note.sgst_total, "sgst"),
        (accounts.INPUT_IGST, note.igst_total, "igst"),
    ):
        value -= gst_input.blocked_gst(lines, field) + gst_input.blocked_gst(charges, field)
        if value:
            gl.append(GLLine(ledger(code), credit=value, remarks="Input GST reversed"))
    for c in charges:
        if not c.in_stock_cost:
            gl.append(
                GLLine(
                    accounts.cogs_ledger(company, c.item),
                    credit=c.amount + gst_input.blocked_gst([c]),
                    remarks=f"{c.item.name} claimed from the supplier",
                )
            )
    cleared = (
        note.taxable_total
        + gst_input.blocked_gst(lines)
        + gst_input.blocked_gst([c for c in charges if c.in_stock_cost])
        - sum((c.amount for c in charges if not c.in_stock_cost), ZERO)
    )
    if grni != cleared:
        gl.append(
            _side(
                ledger(accounts.PRICE_DIFFERENCE),
                grni - cleared,
                "Bill value differs from the receipt value",
            )
        )
    if note.round_off:
        gl.append(_side(ledger(accounts.ROUND_OFF), -note.round_off, ""))
    return gl, values


def _less_tds(remarks: str, note: DebitNote) -> str:
    if note.tds_total:
        return f"{remarks}, less TDS ₹{tds._plain(note.tds_total)} taken back"
    return remarks


def _rate_plan(note: DebitNote, preview: bool = False):
    """A lower agreed rate: Dr the supplier; Cr the stock still on hand and
    "Purchase Price Difference"; Cr the input GST; Round Off."""
    lines = list(
        note.lines.select_related("item", "invoice_line__receipt_line", "invoice_line__item")
    )
    split, revalue, per_line = rates.plan(note, lines, rates.DOWN, preview)
    inv = note.invoice
    back, note.tds_total = tds.note_lines(note, preview)
    gl = [
        GLLine(
            note.supplier,
            debit=note.total - note.tds_total,
            remarks=_less_tds(f"Against bill {inv.bill_no}: rate charged higher".strip(), note),
        ),
        *back,
        *split,
        *rates.gst_lines(note, rates.DOWN, preview, lines),
    ]
    if note.round_off:
        gl.append(
            _side(system_ledger(note.company, accounts.ROUND_OFF, preview), -note.round_off, "")
        )
    return gl, revalue, per_line


def _cash_plan(note: DebitNote, preview: bool = False):
    """A cash discount: Dr the supplier; Cr "Discount Received" (income, the
    goods' cost unchanged); Cr the input GST; Round Off."""
    lines = list(note.lines.select_related("item"))
    inv = note.invoice
    back, note.tds_total = tds.note_lines(note, preview)
    gl = [
        GLLine(
            note.supplier,
            debit=note.total - note.tds_total,
            remarks=_less_tds(f"Against bill {inv.bill_no}: cash discount".strip(), note),
        ),
        *back,
        # An item not eligible for GST input had its GST in the cost; that
        # part is income too, not Input GST.
        GLLine(
            system_ledger(note.company, accounts.DISCOUNT_RECEIVED, preview),
            credit=note.taxable_total + gst_input.blocked_gst(lines),
            remarks="Cash discount allowed by the supplier",
        ),
        *rates.gst_lines(note, rates.DOWN, preview, lines),
    ]
    if note.round_off:
        gl.append(
            _side(system_ledger(note.company, accounts.ROUND_OFF, preview), -note.round_off, "")
        )
    return gl


def _charge_plan(note: DebitNote, preview: bool = False):
    """Charges claimed back: Dr the supplier; Cr each charge booked to expense
    to its own ledger; a charge in the goods' cost comes off the stock still
    on hand (the receipt's lots are revalued), the share for goods already
    used to "Purchase Price Difference"; Cr the input GST; Round Off."""
    inv = note.invoice
    charges = list(note.charges.select_related("item"))
    back, note.tds_total = tds.note_lines(note, preview)
    names = ", ".join(c.item.name for c in charges) or "charges"
    gl = [
        GLLine(
            note.supplier,
            debit=note.total - note.tds_total,
            remarks=_less_tds(f"Against bill {inv.bill_no}: {names} claimed back".strip(), note),
        ),
        *back,
    ]
    for c in charges:
        if not c.in_stock_cost:
            gl.append(
                GLLine(
                    accounts.cogs_ledger(note.company, c.item),
                    credit=c.amount + gst_input.blocked_gst([c]),
                    remarks=f"{c.item.name} claimed back from the supplier",
                )
            )
    revalue = []
    stock = sum((c.amount + gst_input.blocked_gst([c]) for c in charges if c.in_stock_cost), ZERO)
    if stock:
        # Off the goods the receipt spread its charges on, in that proportion
        # (by the bill's value when the receipt spread none).
        ils = [
            il
            for il in inv.lines.select_related("item", "receipt_line").order_by("position")
            if il.receipt_line_id and il.qty
        ]
        weights = {
            il.pk: il.receipt_line.charges_value * il.qty / il.receipt_line.accepted_qty
            if il.receipt_line.accepted_qty
            else ZERO
            for il in ils
        }
        if not any(weights.values()):
            weights = {il.pk: il.taxable for il in ils}
        ils = [il for il in ils if weights[il.pk] > 0]
        weight = sum(weights.values(), ZERO)
        if not ils:
            raise ValidationError(
                {"charges": ["This bill has no goods for the stock-cost charge to come off."]}
            )
        parts, left = [], stock
        for n, il in enumerate(ils):
            share = left if n == len(ils) - 1 else money(stock * weights[il.pk] / weight)
            left -= share
            parts.append(SimpleNamespace(pk=il.pk, invoice_line=il, qty=il.qty, taxable=share))
        split, revalue, _ = rates.plan(note, parts, rates.DOWN, preview)
        gl += split
    gl += rates.gst_lines(note, rates.DOWN, preview, charges)
    if note.round_off:
        gl.append(
            _side(system_ledger(note.company, accounts.ROUND_OFF, preview), -note.round_off, "")
        )
    return gl, revalue


def _submit_charges(note: DebitNote, user) -> None:
    charges = list(note.charges.select_related("item", "bill_charge"))
    if not charges:
        raise ValidationError({"charges": ["Give the amount to claim on at least one charge."]})
    for c in charges:
        bc = PurchaseInvoiceCharge.objects.select_for_update().get(pk=c.bill_charge_id)
        left = bc.amount - claimed(bc.pk, note)
        if c.amount > left:
            raise ValidationError(
                {"charges": [f"{c.item.name}: only ₹{left:,.2f} is left to claim."]}
            )
    note.number = numbering.next_document_number(
        note.company, KIND, note.note_date, note.branch, doc=note
    )
    note.save(update_fields=["number"])
    gl, revalue = _charge_plan(note)
    voucher = Voucher(note.company, note.branch, note.note_date, KIND, note.pk, note.number, user)
    service.post(voucher, gl=gl, revalue=revalue)
    recost.finish(KIND, note.pk, getattr(note, "cost_follow", None))


def _check_kept(note: DebitNote) -> list[DebitNoteLine]:
    lines = list(note.lines.select_related("item", "invoice_line"))
    if not lines:
        raise ValidationError({"lines": ["Type the agreed rate or discount on at least one line."]})
    for ln in lines:
        kept = rates.kept_qty(ln.invoice_line)
        if ln.qty > kept:
            raise ValidationError(
                {"lines": [f"{ln.item.name}: only {_plain(kept)} was billed and kept."]}
            )
    return lines


def _submit_cash(note: DebitNote, user) -> None:
    _check_kept(note)
    note.number = numbering.next_document_number(
        note.company, KIND, note.note_date, note.branch, doc=note
    )
    note.save(update_fields=["number"])
    voucher = Voucher(note.company, note.branch, note.note_date, KIND, note.pk, note.number, user)
    service.post(voucher, gl=_cash_plan(note))


def _submit_rate(note: DebitNote, user) -> None:
    lines = _check_kept(note)
    note.number = numbering.next_document_number(
        note.company, KIND, note.note_date, note.branch, doc=note
    )
    note.save(update_fields=["number"])
    gl, revalue, per_line = _rate_plan(note)
    voucher = Voucher(note.company, note.branch, note.note_date, KIND, note.pk, note.number, user)
    service.post(voucher, gl=gl, revalue=revalue)
    recost.finish(KIND, note.pk, getattr(note, "cost_follow", None))
    for ln in lines:
        ln.stock_difference, ln.price_difference = per_line[ln.pk]
        ln.save(update_fields=["stock_difference", "price_difference"])


def _submit(note: DebitNote, user) -> None:
    if not user.can(SUBMIT):
        raise PermissionDenied("Your role may save drafts but not submit them.")
    attachments.require_file(note, KIND)
    if note.note_date < (note.invoice.posting_date or note.note_date):
        raise ValidationError(
            {"note_date": [f"The bill was posted on {note.invoice.posting_date:%d-%m-%Y}."]}
        )
    if note.reason == BILL_ONLY:
        bill_only_notes.recheck(note)
        note.number = numbering.next_document_number(
            note.company, KIND, note.note_date, note.branch, doc=note
        )
        note.save(update_fields=["number"])
        gl = bill_only_notes.plan(note)
        voucher = Voucher(
            note.company, note.branch, note.note_date, KIND, note.pk, note.number, user
        )
        service.post(voucher, gl=gl)
        bill_only_notes.order_follows(note, +1)
        _done(note, user)
        return
    if note.reason == RATE:
        _submit_rate(note, user)
        _done(note, user)
        return
    if note.reason == CASH:
        _submit_cash(note, user)
        _done(note, user)
        return
    if note.reason == CHARGES:
        _submit_charges(note, user)
        _done(note, user)
        return
    lines = list(note.lines.select_related("item", "invoice_line", "return_line"))
    if not lines:
        raise ValidationError({"lines": ["Give the quantity to debit on at least one line."]})
    work = {}
    for ln in lines:
        rl_id = ln.invoice_line.receipt_line_id
        if rl_id not in work:
            work[rl_id] = GoodsReceiptLine.objects.select_for_update().get(pk=rl_id)
        rln = PurchaseReturnLine.objects.select_for_update().get(pk=ln.return_line_id)
        ln.return_line = rln
    for ln in lines:
        left = _left(ln.invoice_line, ln.return_line, note)
        if ln.qty > left:
            raise ValidationError(
                {"lines": [f"{ln.item.name}: only {_plain(left)} is still to be debited."]}
            )
    note.number = numbering.next_document_number(
        note.company, KIND, note.note_date, note.branch, doc=note
    )
    note.save(update_fields=["number"])
    gl, values = _plan(note, work=work)
    voucher = Voucher(note.company, note.branch, note.note_date, KIND, note.pk, note.number, user)
    service.post(voucher, gl=gl)
    for ln in lines:
        ln.receipt_value = values[ln.pk]
        ln.save(update_fields=["receipt_value"])
        PurchaseReturnLine.objects.filter(pk=ln.return_line_id).update(
            debited_qty=ln.return_line.debited_qty + ln.qty
        )
        ln.return_line.debited_qty += ln.qty
    for rl in work.values():
        rl.save(update_fields=["debited_qty", "debited_value"])
    _done(note, user)


def _done(note: DebitNote, user) -> None:
    note.status = DebitNote.SUBMITTED
    note.submitted_at = timezone.now()
    note.submitted_by = user
    note.save()


def _cancel(note: DebitNote, user, reason: str) -> None:
    if note.status == DebitNote.SUBMITTED:
        service.cancel(KIND, note.pk, user)
        if note.reason == BILL_ONLY:
            bill_only_notes.order_follows(note, -1)
        for ln in note.lines.select_related("invoice_line").filter(return_line__isnull=False):
            rl = GoodsReceiptLine.objects.select_for_update().get(
                pk=ln.invoice_line.receipt_line_id
            )
            rl.debited_qty -= ln.qty
            rl.debited_value -= ln.receipt_value
            rl.save(update_fields=["debited_qty", "debited_value"])
            rln = PurchaseReturnLine.objects.select_for_update().get(pk=ln.return_line_id)
            rln.debited_qty -= ln.qty
            rln.save(update_fields=["debited_qty"])
    note.status = DebitNote.CANCELLED
    note.cancel_reason = reason[:200]
    note.save()


def invoice_debited(inv: PurchaseInvoice) -> str:
    """Why an invoice cannot be cancelled: the debit notes against it."""
    numbers = DebitNote.objects.filter(invoice=inv, status=DebitNote.SUBMITTED).values_list(
        "number", flat=True
    )
    return ", ".join(numbers)


# A new note from an invoice or a return --------------------------------------


def _pairs(invoice_lines, return_lines) -> list[dict]:
    out = []
    used: dict[int, Decimal] = {}
    for il in invoice_lines:
        rl = il.receipt_line
        for rln in return_lines:
            if rln.receipt_line_id != rl.pk:
                continue
            left = _left(il, rln) - used.get(rl.pk, ZERO)
            if left <= 0:
                continue
            used[rl.pk] = used.get(rl.pk, ZERO) + left
            out.append(
                {
                    "invoice_line": il.pk,
                    "return_line": rln.pk,
                    "return_number": rln.ret.number,
                    "item": il.item_id,
                    "item_name": il.item.name,
                    "item_number": il.item.item_number,
                    "hsn": il.item.hsn,
                    "unit_name": il.unit.short_name or il.unit.name,
                    "billed_qty": _plain(il.qty),
                    "left_qty": _plain(left),
                    "qty": _plain(left),
                    "rate": _plain(il.rate),
                    "gst_rate": _plain(il.gst_rate),
                }
            )
    return out


def _submitted_return_lines(**where):
    return list(
        PurchaseReturnLine.objects.select_related("ret")
        .filter(ret__status=PurchaseReturn.SUBMITTED, **where)
        .order_by("ret__return_date", "ret_id", "position")
    )


def _draft_for(inv: PurchaseInvoice, lines: list[dict]) -> dict:
    ils = {il.pk: il for il in inv.lines.select_related("receipt_line")}
    pairs = [(ils[x["invoice_line"]], Decimal(x["qty"])) for x in lines if x["invoice_line"] in ils]
    if not lines:
        raise ValidationError(
            {
                "detail": "Nothing billed on this invoice has been sent back and not yet "
                "debited. Make a Purchase Return from the goods receipt first."
            }
        )
    return _text(
        {
            "invoice": inv.pk,
            "invoice_number": inv.number,
            "bill_no": inv.bill_no,
            "bill_date": inv.bill_date,
            "supplier": inv.supplier_id,
            "supplier_name": inv.supplier.name,
            "branch": inv.branch_id,
            "interstate": inv.interstate,
            "lines": lines,
            "charges": bill_shares(inv, pairs) if lines else [],
            "charge_items": charge_items(),
        }
    )


def _draft_from_invoice(inv: PurchaseInvoice) -> dict:
    ils = list(inv.lines.select_related("receipt_line", "item", "unit"))
    rls = _submitted_return_lines(receipt_line__in=[il.receipt_line_id for il in ils])
    return _draft_for(inv, _pairs(ils, rls))


def _draft_from_return(r: PurchaseReturn) -> dict:
    rls = _submitted_return_lines(ret=r)
    ils = list(
        PurchaseInvoiceLine.objects.select_related("receipt_line", "item", "unit", "invoice")
        .filter(
            receipt_line__in=[x.receipt_line_id for x in rls],
            invoice__status=PurchaseInvoice.SUBMITTED,
        )
        .order_by("invoice__posting_date", "invoice_id", "position")
    )
    by_invoice: dict[int, list] = {}
    for il in ils:
        by_invoice.setdefault(il.invoice_id, []).append(il)
    for group in by_invoice.values():
        if lines := _pairs(group, rls):
            return _draft_for(group[0].invoice, lines)
    raise ValidationError(
        {
            "detail": "These goods are not billed yet: once the supplier's bill is entered, "
            "make the Debit Note from it. If the bill leaves them out, no Debit Note is needed."
        }
    )


# Views -----------------------------------------------------------------------


def _note(request, pk: int, lock: bool = False) -> DebitNote:
    rows = DebitNote.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    note = rows.select_related("company", "invoice").first()
    if note is None or "purchase" not in note.company.modules:
        raise NotFound("No such debit note.")
    return note


# Each column search of the Debit Note list (DebitNotes.tsx COLUMNS).
NOTE_SEARCHES = {
    "number": ["number", paging.draft_number],
    "date": [paging.date_search("note_date")],
    "supplier": ["supplier__name"],
    "invoice": ["invoice__number", "invoice__bill_no"],
    "reason": [paging.choice_search("reason", DebitNote.REASONS)],
    "total": [paging.amount_search("total")],
    "status": [paging.choice_search("status", DebitNote.STATUSES)],
    "taxable": [paging.amount_search("taxable_total")],
    "supplier_note": ["supplier_note_no"],
    "gstin": ["supplier__party__gstin"],
    "branch": ["branch__name"],
    "made_by": ["created_by__full_name", "created_by__email"],
}
NOTE_SORTS = {
    "number": "number",
    "date": "note_date",
    "supplier": "supplier__name",
    "invoice": "invoice__number",
    "reason": "reason",
    "total": "total",
    "status": "status",
    "taxable": "taxable_total",
    "supplier_note": "supplier_note_no",
    "gstin": "supplier__party__gstin",
    "branch": "branch__name",
    "made_by": "created_by__full_name",
}


def _note_page(rows, params) -> dict:
    """?page=N: one page of 25 for the Debit Note list (core/paging.py entry_page)."""
    return paging.entry_page(
        rows,
        params,
        lambda shown: [_note_out(n, lines=False) for n in shown],
        searches=NOTE_SEARCHES,
        sorts=NOTE_SORTS,
        then=("-note_date", "-pk"),
        totals={"total": "total", "taxable": "taxable_total"},
    )


class NoteListView(APIView):
    """GET ?view=submitted|draft|cancelled|all&q=text. POST makes a draft (or,
    with "submit": true, submits it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = _notes(company)
        view = request.query_params.get("view", "submitted")
        if view in (DebitNote.DRAFT, DebitNote.SUBMITTED, DebitNote.CANCELLED):
            rows = rows.filter(status=view)
        for word in request.query_params.get("q", "").split():
            rows = rows.filter(
                Q(number__icontains=word)
                | Q(supplier__name__icontains=word)
                | Q(invoice__number__icontains=word)
                | Q(invoice__bill_no__icontains=word)
            ).distinct()
        if "page" in request.query_params:
            return Response(_note_page(rows, request.query_params))
        return Response([_note_out(n, lines=False) for n in rows[:1000]])

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        serializer = NoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        note = DebitNote(company=company, created_by=request.user, note_date=data["note_date"])
        _save(note, data)
        if data.get("submit"):
            _check(request, SUBMIT)
            if refused := attachments.refuse_submit(note, KIND):
                return refused
            _submit(note, request.user)
        return Response(_fresh(note), status=status.HTTP_201_CREATED)


class NoteDetailView(APIView):
    """GET one note; PATCH a draft (with "submit": true, also submit it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(_fresh(_note(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        note = _note(request, pk, lock=True)
        if note.status != DebitNote.DRAFT:
            raise ValidationError(
                {
                    "detail": "A submitted debit note cannot be changed. "
                    "Cancel it and make a new one."
                }
            )
        serializer = NoteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        _save(note, data)
        if data.get("submit"):
            _check(request, SUBMIT)
            if refused := attachments.refuse_submit(note, KIND):
                return refused
            _submit(note, request.user)
        return Response(_fresh(note))


class NoteCancelView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CANCEL)
        note = _note(request, pk, lock=True)
        if note.status == DebitNote.CANCELLED:
            raise ValidationError({"detail": "This debit note is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(note, request.user, reason)
        return Response(_fresh(note))


class NoteDraftFromView(APIView):
    """GET ?invoice=ID or ?return=ID: a new note's lines, for "Create ▾ › Debit Note"."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        q = request.query_params
        if (v := q.get("invoice", "")).isdigit():
            inv = PurchaseInvoice.objects.filter(
                pk=int(v), company=company, status=PurchaseInvoice.SUBMITTED
            ).first()
            if inv is None:
                raise ValidationError({"invoice": ["Pick a submitted purchase invoice."]})
            if inv.kind == PurchaseInvoice.DIRECT:
                bill_only_notes.check_bill(inv)
                if not (lines := bill_only_notes.draft_lines(inv)):
                    raise ValidationError(
                        {
                            "detail": "Nothing on this bill takes a debit note: only goods "
                            "not kept in stock do, and what is left of them is debited."
                        }
                    )
                return Response({**_draft_for(inv, lines), "reason": BILL_ONLY})
            if q.get("reason") in REPRICED:
                rates.regular_bill(inv)
                if not (lines := rates.draft_lines(inv)):
                    raise ValidationError(
                        {"detail": "Nothing on this bill is left to change the rate of."}
                    )
                return Response({**_draft_for(inv, lines), "reason": q["reason"]})
            if q.get("reason") == CHARGES:
                charge_bill(inv)
                if not (claims := claim_lines(inv)):
                    raise ValidationError(
                        {
                            "detail": "Nothing is left to claim: this bill has no charges, "
                            "or they are all claimed back already."
                        }
                    )
                return Response(
                    _text(
                        {
                            "invoice": inv.pk,
                            "invoice_number": inv.number,
                            "bill_no": inv.bill_no,
                            "bill_date": inv.bill_date,
                            "supplier": inv.supplier_id,
                            "supplier_name": inv.supplier.name,
                            "branch": inv.branch_id,
                            "interstate": inv.interstate,
                            "lines": [],
                            "charges": claims,
                            "charge_items": charge_items(),
                            "reason": CHARGES,
                        }
                    )
                )
            return Response(_draft_from_invoice(inv))
        if (v := q.get("return", "")).isdigit():
            r = PurchaseReturn.objects.filter(
                pk=int(v), company=company, status=PurchaseReturn.SUBMITTED
            ).first()
            if r is None:
                raise ValidationError({"return": ["Pick a submitted purchase return."]})
            return Response(_draft_from_return(r))
        raise ValidationError({"detail": "Name the invoice or the return."})
