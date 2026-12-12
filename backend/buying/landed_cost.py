"""Freight, CHA and loading bills added to the cost of the goods (Sidharth,
2026-12-12, preview mockups/freight-into-cost/1, "ok and approved").

A bill without goods receipt from another party (a transporter, a clearing
agent) carries charge items: services ticked "Purchase Charge". Each item's own
"Add to Stock Cost" (By Value / By Quantity / No) decides, never the bill:

* No: the line goes to its expense account, as before.
* By Value or By Quantity: the line's value before GST is added to the cost of
  the goods named in the bill's "Expense Against" box (here titled "Goods This
  Cost Is For"), which must then name only submitted purchase bills of goods
  kept in stock. One bill takes the whole amount; several give each theirs,
  adding up to the stock-cost lines.

Inside each goods bill the amount is shared over its stock lines by value or
by quantity (the charge item's setting), then over each line's receipt lots by
quantity, and followed to where the goods are now (posting/recost.py, the same
engine as a bill's rate difference): stock still held is revalued, goods used
take their share into the ledger that booked the use, and the bill shows the
"Where The Extra Cost Went" box. GST, TDS and reverse charge stay as they were.

Once submitted, the tags of such a bill are locked (the cost has moved): cancel
and enter it again to change them. A goods bill cannot be cancelled while such
a bill is loaded on it. Goods billed before they came must be received first.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from buying.models import ExpenseAgainst, PurchaseInvoice, PurchaseInvoiceExpenseLine
from core.models import Item
from posting import accounts, recost
from posting.models import StockLot

ZERO = Decimal("0.00")


def loads(item: Item | None) -> bool:
    """A charge item whose bill goes into the goods' cost."""
    return bool(
        item is not None
        and item.item_type == Item.SERVICE
        and item.purchase_charge
        and item.add_to_stock != Item.NO_STOCK_COST
    )


def loading_lines(inv: PurchaseInvoice) -> list[PurchaseInvoiceExpenseLine]:
    if inv.kind != PurchaseInvoice.DIRECT:
        return []
    return [ln for ln in inv.expense_lines.select_related("item") if loads(ln.item)]


def stock_cost(inv: PurchaseInvoice) -> Decimal:
    """What the bill adds to the goods' cost: its stock-cost lines before GST."""
    return sum((ln.taxable for ln in loading_lines(inv)), ZERO)


@dataclass
class Part:
    """One stock line of a goods bill: what it weighs and the lots it made."""

    qty: Decimal
    value: Decimal
    lots: list[StockLot]


def goods_parts(bill: PurchaseInvoice) -> list[Part]:
    """The stock lines of a goods bill, with the receipt lots of each. Refused
    when the bill has none, or its goods billed first have not all come."""
    parts: list[Part] = []
    if bill.kind == PurchaseInvoice.REGULAR:
        for il in bill.lines.select_related("receipt_line", "item"):
            lots = recost.receipt_lots("goods_receipt", il.receipt_line.receipt_id, il.item_id)
            parts.append(Part(il.qty, il.taxable, lots))
    elif bill.kind == PurchaseInvoice.DIRECT:
        from buying.bill_only_notes import sent_back

        for ln in bill.expense_lines.select_related("item"):
            if not (ln.item_id and ln.item.maintain_stock):
                continue
            if ln.received_qty < ln.qty - sent_back(ln):
                raise ValidationError(
                    {
                        "against": [
                            f"{bill.number}: goods not received yet. Enter this bill after "
                            "the Goods Receipt."
                        ]
                    }
                )
            lots: list[StockLot] = []
            seen: set[int] = set()
            for p in ln.advance_parts.select_related("receipt_line"):
                rid = p.receipt_line.receipt_id
                if rid not in seen:
                    seen.add(rid)
                    lots += recost.receipt_lots("goods_receipt", rid, ln.item_id)
            parts.append(Part(ln.qty, ln.taxable, lots))
    if not parts:
        raise ValidationError(
            {"against": [f"{bill.number} has no goods kept in stock to add this cost to."]}
        )
    return parts


