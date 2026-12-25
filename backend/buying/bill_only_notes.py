"""Debit notes on a bill without goods receipt (Sidharth, 2026-12-11, preview
mockups/service-po/2): for goods not kept in stock (printing cylinders,
plates, dies). Each line claims either a lower rate ("Rate": `new_rate` on
`qty`) or pieces sent back ("Sent Back": `qty` at the bill's rate; no bins,
they were never in stock). Services and lines booked to a ledger or a fixed
asset take no debit note. A line can't be claimed beyond what was billed less
earlier debit notes.

Goods kept in stock billed before they came (preview service-po/3 part 4,
2026-12-12): a line takes only "Not Received" for what never came: Cr "Bills
Received but Goods not Received" and the GST held for it ("Input GST on Goods
not Received"); the order line counts it as no longer billed, so it can be
closed or billed again.

Posting: Dr the supplier (less TDS taken back); Cr the ledger the bill booked
the line to (the item's Expense Account); Cr the input GST; Round Off.
"""

from __future__ import annotations

from decimal import Decimal

from django.db.models import Sum
from rest_framework.exceptions import ValidationError

from buying import gst_input, tds
from buying.api import _plain
from buying.invoices import _gst, _side, system_ledger
from buying.models import DebitNote, DebitNoteLine, PurchaseInvoice, PurchaseInvoiceExpenseLine
from core.models import Item
from posting import accounts
from posting.service import GLLine, money

BILL_ONLY = "bill_only"
ZERO = Decimal("0")


def can_debit(ln: PurchaseInvoiceExpenseLine) -> bool:
    """Goods booked to their item: services, ledger and asset lines take no
    debit note."""
    return ln.item_id is not None and not ln.asset_id and ln.item.item_type == Item.GOODS


def to_come(ln: PurchaseInvoiceExpenseLine) -> bool:
    """Goods kept in stock, billed before they came."""
    return ln.item.maintain_stock


def not_received_left(ln: PurchaseInvoiceExpenseLine, note: DebitNote | None = None) -> Decimal:
    """Billed ahead and neither received nor debited yet."""
    return ln.qty - ln.received_qty - sent_back(ln, note)


def claimed(ln: PurchaseInvoiceExpenseLine, note: DebitNote | None = None) -> Decimal:
    """Rupees (before GST) submitted debit notes took off the line, `note` left out."""
    rows = DebitNoteLine.objects.filter(expense_line=ln, note__status=DebitNote.SUBMITTED)
    if note is not None and note.pk:
        rows = rows.exclude(note=note)
    return rows.aggregate(t=Sum("taxable"))["t"] or ZERO


def sent_back(ln: PurchaseInvoiceExpenseLine, note: DebitNote | None = None) -> Decimal:
    rows = DebitNoteLine.objects.filter(
        expense_line=ln, note__status=DebitNote.SUBMITTED, new_rate__isnull=True
    )
    if note is not None and note.pk:
        rows = rows.exclude(note=note)
    return rows.aggregate(q=Sum("qty"))["q"] or ZERO


def check_bill(inv: PurchaseInvoice | None) -> PurchaseInvoice:
    if inv is None or inv.status != PurchaseInvoice.SUBMITTED:
        raise ValidationError({"invoice": ["Pick a submitted purchase invoice of this company."]})
    if inv.reverse_charge:
        raise ValidationError(
            {
                "invoice": [
                    "A debit note on a reverse charge bill without goods receipt is not built yet."
                ]
            }  # fmt: skip
        )
    return inv


def draft_lines(inv: PurchaseInvoice) -> list[dict]:
    """Every line that can be debited, at what is left, as "Rate" (empty) lines."""
    out = []
    for ln in inv.expense_lines.select_related("item", "unit").order_by("position"):
        if not can_debit(ln):
            continue
        left_value = ln.taxable - claimed(ln)
        if left_value <= 0:
            continue
        if to_come(ln):
            left = not_received_left(ln)
            if left <= 0:
                continue
            out.append({**_line_shape(ln, None, left, None), "qty": "0"})
            continue
        out.append(_line_shape(ln, None, ln.qty - sent_back(ln), None))
    return out


