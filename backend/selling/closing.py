"""Closing a sales order's lines (Sidharth, 2026-12-08, preview
mockups/so-line-close/1): "Close Line" says the rest of one line will not be
sent; "Close Order…" does the same for every line still pending, with one
reason. Anyone who may Submit sales orders may close and reopen (decided).

What closing does:
- the balance stops counting as wanted (pending is nought, so Stock Check,
  reorder, picking and Waiting for Stock leave it out);
- open or picked pick lists drop the line's rows, so the stock they kept
  aside is free again; a list left with nothing to pick for the order is
  cancelled;
- draft purchase orders, manufacturing orders and stock transfers made from
  the order for the item are only LISTED with links, never changed (decided:
  "Inform with links only"); submitted ones are never touched.

An order Waiting for Stock whose other lines are all in stock gets its pick
list at once. Reopening puts the balance back as pending; pick list rows do not come back
(make a new pick list from "Create ▾")."""

from collections import defaultdict
from decimal import Decimal

from django.utils import timezone

from posting.reports import PAGES
from selling import picking
from selling.models import PickList, PickListLine, SalesOrder, SalesOrderLine

ZERO = Decimal("0")


def _plain(d: Decimal) -> str:
    s = format(d.normalize(), "f")
    return s if s != "-0" else "0"


def closable(ln: SalesOrderLine) -> bool:
    """A stock line with something still to go, not closed already."""
    return not ln.closed_at and ln.item.maintain_stock and ln.delivered_qty < ln.qty


def _pick_rows(lines: list[SalesOrderLine]):
    return (
        PickListLine.objects.filter(order_line__in=lines, pick_list__status__in=PickList.HOLDING)
        .select_related("pick_list", "location", "item__stock_unit")
        .order_by("pick_list_id", "position", "id")
    )


def effects(order: SalesOrder, lines: list[SalesOrderLine]) -> dict:
    """What closing these lines would do, for the screen to show first."""
    from buying.models import PurchaseOrder
    from manufacturing.models import ManufacturingOrder
    from stock.models import StockTransfer

    out_lines = [
        {
            "id": ln.pk,
            "position": ln.position,
            "item_name": ln.item.name,
            "pending": _plain(picking.pending(ln)),
            "unit_name": ln.unit.short_name,
        }
        for ln in lines
    ]
    lists: dict[int, dict] = {}
    for row in _pick_rows(lines):
        p = row.pick_list
        got = lists.setdefault(
            p.pk,
            {
                "id": p.pk,
                "number": p.number,
                "status": p.status,
                "page": PAGES.get("pick_list", "pick-lists"),
                "rows": defaultdict(lambda: ZERO),
            },
        )
        got["rows"][(row.item.name, row.item.stock_unit.short_name, row.location.name)] += row.qty
    pick_lists = []
    for p in lists.values():
        p["rows"] = [
            {"item_name": i, "qty": _plain(q), "unit_name": u, "place": where}
            for (i, u, where), q in p.pop("rows").items()
        ]
        pick_lists.append(p)

    items = {ln.item_id for ln in lines}
    drafts = []
    pos = PurchaseOrder.objects.filter(
        sales_order=order, status=PurchaseOrder.DRAFT, lines__item_id__in=items
    ).distinct()
    for po in pos.order_by("id"):
        drafts.append(_draft("purchase_order", "Purchase Order", po))
    mos = ManufacturingOrder.objects.filter(
        sales_order=order, status=ManufacturingOrder.DRAFT, item_id__in=items
    )
    for mo in mos.order_by("id"):
        drafts.append(_draft("manufacturing_order", "Manufacturing Order", mo))
    moves = StockTransfer.objects.filter(
        sales_order=order, status=StockTransfer.DRAFT, lines__item_id__in=items
    ).distinct()
    for st in moves.order_by("id"):
        drafts.append(_draft("stock_transfer", "Stock Transfer", st))
    return {"lines": out_lines, "pick_lists": pick_lists, "drafts": drafts}


def _draft(kind: str, label: str, doc) -> dict:
    return {
        "kind": kind,
        "kind_label": label,
        "id": doc.pk,
        "number": str(doc),
        "page": PAGES.get(kind, ""),
    }


def close(order: SalesOrder, lines: list[SalesOrderLine], user, reason: str) -> list[str]:
    """Closes the lines and frees their pick list rows. Returns what was done,
    in words, for the order's Activity."""
    from selling.pick_lists import cancel

    now = timezone.now()
    said = []
    for ln in lines:
        said.append(
            f"Line {ln.position} {ln.item.name} closed, "
            f"{_plain(ln.qty - ln.delivered_qty)} {ln.unit.short_name} not going"
        )
        ln.closed_at, ln.closed_by, ln.close_reason = now, user, reason[:200]
        ln.save(update_fields=["closed_at", "closed_by", "close_reason"])
    touched: dict[int, PickList] = {}
    for row in _pick_rows(lines):
        touched[row.pick_list_id] = row.pick_list
        row.delete()
    for p in touched.values():
        still = PickListLine.objects.filter(pick_list=p).exists()
        if not still and not any(picking.pending(ln) > 0 for ln in order.lines.all()):
            cancel(p, user, "Every line still to go was closed on the sales order.")
            said.append(f"Pick list {p.number} cancelled")
        else:
            said.append(f"Pick list {p.number} lets go of the closed lines")
    # An order waiting for stock (Sidharth, 2026-12-08) that waited only on the
    # closed lines gets its pick list now rather than at the next receipt.
    if order.waiting_for_stock:
        if not picking.stock_lines(order):
            order.waiting_for_stock = False
            order.save(update_fields=["waiting_for_stock"])
        elif (
            not order.bill_and_hold
            and not order.in_place
            and not order.pick_lists.filter(status__in=PickList.HOLDING).exists()
            and picking.all_in_stock(order)
        ):
            made = picking.make(order, user)
            order.waiting_for_stock = False
            order.save(update_fields=["waiting_for_stock"])
            if made is not None:
                said.append(f"Rest in stock: pick list {made.number} made")
    return said
