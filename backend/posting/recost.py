"""Costs that follow the goods (Sidharth, 2026-12-11, previews
mockups/cost-follows-goods/1-2, approved "1 and 2 preview are ok").

Two things change what goods already issued cost:

* A receipt dated before later issues of the same item and branch (entered
  late). It is always allowed now. Each later issue that, oldest first, should
  have taken the new stock instead of newer stock is costed again
  (`later_issues`): its lot uses move from the newer lot to the older one, and
  the difference in its cost is posted as a "Stock Re-cost" entry (RC/…),
  dated the issue's own date, between the stock ledger and the ledger that
  booked the issue. A batch item issues its own batch first, so a late receipt
  of another batch never changes it.

* A change in what a lot is worth after it came in (a bill at another rate,
  customs duty, charges): `push` follows the change to where the goods are
  now. What is still in the lot is revalued; what was moved on (a transfer, an
  ex-bond clearance) follows into the lot it made; what was used is booked to
  the ledger that booked the use (`route`).

Where an issue's cost was booked, by voucher type (`route`):
  delivery_note           Goods Delivered but Bills not Made, and the note's
                          cost (which its sales invoice will take); Cost of
                          Goods Sold once a submitted invoice billed it
  own_use                 the ledger the entry charged
  stock_adjustment        Stock Adjustment
  material_issue          Work in Progress (the order's materials)
  stock_transfer          follows into the In Transit lot it made
  stock_transfer_receipt  follows into the bin's lot; a transit loss to
                          Stock Adjustment
  bill_of_entry_out       follows into the cleared goods' lot
  anything else           Purchase Price Difference
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal

from django.db.models import Exists, OuterRef
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from core import fiscal, numbering
from core.models import Ledger
from posting import accounts
from posting.models import (
    StockLot,
    StockLotUse,
    StockMove,
    StockRecost,
    StockRecostSwap,
    StockRevaluation,
)

ZERO = Decimal("0")
PAISA = Decimal("0.01")
KIND = "stock_recost"
# Value rows of the lots a re-cost swapped: kept apart from the re-cost's own
# voucher so its reversal (written here) is not taken for a revaluation.
SWAP_KIND = "stock_recost_swap"
# Issues that named their lots (goods sent back go out of the receipt's own
# lots; In Transit goods out of their own lot) or were given their value by
# another system: never costed again.
FIXED = {"purchase_return", "stock_transfer_receipt", "erpnext_entry", "erpnext_entry_in"}


def money(value) -> Decimal:
    from posting.service import money as _money

    return _money(value)


def split(total: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """`total` rupees in parts by weight; the last part takes what is left,
    so the parts add up to the paisa."""
    whole = sum(weights, ZERO)
    out, left = [], total
    for n, w in enumerate(weights):
        part = left if n == len(weights) - 1 else (money(total * w / whole) if whole else ZERO)
        out.append(part)
        left -= part
    return out


# Where an issue went ----------------------------------------------------------


@dataclass
class Route:
    """Where a change in an issue's cost goes: into lots it made (`carry`,
    each with the share of the issue it took), the rest booked to `ledger`;
    `apply(value)` keeps the document's own cost in step."""

    ledger: Ledger | None = None
    note: str = ""
    carry: list[tuple[StockLot, Decimal]] = field(default_factory=list)
    apply: Callable[[Decimal], None] | None = None


def _paired(move: StockMove, other_type: str) -> StockMove | None:
    """The move another voucher of the same document made for this one: the
    same place among the moves of each (the goods moved on by Dispatch, or
    cleared out of bond)."""
    mine = list(
        StockMove.objects.filter(
            voucher_type=move.voucher_type, voucher_id=move.voucher_id, is_reversal=False, qty__lt=0
        ).order_by("id")
    )
    theirs = list(
        StockMove.objects.filter(
            voucher_type=other_type, voucher_id=move.voucher_id, is_reversal=False, qty__gt=0
        ).order_by("id")
    )
    k = next((n for n, m in enumerate(mine) if m.pk == move.pk), None)
    if k is None or k >= len(theirs):
        return None
    pair = theirs[k]
    return pair if pair.item_id == move.item_id and pair.batch_id == move.batch_id else None


def _lot_of(move: StockMove | None) -> StockLot | None:
    return StockLot.objects.filter(move=move).first() if move is not None else None


