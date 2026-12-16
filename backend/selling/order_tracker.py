"""Reports › Sales › Orders and Despatch › Sales Order Tracker (Sidharth, 2026-12-16,
preview mockups/sales-order-tracker/1; fold-out lines under the main column headings).

Every line of a submitted sales order from order to bill, the Procurement Tracker
for sales: ordered, picked, delivered, billed, what is pending and the next step.

* Picked = delivered + what waits on a picked pick list (the balance list a part
  delivery leaves holds the same bags, so delivered lists are not counted again).
  Pick lists hold stock units; the order line's unit factor turns them back.
* Billed = the quantity on submitted sales invoices made from the line's delivery
  notes (credit notes are on Sales Returns and Credit Notes, not here).
* Stage, in this order: "Delivered, not billed" (delivered > billed), "Closed"
  (Close Line), "Billed" (all delivered and billed), "Part delivered", "Picked",
  "To pick" (on an open pick list), "Waiting for stock" (on none).
* "Lines": Pending only = still to deliver (not closed) or delivered but not billed;
  Billed = fully billed; All. The figures at the top and By Stage cover the dates,
  customer, salesman and branch picked, whatever "Lines" says.
"""

from __future__ import annotations

import datetime
from collections import Counter, defaultdict
from decimal import Decimal

from django.db.models import Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.api import _letterhead
from buying.models import PurchaseOrder, PurchaseOrderLine
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import ItemUnit, Ledger, SalesPerson
from manufacturing.models import ManufacturingOrder
from selling.api import VIEW, _check, _company
from selling.models import (
    DeliveryNote,
    DeliveryNoteLine,
    PickList,
    PickListLine,
    SalesInvoice,
    SalesInvoiceLine,
    SalesOrder,
    SalesOrderLine,
)

ZERO = Decimal("0")
SUBMITTED = (
    SalesOrder.ORDERED,
    SalesOrder.PART_DELIVERED,
    SalesOrder.DELIVERED,
    SalesOrder.CLOSED,
)
WAITING, TO_PICK, PICKED, PART = "waiting", "to_pick", "picked", "part"
NOT_BILLED, BILLED, CLOSED = "not_billed", "billed", "closed"
STAGES = {
    TO_PICK: "To pick",
    WAITING: "Waiting for stock",
    PICKED: "Picked",
    PART: "Part delivered",
    NOT_BILLED: "Delivered, not billed",
    BILLED: "Billed",
    CLOSED: "Closed",
}
WHICH = ("pending", "billed", "all")
SEARCHES = {
    "number": ["number", "date_text"],
    "customer_text": ["customer"],
    "item_text": ["code", "item"],
    "stage_text": ["stage_label"],
    "next_text": ["next"],
    "salesman_text": ["salesman"],
    "branch_text": ["branch"],
}
SORTS = {
    "number": "date",
    "customer": "customer",
    "item": "item",
    "ordered": "ordered",
    "picked": "picked",
    "delivered": "delivered",
    "billed": "billed",
    "pending": "pending",
    "delivery": "delivery",
    "late": "late",
    "stage": "stage_label",
    "rate": "rate",
    "value": "value",
    "pending_value": "pending_value",
    "salesman": "salesman",
    "branch": "branch",
}
_money = ia._money
_dmy = ia._dmy


def _qty(v) -> str:
    t = f"{Decimal(v).quantize(Decimal('0.001')):f}"
    return t.rstrip("0").rstrip(".") if "." in t else t