def _line_shape(ln: PurchaseInvoiceExpenseLine, row, left_qty, new_rate) -> dict:
    return {
        "expense_line": ln.pk,
        "invoice_line": None,
        "return_line": None,
        "return_number": "",
        "item": ln.item_id,
        "item_name": ln.item.name,
        "item_number": ln.item.item_number,
        "hsn": ln.hsn or ln.item.hsn,
        "unit_name": (ln.unit.short_name or ln.unit.name) if ln.unit_id else "",
        "billed_qty": _plain(ln.qty),
        "left_qty": _plain(left_qty),
        "qty": _plain(row.qty) if row is not None else _plain(left_qty),
        "rate": _plain(ln.rate),
        "new_rate": _plain(new_rate) if new_rate is not None else None,
        "gst_rate": _plain(ln.gst_rate),
        # Billed before the goods came: only "Not Received" (2026-12-12).
        "to_come": to_come(ln),
    }


def line_out(row: DebitNoteLine, note: DebitNote) -> dict:
    ln = row.expense_line
    left = not_received_left(ln, note) if to_come(ln) else ln.qty - sent_back(ln, note)
    return {
        **_line_shape(ln, row, left, row.new_rate),
        "id": row.pk,
        "claim": "rate" if row.new_rate is not None else "sent_back",
        "in_stock": None,
        "stock_difference": row.stock_difference,
        "price_difference": row.price_difference,
        "taxable": row.taxable,
        "cgst": row.cgst,
        "sgst": row.sgst,
        "igst": row.igst,
        "amount": row.amount,
    }


def checked_rows(inv: PurchaseInvoice, lines: list[dict], note: DebitNote) -> list[DebitNoteLine]:
    """The note's lines from what the screen sent, refused where they claim
    more than is left."""
    rows, errors = [], []
    taken: dict[int, Decimal] = {}
    back: dict[int, Decimal] = {}
    for n, line in enumerate(lines, start=1):
        if not line.get("qty"):
            continue
        ln = (
            inv.expense_lines.select_related("item", "unit")
            .filter(pk=line.get("expense_line") or 0)
            .first()
        )
        if ln is None:
            errors.append(f"Line {n}: pick a line of {inv.number}.")
            continue
        if not can_debit(ln):
            errors.append(
                f"Line {n}: {ln.label} takes no debit note (only goods not kept in stock do)."
            )
            continue
        qty, new_rate = line["qty"], line.get("new_rate")
        if to_come(ln) and new_rate is not None:
            errors.append(
                f"Line {n}: {ln.item.name} was billed before it came: only what was "
                "not received can be debited."
            )
            continue
        if new_rate is not None and new_rate >= ln.rate:
            errors.append(
                f"Line {n}: {ln.item.name}: the agreed rate must be below the bill's "
                f"{_plain(ln.rate)}, or leave it empty for pieces sent back."
            )
            continue
        if new_rate is None:
            back[ln.pk] = back.get(ln.pk, ZERO) + qty
            if to_come(ln):
                left_qty = not_received_left(ln, note)
                if back[ln.pk] > left_qty:
                    errors.append(
                        f"Line {n}: only {_plain(left_qty)} of {ln.item.name} is billed and "
                        "not received."
                    )
                    continue
            left_qty = ln.qty - sent_back(ln, note)
            if back[ln.pk] > left_qty:
                errors.append(
                    f"Line {n}: only {_plain(left_qty)} of {ln.item.name} is left to send back."
                )
                continue
        elif qty > ln.qty:
            errors.append(f"Line {n}: only {_plain(ln.qty)} of {ln.item.name} was billed.")
            continue
        taxable = money(qty * (ln.rate if new_rate is None else ln.rate - new_rate))
        taken[ln.pk] = taken.get(ln.pk, ZERO) + taxable
        left = ln.taxable - claimed(ln, note)
        if taken[ln.pk] > left:
            errors.append(
                f"Line {n}: only ₹{left:,.2f} of {ln.item.name} is left to debit "
                "after earlier debit notes."
            )
            continue
        cgst, sgst, igst = _gst(taxable, ln.gst_rate, inv.interstate)
        rows.append(
            DebitNoteLine(
                position=len(rows) + 1,
                expense_line=ln,
                item=ln.item,
                unit=ln.unit or ln.item.stock_unit,
                qty=qty,
                rate=ln.rate,
                new_rate=new_rate,
                taxable=taxable,
                gst_rate=ln.gst_rate,
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                amount=taxable + cgst + sgst + igst,
            )
        )
    if errors:
        raise ValidationError({"lines": errors})
    return rows