def _delivery(move: StockMove) -> Route | None:
    from selling.models import DeliveryNoteBin, SalesInvoice, SalesInvoiceLine

    b = (
        DeliveryNoteBin.objects.select_related("line")
        .filter(
            line__note_id=move.voucher_id,
            line__item_id=move.item_id,
            location_id=move.location_id,
            batch_id=move.batch_id,
            qty=-move.qty,
        )
        .first()
    )
    if b is None:
        return None
    billed = SalesInvoiceLine.objects.filter(
        note_line=b.line, invoice__status=SalesInvoice.SUBMITTED
    ).exists()
    if billed:
        return Route(accounts.cogs_ledger(move.company, move.item), f"Sold on {move.voucher_no}")

    def apply(value: Decimal) -> None:
        b.cost += value
        b.save(update_fields=["cost"])
        b.line.cost += value
        b.line.save(update_fields=["cost"])
        for sl in SalesInvoiceLine.objects.filter(
            note_line=b.line, invoice__status=SalesInvoice.DRAFT
        ):
            sl.cost += value
            sl.save(update_fields=["cost"])

    gdnb = accounts.system_ledger(move.company, accounts.GOODS_DELIVERED_NOT_BILLED)
    return Route(gdnb, f"Sent on {move.voucher_no}, not yet billed", apply=apply)


def _own_use(move: StockMove) -> Route | None:
    from stock.models import OwnUseBin
    from stock.own_use import _ledger_of

    b = (
        OwnUseBin.objects.select_related("line__entry", "line__item")
        .filter(
            line__entry_id=move.voucher_id,
            line__item_id=move.item_id,
            location_id=move.location_id,
            batch_id=move.batch_id,
            qty=-move.qty,
        )
        .first()
    )
    led = _ledger_of(b.line.entry, b.line) if b is not None else None
    if led is None:
        return None

    def apply(value: Decimal) -> None:
        b.cost += value
        b.save(update_fields=["cost"])
        b.line.cost += value
        b.line.save(update_fields=["cost"])
        entry = b.line.entry
        entry.value += value
        entry.save(update_fields=["value"])

    return Route(led, f"Used on {move.voucher_no}", apply=apply)


def _material_issue(move: StockMove) -> Route | None:
    from manufacturing.models import MaterialIssueRow

    r = (
        MaterialIssueRow.objects.select_related("issue")
        .filter(
            issue_id=move.voucher_id,
            item_id=move.item_id,
            location_id=move.location_id,
            batch_id=move.batch_id,
            qty=-move.qty,
        )
        .first()
    )
    if r is None:
        return None

    def apply(value: Decimal) -> None:
        r.cost += value
        r.save(update_fields=["cost"])
        r.issue.value += value
        r.issue.save(update_fields=["value"])

    wip = accounts.system_ledger(move.company, accounts.WIP)
    return Route(wip, f"Issued to production on {move.voucher_no}", apply=apply)


def _transfer_receipt(move: StockMove) -> Route:
    """An In Transit issue: what arrived follows into the bin's lot, a
    transit loss stays with Stock Adjustment."""
    from stock.models import StockTransferBin

    adj = accounts.system_ledger(move.company, accounts.STOCK_ADJUSTMENT)
    b = StockTransferBin.objects.filter(
        line__transfer_id=move.voucher_id,
        line__item_id=move.item_id,
        batch_id=move.batch_id,
        qty=-move.qty,
    ).first()
    if b is None or not b.received_qty:
        return Route(adj, f"Transit loss on {move.voucher_no}")
    into = StockMove.objects.filter(
        voucher_type=move.voucher_type,
        voucher_id=move.voucher_id,
        is_reversal=False,
        item_id=move.item_id,
        batch_id=move.batch_id,
        location_id=b.put_location_id,
        qty=b.received_qty,
    ).first()
    lot = _lot_of(into)
    if lot is None:
        return Route(adj, f"Transit loss on {move.voucher_no}")
    return Route(adj, f"Transit loss on {move.voucher_no}", carry=[(lot, b.received_qty / b.qty)])


def route(move: StockMove) -> Route:
    """Where a change in this issue's cost is booked. A ledger not set up yet
    (an item group's Cost of Goods Sold, say) leaves it with Purchase Price
    Difference."""
    try:
        found = _route(move)
    except ValidationError:
        found = None
    if found is None:
        found = Route(
            accounts.system_ledger(move.company, accounts.PRICE_DIFFERENCE),
            f"Used on {move.voucher_no}",
        )
    return found


