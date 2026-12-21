"""Choosing bins and batches for a sales order (Sidharth, 2026-11-19, preview 6).

The rule, approved with the previews:
- only places in the order's Despatch From (the area and the racks and bins in
  it, or the whole branch);
- earliest expiry first, then oldest received (a batch with no expiry comes
  after those with one);
- a batch held back (Quarantine or Rejected) is never picked, nor a bag
  rejected by a quality inspection (Package.quality_held);
- stock already on an open or picked pick list, or picked for an open
  manufacturing order, is kept aside.

Packages (Sidharth, 2026-11-20, previews 12a/12b): where a bin and batch hold
numbered bags or boxes, each is a place of its own, taken whole, lowest PK
number first; only the last one an item needs is opened. A package on another
open or picked list is not offered. Stock without package numbers (opening
stock, goods before packages) is "No package".

Quantities here are in the item's stock unit.
"""

import datetime
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Min, Q, Sum

from core import numbering
from core.models import Batch, Item, ItemUnit, Package, WarehouseLocation
from posting.models import StockMove
from selling import stock
from selling.models import PickList, PickListLine, SalesOrder, SalesOrderLine

ZERO = Decimal("0")
FAR = datetime.date(9999, 12, 31)
HELD = (Batch.QUARANTINE, Batch.REJECTED)


@dataclass
class Spot:
    """Stock of one item in one place and batch (and package) that may be picked."""

    location: WarehouseLocation
    batch: Batch | None
    free: Decimal
    received: datetime.date | None
    package: Package | None = None

    @property
    def key(self) -> tuple[int, int | None, int | None]:
        return (
            self.location.pk,
            self.batch.pk if self.batch else None,
            self.package.pk if self.package else None,
        )

    @property
    def expiry(self) -> datetime.date | None:
        return self.batch.expiry_date if self.batch else None

    def order(self):
        return (
            self.expiry is None,
            self.expiry or FAR,
            self.received or FAR,
            self.location.name.lower(),
            self.batch.number.lower() if self.batch else "",
            self.package is None,
            self.package.seq if self.package else 0,
        )


def area_of(place: WarehouseLocation) -> WarehouseLocation | None:
    """The area a bin or rack stands in (or the place itself, if an area)."""
    seen = 0
    while place is not None and place.kind != WarehouseLocation.AREA and seen < 5:
        place = place.parent
        seen += 1
    return place


def package_label(pk: Package) -> str:
    return f"{pk.get_kind_display()} {pk.position} of {pk.of_count}"


def factor(line: SalesOrderLine) -> Decimal:
    """Stock units in one of the line's units."""
    row = ItemUnit.objects.filter(item=line.item_id, unit=line.unit_id).first()
    return row.factor if row is not None and row.factor else Decimal("1")


def pending(line: SalesOrderLine) -> Decimal:
    """What is still to go on the line, in its own unit."""
    if line.closed_at:
        return ZERO
    return max(line.qty - line.delivered_qty, ZERO)


def _held(item: Item, leave_out: PickList | None, leave_out_mo) -> list[dict]:
    """Rows of stock kept aside for pick lists and draft or open manufacturing orders:
    location, batch, package, qty."""
    from manufacturing.models import ManufacturingOrder, ManufacturingOrderPick

    held = PickListLine.objects.filter(item=item, pick_list__status__in=PickList.HOLDING)
    if leave_out is not None:
        held = held.exclude(pick_list=leave_out)
    # A draft order's chosen batches are held too (Sidharth, 2026-12-14, preview 11b).
    made = ManufacturingOrderPick.objects.filter(
        item=item, order__status__in=[ManufacturingOrder.DRAFT, *ManufacturingOrder.OPEN]
    )
    if leave_out_mo is not None:
        made = made.exclude(order=leave_out_mo)
    fields = ("location", "batch", "package", "qty")
    return [*held.values(*fields), *made.values(*fields)]


