"""Manufacturing Orders waiting for inputs (Sidharth, 2026-12-21, preview
mockups/mo-waiting-inputs/1).

A submitted order (Not Started or In Process) is "Waiting for Inputs" while any
material it still has to issue is not fully picked from stock; otherwise it is
"Ready for Production". Material already issued to the floor counts as covered.
When goods come in at a branch (everything that calls selling.picking.recheck,
a customer's Stock Receipt and a Material Return), the short materials of the
orders waiting there are picked by the rule, earliest Due date first, so that
an order moves to Ready by itself.
"""

from __future__ import annotations

import datetime
import logging
from decimal import Decimal

from django.db.models import Sum

from core.models import Item
from manufacturing.boms import factor
from manufacturing.models import (
    ManufacturingOrder,
    ManufacturingOrderLine,
    ManufacturingOrderPick,
)

ZERO = Decimal("0")
MO = ManufacturingOrder
Pick = ManufacturingOrderPick


def _plain(q: Decimal) -> str:
    return format(q.quantize(Decimal("0.001")).normalize(), "f") if q else "0"


def shortages(orders) -> dict[int, dict]:
    """Per open order: {"materials": stock materials on it, "lines": the short
    ones as {item, item_name, item_number, unit_name, needed, picked, short}}
    (stock unit). Orders not open have nothing short."""
    orders = [mo for mo in orders if mo.status in MO.OPEN]
    out: dict[int, dict] = {mo.pk: {"materials": 0, "lines": []} for mo in orders}
    if not orders:
        return out
    need: dict[tuple[int, int], Decimal] = {}
    items: dict[int, Item] = {}
    lines = (
        ManufacturingOrderLine.objects.filter(order__in=orders, item__maintain_stock=True)
        .select_related("item__stock_unit")
        .prefetch_related("item__units")
        .order_by("order_id", "position")
    )
    for ln in lines:
        items[ln.item_id] = ln.item
        left = max(ln.required - ln.issued, ZERO) * (factor(ln.item, ln.unit_id) or Decimal(1))
        key = (ln.order_id, ln.item_id)
        need[key] = need.get(key, ZERO) + left
    got = {
        (r["order"], r["item"]): r["q"]
        for r in Pick.objects.filter(order__in=orders)
        .values("order", "item")
        .annotate(q=Sum("qty"))
    }
    for (order_id, item_id), want in need.items():
        out[order_id]["materials"] += 1
        have = got.get((order_id, item_id), ZERO)
        if want - have > 0:
            item = items[item_id]
            unit = item.stock_unit
            out[order_id]["lines"].append(
                {
                    "item": item_id,
                    "item_name": item.name,
                    "item_number": item.item_number,
                    "unit_name": (unit.short_name or unit.name) if unit else "",
                    "needed": _plain(want),
                    "picked": _plain(have),
                    "short": _plain(want - have),
                }
            )
    return out


def waiting_ids(rows) -> set[int]:
    """The open orders among `rows` (a queryset) that wait for inputs."""
    open_rows = list(rows.filter(status__in=MO.OPEN))
    return {pk for pk, s in shortages(open_rows).items() if s["lines"]}


def coming_in(branch, item_ids) -> dict[int, dict]:
    """For each item, the first thing that will bring it to the branch: a draft
    or open purchase order still to receive, a stock transfer on its way, or a
    draft or open manufacturing order still to make. Earliest date first."""
    from buying.models import PurchaseOrder, PurchaseOrderLine
    from stock.models import StockTransfer, StockTransferLine

    ids = set(item_ids)
    if not ids:
        return {}
    found: dict[int, list[tuple]] = {}

    def add(item_id, kind, doc, draft, due):
        row = {"kind": kind, "id": doc.pk, "number": doc.number, "draft": draft, "due": due}
        found.setdefault(item_id, []).append((due or datetime.date.max, row))

    for ln in PurchaseOrderLine.objects.filter(
        order__branch=branch,
        order__status__in=[PurchaseOrder.DRAFT, *PurchaseOrder.OPEN],
        item_id__in=ids,
        closed_at__isnull=True,
    ).select_related("order"):
        if ln.qty - ln.received_qty > 0:
            o = ln.order
            add(ln.item_id, "purchase_order", o, o.status == PurchaseOrder.DRAFT, o.expected_date)
    for ln in StockTransferLine.objects.filter(
        transfer__to_branch=branch,
        transfer__status__in=[StockTransfer.DRAFT, StockTransfer.IN_TRANSIT],
        item_id__in=ids,
    ).select_related("transfer"):
        t = ln.transfer
        add(ln.item_id, "stock_transfer", t, t.status == StockTransfer.DRAFT, t.expected_date)
    for mo in MO.objects.filter(branch=branch, status__in=[MO.DRAFT, *MO.OPEN], item_id__in=ids):
        if mo.qty - mo.made_qty > 0:
            add(mo.item_id, "manufacturing_order", mo, mo.status == MO.DRAFT, mo.due_date)
    return {i: min(rows, key=lambda r: r[0])[1] for i, rows in found.items()}


def detail(mo: MO) -> dict:
    """What the order waits for, with what is coming in for each short material."""
    s = shortages([mo]).get(mo.pk, {"materials": 0, "lines": []})
    coming = coming_in(mo.branch, [ln["item"] for ln in s["lines"]])
    for ln in s["lines"]:
        ln["coming_in"] = coming.get(ln["item"])
    return s


def top_up(mo: MO) -> bool:
    """Pick by the rule what each material of an open order still lacks, keeping
    the picks it has. True when something was picked."""
    from manufacturing import picks
    from selling import picking

    want = picks.needs(mo)
    have: dict[int, Decimal] = {}
    own: dict[tuple, Pick] = {}
    for p in mo.picks.all():
        have[p.item_id] = have.get(p.item_id, ZERO) + p.qty
        own[(p.item_id, p.location_id, p.batch_id, p.package_id)] = p
    added = False
    for item_id, (item, need) in want.items():
        short = need - have.get(item_id, ZERO)
        if short <= 0:
            continue
        # This order's own picks are kept aside here, so what is free is extra.
        for spot in picking.spots(item, mo.branch, mo.materials_from, owner=picks._owner(mo, item)):
            if short <= 0:
                break
            take = min(spot.free, short)
            if take <= 0:
                continue
            short -= take
            added = True
            key = (item_id, *spot.key)
            if key in own:
                own[key].qty += take
                own[key].save(update_fields=["qty"])
            else:
                own[key] = Pick.objects.create(
                    order=mo,
                    item=item,
                    location=spot.location,
                    batch=spot.batch,
                    package=spot.package,
                    qty=take,
                )
    return added


def recheck(company, branch) -> list[MO]:
    """After goods come in at a branch: each order there waiting for inputs gets
    its short materials picked, earliest Due date first. Never fails the entry
    that called it. Returns the orders that picked something."""
    from tenancy.context import tenant_atomic

    rows = MO.objects.filter(company=company, branch=branch, status__in=MO.OPEN)
    waiting = waiting_ids(rows)
    done = []
    for mo in rows.filter(pk__in=waiting).order_by("due_date", "order_date", "pk"):
        try:
            with tenant_atomic():
                mo = MO.objects.select_for_update().get(pk=mo.pk)
                if mo.status in MO.OPEN and top_up(mo):
                    done.append(mo)
        except Exception:  # noqa: BLE001 - the stock entry itself must still go through
            logging.getLogger(__name__).exception("Picks for manufacturing order %s", mo.pk)
    return done
