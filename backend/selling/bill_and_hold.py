"""Bill and Hold (Sidharth, 2026-12-01, previews mockups/bill-and-hold).

Some goods are bought only for one customer, billed to them and never sent:
they stay at our factory as that customer's own goods, under the customer's
own "Customer Provided" item, and their BOMs use that item. The purchased item
names it once ("Customer Provided Item", Item.customer_item).

    Sales Order    Bill and Hold by its items (no tick since 2026-12-10): every
                   stock line is an item bought for this customer. No pick
                   list. Submit makes draft purchase
                   orders tied to the order for what our free stock cannot
                   give (buying/planning.py, Sidharth 2026-12-08); a person
                   submits them. What we already have is held with "Bill and
                   Hold Now"; anything bought over the order stays our own.
    Goods Receipt  its Submit (buying/receipts.py) does the rest at once, from
                   the receipt's own bins, batches and bags, so it is never
                   left out (Sidharth, 2026-12-01):
                   * a picked pick list and a Delivery Note marked Bill and
                     Hold (no transport, no e-way bill), submitted: our stock
                     goes out at FIFO cost to Goods Delivered but Bills not Made;
                   * the customer's Stock Receipt of their own item, submitted:
                     quantity only, same bins and batch numbers, and the same
                     bags keep their PK numbers, now as the customer's item;
                   * a DRAFT Sales Invoice, which a person checks and submits.
                   If any of this cannot be done (a batch held in quality
                   check, a missing ledger, no right to submit sales entries)
                   the receipt still goes in, the reason is kept on it, a bell
                   notice goes to the Sales people and the submitter, and
                   "Bill and Hold Now" on the order does it later from our
                   stock of those items.

Undo: cancel the invoice, then the Delivery Note, which takes its Stock
Receipt with it; refused once the customer's goods have been used (a
Manufacturing Order), as for any stock that is no longer there."""

from __future__ import annotations

from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import Signed
from core.models import Package
from core.notifications import notify, people_with_roles
from selling import picking
from selling.models import (
    DeliveryNote,
    DeliveryNoteBin,
    PickList,
    PickListLine,
    SalesOrder,
    SalesOrderLine,
)
from tenancy.context import tenant_atomic

ZERO = Decimal("0")
GRN = "goods_receipt"


# The order ------------------------------------------------------------------------


def order_problems(party, lines: list[SalesOrderLine]) -> list[str]:
    """Why a Bill and Hold order's lines cannot be held for this customer."""
    out = []
    for ln in lines:
        item = ln.item
        if not item.maintain_stock:
            continue
        twin = item.customer_item
        if twin is None:
            out.append(
                f"Line {ln.position}: {item.name} has no Customer's Own Item (CA Item). Set it "
                'on the item ("Sales", "Sale And CA Stock").'
            )
        elif twin.customer_id != party.pk:
            whose = twin.customer.name if twin.customer_id else "no customer"
            out.append(
                f"Line {ln.position}: {item.name} is held as {twin.name}, which belongs to "
                f"{whose}, not {party.name}."
            )
    return out


def held_need(o: SalesOrder) -> dict[int, Decimal]:
    """What the order still wants of each stock item, in its stock unit; planning
    buys of it only what free stock cannot give."""
    need: dict[int, Decimal] = {}
    for ln in o.lines.select_related("item"):
        if ln.item.maintain_stock:
            need[ln.item_id] = need.get(ln.item_id, ZERO) + picking.pending(ln) * picking.factor(ln)
    return need


# From a goods receipt ---------------------------------------------------------------


def _factor(item_id: int, unit_id: int) -> Decimal:
    from stock.transfers import _factor as factor

    return factor(item_id, unit_id)


