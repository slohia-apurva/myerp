"""Items not eligible for GST input (Sidharth, 2026-12-24, previews
mockups/gst-not-eligible/1-2).

An item ticked "Not Eligible for GST Input" (core.Item.gst_not_eligible) is one
whose GST cannot be claimed back: blocked credit under CGST section 17(5), such
as staff food, gifts, club fees, staff health insurance, motor car repairs, or
works on a building. The supplier still charges GST and the bill still shows it,
but its GST is added to the item's cost instead of Input GST:

* a bill without goods receipt (buying/direct_bills.py): onto the line's ledger,
  an expense or a fixed asset (a fixed asset has the same tick of its own,
  fixed_assets.FixedAsset.gst_not_eligible, locked once the asset is in use);
* a bill against a goods receipt (buying/invoices.py): into the goods' cost, into
  stock for what is still there and consumption for what is used or sold, as a
  bill rate difference does (posting/recost.py);
* goods billed before they come: the GST is held as for any goods
  ("Input GST on Goods not Received") and goes into the goods' value when they
  are received (buying/receipts.py);
* a bill of entry: its import IGST into the goods' cost (buying/bills_of_entry.py);
* a debit note: the GST comes off the cost again, not off Input GST;
* GSTR-2B Reconciliation leaves it out of "ITC to Claim in 3B".

Changing the tick changes only bills submitted afterwards; each line follows its
own item, so one bill can hold both kinds.
"""

from __future__ import annotations

from decimal import Decimal

ZERO = Decimal("0")


def not_eligible(item) -> bool:
    """Whether the GST on buying `item` (an item or a fixed asset) is not claimed
    back but added to its cost."""
    return bool(item is not None and getattr(item, "gst_not_eligible", False))


def line_not_eligible(ln) -> bool:
    """A bill line without goods receipt: its item's or its fixed asset's tick."""
    return not_eligible(ln.item if ln.item_id else None) or not_eligible(
        ln.asset if getattr(ln, "asset_id", None) else None
    )


def line_gst(ln) -> Decimal:
    return (ln.cgst or ZERO) + (ln.sgst or ZERO) + (ln.igst or ZERO)


def blocked_gst(lines, field: str | None = None) -> Decimal:
    """The GST (or only its `field`: cgst, sgst, igst) of the lines whose item is
    not eligible for GST input."""
    total = ZERO
    for ln in lines:
        asset = ln.asset if getattr(ln, "asset_id", None) else None
        if not_eligible(getattr(ln, "item", None)) or not_eligible(asset):
            total += (getattr(ln, field) or ZERO) if field else line_gst(ln)
    return total
