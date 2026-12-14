"""Reports › Stock › Batch Cost (Sidharth, 2026-12-05, preview
mockups/batch-cost/2-batch-cost-period-preview.png).

Each batch received between two dates, under its item, with what one unit of it
cost and how that cost was built up:

* "Purchase Rate": the goods' value on the goods receipt (an import's in rupees
  at the receipt's exchange rate), or the rate of opening stock and other
  entries that bring a batch in;
* "Charges": the receipt's charges added to stock cost;
* "Bill Diff & Notes": what the supplier's bills (and supplementary bills)
  changed against the receipt value, less rate and charge debit notes;
* "Duty": customs duty from bills of entry (BCD, SWS, other duty; IGST is input
  credit and is not cost).

Each document's change is read from the line it was posted on (its
stock_difference plus price_difference), so it counts whole even where part of
the goods had already been used when it came (that part went to "Purchase Price
Difference"; the report shows how much). A change on a receipt line is shared
over all its quantity, so each batch of the line carries it per unit. The item
line gives the period's average purchase rate and cost per unit, weighted by
quantity received.

"Left" and "Value Left" are as on the To date, read from the stock ledger and
revaluations, the same way as the Stock Summary.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q, Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.models import (
    BillOfEntry,
    BillOfEntryLine,
    DebitNote,
    DebitNoteCharge,
    DebitNoteLine,
    GoodsReceipt,
    GoodsReceiptPutaway,
    PurchaseInvoice,
    PurchaseInvoiceLine,
    PurchaseInvoiceRateLine,
)
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed, _company
from core.models import Batch, Brand, ItemGroup, ItemUnit
from posting.models import StockMove, StockRevaluation
from posting.reports import NAMES, PAGES, _see_stock

ZERO = Decimal("0")
ONE = Decimal("1")
ALL_LIMIT = 5000
SHOWS = {"received", "stock"}
# Entries other than a goods receipt that bring a batch in at a cost of its own.
ORIGINS = {
    "opening_stock",
    "stock_adjustment",
    "production_entry",
    "erpnext_entry",
    "erpnext_entry_in",
}
# Moves of our own goods from one place to another: not "used".
TRANSFERS = {
    "stock_transfer",
    "stock_transfer_in",
    "stock_transfer_receipt",
    "bill_of_entry_out",
    "bill_of_entry",
}
STEPS = ("goods", "charges", "bill", "notes", "duty")
STEP_NAMES = {
    "goods": "Purchase Rate",
    "charges": "Charges on Receipt",
    "bill": "Bill Differences and Bill Charges",
    "notes": "Debit Notes",
    "duty": "Customs Duty (Bill of Entry)",
}
FAR_APART = Decimal("3")  # % between an item's cheapest and dearest batch before "Watch" names it
DEARER = Decimal("2")  # % above the previous period before "Watch" names an item
SEARCHES = {
    "item": ("code", "name"),
    "supplier": ("suppliers",),
    "store": ("stores",),
}
# Searched on each batch, so an item keeps only its matching batches (Sidharth, 2026-12-14).
BATCH_SEARCHES = {"batch": ("number",)}
SORTS = {
    "item": "name",
    "qty": "qty_in",
    "left": "qty_left",
    "rate": "rate",
    "cost": "cost",
    "over": "over",
    "value": "value",
    "value_left": "value_left",
}
_money = ia._money
_day = ia._day
_dmy = ia._dmy


def _r(v) -> str:
    return str(Decimal(v).quantize(Decimal("0.01")))


def _q(v) -> str:
    return format(Decimal(v).quantize(Decimal("0.001")), "f")


def _per(amount: Decimal, qty: Decimal) -> Decimal:
    return amount / qty if qty else ZERO


def _pct(now: Decimal, base: Decimal) -> Decimal | None:
    if not base:
        return None
    return ((now - base) / base * 100).quantize(Decimal("0.1"))


def _cancelled(model, voucher_types) -> set[tuple[str, int]]:
    return set(
        model.objects.filter(voucher_type__in=voucher_types, is_reversal=True).values_list(
            "voucher_type", "voucher_id"
        )
    )


class _Factors:
    """Stock units per unit of a line, read once per item and unit."""

    def __init__(self):
        self.seen: dict[tuple[int, int], Decimal] = {}

    def __call__(self, item, unit_id: int) -> Decimal:
        if unit_id == item.stock_unit_id:
            return ONE
        key = (item.pk, unit_id)
        if key not in self.seen:
            row = ItemUnit.objects.filter(item_id=item.pk, unit_id=unit_id).first()
            self.seen[key] = row.factor if row else ONE
        return self.seen[key]


def _doc(kind: str, pk: int, number: str, date, amount: Decimal, ppd: Decimal, note: str):
    return {
        "kind": kind,
        "id": pk,
        "number": number,
        "date": date,
        "amount": amount,
        "ppd": ppd,
        "note": note,
    }


def _receipt_lines(company, end, params, factor) -> dict[int, dict]:
    """Every submitted goods-receipt line with batches, received by `end`: its
    stock quantity, the cost steps posted on it by `end`, and its batches."""
    q = GoodsReceiptPutaway.objects.filter(
        line__receipt__company=company,
        line__receipt__status=GoodsReceipt.SUBMITTED,
        line__receipt__receipt_date__lte=end,
        batch__isnull=False,
        line__value__gt=0,
    )
    if (b := params.get("branch", "")).isdigit():
        q = q.filter(line__receipt__branch_id=int(b))
    for k, v in ia._filters(params).items():
        q = q.filter(**{f"line__{k}": v})
    lines: dict[int, dict] = {}
    for p in q.select_related(
        "line",
        "line__item",
        "line__item__stock_unit",
        "line__receipt",
        "line__receipt__supplier",
        "line__receipt__branch",
        "batch",
    ).order_by("line_id", "position"):
        rl = p.line
        if rl.pk not in lines:
            f = factor(rl.item, rl.unit_id)
            r = rl.receipt
            fc = ""
            if r.currency != "INR" and rl.accepted_qty:
                ol_rate = (rl.value - rl.charges_value) / rl.accepted_qty
                if r.exchange_rate:
                    per = _r(ol_rate / r.exchange_rate)
                    fc = f"{r.currency} {per} @ {r.exchange_rate.normalize():f}"
            lines[rl.pk] = {
                "rl": rl,
                "base": rl.accepted_qty * f,
                "factor": f,
                "fc": fc,
                "batches": defaultdict(lambda: ZERO),
                "steps": {
                    "goods": [
                        _doc(
                            "goods_receipt",
                            r.pk,
                            r.number,
                            r.receipt_date,
                            rl.value - rl.charges_value,
                            ZERO,
                            "goods at the order rate" + (f", {fc}" if fc else ""),
                        )
                    ],
                    "charges": [
                        _doc(
                            "goods_receipt",
                            r.pk,
                            r.number,
                            r.receipt_date,
                            rl.charges_value,
                            ZERO,
                            "charges added to stock cost",
                        )
                    ]
                    if rl.charges_value
                    else [],
                    "bill": [],
                    "notes": [],
                    "duty": [],
                },
                "billed": rl.billed_qty + rl.returned_qty >= rl.accepted_qty,
                "import": r.currency != "INR",
                "duty_done": False,
            }
        lines[rl.pk]["batches"][p.batch_id] += p.qty * lines[rl.pk]["factor"]
    if not lines:
        return lines
    ids = list(lines)

    def add(rl_id, step, row):
        lines[rl_id]["steps"][step].append(row)

    for il in (
        PurchaseInvoiceLine.objects.filter(
            receipt_line_id__in=ids,
            invoice__status=PurchaseInvoice.SUBMITTED,
            invoice__posting_date__lte=end,
        )
        .select_related("invoice")
        .order_by("invoice__posting_date", "id")
    ):
        diff = il.stock_difference + il.price_difference
        if not diff:
            continue
        inv = il.invoice
        rate = f"billed {_r(il.rate)}" + (f" {inv.currency}" if inv.currency != "INR" else "")
        add(
            il.receipt_line_id,
            "bill",
            _doc(
                "purchase_invoice",
                inv.pk,
                inv.number,
                inv.posting_date,
                diff,
                il.price_difference,
                f"{rate}; with its share of charges added to stock cost",
            ),
        )
    for rl_ in (
        PurchaseInvoiceRateLine.objects.filter(
            original_line__receipt_line_id__in=ids,
            invoice__status=PurchaseInvoice.SUBMITTED,
            invoice__posting_date__lte=end,
        )
        .select_related("invoice", "original_line")
        .order_by("invoice__posting_date", "id")
    ):
        diff = rl_.stock_difference + rl_.price_difference
        if not diff:
            continue
        inv = rl_.invoice
        add(
            rl_.original_line.receipt_line_id,
            "bill",
            _doc(
                "purchase_invoice",
                inv.pk,
                inv.number,
                inv.posting_date,
                diff,
                rl_.price_difference,
                f"supplementary bill: rate {_r(rl_.rate)} → {_r(rl_.new_rate)}",
            ),
        )
    for dl in (
        DebitNoteLine.objects.filter(
            invoice_line__receipt_line_id__in=ids,
            note__status=DebitNote.SUBMITTED,
            note__reason="rate",
            note__note_date__lte=end,
        )
        .select_related("note", "invoice_line")
        .order_by("note__note_date", "id")
    ):
        diff = dl.stock_difference + dl.price_difference
        if not diff:
            continue
        n = dl.note
        add(
            dl.invoice_line.receipt_line_id,
            "notes",
            _doc(
                "debit_note",
                n.pk,
                n.number,
                n.note_date,
                diff,
                dl.price_difference,
                f"rate charged higher: {_r(dl.rate)} → {_r(dl.new_rate or 0)}",
            ),
        )
    _charge_notes(ids, end, add)
    for bl in (
        BillOfEntryLine.objects.filter(
            receipt_line_id__in=ids,
            entry__status=BillOfEntry.SUBMITTED,
            entry__boe_type__in=(BillOfEntry.HOME, BillOfEntry.EX_BOND),
            entry__boe_date__lte=end,
        )
        .select_related("entry")
        .order_by("entry__boe_date", "id")
    ):
        lines[bl.receipt_line_id]["duty_done"] = True
        duty = bl.stock_difference + bl.price_difference
        if not duty:
            continue
        e = bl.entry
        add(
            bl.receipt_line_id,
            "duty",
            _doc(
                "bill_of_entry",
                e.pk,
                e.number,
                e.boe_date,
                duty,
                bl.price_difference,
                f"BE {e.boe_no}: BCD {_r(bl.bcd)}, SWS {_r(bl.sws)}"
                + (f", other {_r(bl.other_duty)}" if bl.other_duty else ""),
            ),
        )
    return lines


def _charge_notes(ids, end, add) -> None:
    """Charges claimed back that were in the goods' cost: off the bill's lines
    in the share the debit note took them off (as debit_notes._charge_plan)."""
    notes = DebitNote.objects.filter(
        reason="charges",
        status=DebitNote.SUBMITTED,
        note_date__lte=end,
        invoice__lines__receipt_line_id__in=ids,
    ).distinct()
    for note in notes.select_related("invoice"):
        stock = (
            DebitNoteCharge.objects.filter(note=note, in_stock_cost=True).aggregate(
                v=Sum("amount")
            )["v"]
            or ZERO
        )
        if not stock:
            continue
        ils = [
            il
            for il in note.invoice.lines.select_related("receipt_line").order_by("position")
            if il.receipt_line_id and il.qty
        ]
        weights = {
            il.pk: il.receipt_line.charges_value * il.qty / il.receipt_line.accepted_qty
            if il.receipt_line.accepted_qty
            else ZERO
            for il in ils
        }
        if not any(weights.values()):
            weights = {il.pk: il.taxable for il in ils}
        ils = [il for il in ils if weights[il.pk] > 0]
        weight = sum(weights.values(), ZERO)
        left = stock
        for n, il in enumerate(ils):
            share = left if n == len(ils) - 1 else _money_d(stock * weights[il.pk] / weight)
            left -= share
            if il.receipt_line_id in ids:
                add(
                    il.receipt_line_id,
                    "notes",
                    _doc(
                        "debit_note",
                        note.pk,
                        note.number,
                        note.note_date,
                        -share,
                        ZERO,
                        "charges claimed back from the supplier",
                    ),
                )


def _money_d(v: Decimal) -> Decimal:
    return Decimal(_money(v))


def _other_origins(company, end, params):
    """Opening stock and other entries that bring a batch in at its own rate."""
    q = StockMove.objects.filter(
        company=company,
        voucher_type__in=ORIGINS,
        is_reversal=False,
        valued=True,
        qty__gt=0,
        batch__isnull=False,
        date__lte=end,
    )
    if (b := params.get("branch", "")).isdigit():
        q = q.filter(branch_id=int(b))
    for k, v in ia._filters(params).items():
        q = q.filter(**{k: v})
    gone = _cancelled(StockMove, ORIGINS)
    return [
        m
        for m in q.select_related("item", "item__stock_unit", "branch", "batch")
        if (m.voucher_type, m.voucher_id) not in gone
    ]


def _batches(company, end, params) -> dict[int, dict]:
    """Every batch brought in by `end` (within the filters), with its cost steps."""
    factor = _Factors()
    lines = _receipt_lines(company, end, params, factor)
    out: dict[int, dict] = {}

    def batch(b: Batch, item, branch) -> dict:
        if b.pk not in out:
            out[b.pk] = {
                "id": b.pk,
                "number": b.number,
                "item": item,
                "qty_in": ZERO,
                "amounts": {s: ZERO for s in STEPS},
                "ppd": {s: ZERO for s in STEPS},
                "received": None,
                "receipts": [],
                "suppliers": [],
                "foreign": [],
                "stores": [],
                "pending": set(),
                "parts": [],  # (share, steps) for the cost steps
            }
        x = out[b.pk]
        if branch.name not in x["stores"]:
            x["stores"].append(branch.name)
        return x

    batch_objs = Batch.objects.in_bulk({b for ln in lines.values() for b in ln["batches"]})
    for ln in lines.values():
        rl = ln["rl"]
        r = rl.receipt
        for batch_id, qty in ln["batches"].items():
            x = batch(batch_objs[batch_id], rl.item, r.branch)
            share = qty / ln["base"] if ln["base"] else ZERO
            x["qty_in"] += qty
            for step, docs in ln["steps"].items():
                for d in docs:
                    x["amounts"][step] += d["amount"] * share
                    x["ppd"][step] += d["ppd"] * share
            x["parts"].append((share, ln["steps"]))
            if x["received"] is None or r.receipt_date < x["received"]:
                x["received"] = r.receipt_date
            ref = {"kind": "goods_receipt", "id": r.pk, "number": r.number, "date": r.receipt_date}
            if ref not in x["receipts"]:
                x["receipts"].append(ref)
            if r.supplier.name not in x["suppliers"]:
                x["suppliers"].append(r.supplier.name)
            if ln["fc"] and ln["fc"] not in x["foreign"]:
                x["foreign"].append(ln["fc"])
            if not ln["billed"]:
                x["pending"].add("bill")
            if ln["import"] and not ln["duty_done"]:
                x["pending"].add("duty")
    for m in _other_origins(company, end, params):
        x = batch(m.batch, m.item, m.branch)
        x["qty_in"] += m.qty
        x["amounts"]["goods"] += m.value
        doc = _doc(m.voucher_type, m.voucher_id, m.voucher_no, m.date, m.value, ZERO, "")
        doc["note"] = f"{NAMES.get(m.voucher_type, m.voucher_type)} at its own rate"
        x["parts"].append((ONE, {"goods": [doc]}))
        if x["received"] is None or m.date < x["received"]:
            x["received"] = m.date
        ref = {"kind": m.voucher_type, "id": m.voucher_id, "number": m.voucher_no, "date": m.date}
        if ref not in x["receipts"]:
            x["receipts"].append(ref)
        label = NAMES.get(m.voucher_type, m.voucher_type)
        if label not in x["suppliers"]:
            x["suppliers"].append(label)
    return out


def _left(company, end, ids) -> dict[int, tuple[Decimal, Decimal]]:
    """Quantity and book value of each batch on `end` (our own goods only)."""
    left: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    for row in (
        StockMove.objects.filter(company=company, batch_id__in=ids, date__lte=end, owner=None)
        .values("batch")
        .annotate(q=Sum("qty"), v=Sum("value", filter=Q(valued=True)))
    ):
        left[row["batch"]][0] += row["q"] or ZERO
        left[row["batch"]][1] += row["v"] or ZERO
    for row in (
        StockRevaluation.objects.filter(company=company, lot__move__batch_id__in=ids, date__lte=end)
        .values("lot__move__batch")
        .annotate(v=Sum("value"))
    ):
        left[row["lot__move__batch"]][1] += row["v"] or ZERO
    return {k: (v[0], v[1]) for k, v in left.items()}


def _finish(x: dict, left) -> dict:
    q = x["qty_in"]
    a = {k: _money_d(v) for k, v in x["amounts"].items()}
    total = sum(a.values(), ZERO)
    x["amounts"] = a
    x["ppd"] = {k: _money_d(v) for k, v in x["ppd"].items()}
    x["value"] = total
    x["purchase"] = a["goods"]
    x["rate"] = _per(a["goods"], q)
    x["cost"] = _per(total, q)
    x["over"] = _pct(x["cost"], x["rate"])
    x["qty_left"], x["value_left"] = left.get(x["id"], (ZERO, ZERO))
    x["status"] = (
        "bill" if "bill" in x["pending"] else ("duty" if "duty" in x["pending"] else "final")
    )
    x["batch_numbers"] = x["number"]
    return x


def _item_rows(batches: list[dict]) -> list[dict]:
    by_item: dict[int, dict] = {}
    for x in batches:
        it = x["item"]
        g = by_item.setdefault(
            it.pk,
            {
                "item": it,
                "code": it.item_number,
                "name": it.name,
                "batches": [],
                "qty_in": ZERO,
                "qty_left": ZERO,
                "purchase": ZERO,
                "value": ZERO,
                "value_left": ZERO,
            },
        )
        g["batches"].append(x)
        for k in ("qty_in", "qty_left", "purchase", "value", "value_left"):
            g[k] += x[k]
    rows = []
    for g in by_item.values():
        costs = [x["cost"] for x in g["batches"] if x["qty_in"]]
        g["rate"] = _per(g["purchase"], g["qty_in"])
        g["cost"] = _per(g["value"], g["qty_in"])
        g["over"] = _pct(g["cost"], g["rate"])
        g["low"], g["high"] = (min(costs), max(costs)) if costs else (ZERO, ZERO)
        g["batch_numbers"] = " ".join(x["number"] for x in g["batches"])
        g["suppliers"] = " ".join(s for x in g["batches"] for s in x["suppliers"])
        g["stores"] = " ".join(s for x in g["batches"] for s in x["stores"])
        g["batches"].sort(key=lambda x: (x["received"] or datetime.date.min, x["number"]))
        rows.append(g)
    rows.sort(key=lambda g: g["name"].lower())
    return rows


def _period(params) -> tuple[datetime.date, datetime.date]:
    today = timezone.localdate()
    start = _day(params, "from") or today.replace(day=1)
    end = _day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    return start, end


def _pick(company, start, end, params, show: str) -> list[dict]:
    every = _batches(company, end, params)
    left = _left(company, end, list(every))
    rows = []
    for x in every.values():
        x = _finish(x, left)
        if show == "received":
            if not x["received"] or not (start <= x["received"] <= end):
                continue
        elif x["qty_left"] <= 0:
            continue
        rows.append(x)
    if params.get("not_final") == "1":
        rows = [x for x in rows if x["status"] != "final"]
    return rows


def cost_data(company, params) -> dict:
    start, end = _period(params)
    show = params.get("show", "received") or "received"
    if show not in SHOWS:
        raise ValidationError({"show": ["Pick received or stock."]})
    batches = _pick(company, start, end, params, show)
    items = _item_rows(batches)
    rows = items
    found = batches
    for name, keys in BATCH_SEARCHES.items():
        for word in paging.words(params.get(name, "")):
            w = word.lower()
            found = [x for x in found if any(w in str(x[k] or "").lower() for k in keys)]
    if found is not batches:
        rows = _item_rows(found)
    for name, keys in SEARCHES.items():
        for word in paging.words(params.get(name, "")):
            w = word.lower()
            rows = [g for g in rows if any(w in str(g[k] or "").lower() for k in keys)]
    key = params.get("sort", "")
    if field := SORTS.get(key.removeprefix("-")):

        def value(g):
            v = g[field]
            return v.lower() if isinstance(v, str) else (v if v is not None else Decimal("-1e9"))

        rows = sorted(rows, key=value, reverse=key.startswith("-"))
    return {
        "start": start,
        "end": end,
        "show": show,
        "batches": batches,
        "items": items,
        "rows": rows,
    }


def _previous(company, start, end, params) -> dict[int, Decimal]:
    """Each item's average cost per unit in the same length of time just before."""
    span = end - start
    p_end = start - datetime.timedelta(days=1)
    p_start = p_end - span
    out = {}
    for g in _item_rows(_pick(company, p_start, p_end, params, "received")):
        if g["qty_in"]:
            out[g["item"].pk] = g["cost"]
    return out