def _rows(r, o: SalesOrder, glines) -> list[PickListLine]:
    """Pick rows for the order from what this receipt put away: bag by bag where
    there are bags (each keeps its number), then the loose rest, no more than
    each order line still wants."""
    targets = [
        ln for ln in o.lines.select_related("item", "unit").order_by("position") if not ln.closed_at
    ]
    left = {ln.pk: picking.pending(ln) * picking.factor(ln) for ln in targets}
    bags = list(
        Package.objects.filter(voucher_type=GRN, voucher_id=r.pk, status=Package.IN_STOCK).order_by(
            "seq"
        )
    )
    used: set[int] = set()
    rows: list[PickListLine] = []

    def take(item_id, location, batch, package, qty):
        for t in targets:
            if qty <= 0:
                return
            if t.item_id != item_id or left[t.pk] <= 0:
                continue
            q = min(qty, left[t.pk])
            left[t.pk] -= q
            qty -= q
            rows.append(
                PickListLine(
                    order_line=t,
                    position=t.position,
                    item_id=item_id,
                    location=location,
                    batch=batch,
                    package=package,
                    qty=q,
                )
            )

    for ln in glines:
        f = _factor(ln.item_id, ln.unit_id)
        for p in ln.putaways.all():
            if p.location_id is None:
                continue
            qty = p.qty * f
            for k in bags:
                if k.pk in used or (k.item_id, k.location_id, k.batch_id) != (
                    ln.item_id,
                    p.location_id,
                    p.batch_id,
                ):
                    continue
                if k.qty > qty:
                    break
                used.add(k.pk)
                take(ln.item_id, p.location, p.batch, k, k.qty)
                qty -= k.qty
            if qty > 0:
                take(ln.item_id, p.location, p.batch, None, qty)
    return rows


def after_receipt(r, user) -> list[dict]:
    """Called by a goods receipt's Submit: hold for each Bill and Hold order what
    it brought. Each order is done whole or not at all; the result is kept on
    the receipt (`bill_and_hold`)."""
    from buying.models import GoodsReceipt

    by_order: dict[int, list] = {}
    for ln in r.lines.select_related("item", "order_line__order").prefetch_related(
        "putaways__location", "putaways__batch"
    ):
        so_id = ln.order_line.order.sales_order_id
        if ln.accepted_qty > 0 and so_id and ln.item.customer_item_id:
            by_order.setdefault(so_id, []).append(ln)
    results = []
    for so_id, glines in by_order.items():
        o = SalesOrder.objects.select_for_update().get(pk=so_id)
        if not o.bill_and_hold or o.status not in SalesOrder.OPEN:
            continue
        try:
            with tenant_atomic():
                rows = _rows(r, o, glines)
                if not rows:
                    continue
                p = _picked(o, r.branch, user, f"Goods of Purchase Receipt {r.number}", rows)
                results.append(hold(p, user))
        except (ValidationError, PermissionDenied) as exc:
            results.append(_failed(o, user, exc, f"Purchase Receipt {r.number}"))
    if results:
        GoodsReceipt.objects.filter(pk=r.pk).update(bill_and_hold=results)
        r.bill_and_hold = results
    return results


def _picked(o: SalesOrder, branch, user, why: str, rows: list[PickListLine]) -> PickList:
    from core import numbering

    p = PickList.objects.create(
        company=o.company,
        order=o,
        branch=branch,
        number=numbering.next_document_number(
            o.company, "pick_list", timezone.localdate(), branch, doc=o
        ),
        status=PickList.PICKED,
        notes=f"Bill and Hold: {why}, kept at our factory.",
        created_by=user,
        submitted_at=timezone.now(),
        submitted_by=user,
    )
    for row in rows:
        row.pick_list = p
    PickListLine.objects.bulk_create(rows)
    return p


def _said(exc: ValidationError | PermissionDenied) -> str:
    detail = exc.detail
    if isinstance(detail, dict):
        bits = []
        for key, value in detail.items():
            if key == "problems":
                bits += [p.get("text", "") for p in value]
            elif key not in ("id", "missing", "can_set"):
                bits += [str(v) for v in (value if isinstance(value, list) else [value])]
        return " ".join(b for b in bits if b)
    if isinstance(detail, list):
        return " ".join(str(d) for d in detail)
    return str(detail)


def _failed(o: SalesOrder, user, exc: ValidationError | PermissionDenied, source: str) -> dict:
    why = _said(exc) or "it could not be done"
    notify(
        [*people_with_roles(o.company, "sales"), user],
        o.company,
        f"Bill and Hold not done for {o.number}",
        f"{source} came in for Sales Order {o.number} ({o.customer.name}), but the goods "
        f"could not be held for the customer:\n\n{why}\n\nPut it right, then press "
        '"Bill and Hold Now" on the order.',
        f"#/companies/{o.company_id}/sales-orders/{o.pk}",
    )
    return {"order": o.pk, "order_number": o.number, "error": why}


# Delivery note, the customer's stock receipt and the draft invoice ------------------


