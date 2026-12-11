"""Reports › Purchase › Goods Due and Reorder (Sidharth, 2026-12-05, preview
mockups/goods-due-reorder/1-2).

For one branch, on a day ("As On"):

* Goods Due: every submitted purchase order line with goods still to come
  (closed lines left out), by its Expected Delivery date: overdue, this week,
  next week, later. Each line shows how long the branch's stock lasts at its
  usual daily use, and whether it runs out before the goods come.
* Reorder: the items the branch buys (Stock Planning: Purchase) that are short
  even after everything due (as on Stock Check, buying/planning.py), and those
  whose order-by date (the day stock runs out less the lead time) falls in the
  next 14 days. "Make Draft Orders" posts to Stock Check's own endpoint.

Daily use is what left the branch's stock over the last N days (sales, own
use, production, transfers out), per day; moves inside the branch net to
nothing and goods sent back to suppliers are left out.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import ROUND_FLOOR, Decimal

from django.db.models import Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying import planning
from buying.api import VIEW, _check, _company, _letterhead
from buying.models import (
    GoodsReceipt,
    GoodsReceiptLine,
    OrderReminder,
    PurchaseOrder,
    PurchaseOrderLine,
)
from buying.returns import KIND as RETURN_KIND
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import ItemUnit
from posting.models import StockMove
from selling.stock import on_hand

ZERO = Decimal("0")
ALL_LIMIT = 5000
TABS = {"due", "reorder"}
SHOWS = {"all", "overdue", "risk", "week"}
USE_DAYS = {"30": 30, "60": 60, "90": 90, "180": 180}
SOON = 14  # days ahead an order-by date makes an item worth listing
RISK_LATE = 7  # an overdue line "runs out first" when stock lasts less than this
OFTEN_LATE = Decimal("70")  # on time below this % in the last 90 days
STATUS_LABELS = {"risk": "Runs out first", "late": "Late", "ok": "On track"}
_money = ia._money
_dmy = ia._dmy


def _plain(v: Decimal | None) -> str | None:
    if v is None:
        return None
    text = format(v.quantize(Decimal("0.001")).normalize(), "f")
    return "0" if text in ("-0", "") else text


def _n(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _choice(params, name: str, allowed, default: str) -> str:
    v = params.get(name, default) or default
    if v not in allowed:
        raise ValidationError({name: [f"Pick one of {', '.join(sorted(allowed))}."]})
    return v


def _branch(company, params):
    branches = list(company.branches.order_by("name"))
    if not branches:
        raise ValidationError({"branch": ["The company has no branch."]})
    raw = params.get("branch", "")
    if raw.isdigit():
        for b in branches:
            if b.pk == int(raw):
                return b, branches
        raise ValidationError({"branch": ["Pick a branch of this company."]})
    return branches[0], branches


def _factors(item_ids) -> dict[tuple[int, int], Decimal]:
    return {
        (r.item_id, r.unit_id): r.factor or Decimal("1")
        for r in ItemUnit.objects.filter(item_id__in=item_ids)
    }


def daily_use(branch, item_ids, as_on: datetime.date, days: int) -> dict[int, Decimal]:
    """Stock units a day that left the branch in the `days` up to `as_on`."""
    start = as_on - datetime.timedelta(days=days - 1)
    rows = (
        StockMove.objects.filter(
            branch=branch, item_id__in=item_ids, date__gte=start, date__lte=as_on
        )
        .exclude(voucher_type=RETURN_KIND)
        .values("voucher_type", "voucher_id", "item_id")
        .annotate(q=Sum("qty"))
    )
    out: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for r in rows:
        if r["q"] and r["q"] < 0:
            out[r["item_id"]] -= r["q"]
    return {k: v / days for k, v in out.items()}


def _lasts(free: Decimal, use: Decimal | None, as_on) -> tuple[int | None, datetime.date | None]:
    """Whole days the free stock lasts, and the day it runs out; None when not used."""
    if not use:
        return None, None
    days = int((max(free, ZERO) / use).to_integral_value(ROUND_FLOOR))
    return days, as_on + datetime.timedelta(days=days)


def _bands(as_on: datetime.date) -> list[tuple[str, str, datetime.date | None]]:
    week = as_on + datetime.timedelta(days=6)
    nxt = as_on + datetime.timedelta(days=13)
    return [
        ("overdue", "Overdue", None),
        ("week", f"This week: {as_on:%d-%m} to {week:%d-%m}", week),
        ("next", f"Next week: {as_on + datetime.timedelta(days=7):%d-%m} to {nxt:%d-%m}", nxt),
        ("later", "Later", None),
    ]


def _band(expected, as_on) -> str:
    if expected is None or expected < as_on:
        return "overdue" if expected is not None else "later"
    days = (expected - as_on).days
    return "week" if days <= 6 else "next" if days <= 13 else "later"


# Goods due ---------------------------------------------------------------------------


def _open_lines(company, branch, params):
    q = PurchaseOrderLine.objects.filter(
        order__company=company,
        order__branch=branch,
        order__status__in=PurchaseOrder.OPEN,
        closed_at__isnull=True,
    )
    if (s := params.get("supplier", "")).isdigit():
        q = q.filter(order__supplier_id=int(s))
    if (g := params.get("group", "")).isdigit():
        q = q.filter(item__item_group_id__in=ia._subtree(int(g)))
    return [
        ol
        for ol in q.select_related(
            "order", "order__supplier", "order__purchaser", "item", "item__stock_unit", "unit"
        ).order_by("order__expected_date", "order_id", "position")
        if ol.qty > ol.received_qty
    ]


def _reminders(order_ids) -> dict[int, list[OrderReminder]]:
    out: dict[int, list] = defaultdict(list)
    for r in OrderReminder.objects.filter(order_id__in=order_ids, failed="").order_by("sent_at"):
        out[r.order_id].append(r)
    return out


def due_facts(company, branch, as_on, use_days, params) -> list[dict]:
    lines = _open_lines(company, branch, params)
    ids = list({ol.item_id for ol in lines})
    stock = on_hand(ids, branch)
    held = planning.reserved(branch, ids)
    use = daily_use(branch, ids, as_on, use_days)
    reminders = _reminders({ol.order_id for ol in lines})
    labels = {k: label for k, label, _ in _bands(as_on)}
    rows = []
    for ol in lines:
        o, item = ol.order, ol.item
        pending = ol.qty - ol.received_qty
        rate = ol.taxable / ol.qty if ol.qty else ol.rate
        have = stock.get(item.pk, ZERO)
        free = have - held.get(item.pk, ZERO)
        lasts, runout = _lasts(free, use.get(item.pk), as_on)
        late = (as_on - o.expected_date).days if o.expected_date and o.expected_date < as_on else 0
        if late:
            status = "risk" if lasts is not None and lasts < RISK_LATE else "late"
        else:
            arrive = o.expected_date or as_on
            status = "risk" if runout is not None and runout < arrive else "ok"
        sent = reminders.get(o.pk, [])
        last = timezone.localdate(sent[-1].sent_at) if sent else None
        band = _band(o.expected_date, as_on)
        rows.append(
            {
                "line_id": ol.pk,
                "order_id": o.pk,
                "number": o.number,
                "order_date": o.order_date,
                "purchaser": o.purchaser.name if o.purchaser_id else "",
                "supplier_id": o.supplier_id,
                "supplier": o.supplier.name,
                "item_id": item.pk,
                "code": item.item_number,
                "item": item.name,
                "unit": ol.unit.short_name or ol.unit.name,
                "ordered": ol.qty,
                "pending": pending,
                "value": (pending * rate).quantize(Decimal("0.01")),
                "expected": o.expected_date,
                "late": late,
                "band": band,
                "band_label": labels[band],
                "stock": have,
                "stock_unit": item.stock_unit.short_name or item.stock_unit.name,
                "use": use.get(item.pk),
                "lasts": lasts,
                "runout": runout,
                "status": status,
                "status_label": STATUS_LABELS[status],
                "reminders": len(sent),
                "last_reminder": last,
                "reminded_days": (as_on - last).days if last else None,
                "order_text": f"{o.number} {o.purchaser.name if o.purchaser_id else ''}",
                "item_text": f"{item.item_number} {item.name}",
            }
        )
    show = params.get("show", "all") or "all"
    if show == "overdue":
        rows = [r for r in rows if r["late"]]
    elif show == "risk":
        rows = [r for r in rows if r["status"] == "risk"]
    elif show == "week":
        rows = [r for r in rows if r["late"] or r["band"] == "week"]
    return rows


DUE_SEARCHES = {
    "order": ("order_text",),
    "supplier": ("supplier",),
    "item": ("item_text",),
    "status": ("status_label",),
}
DUE_SORTS = {
    "expected": "expected",
    "order": "number",
    "supplier": "supplier",
    "item": "item",
    "value": "value",
    "lasts": "lasts",
    "status": "status_label",
}


def _reminder_text(r: dict) -> str:
    if not r["reminders"]:
        return "No reminder yet" if r["late"] else ""
    when = r["reminded_days"]
    ago = "today" if when == 0 else "yesterday" if when == 1 else f"{when} days ago"
    nth = f" ({r['reminders']} sent)" if r["reminders"] > 1 else ""
    return f"Reminder sent {ago}{nth}"


def due_out(r: dict) -> dict:
    return {
        "key": f"line:{r['line_id']}",
        **{k: r[k] for k in ("line_id", "order_id", "number", "purchaser", "supplier_id")},
        **{k: r[k] for k in ("supplier", "item_id", "code", "item", "unit", "expected")},
        **{k: r[k] for k in ("late", "band", "band_label", "stock_unit", "lasts", "runout")},
        **{k: r[k] for k in ("status", "status_label", "reminders", "last_reminder")},
        "ordered": _plain(r["ordered"]),
        "pending": _plain(r["pending"]),
        "value": _money(r["value"]),
        "stock": _plain(r["stock"]),
        "use": _plain(r["use"]),
        "reminder_text": _reminder_text(r),
    }


def trail(company, line_id: int, as_on, use_days) -> dict:
    ol = (
        PurchaseOrderLine.objects.filter(pk=line_id, order__company=company)
        .select_related("order", "order__branch", "item", "item__stock_unit", "unit")
        .first()
    )
    if ol is None:
        return {"unit": "", "steps": []}
    o, item = ol.order, ol.item
    lead = (o.expected_date - o.order_date).days if o.expected_date else None
    steps = [
        {
            "step": "Ordered",
            "kind": "purchase-orders",
            "id": o.pk,
            "entry": o.number,
            "date": o.order_date,
            "qty": _plain(ol.qty),
            "note": f"Expected {_dmy(o.expected_date)}"
            + (f" · {lead} days after ordering" if lead and lead > 0 else ""),
        }
    ]
    for rl in (
        GoodsReceiptLine.objects.filter(order_line=ol, receipt__status=GoodsReceipt.SUBMITTED)
        .select_related("receipt")
        .order_by("receipt__receipt_date", "receipt_id")
    ):
        d = rl.receipt.receipt_date
        late = (d - o.expected_date).days if o.expected_date else 0
        steps.append(
            {
                "step": "Received",
                "kind": "goods-receipts",
                "id": rl.receipt_id,
                "entry": rl.receipt.number,
                "date": d,
                "qty": _plain(rl.received_qty),
                "note": f"{late} days late" if late > 0 else "on time",
            }
        )
    for n, r in enumerate(OrderReminder.objects.filter(order=o, failed=""), start=1):
        to = ", ".join(r.sent_to[:2]) if r.sent_to else ""
        steps.append(
            {
                "step": "Reminder",
                "kind": "",
                "id": None,
                "entry": f"Email to {to}" if to else "Email",
                "date": timezone.localdate(r.sent_at),
                "qty": "",
                "note": f"reminder {n}" + (" · automatic" if r.automatic else ""),
            }
        )
    branch = o.branch
    have = on_hand([item.pk], branch).get(item.pk, ZERO)
    held = planning.reserved(branch, [item.pk]).get(item.pk, ZERO)
    use = daily_use(branch, [item.pk], as_on, use_days).get(item.pk)
    lasts, runout = _lasts(have - held, use, as_on)
    su = item.stock_unit.short_name or item.stock_unit.name
    if use:
        note = f"uses about {_plain(use)} {su} a day (last {use_days} days)"
        note += f", lasts {lasts} day{'' if lasts == 1 else 's'}, runs out {_dmy(runout)}"
    else:
        note = f"none used in the last {use_days} days"
    if held:
        note = f"{_plain(held)} {su} reserved · " + note
    steps.append(
        {
            "step": "Stock",
            "kind": "",
            "id": None,
            "entry": branch.name,
            "date": as_on,
            "qty": f"{_plain(have)} {su}",
            "note": note,
        }
    )
    return {"unit": ol.unit.short_name or ol.unit.name, "steps": steps}


# Reorder -----------------------------------------------------------------------------


def reorder_facts(company, branch, as_on, use_days, params) -> list[dict]:
    rows = planning.check(company, branch, everything=True, today=as_on)
    if (g := params.get("group", "")).isdigit():
        keep = ia._subtree(int(g))
        rows = [r for r in rows if r["item_group"] in keep]
    ids = [r["item"] for r in rows]
    use = daily_use(branch, ids, as_on, use_days)
    from core.models import Item, PriceList
    from core.price_lists import find_rate

    items = {i.pk: i for i in Item.objects.filter(pk__in=ids).select_related("stock_unit")}
    factors = planning._factors(ids)
    first_due: dict[int, datetime.date] = {}
    for item_id, d in PurchaseOrderLine.objects.filter(
        order__branch=branch,
        order__status__in=PurchaseOrder.OPEN,
        closed_at__isnull=True,
        item_id__in=ids,
        order__expected_date__isnull=False,
    ).values_list("item_id", "order__expected_date"):
        if item_id not in first_due or d < first_due[item_id]:
            first_due[item_id] = d
    drafts: dict[int, dict] = {}
    for item_id, pk, number in PurchaseOrderLine.objects.filter(
        order__branch=branch, order__status=PurchaseOrder.DRAFT, item_id__in=ids
    ).values_list("item_id", "order_id", "order__number"):
        drafts.setdefault(item_id, {"id": pk, "number": number or "(draft)"})
    ledgers = planning.supplier_ledgers(company)
    supplier = params.get("supplier", "")
    out = []
    for r in rows:
        item = items[r["item"]]
        expected = Decimal(r["expected"])
        free = Decimal(r["in_stock"]) - Decimal(r["reserved"])
        u = use.get(item.pk)
        lasts, runout = _lasts(free, u, as_on)
        lead = item.lead_time_days or 0
        order_by = runout - datetime.timedelta(days=lead) if runout else None
        short = r["short"]
        soon = not short and order_by is not None and order_by <= as_on + datetime.timedelta(SOON)
        if not (short or soon):
            continue
        if supplier.isdigit() and r["supplier"] != int(supplier):
            continue
        qty, unit_id, unit_name = Decimal(r["suggested"]), r["unit"], r["unit_name"]
        rate = Decimal(r["rate"]) if r["rate"] else None
        if soon:
            target = Decimal(r["order_up_to"] or r["safety"])
            then = expected - (u or ZERO) * lead
            unit, qty, _ = planning._in_purchase_unit(item, max(target - then, ZERO), factors)
            unit_id, unit_name = unit.pk, unit.short_name or unit.name
            ledger = ledgers.get(item.preferred_supplier_id)
            rate = None
            if ledger is not None and qty > 0:
                rate = find_rate(ledger.party, item, unit, qty, as_on, PriceList.BUYING)[0]
        first = first_due.get(item.pk)
        out.append(
            {
                "item_id": item.pk,
                "code": r["item_number"],
                "item": r["item_name"],
                "group": r["item_group_name"],
                "stock_unit": r["stock_unit"],
                "in_stock": Decimal(r["in_stock"]),
                "reserved": Decimal(r["reserved"]),
                "incoming": Decimal(r["incoming"]),
                "safety": Decimal(r["safety"]),
                "order_up_to": Decimal(r["order_up_to"]) if r["order_up_to"] else None,
                "use": u,
                "lasts": lasts,
                "runout": runout,
                "lead": lead,
                "order_by": order_by,
                "order_by_past": order_by is not None and order_by < as_on,
                "short": short,
                "kind": "short" if short else "soon",
                "suggested": qty,
                "unit_id": unit_id,
                "unit": unit_name,
                "whole": r["whole_numbers"],
                "supplier_id": r["supplier"],
                "supplier": r["preferred_supplier_name"],
                "supplier_missing": r["supplier_missing"],
                "rate": rate,
                "value": (qty * rate).quantize(Decimal("0.01")) if rate else ZERO,
                "first_due": first,
                "first_late": first is not None and first < as_on,
                "draft": drafts.get(item.pk),
                "item_text": f"{r['item_number']} {r['item_name']} {r['item_group_name']}",
            }
        )
    out.sort(key=lambda x: (not x["short"], x["order_by"] or as_on, x["item"].lower()))
    return out


REORDER_SEARCHES = {"item": ("item_text",), "supplier": ("supplier",)}
REORDER_SORTS = {
    "item": "item",
    "lasts": "lasts",
    "order_by": "order_by",
    "supplier": "supplier",
    "value": "value",
}


def reorder_out(r: dict) -> dict:
    return {
        "key": f"item:{r['item_id']}",
        **{k: r[k] for k in ("item_id", "code", "item", "group", "stock_unit", "lasts")},
        **{k: r[k] for k in ("runout", "lead", "order_by", "order_by_past", "short", "kind")},
        **{k: r[k] for k in ("unit_id", "unit", "whole", "supplier_id", "supplier")},
        **{k: r[k] for k in ("supplier_missing", "first_due", "first_late", "draft")},
        **{k: _plain(r[k]) for k in ("in_stock", "reserved", "incoming", "safety")},
        "order_up_to": _plain(r["order_up_to"]),
        "use": _plain(r["use"]),
        "suggested": _plain(r["suggested"]),
        "rate": None if r["rate"] is None else str(r["rate"].quantize(Decimal("0.01"))),
        "value": _money(r["value"]),
    }


# The whole report --------------------------------------------------------------------


def _search(rows: list[dict], params, searches: dict) -> list[dict]:
    for name, keys in searches.items():
        for word in paging.words(params.get(f"{name}_text", "")):
            w = word.lower()
            rows = [x for x in rows if any(w in str(x.get(k) or "").lower() for k in keys)]
    return rows


def _sort(rows: list[dict], params, sorts: dict) -> list[dict]:
    key = params.get("sort", "")
    field = sorts.get(key.removeprefix("-"))
    if not field:
        return rows

    def value(x):
        v = x[field]
        return v.lower() if isinstance(v, str) else v

    have = [x for x in rows if x[field] not in (None, "")]
    empty = [x for x in rows if x[field] in (None, "")]
    have.sort(key=value, reverse=key.startswith("-"))
    return have + empty


def _on_time(company, branch, as_on) -> dict[int, Decimal]:
    """Per supplier: % of order lines due in the last 90 days received in full by
    their expected date."""
    start = as_on - datetime.timedelta(days=90)
    lines = list(
        PurchaseOrderLine.objects.filter(
            order__company=company,
            order__branch=branch,
            order__expected_date__gte=start,
            order__expected_date__lt=as_on,
        )
        .exclude(order__status__in=[PurchaseOrder.DRAFT, PurchaseOrder.CANCELLED])
        .select_related("order")
    )
    got: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for ol_id, qty, d, expected in GoodsReceiptLine.objects.filter(
        order_line__in=lines, receipt__status=GoodsReceipt.SUBMITTED
    ).values_list(
        "order_line_id", "received_qty", "receipt__receipt_date", "order_line__order__expected_date"
    ):
        if d <= expected:
            got[ol_id] += qty
    count: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for ol in lines:
        c = count[ol.order.supplier_id]
        c[1] += 1
        if got[ol.pk] >= ol.qty:
            c[0] += 1
    return {s: (Decimal(a) * 100 / b).quantize(Decimal("1")) for s, (a, b) in count.items() if b}


def report_data(company, params) -> dict:
    tab = _choice(params, "tab", TABS, "due")
    show = _choice(params, "show", SHOWS, "all")
    use_days = USE_DAYS[_choice(params, "use", USE_DAYS, "90")]
    as_on = ia._day(params, "as_on") or timezone.localdate()
    branch, branches = _branch(company, params)
    due = due_facts(company, branch, as_on, use_days, {**params.dict(), "show": show})
    reorder = reorder_facts(company, branch, as_on, use_days, params)
    if tab == "due":
        rows = _sort(_search(due, params, DUE_SEARCHES), params, DUE_SORTS)
    else:
        rows = _sort(_search(reorder, params, REORDER_SEARCHES), params, REORDER_SORTS)
    return {
        "tab": tab,
        "show": show,
        "use_days": use_days,
        "as_on": as_on,
        "branch": branch,
        "branches": branches,
        "due": due,
        "reorder": reorder,
        "rows": rows,
        "on_time": _on_time(company, branch, as_on),
    }


def summary(a: dict) -> dict:
    due, re, as_on = a["due"], a["reorder"], a["as_on"]
    late = [r for r in due if r["late"]]
    week = [r for r in due if r["band"] == "week"]
    risk = [r for r in due if r["status"] == "risk"]
    short = [r for r in re if r["short"]]
    soon = [r for r in re if not r["short"]]
    weeks = [{"label": "Overdue", "value": sum((r["value"] for r in late), ZERO), "late": True}]
    for k in range(4):
        lo = as_on + datetime.timedelta(days=7 * k)
        hi = lo + datetime.timedelta(days=6)
        v = sum((r["value"] for r in due if r["expected"] and lo <= r["expected"] <= hi), ZERO)
        weeks.append({"label": f"{lo:%d-%m}", "value": v, "late": False})
    end = as_on + datetime.timedelta(days=27)
    v = sum((r["value"] for r in due if r["expected"] and r["expected"] > end), ZERO)
    weeks.append({"label": "Later", "value": v, "late": False})
    suppliers: dict[int, dict] = {}
    for r in due:
        s = suppliers.setdefault(
            r["supplier_id"],
            {"id": r["supplier_id"], "name": r["supplier"], "lines": 0, "late": 0, "value": ZERO},
        )
        s["lines"] += 1
        s["late"] += 1 if r["late"] else 0
        s["value"] += r["value"]
    for s in suppliers.values():
        s["on_time"] = a["on_time"].get(s["id"])
    by_supplier = sorted(suppliers.values(), key=lambda s: (-s["value"], s["name"].lower()))
    watch = []
    for r in sorted(risk, key=lambda r: r["runout"] or as_on)[:3]:
        lasts = (
            f"runs out {_dmy(r['runout'])}"
            if r["runout"]
            else f"{_plain(r['stock'])} {r['stock_unit']} left"
        )
        when = f"{r['late']} days late" if r["late"] else f"due {_dmy(r['expected'])}"
        watch.append(
            {
                "kind": "risk",
                "label": "Runs out first",
                "item_id": r["item_id"],
                "code": r["code"],
                "order_id": r["order_id"],
                "number": r["number"],
                "text": f"{r['item']} {lasts}; order {when}",
            }
        )
    quiet = [r for r in late if r["late"] >= RISK_LATE and not r["reminders"]]
    seen = set()
    for r in sorted(quiet, key=lambda r: -r["late"]):
        if r["order_id"] in seen or len(seen) >= 3:
            continue
        seen.add(r["order_id"])
        watch.append(
            {
                "kind": "quiet",
                "label": "No reminder",
                "order_id": r["order_id"],
                "number": r["number"],
                "text": f"{r['supplier']}: {r['late']} days late, no reminder sent",
            }
        )
    for s in by_supplier:
        if s["on_time"] is not None and s["on_time"] < OFTEN_LATE:
            watch.append(
                {
                    "kind": "often",
                    "label": "Often late",
                    "text": f"{s['name']}: on time on {s['on_time']}% of order lines in the "
                    f"last 90 days, {s['lines']} line{'s' if s['lines'] != 1 else ''} due",
                }
            )
    lonely = [r for r in re if not r["supplier_id"]]
    if lonely:
        watch.append(
            {
                "kind": "nosupplier",
                "label": "No supplier",
                "text": f"{len(lonely)} item{'s' if len(lonely) != 1 else ''} to reorder "
                "with no preferred supplier in this company",
            }
        )
    return {
        "value": _money(sum((r["value"] for r in due), ZERO)),
        "lines": len(due),
        "orders": len({r["order_id"] for r in due}),
        "suppliers": len(suppliers),
        "late_value": _money(sum((r["value"] for r in late), ZERO)),
        "late_lines": len(late),
        "oldest": max((r["late"] for r in late), default=0),
        "week_value": _money(sum((r["value"] for r in week), ZERO)),
        "week_lines": len(week),
        "week_from": as_on,
        "week_to": as_on + datetime.timedelta(days=6),
        "risk_items": len({r["item_id"] for r in risk}),
        "short": len(short),
        "short_value": _money(sum((r["value"] for r in short), ZERO)),
        "soon": len(soon),
        "reorder": len(re),
        "weeks": [{**w, "value": _money(w["value"])} for w in weeks],
        "by_supplier": [{**s, "value": _money(s["value"])} for s in by_supplier],
        "watch": watch[:8],
    }


def _totals(a: dict) -> dict:
    rows = a["rows"]
    return {"lines": len(rows), "value": _money(sum((r["value"] for r in rows), ZERO))}


def _pickers(company) -> dict:
    from core.models import ItemGroup, Ledger

    ids = set(PurchaseOrder.objects.filter(company=company).values_list("supplier_id", flat=True))
    return {
        "suppliers": [
            {"id": s.pk, "name": s.name} for s in Ledger.objects.filter(pk__in=ids).order_by("name")
        ],
        "groups": [{"id": g.pk, "name": g.name} for g in ItemGroup.objects.order_by("name")],
    }


class GoodsDueView(APIView):
    """GET companies/<id>/goods-due-reorder/?tab=due|reorder&branch=&as_on=
    &use=30|60|90|180&show=all|overdue|risk|week&supplier=&group=&page=&sort= and the
    column searches. ?all=1: every row. ?trail=<order line id>: that line's trail."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        if (n := params.get("trail", "")).isdigit():
            as_on = ia._day(params, "as_on") or timezone.localdate()
            days = USE_DAYS[_choice(params, "use", USE_DAYS, "90")]
            return Response(trail(company, int(n), as_on, days))
        a = report_data(company, params)
        rows = a["rows"]
        shape = due_out if a["tab"] == "due" else reorder_out
        head = {
            "company_name": company.name,
            "branch": a["branch"].pk,
            "branch_name": a["branch"].name,
            "branches": [{"id": b.pk, "name": b.name} for b in a["branches"]],
            **_pickers(company),
            "as_on": a["as_on"],
            "tab": a["tab"],
            "summary": summary(a),
            "totals": _totals(a),
        }
        count = len(rows)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError({"detail": f"{count:,} rows is too many to print."})
            return Response({**head, "count": count, "results": [shape(x) for x in rows]})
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
                "results": [shape(x) for x in rows[(page - 1) * size : page * size]],
            }
        )