def _count(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def _fy_start(today: datetime.date) -> datetime.date:
    return datetime.date(today.year if today.month >= 4 else today.year - 1, 4, 1)


def _base(company, start, end, params):
    q = SalesOrderLine.objects.filter(
        order__company=company,
        order__status__in=SUBMITTED,
        order__order_date__gte=start,
        order__order_date__lte=end,
    )
    if (b := params.get("branch", "")).isdigit():
        q = q.filter(order__branch_id=int(b))
    if (c := params.get("customer", "")).isdigit():
        q = q.filter(order__customer_id=int(c))
    if (m := params.get("salesman", "")).isdigit():
        q = q.filter(order__salesman_id=int(m))
    return q.select_related("order__customer", "order__salesman", "order__branch", "item", "unit")


def _factors(lines) -> dict[tuple, Decimal]:
    pairs = {(ln.item_id, ln.unit_id) for ln in lines}
    out = {}
    for row in ItemUnit.objects.filter(item_id__in={p[0] for p in pairs}):
        if (row.item_id, row.unit_id) in pairs and row.factor:
            out[(row.item_id, row.unit_id)] = row.factor
    return out


def _waiting_on(lines) -> dict[int, tuple]:
    """For lines waiting for stock: the manufacturing order or purchase order made
    for their sales order and item, as (text, page, id)."""
    orders = {ln.order_id for ln in lines}
    items = {ln.item_id for ln in lines}
    if not orders:
        return {}
    mos: dict[tuple, ManufacturingOrder] = {}
    live = ManufacturingOrder.objects.exclude(
        status__in=(ManufacturingOrder.CANCELLED, ManufacturingOrder.CLOSED)
    ).filter(item_id__in=items)
    for mo in live.filter(sales_order_id__in=orders).order_by("pk"):
        mos.setdefault((mo.sales_order_id, mo.item_id), mo)
    for mo in live.filter(for_sales__sales_order_id__in=orders).values(
        "pk", "number", "status", "item_id", "for_sales__sales_order_id"
    ):
        key = (mo["for_sales__sales_order_id"], mo["item_id"])
        if key not in mos:
            mos[key] = ManufacturingOrder(
                pk=mo["pk"], number=mo["number"], status=mo["status"], item_id=mo["item_id"]
            )
    pos: dict[tuple, tuple] = {}
    for pk, number, status, so, item in (
        PurchaseOrderLine.objects.filter(order__sales_order_id__in=orders, item_id__in=items)
        .exclude(order__status__in=(PurchaseOrder.CANCELLED, PurchaseOrder.CLOSED))
        .order_by("order_id")
        .values_list(
            "order_id", "order__number", "order__status", "order__sales_order_id", "item_id"
        )
    ):
        pos.setdefault((so, item), (pk, number, status))
    out = {}
    for ln in lines:
        key = (ln.order_id, ln.item_id)
        if mo := mos.get(key):
            number = mo.number or "draft"
            how = {
                ManufacturingOrder.DRAFT: f"Draft MO {number}",
                ManufacturingOrder.NOT_STARTED: f"{number} not started",
                ManufacturingOrder.IN_PROCESS: f"{number} in production",
                ManufacturingOrder.COMPLETED: f"{number} made",
            }.get(mo.status, number)
            out[ln.pk] = ("mo", how, "manufacturing-orders", mo.pk)
        elif po := pos.get(key):
            pk, number, status = po
            how = (
                f"Draft PO {number or ''}".strip()
                if status == PurchaseOrder.DRAFT
                else f"{number} ordered"
            )
            if status == PurchaseOrder.PART_RECEIVED:
                how = f"{number} part received"
            out[ln.pk] = ("po", how, "purchase-orders", pk)
    return out


def facts(company, start, end, params, today) -> list[dict]:
    lines = list(
        _base(company, start, end, params).order_by(
            "order__order_date", "order__number", "position", "pk"
        )
    )
    ids = [ln.pk for ln in lines]
    factors = _factors(lines)
    on_lists: dict[int, dict] = defaultdict(
        lambda: {PickList.OPEN: None, PickList.PICKED: None, "held": ZERO}
    )
    for ol, pl, number, status, qty in (
        PickListLine.objects.filter(order_line_id__in=ids, pick_list__status__in=PickList.HOLDING)
        .values("order_line_id", "pick_list_id", "pick_list__number", "pick_list__status")
        .annotate(q=Sum("qty"))
        .values_list("order_line_id", "pick_list_id", "pick_list__number", "pick_list__status", "q")
        .order_by("pick_list_id")
    ):
        x = on_lists[ol]
        x[status] = (pl, number)
        if status == PickList.PICKED:
            x["held"] += qty or ZERO
    billed: dict[int, Decimal] = defaultdict(lambda: ZERO)
    last_invoice: dict[int, tuple] = {}
    for ol, inv, number, qty in (
        SalesInvoiceLine.objects.filter(
            note_line__order_line_id__in=ids, invoice__status=SalesInvoice.SUBMITTED
        )
        .order_by("invoice__invoice_date", "invoice_id")
        .values_list("note_line__order_line_id", "invoice_id", "invoice__number", "qty")
    ):
        billed[ol] += qty
        last_invoice[ol] = (inv, number)
    last_note: dict[int, tuple] = {}
    for ol, dn, number in (
        DeliveryNoteLine.objects.filter(order_line_id__in=ids, note__status=DeliveryNote.SUBMITTED)
        .order_by("note__note_date", "note_id")
        .values_list("order_line_id", "note_id", "note__number")
    ):
        last_note[ol] = (dn, number)
    rows = []
    for ln in lines:
        o = ln.order
        f = factors.get((ln.item_id, ln.unit_id), Decimal("1"))
        lists = on_lists.get(ln.pk, {PickList.OPEN: None, PickList.PICKED: None, "held": ZERO})
        delivered = ln.delivered_qty
        picked = delivered + lists["held"] / f
        done = billed[ln.pk]
        pending = ZERO if ln.closed_at else max(ln.qty - delivered, ZERO)
        unbilled = max(delivered - done, ZERO)
        if unbilled > 0:
            stage = NOT_BILLED
        elif ln.closed_at:
            stage = CLOSED
        elif pending <= 0:
            stage = BILLED
        elif delivered > 0:
            stage = PART
        elif lists[PickList.PICKED]:
            stage = PICKED
        elif lists[PickList.OPEN]:
            stage = TO_PICK
        else:
            stage = WAITING
        due = o.delivery_date
        each = ln.taxable / ln.qty if ln.qty else ZERO
        rows.append(
            {
                "key": str(ln.pk),
                "id": ln.pk,
                "order_id": o.pk,
                "number": o.number,
                "date": o.order_date,
                "date_text": _dmy(o.order_date),
                "customer": o.customer.name,
                "customer_id": o.customer_id,
                "item_id": ln.item_id,
                "code": ln.item.item_number,
                "item": ln.item.name,
                "unit": ln.unit.short_name or ln.unit.name,
                "ordered": ln.qty,
                "picked": min(picked, ln.qty) if not ln.closed_at else picked,
                "delivered": delivered,
                "billed": done,
                "pending": pending,
                "unbilled": unbilled,
                "delivery": due,
                "late": (today - due).days if pending > 0 and due and due < today else 0,
                "stage": stage,
                "stage_label": STAGES[stage],
                "rate": ln.rate,
                "value": ln.taxable,
                "pending_value": pending * each,
                "unbilled_value": unbilled * each,
                "salesman": o.salesman.name if o.salesman_id else "",
                "branch": o.branch.name,
                "pick": lists[PickList.PICKED] or lists[PickList.OPEN],
                "open_pick": lists[PickList.OPEN],
                "picked_list": lists[PickList.PICKED],
                "note": last_note.get(ln.pk),
                "invoice": last_invoice.get(ln.pk),
                "close_reason": ln.close_reason or "",
            }
        )
    waiting = _waiting_on([ln for ln, r in zip(lines, rows, strict=True) if r["stage"] == WAITING])
    for r in rows:
        r["waits_on"] = waiting.get(r["id"])
        r["next"], r["next_page"], r["next_id"] = _next(r)
    return rows


def _next(r: dict) -> tuple[str, str, int | None]:
    stage = r["stage"]
    if stage == NOT_BILLED:
        if r["note"]:
            return f"Make Invoice from {r['note'][1]}", "delivery-notes", r["note"][0]
        return "Make Invoice", "", None
    if stage == CLOSED:
        return f"Closed: {r['close_reason']}" if r["close_reason"] else "Closed", "", None
    if stage == BILLED:
        return "Done", "", None
    if picked := r["picked_list"]:
        text = "Balance picked: make DN" if stage == PART else "Make Delivery Note"
        return f"{text} ({picked[1]})", "pick-lists", picked[0]
    if listed := r["open_pick"]:
        return f"Pick list {listed[1]} open", "pick-lists", listed[0]
    if waits := r["waits_on"]:
        return waits[1], waits[2], waits[3]
    return "Waiting for stock: make a pick list when it comes", "", None


def report_data(company, params) -> dict:
    today = timezone.localdate()
    start = ia._day(params, "from") or _fy_start(today)
    end = ia._day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    which = params.get("lines", "pending") or "pending"
    if which not in WHICH:
        raise ValidationError({"lines": ["Pick pending, billed or all."]})
    every = facts(company, start, end, params, today)
    rows = every
    if which == "pending":
        rows = [x for x in rows if x["pending"] > 0 or x["unbilled"] > 0]
    elif which == "billed":
        rows = [x for x in rows if x["stage"] == BILLED]
    if params.get("late") == "1":
        rows = [x for x in rows if x["late"]]
    if (stage := params.get("stage", "")) in STAGES:
        rows = [x for x in rows if x["stage"] == stage]
    for field, keys in SEARCHES.items():
        for word in paging.words(params.get(field, "")):
            w = word.lower()
            rows = [x for x in rows if any(w in str(x[k] or "").lower() for k in keys)]
    sort = params.get("sort", "")
    if f := SORTS.get(sort.removeprefix("-")):

        def value(x):
            v = x[f]
            return v.lower() if isinstance(v, str) else v

        have = [x for x in rows if x[f] not in (None, "")]
        empty = [x for x in rows if x[f] in (None, "")]
        have.sort(key=value, reverse=sort.startswith("-"))
        rows = have + empty
    return {"start": start, "end": end, "today": today, "every": every, "rows": rows}


def summary(a: dict) -> dict:
    every, today = a["every"], a["today"]
    pending = [x for x in every if x["pending"] > 0]
    late = [x for x in every if x["late"]]
    waiting = [x for x in every if x["stage"] == WAITING]
    unbilled = [x for x in every if x["unbilled"] > 0]
    stages = Counter(x["stage"] for x in every)
    watch = []
    if late:
        oldest = max(late, key=lambda x: x["late"])
        n = len(late)
        watch.append(
            {
                "kind": "late",
                "label": "Late",
                "note": f"{_count(n, 'line')} past Delivery By, oldest "
                f"{_count(oldest['late'], 'day')} ({oldest['customer']})",
            }
        )
    old_notes = _old_unbilled_notes([x["id"] for x in unbilled], today)
    if old_notes:
        watch.append(
            {
                "kind": "not_billed",
                "label": "Not billed",
                "note": f"{_count(old_notes, 'delivery note')} older than 2 days "
                "with goods not invoiced",
            }
        )
    if waiting:
        mo = sum(1 for x in waiting if x["waits_on"] and x["waits_on"][0] == "mo")
        po = sum(1 for x in waiting if x["waits_on"] and x["waits_on"][0] == "po")
        n = len(waiting)
        parts = [f"{mo} have an MO"] if mo else []
        parts += [f"{po} a purchase order"] if po else []
        if rest := n - mo - po:
            parts.append(f"{rest} nothing yet")
        watch.append(
            {
                "kind": "waiting",
                "label": "Waiting",
                "note": f"{n} line{'s' if n != 1 else ''} waiting for stock: {', '.join(parts)}",
            }
        )
    return {
        "lines": len(every),
        "orders": len({x["order_id"] for x in every}),
        "pending": len(pending),
        "pending_value": _money(sum((x["pending_value"] for x in pending), ZERO)),
        "late": len(late),
        "waiting": len(waiting),
        "not_billed": len(unbilled),
        "not_billed_value": _money(sum((x["unbilled_value"] for x in unbilled), ZERO)),
        "billed": stages[BILLED],
        "by_stage": [
            {"stage": k, "label": label, "lines": stages[k]}
            for k, label in STAGES.items()
            if k != CLOSED or stages[k]
        ],
        "watch": watch,
    }


def _old_unbilled_notes(line_ids: list[int], today) -> int:
    """Submitted delivery notes over 2 days old with a line not fully invoiced."""
    if not line_ids:
        return 0
    notes = set()
    for pk, note, qty in DeliveryNoteLine.objects.filter(
        order_line_id__in=line_ids,
        note__status=DeliveryNote.SUBMITTED,
        note__note_date__lt=today - datetime.timedelta(days=2),
    ).values_list("pk", "note_id", "qty"):
        done = (
            SalesInvoiceLine.objects.filter(
                note_line_id=pk, invoice__status=SalesInvoice.SUBMITTED
            ).aggregate(t=Sum("qty"))["t"]
            or ZERO
        )
        if done < qty:
            notes.add(note)
    return len(notes)


def out(x: dict) -> dict:
    return {
        "key": x["key"],
        "id": x["id"],
        "order_id": x["order_id"],
        "number": x["number"],
        "date": x["date"],
        "customer": x["customer"],
        "item_id": x["item_id"],
        "code": x["code"],
        "item": x["item"],
        "unit": x["unit"],
        "ordered": _qty(x["ordered"]),
        "picked": _qty(x["picked"]),
        "delivered": _qty(x["delivered"]),
        "billed": _qty(x["billed"]),
        "pending": _qty(x["pending"]),
        "delivery": x["delivery"],
        "late": x["late"],
        "stage": x["stage"],
        "stage_label": x["stage_label"],
        "next": x["next"],
        "next_page": x["next_page"],
        "next_id": x["next_id"],
        "rate": _money(x["rate"]),
        "value": _money(x["value"]),
        "pending_value": _money(x["pending_value"]),
        "pick_list": x["pick"][0] if x["pick"] else None,
        "pick_number": x["pick"][1] if x["pick"] else "",
        "dn": x["note"][0] if x["note"] else None,
        "dn_number": x["note"][1] if x["note"] else "",
        "invoice": x["invoice"][0] if x["invoice"] else None,
        "invoice_number": x["invoice"][1] if x["invoice"] else "",
        "salesman": x["salesman"],
        "branch": x["branch"],
    }


def trail_of(company, key: str) -> list[dict]:
    """The pick lists, delivery notes and invoices of one order line, by date."""
    if not key.isdigit():
        return []
    ln = (
        SalesOrderLine.objects.filter(pk=int(key), order__company=company)
        .select_related("unit")
        .first()
    )
    if ln is None:
        return []
    unit = ln.unit.short_name or ln.unit.name
    f = _factors([ln]).get((ln.item_id, ln.unit_id), Decimal("1"))
    rows = []
    lists = (
        PickListLine.objects.filter(order_line=ln)
        .exclude(pick_list__status=PickList.CANCELLED)
        .values("pick_list_id", "pick_list__number", "pick_list__status", "pick_list__created_at")
        .annotate(q=Sum("qty"))
    )
    pick_status = dict(PickList.STATUSES)
    for p in lists:
        rows.append(
            {
                "kind": "pick",
                "page": "pick-lists",
                "id": p["pick_list_id"],
                "number": p["pick_list__number"] or "Draft",
                "date": timezone.localdate(p["pick_list__created_at"])
                if p["pick_list__created_at"]
                else None,
                "what": "Pick List",
                "status": pick_status.get(p["pick_list__status"], p["pick_list__status"]),
                "qty": _qty((p["q"] or ZERO) / f),
                "unit": unit,
            }
        )
    for n in (
        DeliveryNoteLine.objects.filter(order_line=ln)
        .exclude(note__status=DeliveryNote.CANCELLED)
        .values("note_id", "note__number", "note__status", "note__note_date")
        .annotate(q=Sum("qty"))
    ):
        rows.append(
            {
                "kind": "note",
                "page": "delivery-notes",
                "id": n["note_id"],
                "number": n["note__number"] or "Draft",
                "date": n["note__note_date"],
                "what": "Delivery Note",
                "status": n["note__status"].title(),
                "qty": _qty(n["q"] or ZERO),
                "unit": unit,
            }
        )
    for i in (
        SalesInvoiceLine.objects.filter(note_line__order_line=ln)
        .exclude(invoice__status=SalesInvoice.CANCELLED)
        .values("invoice_id", "invoice__number", "invoice__status", "invoice__invoice_date")
        .annotate(q=Sum("qty"))
    ):
        rows.append(
            {
                "kind": "invoice",
                "page": "sales-invoices",
                "id": i["invoice_id"],
                "number": i["invoice__number"] or "Draft",
                "date": i["invoice__invoice_date"],
                "what": "Sales Invoice",
                "status": i["invoice__status"].title(),
                "qty": _qty(i["q"] or ZERO),
                "unit": unit,
            }
        )
    order = {"pick": 0, "note": 1, "invoice": 2}
    rows.sort(key=lambda r: (r["date"] or datetime.date.min, order[r["kind"]], r["id"]))
    return rows


def _pickers(company) -> dict:
    return {
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
        "customers": [
            {"id": pk, "name": n}
            for pk, n in Ledger.objects.filter(company=company, sales_orders__status__in=SUBMITTED)
            .values_list("pk", "name")
            .distinct()
            .order_by("name")
        ],
        "salesmen": [
            {"id": p.pk, "name": p.name}
            for p in SalesPerson.objects.filter(is_salesman=True).order_by("name", "pk")
        ],
    }


class SalesOrderTrackerView(APIView):
    """GET companies/<id>/sales-order-tracker/?from=&to=&lines=pending|billed|all
    &customer=&salesman=&branch=&late=1&stage=&page=&sort= and the searches. ?all=1:
    every line. ?trail=<order line id>: its pick lists, delivery notes and invoices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        if key := params.get("trail", ""):
            return Response({"results": trail_of(company, key)})
        a = report_data(company, params)
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "to": a["end"],
            "summary": summary(a),
            "totals": {"pending_value": _money(sum((x["pending_value"] for x in a["rows"]), ZERO))},
        }
        return ia.paging_response(params, head, a["rows"], out)


# The print -------------------------------------------------------------------------


def tracker_pdf(company, params) -> bytes:
    from reportlab.platypus import Spacer

    from buying.payables_pdf import INK, RED, SUB, _build, _grid, _heading, _Kit, _width

    a = report_data(company, params)
    rows = a["rows"]
    if len(rows) > ia.ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    period = f"Orders {_dmy(a['start'])} to {_dmy(a['end'])}"
    which = {"pending": "Pending only", "billed": "Billed", "all": "All lines"}[
        params.get("lines", "pending") or "pending"
    ]
    story = [
        _heading(
            kit,
            _letterhead(company),
            "SALES ORDER TRACKER",
            [period, f"Lines: {which}", f"Pending ₹{printout.indian(s['pending_value'])}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]

    def cell(main, note="", right=False, ink=INK):
        text = kit.t(main)
        if note:
            text += f'<br/><font size="{S.NOTE}" color="{SUB}">{kit.t(note)}</font>'
        align = "right" if right else "left"
        return kit.p(text, size=kit.size, lead=kit.size * 1.25, colour=ink, align=align)

    heads = [("Order · Date", False), ("Customer", False), ("Item", False), ("Ordered", True)]
    heads += [("Picked", True), ("Delivered", True), ("Billed", True), ("Pending", True)]
    heads += [("Delivery By", False), ("Stage", False), ("Next", False)]
    body = []
    for x in rows:
        o = out(x)
        body.append(
            [
                cell(o["number"], _dmy(o["date"])),
                cell(o["customer"]),
                cell(f"{o['code']} {o['item']}".strip()),
                cell(f"{o['ordered']} {o['unit']}", right=True),
                cell(o["picked"], right=True),
                cell(o["delivered"], right=True),
                cell(o["billed"], right=True),
                cell(o["pending"], right=True),
                cell(
                    _dmy(o["delivery"]),
                    f"{o['late']} days late" if o["late"] else "",
                    ink=RED if o["late"] else INK,
                ),
                cell(o["stage_label"]),
                cell(o["next"]),
            ]
        )
    body.append(
        [kit.cell(f"Total: {len(rows)} line{'s' if len(rows) != 1 else ''}", bold=True)]
        + [kit.cell("")] * 10
    )
    shares = [0.11, 0.13, 0.17, 0.07, 0.06, 0.06, 0.06, 0.06, 0.08, 0.08]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    return _build(
        story,
        landscape=True,
        footer_text=f"Sales Order Tracker · {company.name} · {period}",
        mark=print_mark.mark(company),
        title="Sales Order Tracker",
    )


class SalesOrderTrackerPdfView(APIView):
    """GET companies/<id>/sales-order-tracker/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        pdf = tracker_pdf(company, params)
        stem = printout._slug(
            f"sales-order-tracker-{params.get('from', '')}-to-{params.get('to', '')}"
        )
        response = HttpResponse(pdf, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