def check_target(inv: PurchaseInvoice, kind: str, bill) -> None:
    """While tagging: a bill with stock-cost lines names goods bills only."""
    from buying.expense_against import PURCHASE

    if not loading_lines(inv):
        return
    if kind != PURCHASE or bill.kind == PurchaseInvoice.SUPPLEMENTARY:
        raise ValidationError(
            {
                "against": [
                    f"{bill.number}: this bill's charges go into stock cost, so pick the "
                    "purchase bill of the goods they were spent for."
                ]
            }
        )


def fix_amounts(inv: PurchaseInvoice, save: bool = True) -> list[ExpenseAgainst]:
    """One goods bill takes the whole stock cost (kept when `save`); several
    must add up to it. Returns the tags."""
    total = stock_cost(inv)
    rows = list(inv.against.select_related("purchase_invoice", "sales_invoice"))
    if not rows:
        raise ValidationError(
            {
                "against": [
                    f'₹{total:.2f} of this bill goes into stock cost: in "Goods This Cost Is '
                    'For" pick the purchase bill of the goods it was spent for.'
                ]
            }
        )
    for r in rows:
        if r.sales_invoice_id:
            raise ValidationError(
                {
                    "against": [
                        f"{r.sales_invoice.number}: this bill's charges go into stock cost, so "
                        "pick the purchase bill of the goods they were spent for."
                    ]
                }
            )
    if len(rows) == 1 and rows[0].amount != total:
        rows[0].amount = total
        if save:
            rows[0].save(update_fields=["amount"])
    picked = sum((r.amount for r in rows), ZERO)
    if picked != total:
        raise ValidationError(
            {
                "against": [
                    f"The amounts come to ₹{picked:.2f}; they must add up to the stock-cost "
                    f"lines, ₹{total:.2f}."
                ]
            }
        )
    return rows


def follow(inv: PurchaseInvoice, effect: recost.Effect, save: bool = True) -> None:
    """Add the stock-cost lines to the goods named, followed to where they are
    now. Adds to `effect`; raises when the tags are not right yet."""
    lines = loading_lines(inv)
    if not lines:
        return
    for row in fix_amounts(inv, save):
        bill = row.purchase_invoice
        if bill.status != PurchaseInvoice.SUBMITTED:
            raise ValidationError({"against": [f"{bill.number or 'That draft'} is not submitted."]})
        parts = goods_parts(bill)
        pieces = recost.split(row.amount, [ln.taxable for ln in lines])
        for ln, piece in zip(lines, pieces, strict=True):
            by_qty = ln.item.add_to_stock == Item.BY_QTY
            weights = [p.qty if by_qty else p.value for p in parts]
            if not any(weights):
                weights = [Decimal("1")] * len(parts)
            for part, share in zip(parts, recost.split(piece, weights), strict=True):
                recost.spread(part.lots, share, effect, inv.company)


def booked_to(inv: PurchaseInvoice):
    """For a stock-cost line's "Booked To": the stock ledger of the first goods."""
    for row in inv.against.select_related("purchase_invoice"):
        bill = row.purchase_invoice
        if bill is None:
            continue
        item = next(
            (il.item for il in bill.lines.select_related("item")),
            next(
                (
                    ln.item
                    for ln in bill.expense_lines.select_related("item")
                    if ln.item_id and ln.item.maintain_stock
                ),
                None,
            ),
        )
        if item is not None:
            return accounts.stock_ledger(inv.company, item)
    return None


def loaded_on(bill: PurchaseInvoice) -> list[str]:
    """Submitted bills whose cost was added to this goods bill's goods."""
    out = []
    for a in bill.expenses_against.select_related("invoice").filter(
        invoice__status=PurchaseInvoice.SUBMITTED
    ):
        if loading_lines(a.invoice) and a.invoice.number not in out:
            out.append(a.invoice.number)
    return out