def _route(move: StockMove) -> Route | None:
    found = None
    kind = move.voucher_type
    if kind == "delivery_note":
        found = _delivery(move)
    elif kind == "own_use":
        found = _own_use(move)
    elif kind == "material_issue":
        found = _material_issue(move)
    elif kind == "stock_adjustment":
        found = Route(
            accounts.system_ledger(move.company, accounts.STOCK_ADJUSTMENT),
            f"Shortage on {move.voucher_no}",
        )
    elif kind == "stock_transfer":
        lot = _lot_of(_paired(move, "stock_transfer_in"))
        if lot is not None:
            found = Route(carry=[(lot, Decimal("1"))], note=f"Moved on {move.voucher_no}")
    elif kind == "stock_transfer_receipt":
        found = _transfer_receipt(move)
    elif kind == "bill_of_entry_out":
        lot = _lot_of(_paired(move, "bill_of_entry"))
        if lot is not None:
            found = Route(carry=[(lot, Decimal("1"))], note=f"Cleared on {move.voucher_no}")
    return found


# Following a change ----------------------------------------------------------


@dataclass
class Effect:
    """What following a change writes: GL amounts by ledger (+ debit), lot
    revaluations, document cost updates, and a line per place for showing."""

    gl: dict[int, list] = field(default_factory=dict)  # ledger id -> [ledger, signed, notes]
    revalue: list = field(default_factory=list)  # service.Revalue
    after: list[Callable[[], None]] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)

    def add(self, ledger: Ledger, value: Decimal, note: str = "") -> None:
        if not value:
            return
        row = self.gl.setdefault(ledger.pk, [ledger, ZERO, []])
        row[1] += value
        if note and note not in row[2]:
            row[2].append(note)

    def lines(self):
        from posting.service import GLLine

        out = []
        for ledger, value, notes in self.gl.values():
            note = "; ".join(notes)[:300]
            if value > 0:
                out.append(GLLine(ledger, debit=value, remarks=note))
            elif value < 0:
                out.append(GLLine(ledger, credit=-value, remarks=note))
        return out


def _reversed(qs):
    """Rows of `qs` (StockMoves) whose voucher has since been cancelled."""
    return Exists(
        StockMove.objects.filter(
            voucher_type=OuterRef("voucher_type"),
            voucher_id=OuterRef("voucher_id"),
            is_reversal=True,
        )
    )


def live_uses(
    lot: StockLot, skip: frozenset | set = frozenset()
) -> list[tuple[StockMove, Decimal]]:
    """The issues that took from the lot and still stand, with how much each took."""
    moves = (
        StockMove.objects.filter(lot_uses__lot=lot, is_reversal=False)
        .annotate(gone=_reversed(StockMove.objects))
        .filter(gone=False)
        .exclude(voucher_type__in=skip)
        .distinct()
        .order_by("date", "id")
    )
    out = []
    for m in moves:
        took = sum((u.qty for u in StockLotUse.objects.filter(move=m, lot=lot)), ZERO)
        if took > 0:
            out.append((m, took))
    return out


def book(move: StockMove, value: Decimal, effect: Effect, depth: int = 0) -> None:
    """A change of `value` (signed rupees: more cost is +) in what an issue
    cost, booked where the issue went."""
    if not value:
        return
    r = route(move)
    left = value
    for lot, share in r.carry:
        part = money(value * share)
        if part:
            push(lot, part, effect, depth=depth + 1)
            left -= part
    if left:
        ledger = r.ledger or accounts.system_ledger(move.company, accounts.PRICE_DIFFERENCE)
        effect.add(ledger, left, r.note)
        if r.apply is not None:
            apply = r.apply
            effect.after.append(lambda v=left: apply(v))
        effect.rows.append(
            {"lot": None, "move": move, "qty": -move.qty, "value": left, "ledger": ledger}
        )