def spots(
    item: Item, branch, area=None, leave_out: PickList | None = None, owner=None, leave_out_mo=None
) -> list[Spot]:
    """Where the item may be picked from, in the order the rule picks them. With
    an owner (a customer's core.Party), only that customer's own goods.
    `leave_out` / `leave_out_mo`: the pick list or manufacturing order asking,
    whose own picks are not kept aside from it."""
    moves = StockMove.objects.filter(item=item, location__in=stock.places(branch, area))
    if owner is not None:
        moves = moves.filter(owner=owner)
    rows = moves.values("location", "batch").annotate(
        q=Sum("qty"), first=Min("date", filter=Q(qty__gt=0))
    )
    kept: dict[tuple, Decimal] = {}
    on_lists: dict[int, Decimal] = {}
    for r in _held(item, leave_out, leave_out_mo):
        key = (r["location"], r["batch"])
        kept[key] = kept.get(key, ZERO) + r["qty"]
        # A package on another list is not offered at all (Sidharth, 2026-11-20),
        # nor what is left in it beyond what that list takes.
        if r["package"] is not None:
            on_lists[r["package"]] = on_lists.get(r["package"], ZERO) + r["qty"]
    busy = set(on_lists)
    rest: dict[tuple, Decimal] = {}
    for pk in Package.objects.filter(pk__in=busy, left_qty__gt=0):
        left = pk.left_qty - on_lists[pk.pk]
        if left > 0:
            key = (pk.location_id, pk.batch_id)
            rest[key] = rest.get(key, ZERO) + left
    places = {
        p.pk: p
        for p in WarehouseLocation.objects.filter(
            pk__in={r["location"] for r in rows}
        ).select_related("parent__parent")
    }
    batches = {b.pk: b for b in Batch.objects.filter(pk__in={r["batch"] for r in rows} - {None})}
    bags: dict[tuple, list[Package]] = {}
    for pk in Package.objects.filter(
        item=item,
        location__in=places,
        status__in=(Package.IN_STOCK, Package.PART_USED),
        left_qty__gt=0,
    ).exclude(pk__in=busy):
        if pk.quality_held:  # rejected by a quality inspection: kept out entirely
            key = (pk.location_id, pk.batch_id)
            rest[key] = rest.get(key, ZERO) + pk.left_qty
            continue
        bags.setdefault((pk.location_id, pk.batch_id), []).append(pk)
    out = []
    for r in rows:
        batch = batches.get(r["batch"]) if r["batch"] else None
        if batch is not None and batch.status in HELD:
            continue
        key = (r["location"], r["batch"])
        free = (r["q"] or ZERO) - kept.get(key, ZERO) - rest.get(key, ZERO)
        place = places[r["location"]]
        for pk in sorted(bags.get((r["location"], r["batch"]), []), key=lambda x: x.seq):
            take = min(pk.left_qty, free)
            if take <= 0:
                break
            out.append(Spot(place, batch, take, r["first"], pk))
            free -= take
        if free > 0:
            out.append(Spot(place, batch, free, r["first"]))
    return sorted(out, key=Spot.order)


def stock_lines(order: SalesOrder) -> list[SalesOrderLine]:
    """The order's lines the stores pick: stock items with something to go."""
    return [
        ln
        for ln in order.lines.select_related("item", "unit")
        if ln.item.maintain_stock and pending(ln) > 0
    ]


def free_now(order: SalesOrder) -> dict[int, tuple[Decimal, Decimal]]:
    """For each stock item still to go on the order: (wanted, free), in its
    stock unit. Free is what the pick rule could take in the order's Despatch
    From now: stock less what open pick lists and manufacturing orders keep
    aside, held-back batches left out."""
    want: dict[int, Decimal] = {}
    items: dict[int, Item] = {}
    for ln in stock_lines(order):
        want[ln.item_id] = want.get(ln.item_id, ZERO) + pending(ln) * factor(ln)
        items[ln.item_id] = ln.item
    return {
        item_id: (
            qty,
            sum((s.free for s in spots(items[item_id], order.branch, order.area)), ZERO),
        )
        for item_id, qty in want.items()
    }


def all_in_stock(order: SalesOrder) -> bool:
    """Every stock line could be picked in full now (Sidharth, 2026-12-08)."""
    return all(free >= want for want, free in free_now(order).values())


def make_when_in_stock(order: SalesOrder, user) -> PickList | None:
    """Sales order Submit (Sidharth, 2026-12-08, preview
    mockups/pick-when-in-stock/2-v2): the pick list only when every line is in
    stock; else the order waits ("Waiting for Stock") and gets its pick list
    when goods come in (`recheck`). No part pick list is made by itself."""
    if not stock_lines(order):
        return None
    if all_in_stock(order):
        order.waiting_for_stock = False
        order.save(update_fields=["waiting_for_stock"])
        return make(order, user)
    order.waiting_for_stock = True
    order.save(update_fields=["waiting_for_stock"])
    return None