def summary(company, a: dict, params) -> dict:
    batches = [x for g in a["rows"] for x in g["batches"]]
    purchase = sum((x["purchase"] for x in batches), ZERO)
    value = sum((x["value"] for x in batches), ZERO)
    steps = []
    for s in STEPS[1:]:
        amount = sum((x["amounts"][s] for x in batches), ZERO)
        n = sum(1 for x in batches if x["amounts"][s])
        steps.append(
            {
                "step": s,
                "name": STEP_NAMES[s],
                "batches": n,
                "amount": _money(amount),
                "pct": None if not purchase else str(_pct(purchase + amount, purchase)),
                "ppd": _money(sum((x["ppd"][s] for x in batches), ZERO)),
            }
        )
    added = value - purchase
    watch = []
    bill = [x["number"] for x in batches if x["status"] == "bill"]
    if bill:
        watch.append(
            {
                "kind": "bill",
                "label": "Bill Pending",
                "name": f"{len(bill)} batch{'es' if len(bill) != 1 else ''}",
                "note": ", ".join(bill[:4])
                + (" …" if len(bill) > 4 else "")
                + ": cost will change when the supplier's bill is entered",
            }
        )
    duty = [x["number"] for x in batches if "duty" in x["pending"]]
    if duty:
        watch.append(
            {
                "kind": "duty",
                "label": "Duty Pending",
                "name": f"{len(duty)} batch{'es' if len(duty) != 1 else ''}",
                "note": ", ".join(duty[:4])
                + (" …" if len(duty) > 4 else "")
                + ": imported, no bill of entry submitted yet",
            }
        )
    if a["show"] == "received":
        before = _previous(company, a["start"], a["end"], params)
        for g in a["rows"]:
            was = before.get(g["item"].pk)
            change = _pct(g["cost"], was) if was else None
            if change is not None and change >= DEARER:
                unit = g["item"].stock_unit.short_name
                watch.append(
                    {
                        "kind": "dearer",
                        "label": "Dearer",
                        "name": g["name"],
                        "note": f"average {_r(g['cost'])} a {unit} against {_r(was)} "
                        f"in the period before (+{change}%)",
                    }
                )
    for g in a["rows"]:
        if len(g["batches"]) > 1 and g["low"]:
            gap = _pct(g["high"], g["low"])
            if gap is not None and gap >= FAR_APART:
                unit = g["item"].stock_unit.short_name
                watch.append(
                    {
                        "kind": "apart",
                        "label": "Far Apart",
                        "name": g["name"],
                        "note": f"batches cost {_r(g['low'])} to {_r(g['high'])} a {unit} "
                        f"({gap}% apart)",
                    }
                )
    late = [x["number"] for x in batches if any(x["ppd"].values())]
    if late:
        watch.append(
            {
                "kind": "late",
                "label": "Cost Came Late",
                "name": f"{len(late)} batch{'es' if len(late) != 1 else ''}",
                "note": ", ".join(late[:4])
                + (" …" if len(late) > 4 else "")
                + ": part of the batch was used before a bill, note or duty came; "
                "that share went to Purchase Price Difference",
            }
        )
    return {
        "items": len(a["rows"]),
        "batches": len(batches),
        "value": _money(value),
        "purchase": _money(purchase),
        "added": _money(added),
        "added_pct": None if not purchase else str(_pct(value, purchase)),
        "not_final": sum(1 for x in batches if x["status"] != "final"),
        "value_left": _money(sum((x["value_left"] for x in batches), ZERO)),
        "steps": steps,
        "watch": watch,
    }