def push(
    lot: StockLot,
    value: Decimal,
    effect: Effect,
    skip: frozenset | set = frozenset(),
    depth: int = 0,
) -> None:
    """A change of `value` in what the whole lot is worth, followed to where
    its goods are now: what is left in it is revalued (Dr/Cr its stock
    ledger), each issue that took from it gets its share by quantity (`book`).
    Issues of the types in `skip` get none."""
    from posting.service import Revalue

    if not value:
        return
    if depth > 20:
        raise ValidationError({"detail": ["The goods moved too many times to follow the cost."]})
    lot = StockLot.objects.select_related("move", "company", "item").get(pk=lot.pk)
    uses = live_uses(lot, skip)
    parts: list[tuple[StockMove | None, Decimal]] = []
    if lot.qty_left > 0:
        parts.append((None, lot.qty_left))
    parts += uses
    if not parts:
        book_none = accounts.system_ledger(lot.company, accounts.PRICE_DIFFERENCE)
        effect.add(book_none, value, "No goods left to carry it")
        return
    for (move, _qty), share in zip(parts, split(value, [q for _m, q in parts]), strict=True):
        if not share:
            continue
        if move is None:
            stock = accounts.stock_ledger(lot.company, lot.item)
            effect.revalue.append(Revalue(lot, share))
            effect.add(stock, share, "Still in stock")
            effect.rows.append(
                {"lot": lot, "move": None, "qty": lot.qty_left, "value": share, "ledger": stock}
            )
        else:
            book(move, share, effect, depth)


# Receipts entered late -------------------------------------------------------


def _key(lot: StockLot, move: StockMove) -> tuple:
    """How soon an issue takes a lot: its own batch and bin, then its own
    batch, then oldest first (posting.service._lot_order)."""
    same_place = lot.move.location_id == move.location_id
    same_batch = move.batch_id is None or lot.move.batch_id == move.batch_id
    return (not (same_batch and same_place), not same_batch, lot.date, lot.pk)


def later_issues(voucher, lot: StockLot, user=None) -> list[StockRecost]:
    """A valued receipt dated `voucher.date` brought `lot` in. Cost again,
    oldest first, every later issue of the item in the branch that should have
    taken it (or stock it frees) before newer stock."""
    from posting.service import Voucher, post

    later = (
        StockMove.objects.filter(
            company=voucher.company,
            branch=voucher.branch,
            item_id=lot.item_id,
            valued=True,
            qty__lt=0,
            date__gt=voucher.date,
            is_reversal=False,
        )
        .annotate(gone=_reversed(StockMove.objects))
        .filter(gone=False)
        .exclude(voucher_type__in=FIXED)
        .order_by("date", "id")
    )
    if not later.exists():
        return []
    free = {lot.pk: StockLot.objects.select_related("move").get(pk=lot.pk)}
    made = []
    for move in later:
        swaps = _swap(move, free)
        if not swaps:
            continue
        back = sum((s.value_back for s in swaps), ZERO)
        taken = sum((s.value_taken for s in swaps), ZERO)
        diff = taken - back  # + costs more
        try:
            fiscal.assert_open(voucher.company, move.date)
        except ValidationError as e:
            raise ValidationError(
                {
                    "detail": [
                        f"{move.voucher_no} of {move.date:%d-%m-%Y} took newer stock of "
                        f"{lot.item.name} and must be costed again, but its month is locked. "
                        "Open the month first."
                    ]
                }
            ) from e
        number = numbering.next_document_number(voucher.company, KIND, move.date, voucher.branch)
        effect = Effect()
        stock = accounts.stock_ledger(voucher.company, lot.item)
        effect.add(stock, -diff, f"{move.voucher_no} costed again")
        book(move, diff, effect)
        rc = StockRecost.objects.create(
            company=voucher.company,
            branch=voucher.branch,
            number=number,
            date=move.date,
            item_id=lot.item_id,
            cause_type=voucher.type,
            cause_id=voucher.id,
            cause_no=voucher.number,
            issue=move,
            cost_was=-move.value,
            cost_now=-move.value + diff,
            booked_to=", ".join(str(r["ledger"]) for r in effect.rows)[:200],
            created_by=user,
        )
        for s in swaps:
            s.recost = rc
        StockRecostSwap.objects.bulk_create(swaps)
        _swap_rows(rc, swaps, sign=1, user=user)
        lines = effect.lines()
        if lines or effect.revalue:
            post(
                Voucher(voucher.company, voucher.branch, move.date, KIND, rc.pk, number, user),
                gl=lines,
                revalue=effect.revalue,
            )
        for fn in effect.after:
            fn()
        made.append(rc)
    return made


