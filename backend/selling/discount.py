"""A customer's Invoice Discount (Sidharth, 2026-12-22, preview
mockups/invoice-discount/1).

The customer's ledger in each company carries a percentage. Every Sales Order
takes it when first saved and gives each item line its share: the line's value
(qty × rate) less the discount is its taxable value, so GST is worked on the
value after discount, line by line (lines carry different GST rates). Items
ticked "No Invoice Discount" keep their full value, and charges such as freight
are never discounted. A foreign currency order takes none.

The Sales Invoice takes each line's percentage from its order line, and a
Credit Note gives back the discounted value. Sales are booked net of the
discount: there is no separate discount ledger."""

from decimal import Decimal

from buying.api import _money

ZERO = Decimal("0")


def line_pct(item, order_pct: Decimal) -> Decimal:
    """The order's percentage, or none for an item ticked "No Invoice Discount"."""
    return ZERO if item.no_invoice_discount else (order_pct or ZERO)


def amount(gross: Decimal, pct: Decimal) -> Decimal:
    """The discount on a line worth `gross` before it."""
    return _money(gross * pct / 100) if pct else ZERO
