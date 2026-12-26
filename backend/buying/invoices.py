"""Purchase invoices (Sidharth, 2026-11-15, preview 67): the supplier's bill,
entered against goods receipts.

Each line bills a quantity of a receipt line still to be billed, at the bill's
rate. The bill's grand total is typed in ("Supplier's Bill Total") and Submit
needs ours to match it; a difference under a rupee goes to Round Off.

Submit posts (posting.service):
* Dr "Goods Received but Bills not Received": the receipt value of what is
  billed (goods plus the charges the receipt added to stock cost);
* Dr the item's stock ledger for the rate difference on the stock still on
  hand (its lots are revalued), Dr "Purchase Price Difference" for the rest;
* Dr Input CGST / SGST / IGST; Dr the expense ledger of charges that were not
  added to stock cost; Dr/Cr Round Off;
* Cr the supplier, with due dates from the credit term counted from the bill
  date (Sidharth, 2026-11-15).
It moves no stock: the receipt brought the goods in.

An import bill (Sidharth, 2026-12-03, previews mockups/import-bill/1-2) bills
receipts in the supplier's currency: rates, charges and the bill total are typed
in that currency with the bill's exchange rate (starting at the receipt's), and
kept in rupees at that rate as on any bill. It has no GST (import IGST and duty
are paid on the bill of entry, a later entry) and no Bill Check (built for Indian
GST bills). A rate other than the receipt's makes a rate difference like any.
"""

from __future__ import annotations

import datetime
import html as html_lib
from collections import defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import F, Min, Q, Value
from django.db.models.functions import Replace, Upper
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import bill_check, gst_input, order_advances, tds
from buying.api import CANCEL, CREATE, SUBMIT, VIEW, _check, _company, _plain, orders_insurance
from buying.models import (
    GoodsReceipt,
    GoodsReceiptLine,
    PurchaseInvoice,
    PurchaseInvoiceCharge,
    PurchaseInvoiceDue,
    PurchaseInvoiceLine,
    PurchaseOrder,
)
from buying.receipts import _draft_bills
from core import attachments, duplicates, mail, numbering, paging
from core.api import Signed
from core.companies import visible_companies
from core.credit_terms import summary as term_summary
from core.items import held_as
from core.models import Branch, CreditTerm, FiscalYear, Item, Ledger
from core.notifications import notify, people_with_roles
from core.price_lists import is_locked
from core.printout import indian
from posting import accounts, recost, service
from posting.models import GLEntry, StockLot, StockMove
from posting.service import GLLine, Revalue, Voucher, money
from tenancy.context import tenant_atomic

KIND = "purchase_invoice"
ZERO = Decimal("0")
RUPEE = Decimal("1")


def _text(value):
    """Decimals as strings (never floats) all through a reply."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _text(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_text(v) for v in value]
    return value


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def _receipt_rate(rl: GoodsReceiptLine) -> Decimal:
    """The order's rate per unit after discount, before GST."""
    ol = rl.order_line
    return (ol.taxable / ol.qty).quantize(Decimal("0.000001")) if ol.qty else ZERO


def _unbilled(rl: GoodsReceiptLine) -> Decimal:
    """What a bill may still take: a supplier may bill goods we sent back
    (a debit note then settles them), so returns do not lower this."""
    return max(rl.accepted_qty - rl.billed_qty, ZERO)


def _to_bill(rl: GoodsReceiptLine) -> Decimal:
    """What a new bill is offered: received, less billed and sent back."""
    return max(rl.accepted_qty - rl.billed_qty - rl.returned_qty, ZERO)


def open_qty(rl: GoodsReceiptLine) -> Decimal:
    """Received goods still waiting in "Goods Received but Bills not
    Received": not billed, not sent back (a debit note puts back what it
    settles of a return that had been billed)."""
    return rl.accepted_qty - rl.billed_qty - rl.returned_qty + rl.debited_qty


def open_value(rl: GoodsReceiptLine) -> Decimal:
    return rl.value - rl.billed_value - rl.returned_value + rl.debited_value


def grni_value(rl: GoodsReceiptLine, qty: Decimal, sign: int = -1) -> Decimal:
    """The receipt value `qty` moves in or out of "Goods Received but Bills not
    Received" (sign -1 for a bill or a return, +1 for a debit note). The
    document that brings the line's open quantity to nil takes exactly what is
    left, so no paisa stays behind."""
    if open_qty(rl) + sign * qty == 0:
        return abs(open_value(rl))
    return money(rl.value * qty / rl.accepted_qty) if rl.accepted_qty else ZERO


def _gst(taxable: Decimal, rate: Decimal, interstate: bool) -> tuple[Decimal, Decimal, Decimal]:
    tax = money(taxable * rate / 100)
    if interstate:
        return ZERO, ZERO, tax
    cgst = money(tax / 2)
    return cgst, tax - cgst, ZERO


# Reading ---------------------------------------------------------------------


def _invoices(company):
    return (
        PurchaseInvoice.objects.filter(company=company)
        .select_related(
            "supplier__party", "branch", "credit_term", "created_by", "submitted_by", "original"
        )
        .prefetch_related("receipts", "dues")
    )


def _receipt_lines():
    return GoodsReceiptLine.objects.select_related(
        "receipt", "order_line__order", "item", "unit"
    ).filter(receipt__status=GoodsReceipt.SUBMITTED)


def is_import(inv: PurchaseInvoice) -> bool:
    return inv.currency != "INR"


def _fc(value: Decimal, rate: Decimal) -> Decimal:
    """An amount in the supplier's currency, in rupees at `rate`."""
    return money(value * rate)


def _batches(rl: GoodsReceiptLine) -> list[dict]:
    """The batches the received goods went into (the GRN line's bins), each once,
    so the invoice can link them to Batch Trace (Sidharth, 2026-12-01)."""
    seen: dict[int, dict] = {}
    for p in rl.putaways.all():
        if p.batch_id and p.batch_id not in seen:
            seen[p.batch_id] = {"id": p.batch_id, "number": p.batch.number}
    return list(seen.values())


