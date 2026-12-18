"""Goods billed but never sent (Sidharth, 2026-12-10, preview
mockups/not-despatched/1): items kept out of stock ("Maintain stock" off), such
as printing cylinders, plates and punching dies that stay with the printer. A
Sales Order line of such an item is "Not Sent": it is never picked; the order's
first Delivery Note carries it in full with no bins and no stock move
(selling/delivery.add_not_sent), so it reaches the order's first Sales Invoice
like the order's charges. An order with only such lines has nothing to pick:
"Create ▾ › Sales Invoice" on it makes that note (no stock, nothing posted) and
the draft invoice at once.
"""

from __future__ import annotations

from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import Signed
from selling import delivery, invoices, picking
from selling.models import PickList, SalesInvoice, SalesOrder
from tenancy.context import tenant_atomic


def draft_invoice(o: SalesOrder) -> SalesInvoice | None:
    """A draft invoice already made for the order's "Not Sent" lines."""
    return (
        SalesInvoice.objects.filter(
            status=SalesInvoice.DRAFT,
            delivery_notes__order=o,
            delivery_notes__pick_list__lines__isnull=True,
        )
        .distinct()
        .first()
    )


def billable(o: SalesOrder) -> bool:
    """Only "Not Sent" lines are left to go, so no pick list will carry them."""
    if o.status not in SalesOrder.OPEN or o.bill_and_hold or o.in_place:
        return False
    if picking.stock_lines(o):
        return False
    return bool(delivery.not_sent_lines(o))


def bill(o: SalesOrder, user) -> SalesInvoice:
    """The note of the order's "Not Sent" lines, submitted (it moves nothing),
    and the draft invoice for it."""
    from core import numbering

    p = PickList.objects.create(
        company=o.company,
        order=o,
        branch=o.branch,
        area=o.area,
        number=numbering.next_document_number(
            o.company, "pick_list", timezone.localdate(), o.branch, doc=o
        ),
        status=PickList.PICKED,
        notes="Nothing to pick: lines billed but not sent.",
        created_by=user,
        submitted_at=timezone.now(),
        submitted_by=user,
    )
    n = delivery.make(p, user)
    n.transporter = None
    n.notes = p.notes
    n.save()
    delivery._submit(n, user)
    return invoices.make(n, user)


class BillNotSentView(APIView):
    """POST: "Create ▾ › Sales Invoice" on an order with only "Not Sent" lines left;
    answers the draft invoice (an existing draft is opened, never a second one)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        from selling.api import _order

        if not request.user.can("sales.submit"):
            raise ValidationError({"detail": "Your role may not submit sales entries."})
        o = _order(request, pk, lock=True)
        inv = draft_invoice(o)
        if inv is None:
            if not billable(o):
                raise ValidationError(
                    {
                        "detail": "This order has goods to send: its invoice is made from the "
                        "Delivery Note."
                    }
                )
            inv = bill(o, request.user)
        return Response({"invoice": inv.pk})