def _swap(move: StockMove, free: dict[int, StockLot]) -> list[StockRecostSwap]:
    """Move the issue's newest lot uses onto lots in `free` that it would take
    first. Lots it gives back join `free` for the issues after it."""
    out = []
    uses = {u.lot_id: u for u in StockLotUse.objects.select_related("lot__move").filter(move=move)}
    while True:
        cands = [x for x in free.values() if x.qty_left > 0 and x.date <= move.date]
        held = [u for u in uses.values() if u.qty > 0]
        if not cands or not held:
            return out
        best = min(cands, key=lambda x: _key(x, move))
        worst = max(held, key=lambda u: _key(u.lot, move))
        if _key(best, move) >= _key(worst.lot, move):
            return out
        q = min(best.qty_left, worst.qty)
        back = worst.value if q == worst.qty else money(worst.value * q / worst.qty)
        taken = best.value_left if q == best.qty_left else money(q * best.rate)
        given = StockLot.objects.select_related("move").get(pk=worst.lot_id)
        given.qty_left += q
        given.value_left += back
        given.save(update_fields=["qty_left", "value_left"])
        free[given.pk] = given
        best.qty_left -= q
        best.value_left -= taken
        best.save(update_fields=["qty_left", "value_left"])
        worst.qty -= q
        worst.value -= back
        if worst.qty > 0:
            worst.save(update_fields=["qty", "value"])
        else:
            worst.delete()
            del uses[worst.lot_id]
        use = uses.get(best.pk)
        if use is None:
            use = StockLotUse(move=move, lot=best, qty=ZERO, value=ZERO)
            use.lot = best
            uses[best.pk] = use
        use.qty += q
        use.value += taken
        use.save()
        out.append(
            StockRecostSwap(from_lot=given, to_lot=best, qty=q, value_back=back, value_taken=taken)
        )


def _swap_rows(rc: StockRecost, swaps, sign: int, user=None) -> None:
    """The stock ledger's value rows for the lots swapped: the lot given back
    gains, the lot taken loses (and the reverse on a cancel)."""
    rows = []
    for s in swaps:
        for lot, value in ((s.from_lot, s.value_back), (s.to_lot, -s.value_taken)):
            if value:
                rows.append(
                    StockRevaluation(
                        company=rc.company,
                        branch=rc.branch,
                        item_id=rc.item_id,
                        lot=lot,
                        date=rc.date,
                        value=sign * value,
                        qty_left=StockLot.objects.get(pk=lot.pk).qty_left,
                        voucher_type=SWAP_KIND,
                        voucher_id=rc.pk,
                        voucher_no=rc.number,
                        is_reversal=sign < 0,
                        created_by=user,
                    )
                )
    StockRevaluation.objects.bulk_create(rows)


def _undo_value(rc: StockRecost, user=None) -> None:
    """Take back what the re-cost booked: the same difference the other way,
    booked where the issue's goods are now."""
    from posting.service import Voucher, post_reversal

    diff = rc.cost_now - rc.cost_was
    effect = Effect()
    effect.add(accounts.stock_ledger(rc.company, rc.item), diff, f"{rc.number} cancelled")
    book(rc.issue, -diff, effect)
    lines = effect.lines()
    if lines or effect.revalue:
        post_reversal(
            Voucher(rc.company, rc.branch, rc.date, KIND, rc.pk, rc.number, user),
            gl=lines,
            revalue=effect.revalue,
        )
    for fn in effect.after:
        fn()
    rc.cancelled_at = timezone.now()
    rc.save(update_fields=["cancelled_at"])


def undo_for_cause(voucher_type: str, voucher_id: int, user=None) -> None:
    """The late receipt is being cancelled: its issues go back to the lots
    they took before, newest re-cost first."""
    for rc in StockRecost.objects.filter(
        cause_type=voucher_type, cause_id=voucher_id, cancelled_at__isnull=True
    ).order_by("-id"):
        fiscal.assert_open(rc.company, rc.date)
        swaps = list(rc.swaps.select_related("from_lot", "to_lot").order_by("-id"))
        for s in swaps:
            given = StockLot.objects.select_for_update().get(pk=s.from_lot_id)
            if given.qty_left < s.qty:
                raise ValidationError(
                    {
                        "detail": [
                            f"{rc.issue.voucher_no} was costed again from this entry, and the "
                            f"{rc.item.name} it gave back has since been used; cancel those "
                            "entries first."
                        ]
                    }
                )
            taken = StockLot.objects.select_for_update().get(pk=s.to_lot_id)
            given.qty_left -= s.qty
            given.value_left -= s.value_back
            given.save(update_fields=["qty_left", "value_left"])
            taken.qty_left += s.qty
            taken.value_left += s.value_taken
            taken.save(update_fields=["qty_left", "value_left"])
            use = StockLotUse.objects.get(move=rc.issue, lot=taken)
            use.qty -= s.qty
            use.value -= s.value_taken
            if use.qty > 0:
                use.save(update_fields=["qty", "value"])
            else:
                use.delete()
            back, _ = StockLotUse.objects.get_or_create(
                move=rc.issue, lot=given, defaults={"qty": ZERO, "value": ZERO}
            )
            back.qty += s.qty
            back.value += s.value_back
            back.save(update_fields=["qty", "value"])
        _swap_rows(rc, swaps, sign=-1, user=user)
        _undo_value(rc, user)