def out_batch(x: dict) -> dict:
    unit = x["item"].stock_unit.short_name
    per = {s: _r(_per(x["amounts"][s], x["qty_in"])) for s in STEPS}
    return {
        "key": f"b{x['id']}",
        "id": x["id"],
        "number": x["number"],
        "stores": x["stores"],
        "received": x["received"],
        "receipts": [{**r, "page": PAGES.get(r["kind"], "")} for r in x["receipts"]],
        "suppliers": x["suppliers"],
        "foreign": x["foreign"],
        "unit": unit,
        "qty_in": _q(x["qty_in"]),
        "qty_left": _q(x["qty_left"]),
        "rate": per["goods"],
        "charges": per["charges"],
        "duty": per["duty"],
        "bill": per["bill"],
        "notes": per["notes"],
        "cost": _r(x["cost"]),
        "over": None if x["over"] is None else str(x["over"]),
        "value": _money(x["value"]),
        "value_left": _money(x["value_left"]),
        "status": x["status"],
    }


def out_item(g: dict) -> dict:
    it = g["item"]
    return {
        "key": f"i{it.pk}",
        "item_id": it.pk,
        "code": it.item_number,
        "name": it.name,
        "hsn": it.hsn or "",
        "unit": it.stock_unit.short_name,
        "qty_in": _q(g["qty_in"]),
        "qty_left": _q(g["qty_left"]),
        "rate": _r(g["rate"]),
        "cost": _r(g["cost"]),
        "low": _r(g["low"]),
        "high": _r(g["high"]),
        "over": None if g["over"] is None else str(g["over"]),
        "value": _money(g["value"]),
        "value_left": _money(g["value_left"]),
        "batches": [out_batch(x) for x in g["batches"]],
    }