def _line_out(ln: PurchaseInvoiceLine, inv: PurchaseInvoice) -> dict:
    rl = ln.receipt_line
    unbilled = _unbilled(rl) + (ln.qty if inv.status == PurchaseInvoice.SUBMITTED else ZERO)
    return {
        "id": ln.pk,
        "receipt_line": rl.pk,
        "receipt": rl.receipt_id,
        "receipt_number": rl.receipt.number,
        "order_number": rl.order_line.order.number,
        "item": ln.item_id,
        "item_name": ln.item.name,
        "item_number": ln.item.item_number,
        "held_as": held_as(ln.item),
        "gst_not_eligible": ln.item.gst_not_eligible,
        "hsn": ln.item.hsn,
        "unit": ln.unit_id,
        "unit_name": ln.unit.short_name or ln.unit.name,
        "unbilled_qty": _plain(unbilled),
        "qty": _plain(ln.qty),
        "receipt_rate": _plain(_receipt_rate(rl)),
        "batches": _batches(rl),
        "rate_locked": is_locked(rl.order_line.rate_source),
        "rate_source": rl.order_line.rate_source,
        "rate": _plain(ln.rate),
        "taxable": ln.taxable,
        "gst_rate": _plain(ln.gst_rate),
        "cgst": ln.cgst,
        "sgst": ln.sgst,
        "igst": ln.igst,
        "amount": ln.amount,
        "receipt_value": ln.receipt_value,
        "stock_difference": ln.stock_difference,
        "price_difference": ln.price_difference,
        "fc_rate": _plain(ln.fc_rate) if ln.fc_rate is not None else None,
        "fc_amount": ln.fc_amount,
    }


def _charge_out(c: PurchaseInvoiceCharge) -> dict:
    return {
        "id": c.pk,
        "item": c.item_id,
        "item_name": c.item.name,
        "sac": c.item.hsn,
        "amount": c.amount,
        "gst_rate": _plain(c.gst_rate),
        "cgst": c.cgst,
        "sgst": c.sgst,
        "igst": c.igst,
        "in_stock_cost": c.in_stock_cost,
        "fc_amount": c.fc_amount,
    }


def _invoice_out(inv: PurchaseInvoice, lines: bool = True) -> dict:
    from buying.reverse_charge import needs_self_invoice

    party = inv.supplier.party
    dues = list(inv.dues.all())
    receipts = list(inv.receipts.all())
    data = {
        "id": inv.pk,
        "company": inv.company_id,
        "kind": inv.kind,
        "kind_label": inv.get_kind_display(),
        "original": inv.original_id,
        "original_number": inv.original.number if inv.original_id else "",
        "original_bill_no": inv.original.bill_no if inv.original_id else "",
        "original_bill_date": inv.original.bill_date if inv.original_id else None,
        "number": inv.number,
        "status": inv.status,
        "status_label": inv.get_status_display(),
        "supplier": inv.supplier_id,
        "supplier_name": inv.supplier.name,
        "supplier_gstin": party.gstin if party else "",
        "branch": inv.branch_id,
        "branch_name": inv.branch.name,
        "bill_no": inv.bill_no,
        "bill_date": inv.bill_date,
        "posting_date": inv.posting_date,
        "credit_term": inv.credit_term_id,
        "credit_term_name": inv.credit_term.name if inv.credit_term else "",
        "credit_term_summary": term_summary(inv.credit_term) if inv.credit_term else "",
        "bill_total": inv.bill_total,
        "currency": inv.currency,
        "exchange_rate": _plain(inv.exchange_rate) if inv.exchange_rate is not None else None,
        "fc_bill_total": inv.fc_bill_total,
        "fc_total": inv.fc_total,
        "interstate": inv.interstate,
        "taxable_total": inv.taxable_total,
        "cgst_total": inv.cgst_total,
        "sgst_total": inv.sgst_total,
        "igst_total": inv.igst_total,
        "round_off": inv.round_off,
        "total": inv.total,
        "tds_total": inv.tds_total,
        "reverse_charge": inv.reverse_charge,
        "reverse_charge_reason": inv.reverse_charge_reason,
        "rcm_input_credit": inv.rcm_input_credit,
        "self_invoice_no": inv.self_invoice_no,
        "needs_self_invoice": inv.reverse_charge and needs_self_invoice(party),
        "notes": inv.notes,
        "cancel_reason": inv.cancel_reason,
        "receipts": [{"id": r.pk, "number": r.number} for r in receipts],
        "first_due": dues[0].due_date if dues else None,
        "created_by_name": inv.created_by.display_name if inv.created_by else "",
        "created_at": inv.created_at,
        "submitted_at": inv.submitted_at,
        "submitted_by_name": inv.submitted_by.display_name if inv.submitted_by else "",
    }
    if lines:
        rows = inv.lines.select_related(
            "item", "unit", "receipt_line__receipt", "receipt_line__order_line__order"
        ).prefetch_related("receipt_line__putaways__batch")
        data["lines"] = [_line_out(ln, inv) for ln in rows]
        data["charges"] = [_charge_out(c) for c in inv.charges.select_related("item")]
        data["dues"] = [{"due_date": d.due_date, "amount": d.amount} for d in dues] or _due_rows(
            inv
        )
        if is_import(inv) and inv.exchange_rate:
            for d in data["dues"]:
                d["fc_amount"] = money(d["amount"] / inv.exchange_rate)
        data["orders"] = sorted({(r["order_number"]) for r in data["lines"] if r["order_number"]})
        data["insurance"] = orders_insurance(
            PurchaseOrder.objects.filter(receipts__in=receipts)
            .distinct()
            .select_related("insurance_policy__insurer")
        )
        data["entries"] = _entries(inv)
        data["tds"] = tds.box(inv)
        data["order_advances"] = order_advances.invoice_box(inv)
        from selling.in_place import made_by

        data["made_by"] = made_by("purchase_invoice", inv)  # Goods Stay in Place
        if inv.kind == PurchaseInvoice.SUPPLEMENTARY:
            from buying.supplementary import rate_line_out

            data["rate_lines"] = [
                rate_line_out(ln)
                for ln in inv.rate_lines.select_related(
                    "item", "unit", "original_line__receipt_line"
                )
            ]
        if inv.kind == PurchaseInvoice.DIRECT:
            from buying.direct_bills import lines_of
            from buying.expense_against import rows_out

            data["expense_lines"] = lines_of(inv)
            from buying.landed_cost import stock_cost

            data["against"] = rows_out(inv)
            # Freight/CHA into the goods' cost (buying/landed_cost.py): its tags lock at Submit.
            data["stock_cost"] = stock_cost(inv)
        data["later"] = [
            {"id": x.pk, "number": x.number, "kind": "supplementary", "total": x.total}
            for x in inv.supplementaries.filter(status=PurchaseInvoice.SUBMITTED)
        ] + [
            {"id": n.pk, "number": n.number, "kind": "debit_note", "total": n.total}
            for n in inv.debit_notes.filter(status="submitted")
        ]
    return _text(data)


def _fresh(inv: PurchaseInvoice) -> dict:
    return _invoice_out(_invoices(inv.company).get(pk=inv.pk))