def recheck(company, branch, user) -> list[PickList]:
    """After goods come in at a branch (a Goods Receipt, a Stock Transfer
    received, a Stock Adjustment gain, Opening Stock; later a Production Entry):
    each order there waiting for stock and with no pick list holding stock gets
    its pick list once every line is in stock, and an open pick list there that
    came out short (and nobody has started scanning) chooses its bins again once
    its place now holds everything (Sidharth, 2026-12-09). Earliest Delivery
    date first, so an earlier order keeps the stock it takes. Never fails the
    entry that called it. Manufacturing orders there waiting for inputs then
    pick what they lack (manufacturing/waiting.py). Returns the lists made or
    filled again."""
    import logging

    from tenancy.context import tenant_atomic

    jobs: list[tuple[tuple, SalesOrder | None, PickList | None]] = []
    waiting = SalesOrder.objects.filter(
        company=company,
        branch=branch,
        status__in=SalesOrder.OPEN,
        waiting_for_stock=True,
        bill_and_hold=False,
        in_place=False,
    ).exclude(pick_lists__status__in=PickList.HOLDING)
    for order in waiting:
        jobs.append(((order.delivery_date, order.order_date, order.pk), order, None))
    short_lists = (
        PickList.objects.filter(
            company=company,
            branch=branch,
            status=PickList.OPEN,
            order__status__in=SalesOrder.OPEN,
        )
        .exclude(scans__isnull=False)
        .select_related("order", "area", "branch")
    )
    for pick in short_lists:
        o = pick.order
        jobs.append(((o.delivery_date, o.order_date, o.pk), None, pick))
    jobs.sort(key=lambda j: (j[0][0] or datetime.date.max, j[0][1], j[0][2]))

    done = []
    for _, order, pick in jobs:
        try:
            with tenant_atomic():
                got = _wake(order, user) if order is not None else _refill(pick)
        except Exception:  # noqa: BLE001 - the stock entry itself must still go through
            logging.getLogger(__name__).exception(
                "Pick list for order %s", order.pk if order is not None else pick.order_id
            )
            continue
        if got is not None:
            done.append(got)
    # Then manufacturing orders there waiting for inputs (Sidharth, 2026-12-21).
    from manufacturing.waiting import recheck as recheck_orders

    recheck_orders(company, branch)
    return done


def _wake(order: SalesOrder, user) -> PickList | None:
    """A waiting order's pick list, once every line is in stock."""
    if not stock_lines(order):
        order.waiting_for_stock = False
        order.save(update_fields=["waiting_for_stock"])
        return None
    if not all_in_stock(order):
        return None
    pick = make(order, user)
    order.waiting_for_stock = False
    order.save(update_fields=["waiting_for_stock"])
    return pick


def _refill(pick: PickList) -> PickList | None:
    """An open list that came out short (made before the order waited for
    stock, or made by hand): its bins and batches are chosen again, in the
    same place, once that place holds every line in full. A list already full,
    or one being scanned, is left as it is."""
    if summary(pick)["all_in"]:
        return None
    full, count = coverage(pick, pick.branch, pick.area)
    if not count or full < count:
        return None
    fill(pick)
    order = pick.order
    if order.waiting_for_stock:
        order.waiting_for_stock = False
        order.save(update_fields=["waiting_for_stock"])
    return pick


def make(order: SalesOrder, user) -> PickList | None:
    """A new open pick list for what is still to go on the order, with bins and
    batches chosen by the rule. None when no line holds a stock item."""
    lines = stock_lines(order)
    if not lines:
        return None
    pick = PickList.objects.create(
        company=order.company,
        order=order,
        branch=order.branch,
        area=order.area,
        number=numbering.next_document_number(
            order.company, "pick_list", order.order_date, order.branch, doc=order
        ),
        created_by=user,
    )
    fill(pick, lines)
    return pick