def undo_for_issue(move: StockMove, user=None) -> None:
    """The re-costed issue itself is being cancelled: its lot uses are already
    the corrected ones (the cancel puts those back), so only the value rows
    and the booked difference are taken back."""
    for rc in StockRecost.objects.filter(issue=move, cancelled_at__isnull=True).order_by("-id"):
        _swap_rows(rc, list(rc.swaps.select_related("from_lot", "to_lot")), sign=-1, user=user)
        _undo_value(rc, user)


# A receipt's value changed (bills, duty, debit notes) -------------------------

RETURNS = frozenset({"purchase_return"})


def receipt_lots(voucher_type: str, voucher_id: int, item_id: int) -> list[StockLot]:
    """Every lot a receipt made for the item, used up or not."""
    moves = StockMove.objects.filter(
        voucher_type=voucher_type,
        voucher_id=voucher_id,
        item_id=item_id,
        is_reversal=False,
        qty__gt=0,
        valued=True,
    )
    return list(StockLot.objects.filter(move__in=moves).select_related("move").order_by("id"))


def spread(lots: list[StockLot], value: Decimal, effect: Effect, company=None) -> Decimal:
    """A change in what a receipt's goods are worth (signed rupees), shared by
    quantity over its lots and followed to where the goods are now. Goods sent
    back to the supplier take none (the debit note settles them). Returns the
    part that went to stock still held."""
    if not value:
        return ZERO
    weights = []
    for lot in lots:
        fresh = StockLot.objects.get(pk=lot.pk)
        weights.append(fresh.qty_left + sum((q for _m, q in live_uses(fresh, RETURNS)), ZERO))
    if not any(weights):
        company = lots[0].company if lots else company
        ppd = accounts.system_ledger(company, accounts.PRICE_DIFFERENCE)
        effect.add(ppd, value, "No goods of the receipt left to carry it")
        return ZERO
    before = len(effect.rows)
    for lot, part in zip(lots, split(value, weights), strict=True):
        push(lot, part, effect, skip=RETURNS)
    return sum((r["value"] for r in effect.rows[before:] if r["lot"] is not None), ZERO)


def finish(voucher_type: str, voucher_id: int, effect: Effect | None) -> None:
    """After the document posted: keep the documents' own costs in step and
    note where each part went."""
    if effect is None:
        return
    for fn in effect.after:
        fn()
    from posting.models import CostFollow

    CostFollow.objects.bulk_create(
        [
            CostFollow(
                voucher_type=voucher_type,
                voucher_id=voucher_id,
                lot=r["lot"],
                move=r["move"],
                ledger=r["ledger"],
                qty=r["qty"],
                value=r["value"],
            )
            for r in effect.rows
            if r["value"]
        ]
    )


def undo_follow(voucher, user=None) -> None:
    """`voucher` (posting.service.Voucher) is being cancelled; the cancel
    reverses its GL and lot values as posted. Documents' own costs go back,
    and a cost booked to "Goods Delivered but Bills not Made" whose goods were
    invoiced since is first moved on to Cost of Goods Sold, as the invoice
    moved the rest, so the cancel leaves both right."""
    from posting.models import CostFollow
    from posting.service import GLLine, post_reversal

    rows = CostFollow.objects.filter(
        voucher_type=voucher.type, voucher_id=voucher.id, move__isnull=False
    ).select_related("move", "ledger")
    for row in rows:
        r = route(row.move)
        if r.carry or r.ledger is None:
            continue
        if r.ledger.pk == row.ledger_id:
            if r.apply is not None:
                r.apply(-row.value)
            continue
        note = f"{row.move.voucher_no} invoiced since"
        v = row.value
        post_reversal(
            voucher,
            gl=[
                GLLine(row.ledger, debit=v, remarks=note) if v > 0
                else GLLine(row.ledger, credit=-v, remarks=note),
                GLLine(r.ledger, credit=v, remarks=note) if v > 0
                else GLLine(r.ledger, debit=-v, remarks=note),
            ],
        )  # fmt: skip