def plan(note: DebitNote, preview: bool = False) -> list[GLLine]:
    from buying.debit_notes import _less_tds
    from buying.direct_bills import _line_ledger

    inv = note.invoice
    lines = list(
        note.lines.select_related(
            "item", "expense_line__ledger", "expense_line__asset", "expense_line__item"
        )
    )
    back, note.tds_total = tds.note_lines(note, preview)
    gl = [
        GLLine(
            note.supplier,
            debit=note.total - note.tds_total,
            remarks=_less_tds(f"Against bill {inv.bill_no}".strip(), note),
        ),
        *back,
    ]
    by_ledger: dict[int, list] = {}
    held = {"cgst": ZERO, "sgst": ZERO, "igst": ZERO}
    # GST of an item not eligible for GST input went onto its line's ledger
    # (direct_bills.plan): it comes off there (Sidharth, 2026-12-24).
    blocked = {"cgst": ZERO, "sgst": ZERO, "igst": ZERO}
    cost_gst = inv.reverse_charge and not inv.rcm_input_credit
    for ln in lines:
        led = _line_ledger(note.company, ln.expense_line)
        on_cost = False
        if to_come(ln.expense_line):
            why = "not received"
            for k in held:
                held[k] += getattr(ln, k)
        else:
            why = "rate lower" if ln.new_rate is not None else "sent back"
            on_cost = not cost_gst and gst_input.line_not_eligible(ln.expense_line)
            if on_cost:
                for k in blocked:
                    blocked[k] += getattr(ln, k)
        row = by_ledger.setdefault(led.pk, [led, ZERO, []])
        row[1] += ln.taxable + (gst_input.line_gst(ln) if on_cost else ZERO)
        row[2].append(f"{ln.item.name} {why}")
    for led, value, whys in by_ledger.values():
        gl.append(GLLine(led, credit=value, remarks="; ".join(dict.fromkeys(whys))[:300]))
    # GST of goods never received was held, never claimed: it comes off there.
    for code, total, field in (
        (accounts.INPUT_CGST, note.cgst_total, "cgst"),
        (accounts.INPUT_SGST, note.sgst_total, "sgst"),
        (accounts.INPUT_IGST, note.igst_total, "igst"),
    ):
        if total - held[field] - blocked[field]:
            gl.append(
                _side(
                    system_ledger(note.company, code, preview),
                    -(total - held[field] - blocked[field]),
                    "Input GST reversed",
                )
            )
    if any(held.values()):
        gl.append(
            GLLine(
                system_ledger(note.company, accounts.GST_GOODS_NOT_RECEIVED, preview),
                credit=sum(held.values(), ZERO),
                remarks="GST of goods not received",
            )
        )
    if note.round_off:
        gl.append(
            _side(system_ledger(note.company, accounts.ROUND_OFF, preview), -note.round_off, "")
        )
    return gl


def recheck(note: DebitNote) -> None:
    """On Submit: what is left may have changed since the draft was saved."""
    rows = list(note.lines.select_related("expense_line__item", "item"))
    if not rows:
        raise ValidationError({"lines": ["Give the quantity to debit on at least one line."]})
    for ln in {r.expense_line_id: r.expense_line for r in rows}.values():
        PurchaseInvoiceExpenseLine.objects.select_for_update().get(pk=ln.pk)
    checked_rows(
        note.invoice,
        [{"expense_line": r.expense_line_id, "qty": r.qty, "new_rate": r.new_rate} for r in rows],
        note,
    )


def order_follows(note: DebitNote, sign: int) -> None:
    """Submit (+1) or Cancel (-1): goods billed ahead and debited as not
    received are no longer billed on their order line."""
    from buying.models import PurchaseOrderLine

    for row in note.lines.select_related("expense_line__item").filter(new_rate__isnull=True):
        bl = row.expense_line
        if bl is None or not bl.order_line_id or not to_come(bl):
            continue
        ol = PurchaseOrderLine.objects.select_for_update().get(pk=bl.order_line_id)
        ol.billed_ahead -= sign * row.qty
        ol.save(update_fields=["billed_ahead"])