def _entries(inv: PurchaseInvoice) -> list[dict]:
    """The GL lines: as posted for a submitted invoice, else what Submit would post."""
    if inv.status == PurchaseInvoice.SUBMITTED:
        rows = GLEntry.objects.filter(
            voucher_type=KIND, voucher_id=inv.pk, is_reversal=False
        ).select_related("ledger")
        return [
            {"ledger": e.ledger.name, "why": e.remarks, "debit": e.debit, "credit": e.credit}
            for e in rows
        ]
    if inv.status == PurchaseInvoice.DRAFT and inv.kind == PurchaseInvoice.SUPPLEMENTARY:
        from buying.supplementary import entries

        return entries(inv)
    if inv.status == PurchaseInvoice.DRAFT and inv.kind == PurchaseInvoice.DIRECT:
        from buying.direct_bills import entries as direct_entries

        return direct_entries(inv)
    if inv.status != PurchaseInvoice.DRAFT or not inv.lines.exists():
        return []
    try:
        plan = _plan(inv, preview=True)
    except ValidationError as exc:
        return [{"ledger": "", "why": _first_error(exc), "debit": "", "credit": ""}]
    return [
        {"ledger": g.ledger.name, "why": g.remarks, "debit": g.debit, "credit": g.credit}
        for g in plan.gl
    ]


def _first_error(exc: ValidationError) -> str:
    detail = exc.detail
    while isinstance(detail, list | dict):
        detail = next(iter(detail.values())) if isinstance(detail, dict) else detail[0]
    return str(detail)


# Due dates -------------------------------------------------------------------


def _due_rows(inv: PurchaseInvoice) -> list[dict]:
    """The credit term's parts as due dates, each counted from the bill date
    (Sidharth, 2026-11-15); the last part takes what is left."""
    total = (inv.total or ZERO) - inv.tds_total
    day = inv.bill_date or inv.posting_date
    if not total or day is None:
        return []
    parts = list(inv.credit_term.parts.all()) if inv.credit_term else []
    if not parts:
        return [{"due_date": day, "amount": total}]
    rows, left = [], total
    for n, p in enumerate(parts):
        amount = left if n == len(parts) - 1 else money(total * p.percent / 100)
        left -= amount
        rows.append({"due_date": day + datetime.timedelta(days=p.days), "amount": amount})
    return rows


# Saving ----------------------------------------------------------------------


class LineSerializer(serializers.Serializer):
    receipt_line = serializers.IntegerField()
    qty = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0"))
    rate = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0"))
    gst_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("100")
    )


class ChargeSerializer(serializers.Serializer):
    item = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0"))
    gst_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("100")
    )
    in_stock_cost = serializers.BooleanField(default=False)


