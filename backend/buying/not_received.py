"""Goods bought but never received (Sidharth, 2026-12-10, preview
mockups/not-despatched/2): items kept out of stock ("Maintain stock" off), such
as printing cylinders, plates and punching dies that stay with the printer. On
a purchase order such a line is "Not Received": it never goes on a Goods
Receipt; "Create ▾ › Purchase Invoice" on the order makes a draft bill without
goods receipt (buying/direct_bills.py) for what is still to be billed, each
line tied to its order line, booked to the item's Expense Account. Submitting
the bill counts the lines as received on the order; cancelling it undoes that.
"""

from __future__ import annotations

from decimal import Decimal

from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import CREATE, _check
from buying.models import PurchaseInvoice, PurchaseOrder, PurchaseOrderLine
from core.api import Signed
from core.models import Item
from tenancy.context import tenant_atomic

ZERO = Decimal("0")


def bill_only(item: Item) -> bool:
    """A line never on a Goods Receipt, billed straight from its order: a
    service, or goods kept out of stock (Sidharth, 2026-12-11, preview
    service-po/1). The item's own settings decide it."""
    return item.item_type == Item.SERVICE or (
        item.item_type == Item.GOODS and not item.maintain_stock
    )


def ahead_left(ol: PurchaseOrderLine) -> Decimal:
    """Goods kept in stock that a bill may still take before they come
    (Sidharth, 2026-12-11, preview service-po/3): ordered, less received, less
    billed ahead and not yet received. Rupee orders only (an import's bill
    comes with its goods)."""
    if bill_only(ol.item) or ol.closed_at or ol.order.currency != "INR":
        return ZERO
    return max(ol.qty - ol.received_qty - (ol.billed_ahead - ol.received_ahead), ZERO)


def to_bill(ol: PurchaseOrderLine) -> Decimal:
    """What a bill made from the order takes on this line."""
    if bill_only(ol.item):
        return ZERO if ol.closed_at else max(ol.qty - ol.received_qty, ZERO)
    return ahead_left(ol)


def pending(o: PurchaseOrder) -> list[PurchaseOrderLine]:
    """The order's lines a bill made from it takes: "Bill Only" lines still to
    be billed, and goods kept in stock not yet received or billed."""
    if o.status not in (PurchaseOrder.ORDERED, PurchaseOrder.PART_RECEIVED):
        return []
    return [
        ol
        for ol in o.lines.select_related("item", "unit", "order").order_by("position")
        if to_bill(ol) > 0
    ]


def draft_bill(o: PurchaseOrder) -> PurchaseInvoice | None:
    return (
        PurchaseInvoice.objects.filter(
            status=PurchaseInvoice.DRAFT,
            kind=PurchaseInvoice.DIRECT,
            expense_lines__order_line__order=o,
        )
        .distinct()
        .first()
    )


def make_bill(o: PurchaseOrder, user) -> PurchaseInvoice:
    from buying.direct_bills import _save

    lines = [
        {
            "item": ol.item_id,
            "ledger": None,
            "asset": None,
            "description": "",
            "hsn": "",
            "unit": ol.unit_id,
            "qty": to_bill(ol),
            "rate": ol.rate,
            "gst_rate": ol.gst_rate,
            "order_line": ol.pk,
        }
        for ol in pending(o)
    ]
    inv = PurchaseInvoice(company=o.company, created_by=user)
    _save(
        inv,
        {
            "supplier": o.supplier_id,
            "branch": o.branch_id,
            "credit_term": o.credit_term_id,
            "notes": f"Billed from Purchase Order {o.number}.",
            "lines": lines,
        },
    )
    return inv


def _received_unbilled(o: PurchaseOrder) -> bool:
    from django.db.models import F

    from buying.models import GoodsReceipt, GoodsReceiptLine

    return GoodsReceiptLine.objects.filter(
        order_line__order=o,
        receipt__status=GoodsReceipt.SUBMITTED,
        accepted_qty__gt=F("billed_qty") + F("returned_qty"),
    ).exists()


def order_out(o: PurchaseOrder) -> dict:
    draft = draft_bill(o)
    return {
        "bill_not_received": bool(pending(o)) and draft is None,
        "not_received_draft": draft.pk if draft else None,
        # Goods received and not yet billed: "Purchase Invoice" from their receipts.
        "received_unbilled": _received_unbilled(o),
        # Anything for a Goods Receipt: lines kept in stock still to come.
        "receivable": any(
            ol.item.maintain_stock and not ol.closed_at and ol.received_qty < ol.qty
            for ol in o.lines.select_related("item")
        ),
    }


class BillNotReceivedView(APIView):
    """POST: "Create ▾ › Purchase Invoice" for the order's "Bill Only" lines;
    answers the draft bill (an existing draft is opened, never a second one)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        from buying.api import _order

        _check(request, CREATE)
        o = _order(request, pk, lock=True)
        inv = draft_bill(o)
        if inv is None:
            if not pending(o):
                raise ValidationError(
                    {"detail": "Nothing on this order is left to bill without a goods receipt."}
                )
            inv = make_bill(o, request.user)
        return Response({"invoice": inv.pk})