# The print -------------------------------------------------------------------------

SHOW_LABELS = {
    "all": "All goods due",
    "overdue": "Overdue only",
    "risk": "Stock runs out first only",
    "week": "Overdue and due this week",
}


def goods_due_pdf(company, params) -> bytes:
    from reportlab.lib import colors
    from reportlab.platypus import Spacer, Table, TableStyle

    from buying.payables_pdf import (
        CARD,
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

    amber = "#7A4B00"
    a = report_data(company, params)
    rows = a["rows"]
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} rows is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.6
    width = _width(True)
    day = f"As on {_dmy(a['as_on'])} · {a['branch'].name}"
    title = "GOODS DUE" if a["tab"] == "due" else "REORDER SUGGESTIONS"
    story = [
        _heading(
            kit, _letterhead(company), title, [day, f"Printed {_dmy(datetime.date.today())}"], width
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}

    def pairs_table(pairs):
        body = [
            [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
            for k, v in pairs
        ]
        t = Table(body, colWidths=[None, 90])
        t.setStyle(
            TableStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 1.2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2),
                ]
            )
        )
        return t

    shown_lines = [day, f"Daily use from the last {a['use_days']} days"]
    if a["tab"] == "due":
        shown_lines.append(SHOW_LABELS[a["show"]])
    else:
        shown_lines.append("Short items, and items to order within 14 days")
    shown = [kit.p("SHOWN", **cap)] + [kit.p(kit.t(x), size=S.BODY) for x in shown_lines]
    totals = [
        kit.p("TOTALS", **cap),
        pairs_table(
            [
                ("Goods due", f"{_n(s['lines'], 'line')} · {printout.indian(s['value'])}"),
                ("Overdue", f"{_n(s['late_lines'], 'line')} · {printout.indian(s['late_value'])}"),
                (
                    "Due this week",
                    f"{_n(s['week_lines'], 'line')} · {printout.indian(s['week_value'])}",
                ),
                ("Stock runs out first", _n(s["risk_items"], "item")),
                (
                    "Reorder now",
                    _n(s["short"], "item")
                    + (
                        f" · {printout.indian(s['short_value'])}"
                        if Decimal(s["short_value"])
                        else ""
                    ),
                ),
                ("Order by within 14 days", _n(s["soon"], "item")),
            ]
        ),
    ]
    sup = [kit.p("BY SUPPLIER", **cap)]
    sup.append(
        pairs_table(
            [(x["name"], printout.indian(x["value"])) for x in s["by_supplier"][:6]]
            or [("Nothing due", "")]
        )
    )
    third = (width - 20) / 3
    boxes = Table([[shown, "", totals, "", sup]], colWidths=[third, 10, third, 10, third])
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
        return kit.p(
            text,
            size=kit.size,
            lead=kit.size * 1.25,
            colour=ink,
            align="right" if right else "left",
        )

    def qty(v, unit) -> str:
        return f"{printout.indian(_plain(v))} {unit}" if v is not None else ""

    body = []
    if a["tab"] == "due":
        heads = [("Expected", False), ("PO · Purchaser", False), ("Supplier", False)]
        heads += [("Item", False), ("Still to Come", True), ("Value ₹", True)]
        heads += [("In Stock", True), ("Stock Lasts", True), ("Status", False)]
        for r in rows:
            ink = RED if r["status"] == "risk" else amber if r["status"] == "late" else INK
            lasts = "" if r["lasts"] is None else _n(r["lasts"], "day")
            body.append(
                [
                    cell(_dmy(r["expected"]), f"{r['late']} days late" if r["late"] else ""),
                    cell(r["number"], r["purchaser"]),
                    cell(r["supplier"]),
                    cell(f"{r['code']} {r['item']}"),
                    cell(qty(r["pending"], r["unit"]), right=True),
                    cell(printout.indian(_money(r["value"])), right=True),
                    cell(qty(r["stock"], r["stock_unit"]), right=True),
                    cell(lasts, f"runs out {r['runout']:%d-%m}" if r["runout"] else "", True),
                    cell(r["status_label"], _reminder_text(r), ink=ink),
                ]
            )
        t = _totals(a)
        total = [cell("Total", bold=True), cell(_n(t["lines"], "line"))]
        total += [cell("") for _ in range(3)]
        total += [cell(printout.indian(t["value"]), right=True, bold=True)]
        total += [cell("") for _ in range(3)]
        body.append(total)
        shares = [0.08, 0.11, 0.15, 0.18, 0.1, 0.1, 0.08, 0.09]
    else:
        heads = [("Item · Group", False), ("In Stock", True), ("Reserved", True)]
        heads += [("Due In", True), ("Safety Stock", True), ("Daily Use", True)]
        heads += [("Lasts", True), ("Order By", False), ("Suggested", True)]
        heads += [("Preferred Supplier", False), ("Value ₹", True)]
        for r in rows:
            past = r["order_by_past"]
            by = _dmy(r["order_by"]) if r["order_by"] else ""
            up = f"up to {printout.indian(_plain(r['order_up_to']))}" if r["order_up_to"] else ""
            rate = f"₹{r['rate'].quantize(Decimal('0.01'))} / {r['unit']}" if r["rate"] else ""
            body.append(
                [
                    cell(f"{r['code']} {r['item']}", r["group"]),
                    cell(qty(r["in_stock"], r["stock_unit"]), right=True),
                    cell(qty(r["reserved"], "") if r["reserved"] else "", right=True),
                    cell(
                        qty(r["incoming"], "") if r["incoming"] else "",
                        _dmy(r["first_due"]),
                        True,
                    ),
                    cell(printout.indian(_plain(r["safety"])), up, True),
                    cell(_plain(r["use"]) or "", right=True),
                    cell(
                        _n(r["lasts"], "day") if r["lasts"] is not None else "",
                        f"runs out {r['runout']:%d-%m}" if r["runout"] else "",
                        True,
                    ),
                    cell(by, "already past" if past else "", ink=RED if past else INK),
                    cell(qty(r["suggested"], r["unit"]), right=True, bold=True),
                    cell(r["supplier"] or "no preferred supplier", rate),
                    cell(printout.indian(_money(r["value"])) if r["value"] else "", right=True),
                ]
            )
        t = _totals(a)
        total = [cell(f"Total: {_n(t['lines'], 'item')}", bold=True)]
        total += [cell("") for _ in range(9)]
        total += [cell(printout.indian(t["value"]), right=True, bold=True)]
        body.append(total)
        shares = [0.15, 0.08, 0.07, 0.08, 0.08, 0.06, 0.08, 0.08, 0.09, 0.15]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    name = "Goods Due" if a["tab"] == "due" else "Reorder Suggestions"
    return _build(
        story,
        landscape=True,
        footer_text=f"{name} · {company.name} · {day}",
        mark=print_mark.mark(company),
        title=name,
    )


class GoodsDuePdfView(APIView):
    """GET companies/<id>/goods-due-reorder/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = goods_due_pdf(company, params)
        tab = "reorder" if params.get("tab") == "reorder" else "goods-due"
        stem = printout._slug(f"{tab}-{params.get('as_on', '') or timezone.localdate()}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