class InvoiceSerializer(serializers.Serializer):
    supplier = serializers.IntegerField()
    branch = serializers.IntegerField()
    bill_no = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    bill_date = serializers.DateField(required=False, allow_null=True)
    posting_date = serializers.DateField(required=False, allow_null=True)
    credit_term = serializers.IntegerField(required=False, allow_null=True)
    bill_total = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, allow_null=True
    )
    # An import bill: rupees per unit of the receipts' currency. Its rates,
    # charges and bill_total are then in that currency.
    exchange_rate = serializers.DecimalField(
        max_digits=18, decimal_places=9, required=False, allow_null=True, min_value=Decimal("0")
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    lines = LineSerializer(many=True, required=False, default=list)
    charges = ChargeSerializer(many=True, required=False, default=list)
    submit = serializers.BooleanField(required=False, default=False)
    # Why Submit goes ahead though the supplier's bill differs (buying/bill_check.py).
    bill_check_reason = serializers.CharField(required=False, allow_blank=True, default="")


def _save(inv: PurchaseInvoice, data: dict) -> None:
    company = inv.company
    supplier = Ledger.objects.filter(
        pk=data["supplier"], company=company, party_side="supplier", party__isnull=False
    ).first()
    if supplier is None:
        raise ValidationError({"supplier": ["Pick a supplier of this company."]})
    branch = Branch.objects.filter(pk=data["branch"], company=company).first()
    if branch is None:
        raise ValidationError({"branch": ["Pick a branch of this company."]})
    term = None
    if data.get("credit_term"):
        term = CreditTerm.objects.filter(pk=data["credit_term"]).first()
        if term is None:
            raise ValidationError({"credit_term": ["Pick a credit term from the list."]})

    rows, errors, seen = [], [], set()
    interstate = None
    currency = None
    for n, line in enumerate(data.get("lines") or [], start=1):
        rl = _receipt_lines().filter(pk=line["receipt_line"], receipt__company=company).first()
        if rl is None:
            errors.append(f"Line {n}: pick a line of a submitted goods receipt.")
            continue
        if currency is None:
            currency = rl.receipt.currency
        elif rl.receipt.currency != currency:
            errors.append(
                f"Line {n}: {rl.receipt.number} is in {rl.receipt.currency}, the bill in "
                f"{currency}. Bill each currency on its own."
            )
            continue
        if rl.receipt.supplier_id != supplier.pk or rl.receipt.branch_id != branch.pk:
            errors.append(f"Line {n}: {rl.receipt.number} is of another supplier or branch.")
            continue
        if rl.pk in seen:
            errors.append(f"Line {n}: {rl.item.name} of {rl.receipt.number} is billed twice.")
            continue
        seen.add(rl.pk)
        if line["qty"] <= 0:
            errors.append(f"Line {n}: give the quantity billed.")
            continue
        if line["qty"] > _unbilled(rl):
            errors.append(
                f"Line {n}: only {_plain(_unbilled(rl))} {rl.unit.short_name} of {rl.item.name} "
                f"on {rl.receipt.number} is still to be billed."
            )
            continue
        order = rl.order_line.order
        interstate = order.interstate if interstate is None else interstate
        taxable = money(line["qty"] * line["rate"])
        cgst, sgst, igst = _gst(taxable, line["gst_rate"], interstate)
        rows.append(
            PurchaseInvoiceLine(
                position=n,
                receipt_line=rl,
                item=rl.item,
                unit=rl.unit,
                qty=line["qty"],
                rate=line["rate"],
                taxable=taxable,
                gst_rate=line["gst_rate"],
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                amount=taxable + cgst + sgst + igst,
            )
        )
    if errors:
        raise ValidationError({"lines": errors})
    currency = currency or (inv.currency if inv.pk else "INR")
    rate = None
    if currency != "INR":
        rate = data.get("exchange_rate")
        if not rate:
            first = rows[0].receipt_line.receipt if rows else None
            rate = first.exchange_rate if first else None
    if interstate is None:
        party = supplier.party
        interstate = bool(party and party.state_code and party.state_code != branch.state_code)
    charges = []
    for n, c in enumerate(data.get("charges") or [], start=1):
        item = Item.objects.filter(pk=c["item"]).first()
        if item is None:
            raise ValidationError({"charges": [f"Charge {n}: pick a charge from the list."]})
        if not c["amount"]:
            continue
        cgst, sgst, igst = _gst(c["amount"], c["gst_rate"], interstate)
        if currency != "INR":
            cgst = sgst = igst = ZERO
        charges.append(
            PurchaseInvoiceCharge(
                position=n,
                item=item,
                amount=c["amount"],
                gst_rate=c["gst_rate"],
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                in_stock_cost=c["in_stock_cost"],
            )
        )

    inv.supplier, inv.branch, inv.credit_term = supplier, branch, term
    inv.bill_no = data.get("bill_no", "").strip()
    inv.bill_date = data.get("bill_date")
    inv.posting_date = data.get("posting_date") or inv.bill_date
    inv.bill_total = data.get("bill_total")
    inv.currency, inv.exchange_rate = currency, rate
    inv.fc_bill_total, inv.fc_total = None, ZERO
    if currency != "INR":
        _in_rupees(inv, rows, charges)
    bill_clash(inv, drafts=True)
    inv.notes = data.get("notes", "").strip()
    inv.interstate = interstate
    both = [*rows, *charges]
    inv.taxable_total = sum((r.taxable for r in rows), ZERO) + sum(
        (c.amount for c in charges), ZERO
    )
    inv.cgst_total = sum((r.cgst for r in both), ZERO)
    inv.sgst_total = sum((r.sgst for r in both), ZERO)
    inv.igst_total = sum((r.igst for r in both), ZERO)
    exact = inv.taxable_total + inv.cgst_total + inv.sgst_total + inv.igst_total
    inv.total = exact.quantize(RUPEE, rounding=ROUND_HALF_UP)
    # The supplier's own rounding wins when it is within a rupee of ours.
    if inv.bill_total is not None and abs(inv.bill_total - exact) < RUPEE:
        inv.total = inv.bill_total
    inv.round_off = inv.total - exact
    if currency != "INR":
        # Rupees at the bill's rate, as typed: no rounding to the rupee.
        inv.total, inv.round_off = exact, ZERO
    inv.save()
    inv.lines.all().delete()
    for r in rows:
        r.invoice = inv
    PurchaseInvoiceLine.objects.bulk_create(rows)
    inv.charges.all().delete()
    for c in charges:
        c.invoice = inv
    PurchaseInvoiceCharge.objects.bulk_create(charges)
    inv.receipts.set({r.receipt_line.receipt_id for r in rows})
    tds.refresh(inv)


def _in_rupees(inv: PurchaseInvoice, rows, charges) -> None:
    """An import bill: what was typed in the supplier's currency becomes the
    fc_ fields, and the rupee fields are those at the exchange rate. No GST.
    The paise lost turning each line into rupees go to the last line, so the
    rupee total is exactly the bill's total at the rate."""
    rate = inv.exchange_rate
    fc_total = ZERO
    for r in rows:
        r.fc_rate, r.fc_amount = r.rate, r.taxable
        r.gst_rate = r.cgst = r.sgst = r.igst = ZERO
        fc_total += r.fc_amount
    for c in charges:
        c.fc_amount = c.amount
        c.gst_rate = ZERO
        fc_total += c.fc_amount
    inv.fc_total = fc_total
    inv.fc_bill_total, inv.bill_total = inv.bill_total, None
    if not rate:
        for r in rows:
            r.taxable = r.amount = r.rate = ZERO
        for c in charges:
            c.amount = ZERO
        return
    if inv.fc_bill_total is not None:
        inv.bill_total = _fc(inv.fc_bill_total, rate)
    for r in rows:
        r.rate = (r.fc_rate * rate).quantize(Decimal("0.000001"))
        r.taxable = r.amount = _fc(r.fc_amount, rate)
    for c in charges:
        c.amount = _fc(c.fc_amount, rate)
    parts = [*rows, *charges]
    if parts:
        gap = _fc(fc_total, rate) - sum((p.taxable if p in rows else p.amount for p in parts), ZERO)
        last = parts[-1]
        if last in rows:
            last.taxable += gap
            last.amount += gap
        else:
            last.amount += gap


# Posting ---------------------------------------------------------------------


@dataclass
class _Plan:
    gl: list[GLLine]
    revalue: list[Revalue]
    per_line: dict[int, tuple[Decimal, Decimal, Decimal]]  # receipt value, stock, goods used
    effect: object = None  # posting.recost.Effect


def _side(ledger: Ledger, value: Decimal, remarks: str) -> GLLine:
    """A signed amount as a debit (positive) or a credit (negative)."""
    if value >= 0:
        return GLLine(ledger, debit=value, remarks=remarks)
    return GLLine(ledger, credit=-value, remarks=remarks)


def _receipt_value(rl: GoodsReceiptLine, qty: Decimal) -> Decimal:
    """The share of the receipt line's stock value this bill clears."""
    return grni_value(rl, qty)


def _lots(rl: GoodsReceiptLine) -> list[StockLot]:
    moves = StockMove.objects.filter(
        voucher_type="goods_receipt",
        voucher_id=rl.receipt_id,
        item_id=rl.item_id,
        is_reversal=False,
        qty__gt=0,
    )
    return list(StockLot.objects.filter(move__in=moves, qty_left__gt=0).order_by("id"))


def rate_split(il, qty: Decimal, diff: Decimal, effect):
    """A change in what `qty` of a billed (or cleared) line cost (signed rupees:
    more is positive), followed to where the receipt's goods are now
    (posting/recost.py): stock still held is revalued, goods used take it into
    the ledger that booked their use. Adds to `effect`; returns (to stock
    still held, to goods used)."""
    company = il.receipt_line.receipt.company
    lots = recost.receipt_lots("goods_receipt", il.receipt_line.receipt_id, il.item_id)
    in_stock = recost.spread(lots, diff, effect, company)
    return in_stock, diff - in_stock


def system_ledger(company, code, preview: bool):
    """A system ledger; a preview names it without making it."""
    if preview:
        from posting.accounts import SYSTEM_LEDGERS

        found = Ledger.objects.filter(company=company, system_code=code).first()
        return found or Ledger(company=company, name=SYSTEM_LEDGERS[code][0])
    return accounts.system_ledger(company, code)


def bill_key(bill_no: str) -> str:
    """A supplier's bill number as compared: capitals and spaces ignored."""
    return "".join((bill_no or "").split()).upper()


def same_bill(inv: PurchaseInvoice, bill_no: str | None = None, drafts: bool = False):
    """Another entry of this supplier's bill `bill_no` (the entry's own number
    by default) in the fiscal year of its bill date, or None. Cancelled
    entries never count; drafts count only when `drafts` is set."""
    key = bill_key(inv.bill_no if bill_no is None else bill_no)
    if not key or not inv.supplier_id:
        return None
    statuses = [PurchaseInvoice.SUBMITTED] + ([PurchaseInvoice.DRAFT] if drafts else [])
    same = (
        PurchaseInvoice.objects.filter(
            company_id=inv.company_id, supplier_id=inv.supplier_id, status__in=statuses
        )
        .exclude(pk=inv.pk)
        .annotate(key=Replace(Upper("bill_no"), Value(" "), Value("")))
        .filter(key=key)
        .order_by("-status", "id")  # a submitted one first
    )
    if inv.bill_date is not None:
        year = _fiscal_year(inv.company, inv.bill_date)
        if year is not None:
            same = same.filter(
                Q(bill_date__gte=year.start_date, bill_date__lte=year.end_date)
                | Q(bill_date__isnull=True)
            )
    for found in same:
        if bill_key(found.bill_no) == key:  # tabs and other spaces too
            return found
    return None


def bill_clash_message(inv: PurchaseInvoice, clash: PurchaseInvoice, bill_no: str = "") -> str:
    bill_no = bill_no or inv.bill_no
    if clash.status == PurchaseInvoice.SUBMITTED:
        where = f"as {clash.number}"
        if clash.bill_date:
            where += f" (bill date {clash.bill_date:%d-%m-%Y})"
    else:
        where = "in a saved draft, not yet submitted"
    return f"{inv.supplier.name}'s bill {bill_no} is already entered {where}."


def bill_clash(inv: PurchaseInvoice, drafts: bool = False) -> None:
    """One supplier's bill number is entered once a fiscal year (Sidharth,
    2026-11-30): refused on Save against submitted bills and other drafts, and
    on Submit against submitted bills. The refusal links to the other entry."""
    if not drafts and inv.supplier_id:
        # Two people submitting the same bill at once: one waits for the other.
        Ledger.objects.select_for_update().filter(pk=inv.supplier_id).first()
    if clash := same_bill(inv, drafts=drafts):
        duplicates.refuse(
            "bill_no",
            bill_clash_message(inv, clash),
            clash,
            "purchase_invoice",
            name=clash.number or f"Draft bill {clash.bill_no}",
        )


def _plan(inv: PurchaseInvoice, preview: bool = False) -> _Plan:
    company = inv.company
    lines = list(
        inv.lines.select_related("item", "receipt_line__receipt", "receipt_line__item").all()
    )
    charges = list(inv.charges.select_related("item"))
    values = {ln.pk: _receipt_value(ln.receipt_line, ln.qty) for ln in lines}
    total_value = sum(values.values(), ZERO)
    # GST of items not eligible for GST input goes into their cost, with the
    # goods' rate difference (Sidharth, 2026-12-24, preview gst-not-eligible/2).
    stock_charges = sum(
        (c.amount + gst_input.blocked_gst([c]) for c in charges if c.in_stock_cost), ZERO
    )

    gl: list[GLLine] = []
    per_line = {}
    # Where the bill's difference from the receipt goes: it follows the goods
    # to where they are now (Sidharth, 2026-12-11, preview cost-follows-goods/1).
    effect = recost.Effect()
    left_charges = stock_charges
    for n, ln in enumerate(lines):
        # The bill's goods plus its share of the stock-cost charges, against
        # what the receipt put into stock for them.
        if n == len(lines) - 1:
            share = left_charges
        else:
            share = money(stock_charges * values[ln.pk] / total_value) if total_value else ZERO
        left_charges -= share
        diff = ln.taxable + gst_input.blocked_gst([ln]) + share - values[ln.pk]
        in_stock = rate_split(ln, ln.qty, diff, effect)[0] if diff else ZERO
        per_line[ln.pk] = (values[ln.pk], in_stock, diff - in_stock)

    def ledger(code):
        if preview:
            from posting.accounts import SYSTEM_LEDGERS

            found = Ledger.objects.filter(company=company, system_code=code).first()
            return found or Ledger(company=company, name=SYSTEM_LEDGERS[code][0])
        return accounts.system_ledger(company, code)

    receipts = ", ".join(sorted({ln.receipt_line.receipt.number for ln in lines}))
    gl.append(GLLine(ledger(accounts.GRNI), debit=total_value, remarks=f"Clears {receipts}"))
    gl += effect.lines()
    for c in charges:
        if not c.in_stock_cost:
            gl.append(GLLine(accounts.cogs_ledger(company, c.item),
                             debit=c.amount + gst_input.blocked_gst([c]),
                             remarks=c.item.name))  # fmt: skip
    for code, value, field in (
        (accounts.INPUT_CGST, inv.cgst_total, "cgst"),
        (accounts.INPUT_SGST, inv.sgst_total, "sgst"),
        (accounts.INPUT_IGST, inv.igst_total, "igst"),
    ):
        value -= gst_input.blocked_gst(lines, field) + gst_input.blocked_gst(charges, field)
        if value:
            gl.append(GLLine(ledger(code), debit=value))
    if inv.round_off:
        gl.append(_side(ledger(accounts.ROUND_OFF), inv.round_off, ""))
    gl += tds.bill_lines(inv, preview)
    gl.append(tds.supplier_line(inv, f"Bill {inv.bill_no}".strip()))
    gl += order_advances.gl_lines(inv, preview)  # a foreign advance's exchange difference
    return _Plan(gl, effect.revalue, per_line, effect)


def _fiscal_year(company, day):
    return FiscalYear.objects.filter(
        company=company, start_date__lte=day, end_date__gte=day
    ).first()


def _submit(inv: PurchaseInvoice, user) -> None:
    attachments.require_file(inv, "purchase_invoice")
    errors = {}
    if not inv.bill_no:
        errors["bill_no"] = ["Give the supplier's invoice number."]
    if inv.bill_date is None:
        errors["bill_date"] = ["Give the supplier's invoice date."]
    if is_import(inv) and not inv.exchange_rate:
        errors["exchange_rate"] = [f"Give the exchange rate: rupees per {inv.currency}."]
    if (inv.fc_bill_total if is_import(inv) else inv.bill_total) is None:
        errors["bill_total"] = ["Type the grand total printed on the supplier's bill."]
    lines = list(inv.lines.select_related("receipt_line", "item"))
    if not lines:
        errors["lines"] = ["Add the goods billed."]
    if errors:
        raise ValidationError(errors)
    if inv.posting_date is None:
        inv.posting_date = inv.bill_date
    if is_import(inv) and inv.fc_bill_total != inv.fc_total:
        raise ValidationError(
            {
                "bill_total": [
                    f"Our total {inv.currency} {inv.fc_total} does not match the supplier's "
                    f"bill total {inv.currency} {inv.fc_bill_total}. Check the rates, "
                    "quantities and charges."
                ]
            }
        )
    if not is_import(inv) and inv.bill_total != inv.total:
        raise ValidationError(
            {
                "bill_total": [
                    f"Our total {inv.total} does not match the supplier's bill total "
                    f"{inv.bill_total}. Check the rates, quantities, GST and charges."
                ]
            }
        )
    bill_clash(inv)
    # Lock the receipt lines and check again what is still to be billed.
    for ln in lines:
        rl = GoodsReceiptLine.objects.select_for_update().get(pk=ln.receipt_line_id)
        ln.receipt_line = rl
        if ln.qty > _unbilled(rl):
            raise ValidationError(
                {"lines": [f"{ln.item.name}: only {_plain(_unbilled(rl))} is still to be billed."]}
            )

    inv.number = numbering.next_document_number(
        inv.company, KIND, inv.posting_date, inv.branch, doc=inv
    )
    inv.save(update_fields=["number", "posting_date"])
    tds.refresh(inv)
    order_advances.fix(inv)  # advances against the bill's purchase orders
    plan = _plan(inv)
    voucher = Voucher(inv.company, inv.branch, inv.posting_date, KIND, inv.pk, inv.number, user)
    service.post(voucher, gl=plan.gl, revalue=plan.revalue)
    recost.finish(KIND, inv.pk, plan.effect)
    for ln in lines:
        value, stock, price = plan.per_line[ln.pk]
        ln.receipt_value, ln.stock_difference, ln.price_difference = value, stock, price
        ln.save(update_fields=["receipt_value", "stock_difference", "price_difference"])
        GoodsReceiptLine.objects.filter(pk=ln.receipt_line_id).update(
            billed_qty=F("billed_qty") + ln.qty, billed_value=F("billed_value") + value
        )
    inv.dues.all().delete()
    PurchaseInvoiceDue.objects.bulk_create(
        [
            PurchaseInvoiceDue(invoice=inv, position=n, due_date=d["due_date"], amount=d["amount"])
            for n, d in enumerate(_due_rows(inv), start=1)
        ]
    )
    inv.status = PurchaseInvoice.SUBMITTED
    inv.submitted_at = timezone.now()
    inv.submitted_by = user
    inv.save()
    tell_rate_differences(inv, lines)


def _rs(value: Decimal) -> str:
    return f"₹ {indian(f'{value:.2f}')}"


def above_locked(lines) -> list[dict]:
    """Bill lines whose rate is above the order's locked rate (one from the
    supplier's own price or price list): what a rate-difference debit note is for."""
    out = []
    for ln in lines:
        ol = ln.receipt_line.order_line
        if not is_locked(ol.rate_source):
            continue
        agreed = _receipt_rate(ln.receipt_line)
        billed = ln.fc_rate if ln.fc_rate is not None else ln.rate
        if billed > agreed:
            out.append(
                {
                    "item": ln.item.name,
                    "order": ol.order,
                    "qty": ln.qty,
                    "unit": ln.unit.short_name or ln.unit.name,
                    "agreed": agreed,
                    "billed": billed,
                    "more": money((billed - agreed) * ln.qty * (ln.invoice.exchange_rate or 1)),
                    "source": ol.rate_source,
                }
            )
    return out


def tell_rate_differences(inv: PurchaseInvoice, lines) -> None:
    """Sidharth, 2026-11-26: the Bill Rate stays open to match the supplier's
    bill; when it is above a locked order rate, the order's purchaser gets a bell
    notice and an email, so a rate-difference debit note can be issued."""
    rows = above_locked(lines)
    if not rows:
        return
    purchasers = {r["order"].purchaser for r in rows if r["order"].purchaser_id}
    users = [p.user for p in purchasers if p.user_id and p.user.is_active]
    if not users:
        users = people_with_roles(inv.company, "purchase", "owner")
    total = sum((r["more"] for r in rows), Decimal("0"))
    title = f"Bill {inv.bill_no} of {inv.supplier.name}: rate above the agreed price"
    said = "\n".join(
        f"• {r['item']} (PO {r['order'].number}, {r['source']}): billed {_plain(r['billed'])} "
        f"against {_plain(r['agreed'])} per {r['unit']} on {_plain(r['qty'])}, "
        f"{_rs(r['more'])} more"
        for r in rows
    )
    ask = (
        f"Purchase Invoice {inv.number} was booked at the bill's rates, {_rs(total)} above "
        "the agreed prices. Issue a rate-difference debit note to the supplier "
        '(open the invoice, "Create ▾ › Debit Note").'
    )
    to = sorted({p.email or (p.user.email if p.user_id else "") for p in purchasers} - {""})
    mailed = ""
    if to:
        try:
            body = f"{ask}\n\n{said}\n"
            mail.send(
                inv.company,
                to=to,
                subject=title,
                text=body,
                html='<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px">'
                + "".join(
                    f'<p style="margin:0 0 10px">{html_lib.escape(p).replace(chr(10), "<br>")}</p>'
                    for p in (ask, said)
                )
                + "</div>",
            )
            mailed = f"\n\nMailed to {', '.join(to)}."
        except mail.NotSetUp as exc:
            mailed = f"\n\nNot mailed: {exc}"
        except ValidationError as exc:
            detail = exc.detail.get("detail") if isinstance(exc.detail, dict) else exc.detail
            mailed = f"\n\nNot mailed: {detail[0] if isinstance(detail, list) else detail}"
    else:
        mailed = "\n\nNot mailed: the order has no purchaser with an email address."
    notify(
        users,
        inv.company,
        title,
        f"{ask}\n\n{said}{mailed}",
        f"#/companies/{inv.company_id}/purchase-invoices?view={inv.pk}",
    )


def _cancel(inv: PurchaseInvoice, user, reason: str) -> None:
    from buying.debit_notes import invoice_debited
    from buying.tds_check import covering, tds_in_quarter
    from selling.in_place import guard

    guard("purchase_invoice", inv)

    if adjusted := covering(inv):
        raise ValidationError(
            {"detail": f"TDS Adjustment {adjusted} names this bill; cancel it first."}
        )
    from buying.payments import covering as paid_by

    if paid := paid_by(inv):
        raise ValidationError({"detail": f"Payment {paid} pays this bill; cancel it first."})
    from posting.journal import against_bill

    if journals := against_bill(purchase_invoice=inv):
        raise ValidationError(
            {"detail": f"Journal entry {journals} is against this bill; cancel it first."}
        )
    if inv.status == PurchaseInvoice.SUBMITTED:
        tds_in_quarter(inv)

    from buying.bills_of_entry import bill_cleared_by

    if entries := bill_cleared_by(inv):
        raise ValidationError(
            {"detail": f"Bill of entry {entries} is made from this bill; cancel it first."}
        )
    if notes := invoice_debited(inv):
        raise ValidationError(
            {"detail": f"Debit note {notes} is against this bill; cancel it first."}
        )
    from buying.landed_cost import loaded_on

    if loaded := loaded_on(inv):
        raise ValidationError(
            {
                "detail": f"Bill {', '.join(loaded)} added its cost to this bill's goods; "
                "cancel it first."
            }
        )
    extra = inv.supplementaries.filter(status=PurchaseInvoice.SUBMITTED).values_list(
        "number", flat=True
    )
    if extra:
        raise ValidationError(
            {
                "detail": f"Supplementary bill {', '.join(extra)} is against this bill; "
                "cancel it first."
            }
        )
    if inv.status == PurchaseInvoice.SUBMITTED:
        service.cancel(KIND, inv.pk, user)
        if inv.kind == PurchaseInvoice.DIRECT:  # goods never received, billed from the order
            from buying.direct_bills import billed_from_orders

            billed_from_orders(inv, -1)
        for ln in inv.lines.all():
            GoodsReceiptLine.objects.filter(pk=ln.receipt_line_id).update(
                billed_qty=F("billed_qty") - ln.qty,
                billed_value=F("billed_value") - ln.receipt_value,
            )
    inv.status = PurchaseInvoice.CANCELLED
    inv.cancel_reason = reason[:200]
    inv.save()


# A new invoice from receipts or an order ---------------------------------------


def _draft_from(company, receipt_lines: list[GoodsReceiptLine]) -> dict:
    """A ready-to-fill form: the lines still to be billed at the order's rate
    and GST, and the order's charges in proportion to what is billed."""
    if not receipt_lines:
        raise ValidationError({"detail": "Everything received here has been billed."})
    first = receipt_lines[0]
    order = first.order_line.order
    lines = [
        {
            "receipt_line": rl.pk,
            "receipt": rl.receipt_id,
            "receipt_number": rl.receipt.number,
            "order_number": rl.order_line.order.number,
            "item": rl.item_id,
            "item_name": rl.item.name,
            "item_number": rl.item.item_number,
            "gst_not_eligible": rl.item.gst_not_eligible,
            "hsn": rl.item.hsn,
            "unit": rl.unit_id,
            "unit_name": rl.unit.short_name or rl.unit.name,
            "unbilled_qty": _plain(_unbilled(rl)),
            # The full quantity still to bill, returns included: suppliers bill what they sent,
            # and a debit note settles goods sent back (Sidharth, 2026-11-26).
            "qty": _plain(_unbilled(rl)),
            "receipt_rate": _plain(_receipt_rate(rl)),
            "rate_locked": is_locked(rl.order_line.rate_source),
            "rate_source": rl.order_line.rate_source,
            "rate": _plain(_receipt_rate(rl)),
            "gst_rate": _plain(rl.order_line.gst_rate),
        }
        for rl in receipt_lines
    ]
    charges = []
    by_order: dict[int, Decimal] = defaultdict(lambda: ZERO)
    orders = {}
    for rl in receipt_lines:
        o = rl.order_line.order
        orders[o.pk] = o
        by_order[o.pk] += _receipt_rate(rl) * _unbilled(rl)
    for oid, billed in by_order.items():
        o = orders[oid]
        goods = sum((ln.taxable for ln in o.lines.all()), ZERO)
        for c in o.charges.select_related("item"):
            amount = money(c.amount * billed / goods) if goods else ZERO
            if amount:
                charges.append(
                    {
                        "item": c.item_id,
                        "item_name": c.item.name,
                        "sac": c.item.hsn,
                        "amount": str(amount),
                        "gst_rate": _plain(c.gst_rate),
                        "in_stock_cost": c.add_to_stock != Item.NO_STOCK_COST,
                    }
                )
    term = order.credit_term
    imported = first.receipt.currency != "INR"
    return {
        "currency": first.receipt.currency,
        "exchange_rate": _plain(first.receipt.exchange_rate) if imported else None,
        "supplier": first.receipt.supplier_id,
        "supplier_name": first.receipt.supplier.name,
        "branch": first.receipt.branch_id,
        "branch_name": first.receipt.branch.name,
        "credit_term": term.pk if term else None,
        "interstate": order.interstate,
        "lines": lines,
        "charges": charges,
    }


def _open_receipt_lines(company, **where) -> list[GoodsReceiptLine]:
    rows = _receipt_lines().filter(receipt__company=company, **where)
    return [
        rl
        for rl in rows.filter(accepted_qty__gt=F("billed_qty") + F("returned_qty")).order_by(
            "receipt_id", "position"
        )
    ]


# Views -----------------------------------------------------------------------


def _invoice(request, pk: int, lock: bool = False) -> PurchaseInvoice:
    rows = PurchaseInvoice.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    inv = rows.select_related("company").first()
    if inv is None or "purchase" not in inv.company.modules:
        raise NotFound("No such purchase invoice.")
    return inv


def _receipts_column(word: str) -> Q:
    """ "Goods Receipts" shows the receipt numbers, "Supplementary against <bill>" or
    "No GRN"."""
    w = word.lower()
    found = Q(receipts__number__icontains=word) | Q(original__number__icontains=word)
    if w in "supplementary against":
        found |= Q(kind=PurchaseInvoice.SUPPLEMENTARY)
    if w in "no grn":
        found |= Q(kind=PurchaseInvoice.DIRECT)
    return found


# Each column search of the Purchase Invoice list (PurchaseInvoices.tsx COLUMNS).
INVOICE_SEARCHES = {
    "number": ["number", paging.draft_number],
    "date": [paging.date_search("posting_date")],
    "supplier": ["supplier__name"],
    "bill": ["bill_no"],
    "bill_date": [paging.date_search("bill_date")],
    "receipts": [_receipts_column],
    "total": [paging.amount_search("total")],
    "due": [paging.date_search("first_due")],
    "status": [paging.choice_search("status", PurchaseInvoice.STATUSES)],
    "taxable": [paging.amount_search("taxable_total")],
    "kind": [paging.choice_search("kind", PurchaseInvoice.KINDS)],
    "term": ["credit_term__name"],
    "gstin": ["supplier__party__gstin"],
    "branch": ["branch__name"],
    "made_by": ["created_by__full_name", "created_by__email"],
}
INVOICE_SORTS = {
    "number": "number",
    "date": "posting_date",
    "supplier": "supplier__name",
    "bill": "bill_no",
    "bill_date": "bill_date",
    "total": "total",
    "due": "first_due",
    "status": "status",
    "taxable": "taxable_total",
    "kind": "kind",
    "term": "credit_term__name",
    "gstin": "supplier__party__gstin",
    "branch": "branch__name",
    "made_by": "created_by__full_name",
}


def _invoice_page(rows, params) -> dict:
    """?page=N: one page of 25 for the Purchase Invoice list (core/paging.py entry_page)."""
    if params.get("due") or params.get("sort", "").removeprefix("-") == "due":
        rows = rows.annotate(first_due=Min("dues__due_date"))
    return paging.entry_page(
        rows,
        params,
        lambda shown: [_invoice_out(inv, lines=False) for inv in shown],
        searches=INVOICE_SEARCHES,
        sorts=INVOICE_SORTS,
        then=("-posting_date", "-pk"),
        totals={"total": "total", "taxable": "taxable_total"},
        searched_many=bool(params.get("receipts")),
    )


class InvoiceListView(APIView):
    """GET ?view=submitted|draft|cancelled|all&q=text. POST makes a draft (or,
    with "submit": true, submits it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = _invoices(company)
        view = request.query_params.get("view", "submitted")
        if view in (PurchaseInvoice.DRAFT, PurchaseInvoice.SUBMITTED, PurchaseInvoice.CANCELLED):
            rows = rows.filter(status=view)
        for word in request.query_params.get("q", "").split():
            rows = rows.filter(
                Q(number__icontains=word)
                | Q(supplier__name__icontains=word)
                | Q(bill_no__icontains=word)
                | Q(receipts__number__icontains=word)
            ).distinct()
        if "page" in request.query_params:
            return Response(_invoice_page(rows, request.query_params))
        return Response([_invoice_out(inv, lines=False) for inv in rows[:1000]])

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        serializer = InvoiceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        inv = PurchaseInvoice(company=company, created_by=request.user)
        _save(inv, data)
        order_advances.take_choices(inv, request.data)
        if data.get("submit"):
            _check(request, SUBMIT)
            if refused := attachments.refuse_submit(inv, "purchase_invoice"):
                return refused
            if refused := bill_check.refuse_submit(
                inv, request.user, data.get("bill_check_reason", "")
            ):
                return refused
            _submit(inv, request.user)
        return Response(_fresh(inv), status=status.HTTP_201_CREATED)


class InvoiceDetailView(APIView):
    """GET one invoice; PATCH a draft (with "submit": true, also submit it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(_fresh(_invoice(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        inv = _invoice(request, pk, lock=True)
        if inv.status != PurchaseInvoice.DRAFT:
            raise ValidationError(
                {"detail": "A submitted invoice cannot be changed. Cancel it and make a new one."}
            )
        if inv.kind != PurchaseInvoice.REGULAR:
            raise ValidationError({"detail": "Change this bill on its own form."})
        serializer = InvoiceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        _save(inv, data)
        order_advances.take_choices(inv, request.data)
        if data.get("submit"):
            _check(request, SUBMIT)
            if refused := attachments.refuse_submit(inv, "purchase_invoice"):
                return refused
            if refused := bill_check.refuse_submit(
                inv, request.user, data.get("bill_check_reason", "")
            ):
                return refused
            _submit(inv, request.user)
        return Response(_fresh(inv))


class InvoiceAdvanceCancelView(APIView):
    """POST {advance, order}: the Owner's "Cancel adjustment" of an advance on a
    submitted bill (buying/order_advances.py); it posts nothing."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, VIEW)
        if not request.user.is_owner:
            raise PermissionDenied("Only the Owner may cancel an adjustment.")
        inv = _invoice(request, pk, lock=True)
        try:
            advance, order = int(request.data.get("advance")), int(request.data.get("order"))
        except (TypeError, ValueError):
            raise ValidationError({"detail": "Name the advance and its order."}) from None
        order_advances.cancel_adjustment(inv, advance, order)
        return Response(_fresh(inv))


class InvoiceCancelView(APIView):
    """POST {reason}. Reverses the entries; refused if revalued stock has since been used."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CANCEL)
        inv = _invoice(request, pk, lock=True)
        if inv.status == PurchaseInvoice.CANCELLED:
            raise ValidationError({"detail": "This invoice is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(inv, request.user, reason)
        return Response(_fresh(inv))


class InvoiceDraftFromView(APIView):
    """GET ?receipt=ID or ?order=ID (or ?supplier=ID&branch=ID): the lines still to
    be billed, for "Create ▾ › Purchase Invoice"."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        q = request.query_params
        where = {}
        for key, field in (
            ("receipt", "receipt_id"),
            ("order", "order_line__order_id"),
            ("supplier", "receipt__supplier_id"),
            ("branch", "receipt__branch_id"),
        ):
            if value := q.get(key):
                if not value.isdigit():
                    raise ValidationError({key: ["Give a number."]})
                where[field] = int(value)
        if not where:
            raise ValidationError({"detail": "Name a receipt, an order or a supplier."})
        lines = _open_receipt_lines(company, **where)
        if lines:
            first = lines[0]
            lines = [
                rl
                for rl in lines
                if rl.receipt.supplier_id == first.receipt.supplier_id
                and rl.receipt.branch_id == first.receipt.branch_id
                and rl.receipt.currency == first.receipt.currency
            ]
        return Response(_text(_draft_from(company, lines)))


class UnbilledView(APIView):
    """GET: "Goods received, not billed": submitted receipts with lines still to bill."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        by_receipt: dict[int, dict] = {}
        for rl in _open_receipt_lines(company):
            r = rl.receipt
            row = by_receipt.setdefault(
                r.pk,
                {
                    "receipt": r.pk,
                    "receipt_number": r.number,
                    "receipt_date": r.receipt_date,
                    "supplier_name": r.supplier.name,
                    "branch_name": r.branch.name,
                    "orders": set(),
                    "lines": 0,
                    "value": ZERO,
                },
            )
            row["orders"].add(rl.order_line.order.number)
            row["lines"] += 1
            row["value"] += grni_value(rl, _to_bill(rl))
        drafts = _draft_bills(list(by_receipt))
        rows = []
        for row in by_receipt.values():
            row["orders"] = ", ".join(sorted(row["orders"]))
            row["draft_bills"] = drafts.get(row["receipt"], [])
            rows.append(row)
        return Response(_text(rows))


# Something else may not change once billed ------------------------------------


def receipt_billed(r: GoodsReceipt) -> str:
    """Why a receipt cannot be cancelled: the invoices that billed it."""
    numbers = (
        PurchaseInvoice.objects.filter(receipts=r, status=PurchaseInvoice.SUBMITTED)
        .values_list("number", flat=True)
        .distinct()
    )
    return ", ".join(numbers)