def fill(pick: PickList, lines: list[SalesOrderLine] | None = None) -> None:
    """Choose bins and batches for the lines in the list's Despatch From, by the
    rule, replacing any rows the list had (its own rows are not kept aside)."""
    if lines is None:
        lines = stock_lines(pick.order)
    pick.lines.all().delete()
    taken: dict[tuple[int, tuple], Decimal] = {}
    rows = []
    for ln in lines:
        need = pending(ln) * factor(ln)
        for spot in spots(ln.item, pick.branch, pick.area, pick):
            if need <= 0:
                break
            mine = (ln.item_id, spot.key)
            left = spot.free - taken.get(mine, ZERO)
            if left <= 0:
                continue
            take = min(left, need)
            taken[mine] = taken.get(mine, ZERO) + take
            need -= take
            rows.append(
                PickListLine(
                    pick_list=pick,
                    order_line=ln,
                    position=ln.position,
                    item=ln.item,
                    location=spot.location,
                    batch=spot.batch,
                    package=spot.package,
                    qty=take,
                )
            )
    PickListLine.objects.bulk_create(rows)


def coverage(pick: PickList, branch, area=None) -> tuple[int, int]:
    """How many of the list's items could be picked in full at a place (stock
    there less what other lists keep aside), and how many there are."""
    lines = stock_lines(pick.order)
    need: dict[int, Decimal] = {}
    for ln in lines:
        need[ln.item_id] = need.get(ln.item_id, ZERO) + pending(ln) * factor(ln)
    items = {ln.item_id: ln.item for ln in lines}
    full = sum(
        1
        for item_id, want in need.items()
        if sum((s.free for s in spots(items[item_id], branch, area, pick)), ZERO) >= want
    )
    return full, len(need)


def plain(n: Decimal) -> str:
    n = n.quantize(Decimal("0.001")).normalize()
    return f"{n:f}"


def summary(pick: PickList) -> dict:
    """Per order line: ordered, picked and short (in the line's unit and the
    stock unit), and the sentence the order and the list show."""
    rows = list(pick.lines.select_related("location__parent__parent", "batch", "package"))
    items = []
    for ln in stock_lines_of(pick):
        f = factor(ln)
        want = pending(ln) * f
        got = sum((r.qty for r in rows if r.order_line_id == ln.pk), ZERO)
        short = max(want - got, ZERO)
        stock_name = ln.item.stock_unit.short_name or ln.item.stock_unit.name
        unit_name = ln.unit.short_name or ln.unit.name
        items.append(
            {
                "line": ln,
                "factor": f,
                "want": want,
                "got": got,
                "short": short,
                "unit_name": unit_name,
                "stock_unit_name": stock_name,
                "rows": [r for r in rows if r.order_line_id == ln.pk],
            }
        )
    full = sum(1 for i in items if i["short"] <= 0)
    shorts = [
        f"{i['line'].item.name}: ordered {plain(i['want'] / i['factor'])} {i['unit_name']}, "
        f"found {plain(i['got'] / i['factor'])} {i['unit_name']}"
        + (f" ({plain(i['got'])} {i['stock_unit_name']})" if i["factor"] != 1 else "")
        + f", short {plain(i['short'] / i['factor'])} {i['unit_name']}"
        + (f" ({plain(i['short'])} {i['stock_unit_name']})" if i["factor"] != 1 else "")
        for i in items
        if i["short"] > 0
    ]
    if not items:
        text = "Nothing to pick."
    elif not shorts:
        text = f"All in stock: {len(items)} of {len(items)} items fully picked."
    else:
        text = (
            f"Not all in stock: {full} of {len(items)} items fully picked from stock. "
            + "; ".join(shorts)
            + "."
        )
    return {"items": items, "full": full, "count": len(items), "all_in": not shorts, "text": text}


def stock_lines_of(pick: PickList) -> list[SalesOrderLine]:
    """The order lines this list covers: those it has rows for, and stock lines
    with something to go (so a line with nothing found still shows as short).
    A picked or cancelled list keeps what it had."""
    have = set(pick.lines.values_list("order_line", flat=True))
    lines = pick.order.lines.select_related("item", "item__stock_unit", "unit")
    if pick.status != PickList.OPEN:
        return [ln for ln in lines if ln.pk in have or (ln.item.maintain_stock and ln.qty > 0)]
    return [ln for ln in lines if ln.pk in have or (ln.item.maintain_stock and pending(ln) > 0)]