def steps_of(company, batch_id: int, params) -> dict:
    """One batch's cost steps, the entries behind them, what was used and what is left."""
    _, end = _period(params)
    b = Batch.objects.filter(pk=batch_id).select_related("item", "item__stock_unit").first()
    if b is None:
        raise NotFound("No such batch.")
    one = {k: v for k, v in params.items() if k in ("branch",)}
    every = _batches(company, end, one)
    if batch_id not in every:
        raise NotFound("This batch came in after the To date or not in this company.")
    x = _finish(every[batch_id], _left(company, end, [batch_id]))
    unit = b.item.stock_unit.short_name
    q = x["qty_in"]
    rows = []
    for step in STEPS:
        merged: dict[tuple, dict] = {}
        for share, steps in x["parts"]:
            for d in steps.get(step, []):
                k = (d["kind"], d["id"], d["note"])
                m = merged.setdefault(k, {**d, "amount": ZERO, "ppd": ZERO})
                m["amount"] += d["amount"] * share
                m["ppd"] += d["ppd"] * share
        for d in merged.values():
            amount = _money_d(d["amount"])
            if not amount and step != "goods":
                continue
            rows.append(
                {
                    "step": step,
                    "name": STEP_NAMES[step] if step != "bill" else "Bill Difference",
                    "kind": d["kind"],
                    "page": PAGES.get(d["kind"], ""),
                    "id": d["id"],
                    "number": d["number"],
                    "date": d["date"],
                    "amount": _money(amount),
                    "per_unit": _r(_per(amount, q)),
                    "ppd": _money(d["ppd"]),
                    "note": d["note"],
                }
            )
    used = []
    moves = (
        StockMove.objects.filter(company=company, batch_id=batch_id, date__lte=end, owner=None)
        .exclude(voucher_type__in=TRANSFERS)
        .filter(qty__lt=0)
        .values("voucher_type", "voucher_id", "voucher_no")
        .annotate(q=Sum("qty"), v=Sum("value"))
    )
    reversed_ = {
        (m["voucher_type"], m["voucher_id"])
        for m in StockMove.objects.filter(batch_id=batch_id, is_reversal=True).values(
            "voucher_type", "voucher_id"
        )
    }
    for m in moves.order_by("voucher_type", "voucher_id"):
        if (m["voucher_type"], m["voucher_id"]) in reversed_:
            continue
        used.append(
            {
                "kind": m["voucher_type"],
                "label": NAMES.get(m["voucher_type"], m["voucher_type"]),
                "page": PAGES.get(m["voucher_type"], ""),
                "id": m["voucher_id"],
                "number": m["voucher_no"],
                "qty": _q(-m["q"]),
                "value": _money(-(m["v"] or ZERO)),
            }
        )
    used_qty = sum((Decimal(u["qty"]) for u in used), ZERO)
    used_value = sum((Decimal(u["value"]) for u in used), ZERO)
    return {
        "batch": x["number"],
        "unit": unit,
        "qty_in": _q(q),
        "cost": _r(x["cost"]),
        "value": _money(x["value"]),
        "steps": rows,
        "used": used,
        "used_qty": _q(used_qty),
        "used_value": _money(used_value),
        "qty_left": _q(x["qty_left"]),
        "value_left": _money(x["value_left"]),
    }