def hold(p: PickList, user) -> dict:
    """Deliver a picked list as Bill and Hold: the note, the customer's own stock
    and a draft invoice, all at once."""
    from selling import delivery, invoices

    n = delivery.make(p, user)
    n.bill_and_hold = True
    n.transporter = None
    n.notes = p.notes
    n.save()
    delivery._submit(n, user)
    e = _receipt(n, user)
    inv = invoices.make(n, user)
    return {
        "order": n.order_id,
        "order_number": n.order.number,
        "delivery_note": n.pk,
        "delivery_note_number": n.number,
        "stock_receipt": e.pk,
        "stock_receipt_number": e.number,
        "invoice": inv.pk,
        "error": "",
    }


def _receipt(n: DeliveryNote, user):
    """The customer's Stock Receipt of their own items, bin by bin as the note
    sent, submitted; the bags become theirs, keeping their numbers."""
    from stock import customer as theirs
    from stock.models import CustomerStock, CustomerStockLine

    e = CustomerStock.objects.create(
        company=n.company,
        kind=CustomerStock.RECEIPT,
        customer=n.customer,
        branch=n.branch,
        entry_date=n.note_date,
        reason=f"Bill and Hold: Sales Order {n.order.number}, Delivery Note {n.number}"[:200],
        delivery_note=n,
        created_by=user,
    )
    k = 0
    for ln in n.lines.select_related("item__customer_item__stock_unit"):
        twin = ln.item.customer_item
        for b in ln.bins.select_related("batch", "location"):
            if not b.qty:
                continue
            k += 1
            batch = b.batch.number if b.batch_id else ""
            if twin.batch_tracked and not batch:
                batch = n.number  # our goods had no batch: the note names the lot
            CustomerStockLine.objects.create(
                entry=e,
                position=k,
                item=twin,
                unit=twin.stock_unit,
                qty=b.qty,
                location=b.location,
                batch_number=batch if twin.batch_tracked else "",
                expiry_date=b.batch.expiry_date if b.batch_id and twin.batch_tracked else None,
                package=b.package,
            )
    theirs._submit(e, user)
    for ln in e.lines.select_related("package"):
        if ln.package_id:
            k = ln.package
            k.item, k.batch, k.location = ln.item, ln.batch, ln.location
            k.left_qty = ln.qty
            k.status = Package.IN_STOCK if ln.qty >= k.qty else Package.PART_USED
            k.save(update_fields=["item", "batch", "location", "left_qty", "status"])
    return e


def undo(n: DeliveryNote, user, reason: str) -> None:
    """A Bill and Hold note being cancelled: its Stock Receipt goes first (refused
    if the customer's goods are no longer there), and the bags are ours again."""
    from stock import customer as theirs
    from stock.models import CustomerStock

    for e in n.stock_receipts.exclude(status=CustomerStock.CANCELLED):
        try:
            theirs._cancel(e, user, reason)
        except ValidationError as exc:
            raise ValidationError(
                {
                    "detail": f"The customer's goods of Stock Receipt {e.number} are no longer "
                    f"all there (used on a Manufacturing Order or sent back), so this note "
                    f"cannot be cancelled. {_said(exc)}"
                }
            ) from exc
        for ln in e.lines.exclude(package=None).select_related("package"):
            k = ln.package
            src = DeliveryNoteBin.objects.filter(line__note=n, package=k.pk).select_related("line")
            if (b := src.first()) is not None:
                k.item_id, k.batch_id = b.line.item_id, b.batch_id
            k.left_qty = ZERO
            k.status = Package.USED_UP
            k.save(update_fields=["item", "batch", "left_qty", "status"])


# "Bill and Hold Now" on the order --------------------------------------------------


class HoldNowView(APIView):
    """POST: hold for a Bill and Hold order what we have of its items now, picked
    by the rule (earliest expiry first), when a receipt could not do it."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        from selling.api import _fresh, _order

        if not request.user.can("sales.submit"):
            raise ValidationError({"detail": "Your role may not submit sales entries."})
        o = _order(request, pk, lock=True)
        if not o.bill_and_hold:
            raise ValidationError({"detail": "This order is not Bill and Hold."})
        if o.status not in SalesOrder.OPEN:
            raise ValidationError({"detail": f"The order is {o.get_status_display()}."})
        p = picking.make(o, request.user)
        if p is None or not p.lines.exists():
            if p is not None:
                p.delete()
            raise ValidationError(
                {"detail": f"There is none of the order's items free at {o.branch.name}."}
            )
        p.status = PickList.PICKED
        p.notes = "Bill and Hold: from our stock, kept at our factory."
        p.submitted_at, p.submitted_by = timezone.now(), request.user
        p.save()
        done = hold(p, request.user)
        return Response({**_fresh(o), "held": done})