def _pickers() -> dict:
    return {
        "groups": [
            {"id": g.pk, "name": g.name}
            for g in ItemGroup.objects.filter(is_active=True).order_by("name")
        ],
        "brands": [{"id": b.pk, "name": b.name} for b in Brand.objects.order_by("name")],
    }


def _totals(a: dict) -> dict:
    rows = a["rows"]
    return {
        "items": len(rows),
        "batches": sum(len(g["batches"]) for g in rows),
        "value": _money(sum((g["value"] for g in rows), ZERO)),
        "value_left": _money(sum((g["value_left"] for g in rows), ZERO)),
    }


class BatchCostView(APIView):
    """GET companies/<id>/batch-cost/?from=&to=&show=received|stock&branch=&group=&brand=
    &not_final=1&page=&sort= and the searches (item, batch, supplier, store).
    ?all=1: every item. ?batch=<id>: that batch's cost steps."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see_stock(request)
        company = _company(request, pk)
        params = request.query_params
        if (b := params.get("batch", "")).isdigit():
            return Response(steps_of(company, int(b), params))
        a = cost_data(company, params)
        rows = a["rows"]
        head = {
            "company_name": company.name,
            "branches": [{"id": x.pk, "name": x.name} for x in company.branches.order_by("name")],
            **_pickers(),
            "from": a["start"],
            "to": a["end"],
            "show": a["show"],
            "summary": summary(company, a, params),
            "totals": _totals(a),
        }
        count = len(rows)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError(
                    {"detail": f"{count:,} items is too many to print. Narrow the dates."}
                )
            return Response({**head, "count": count, "results": [out_item(g) for g in rows]})
        size = paging.PAGE_SIZE
        last = max(1, -(-count // size))
        try:
            page = min(max(1, int(params.get("page", 1))), last)
        except ValueError:
            page = 1
        return Response(
            {
                **head,
                "count": count,
                "page": page,
                "pages": last,
                "page_size": size,
                "results": [out_item(g) for g in rows[(page - 1) * size : page * size]],
            }
        )


# The print -------------------------------------------------------------------------

SHOW_NAMES = {"received": "Batches received in period", "stock": "Batches in stock on To date"}


def cost_pdf(company, params) -> bytes:
    from reportlab.lib import colors
    from reportlab.platypus import Spacer, Table, TableStyle

    from buying.api import _letterhead
    from buying.payables_pdf import (
        CARD,
        DEEP,
        INK,
        LEAF,
        RED,
        SUB,
        _build,
        _grid,
        _heading,
        _Kit,
        _width,
    )

    a = cost_data(company, params)
    rows = a["rows"]
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} items is too many to print."})
    s = summary(company, a, params)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.4
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "BATCH COST",
            [period, f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}

    def pairs_table(pairs, last_bold=True):
        body = [
            [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
            for k, v in pairs
        ]
        if last_bold:
            k, v = pairs[-1]
            body[-1] = [
                kit.p(kit.t(k), size=S.GRAND, bold=True, colour=DEEP),
                kit.p(kit.t(v), size=S.GRAND, bold=True, colour=DEEP, align="right"),
            ]
        t = Table(body, colWidths=[None, 90])
        style = [
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 1.2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2),
        ]
        if last_bold:
            style += [
                ("LINEABOVE", (0, -1), (-1, -1), 1.6, colors.HexColor(LEAF)),
                ("TOPPADDING", (0, -1), (-1, -1), S.HEAD_PAD),
            ]
        t.setStyle(TableStyle(style))
        return t

    shown_lines = [SHOW_NAMES[a["show"]]]
    if params.get("not_final") == "1":
        shown_lines.append("Cost not final only")
    shown = [kit.p("SHOWN", **cap)] + [kit.p(kit.t(x), size=S.BODY) for x in shown_lines]
    totals = [
        kit.p("TOTALS", **cap),
        pairs_table(
            [
                ("Items · batches", f"{s['items']} · {s['batches']}"),
                ("Purchase value", printout.indian(s["purchase"])),
                ("Added over purchase rate", printout.indian(s["added"])),
                ("Value at landed cost", printout.indian(s["value"])),
            ]
        ),
    ]
    extra = [kit.p("WHERE THE EXTRA COST CAME FROM", **cap)]
    extra.append(
        pairs_table(
            [(x["name"], printout.indian(x["amount"])) for x in s["steps"]]
            + [("Total", printout.indian(s["added"]))]
        )
    )
    third = (width - 20) / 3
    boxes = Table([[shown, "", totals, "", extra]], colWidths=[third, 10, third, 10, third])
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), S.BOX_PAD),
        ("BOTTOMPADDING", (0, 0), (-1, -1), S.BOX_PAD),
    ]
    for col in (0, 2, 4):
        style.append(("BACKGROUND", (col, 0), (col, 0), colors.HexColor(CARD)))
    for col in (1, 3):
        style += [("LEFTPADDING", (col, 0), (col, 0), 0), ("RIGHTPADDING", (col, 0), (col, 0), 0)]
    boxes.setStyle(TableStyle(style))
    story += [boxes, Spacer(1, S.GAP)]

    def cell(main, note="", right=False, ink=INK, bold=False):
        text = kit.t(main)
        if bold:
            text = f"<b>{text}</b>"
        if note:
            text += f'<br/><font size="{S.NOTE}" color="{SUB}">{kit.t(note)}</font>'
        align = "right" if right else "left"
        return kit.p(text, size=kit.size, lead=kit.size * 1.25, colour=ink, align=align)

    def blank(v: str) -> str:
        return "" if Decimal(v) == 0 else v

    def qty(v: str, unit: str) -> str:
        return f"{printout.indian(v)} {unit}"

    heads = [("Item · Batch No", False), ("Received", False), ("Supplier / Source", False)]
    heads += [("Qty Received", True), (f"Left on {_dmy(a['end'])}", True)]
    heads += [("Purchase Rate ₹", True), ("Charges ₹", True), ("Duty ₹", True)]
    heads += [("Bill Diff & Notes ₹", True), ("Cost Per Unit ₹", True), ("Over Purchase", True)]
    heads += [("Value Received ₹", True)]
    body = []
    bold_rows = []
    for g in rows:
        o = out_item(g)
        bold_rows.append(len(body))
        body.append(
            [
                cell(f"{o['code']} {o['name']}".strip(), f"{len(o['batches'])} batches", bold=True),
                cell(""),
                cell(""),
                cell(qty(o["qty_in"], o["unit"]), right=True, bold=True),
                cell(printout.indian(o["qty_left"]), right=True, bold=True),
                cell(o["rate"], "average", right=True, bold=True),
                cell(""),
                cell(""),
                cell(""),
                cell(
                    o["cost"],
                    f"{o['low']}–{o['high']}" if len(o["batches"]) > 1 else "",
                    right=True,
                    bold=True,
                ),
                cell(_signed_pct(o["over"]), right=True, bold=True),
                cell(printout.indian(o["value"]), right=True, bold=True),
            ]
        )
        for b in o["batches"]:
            notes = Decimal(b["bill"]) + Decimal(b["notes"])
            status = {"bill": "Bill Pending", "duty": "Duty Pending"}.get(b["status"], "")
            body.append(
                [
                    cell(f"· {b['number']}", status),
                    cell(
                        _dmy(b["received"]),
                        ", ".join(r["number"] for r in b["receipts"]),
                    ),
                    cell("; ".join(b["suppliers"]), ", ".join(b["stores"] + b["foreign"])),
                    cell(qty(b["qty_in"], b["unit"]), right=True),
                    cell(printout.indian(b["qty_left"]), right=True),
                    cell(b["rate"], right=True),
                    cell(blank(b["charges"]), right=True),
                    cell(blank(b["duty"]), right=True),
                    cell(
                        "" if not notes else ("+" if notes > 0 else "") + _r(notes),
                        right=True,
                        ink=RED if notes > 0 else (LEAF if notes < 0 else INK),
                    ),
                    cell(b["cost"], right=True),
                    cell(_signed_pct(b["over"]), right=True),
                    cell(printout.indian(b["value"]), right=True),
                ]
            )
    t = _totals(a)
    total = [kit.cell(f"Total: {t['items']} items, {t['batches']} batches", bold=True)]
    total += [kit.cell("") for _ in range(10)]
    total.append(kit.cell(printout.indian(t["value"]), right=True, bold=True))
    body.append(total)
    shares = [0.15, 0.09, 0.15, 0.08, 0.07, 0.07, 0.06, 0.06, 0.07, 0.07, 0.06]
    shares.append(1 - sum(shares))
    grid = _grid(kit, heads, body, [width * x for x in shares])
    tint = [("BACKGROUND", (0, r + 1), (-1, r + 1), colors.HexColor(CARD)) for r in bold_rows]
    if tint:
        grid.setStyle(TableStyle(tint))
    story.append(grid)
    footer = f"Batch Cost · {company.name} · {period}"
    return _build(
        story,
        landscape=True,
        footer_text=footer,
        mark=print_mark.mark(company),
        title="Batch Cost",
    )


def _signed_pct(v: str | None) -> str:
    if v is None:
        return ""
    d = Decimal(v)
    return f"{'+' if d > 0 else ''}{v}%"


class BatchCostPdfView(APIView):
    """GET companies/<id>/batch-cost/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see_stock(request)
        company = _company(request, pk)
        params = request.query_params
        data = cost_pdf(company, params)
        stem = printout._slug(f"batch-cost-{params.get('from', '')}-to-{params.get('to', '')}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
