"""Reports › Sales › Pending Sales Orders (Sidharth, 2026-12-14, preview
mockups/so-pending/2): every line of a submitted, open order still to send,
one row per line. A line is pending while less than its quantity has gone on
delivery notes and nobody used "Close Line" on it. Its state says what is
next: "Picked" (on a picked list, ready for a delivery note), "To Pick" (on
an open pick list) or "Waiting for Stock" (on no pick list). Like the other
long lists: 25 rows a page, a search per column on the server, ?sort=key /
-key, and ?all=1 for Print, PDF and Excel.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.db.models import (
    Case,
    CharField,
    DecimalField,
    Exists,
    ExpressionWrapper,
    F,
    OuterRef,
    Subquery,
    Value,
    When,
)
from django.utils import timezone
from rest_framework.views import APIView

from buying.api import _plain
from buying.reports import _answer, _branches, _dmy, _money, _sorted
from core import paging
from core.api import Signed
from selling.api import VIEW, _check, _company
from selling.models import DeliveryNote, PickList, PickListLine, SalesOrder, SalesOrderLine

ZERO = Decimal("0")
QTY = DecimalField(max_digits=30, decimal_places=10)
PICKED, TO_PICK, WAITING = "picked", "to_pick", "waiting"
STATES = {PICKED: "Picked", TO_PICK: "To Pick", WAITING: "Waiting for Stock"}

SORTS = {
    "number": "order__number",
    "date": "order__order_date",
    "customer": "order__customer__name",
    "item_code": "item__item_number",
    "item_name": "item__name",
    "branch": "order__branch__name",
    "salesman": "order__salesman__name",
    "delivery": "order__delivery_date",
    "late": "-order__delivery_date",
    "ordered": "qty",
    "delivered": "delivered_qty",
    "pending": "balance",
    "value": "pending_value",
    "state": "state",
}
SEARCHES = {
    "number": ["order__number"],
    "date": ["date_text"],
    "customer": ["order__customer__name"],
    "item_code": ["item__item_number"],
    "item_name": ["item__name"],
    "branch_name": ["order__branch__name"],
    "salesman": ["order__salesman__name"],
    "delivery": ["delivery_text"],
}


def _on_list(status: str) -> Exists:
    return Exists(PickListLine.objects.filter(order_line=OuterRef("pk"), pick_list__status=status))


def pending_lines(company, params, today: datetime.date):
    rows = SalesOrderLine.objects.filter(
        order__company=company,
        order__status__in=SalesOrder.OPEN,
        closed_at__isnull=True,
        qty__gt=F("delivered_qty"),
    )
    if branch := params.get("branch", ""):
        rows = rows.filter(order__branch_id=branch) if branch.isdigit() else rows.none()
    if customer := params.get("customer_id", ""):
        rows = rows.filter(order__customer_id=customer) if customer.isdigit() else rows.none()
    if params.get("late") == "1":
        rows = rows.filter(order__delivery_date__lt=today)
    if params.get("part") == "1":
        rows = rows.filter(order__status=SalesOrder.PART_DELIVERED)
    balance = ExpressionWrapper(F("qty") - F("delivered_qty"), output_field=QTY)
    rows = rows.annotate(
        date_text=_dmy("order__order_date"),
        delivery_text=_dmy("order__delivery_date"),
        balance=balance,
        pending_value=ExpressionWrapper(balance * F("taxable") / F("qty"), output_field=QTY),
        state=Case(
            When(_on_list(PickList.PICKED), then=Value(PICKED)),
            When(_on_list(PickList.OPEN), then=Value(TO_PICK)),
            default=Value(WAITING),
            output_field=CharField(),
        ),
        pick_number=Subquery(
            PickListLine.objects.filter(
                order_line=OuterRef("pk"), pick_list__status__in=PickList.HOLDING
            )
            .order_by("-pick_list_id")
            .values("pick_list__number")[:1]
        ),
        pick_id=Subquery(
            PickListLine.objects.filter(
                order_line=OuterRef("pk"), pick_list__status__in=PickList.HOLDING
            )
            .order_by("-pick_list_id")
            .values("pick_list_id")[:1]
        ),
    )
    if (state := params.get("state", "")) in STATES:
        rows = rows.filter(state=state)
    rows = paging.search(rows, params, SEARCHES)
    return rows.select_related(
        "order__customer", "order__branch", "order__salesman", "item", "unit"
    )


def _row(ln: SalesOrderLine, today: datetime.date) -> dict:
    o = ln.order
    due = o.delivery_date
    return {
        "id": ln.pk,
        "order_id": o.pk,
        "number": o.number,
        "date": o.order_date,
        "customer": o.customer.name,
        "item_code": ln.item.item_number,
        "item_name": ln.item.name,
        "branch": o.branch.name,
        "salesman": o.salesman.name if o.salesman_id else "",
        "delivery": due,
        "late": (today - due).days if due and due < today else 0,
        "unit": ln.unit.short_name or ln.unit.name,
        "ordered": _plain(ln.qty),
        "delivered": _plain(ln.delivered_qty),
        "pending": _plain(ln.balance),
        "value": _money(ln.pending_value),
        "part": o.status == SalesOrder.PART_DELIVERED,
        "state": ln.state,
        "state_label": STATES[ln.state],
        "pick_list": ln.pick_id,
        "pick_number": ln.pick_number or "",
    }


class PendingSalesOrdersView(APIView):
    """GET companies/<id>/pending-sales-orders/?branch=&customer_id=&state=&late=1&part=1
    &page=&sort= and a search per column. ?all=1 gives every row, for printing."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        today = datetime.date.today()
        params = request.query_params
        rows = pending_lines(company, params, today)
        # The figures at the top cover every page.
        orders, late, waiting, part = set(), set(), set(), set()
        lines = waiting_lines = 0
        value = ZERO
        for r in rows.values(
            "order_id", "order__delivery_date", "order__status", "state", "pending_value"
        ):
            lines += 1
            orders.add(r["order_id"])
            value += r["pending_value"] or ZERO
            if r["order__delivery_date"] and r["order__delivery_date"] < today:
                late.add(r["order_id"])
            if r["state"] == WAITING:
                waiting.add(r["order_id"])
                waiting_lines += 1
            if r["order__status"] == SalesOrder.PART_DELIVERED:
                part.add(r["order_id"])
        out = {
            "company_name": company.name,
            "branches": _branches(company),
            "totals": {
                "orders": len(orders),
                "lines": lines,
                "value": _money(value),
                "late": len(late),
                "waiting": len(waiting),
                "waiting_lines": waiting_lines,
                "part": len(part),
            },
        }
        rows = _sorted(
            rows,
            params.get("sort", ""),
            sorts=SORTS,
            then=("order__delivery_date", "order__number", "position"),
        )
        return _answer(out, rows, lines, params, lambda ln: _row(ln, today), "lines")


# Reports › Sales › Pending Despatch ------------------------------------------------------
# (Sidharth, 2026-12-15, preview mockups/pending-despatch/1): one row per pick list
# picked (Submit) whose goods have not gone on a submitted delivery note, oldest picked
# first, with "Make Delivery Note", or "Open Saved Draft" when a draft note waits.

DESPATCH_SORTS = {
    "number": "number",
    "order": "order__number",
    "customer": "order__customer__name",
    "branch": "branch__name",
    "salesman": "order__salesman__name",
    "picked": "submitted_at",
    "waiting": "-submitted_at",
    "delivery": "order__delivery_date",
}
DESPATCH_SEARCHES = {
    "number": ["number"],
    "order": ["order__number"],
    "customer": ["order__customer__name"],
    "branch_name": ["branch__name"],
    "salesman": ["order__salesman__name"],
}
SEE_DESPATCH = ("sales.view", "stock.view")


def pending_despatch(company, params, today: datetime.date):
    """Picked pick lists of the company still to go out."""
    rows = PickList.objects.filter(company=company, status=PickList.PICKED)
    if branch := params.get("branch", ""):
        rows = rows.filter(branch_id=branch) if branch.isdigit() else rows.none()
    if customer := params.get("customer_id", ""):
        rows = rows.filter(order__customer_id=customer) if customer.isdigit() else rows.none()
    if params.get("late") == "1":
        rows = rows.filter(order__delivery_date__lt=today)
    rows = rows.annotate(
        draft=Subquery(
            DeliveryNote.objects.filter(pick_list=OuterRef("pk"), status=DeliveryNote.DRAFT)
            .order_by("-pk")
            .values("pk")[:1]
        ),
    )
    rows = paging.search(rows, params, DESPATCH_SEARCHES)
    return rows.select_related("order__customer", "order__salesman", "branch")


def despatch_figures(pick_ids) -> dict[int, dict]:
    """Each pick list's bags, items, quantity (in the order's unit) and value at the
    order rate. Picked quantities are in the stock unit; the order line's factor turns
    them back."""
    from selling.picking import factor

    out: dict[int, dict] = {}
    factors: dict[int, Decimal] = {}
    lines = PickListLine.objects.filter(pick_list_id__in=list(pick_ids)).select_related(
        "item", "order_line__unit"
    )
    for ln in lines.order_by("pick_list_id", "position", "pk"):
        ol = ln.order_line
        if ol.pk not in factors:
            factors[ol.pk] = factor(ol)
        qty = ln.qty / factors[ol.pk]
        f = out.setdefault(
            ln.pick_list_id,
            {"bags": set(), "items": {}, "qty": ZERO, "value": ZERO, "unit": ""},
        )
        if ln.package_id:
            f["bags"].add(ln.package_id)
        f["items"].setdefault(ln.item_id, ln.item.name)
        f["qty"] += qty
        f["unit"] = f["unit"] or (ol.unit.short_name or ol.unit.name)
        f["value"] += qty * ol.taxable / ol.qty
    return out


def _despatch_row(p: PickList, f: dict | None, today: datetime.date) -> dict:
    o = p.order
    due = o.delivery_date
    picked = timezone.localdate(p.submitted_at) if p.submitted_at else None
    f = f or {"bags": set(), "items": {}, "qty": ZERO, "value": ZERO, "unit": ""}
    one = len(f["items"]) == 1
    return {
        "id": p.pk,
        "number": p.number,
        "order_id": o.pk,
        "order": o.number,
        "customer": o.customer.name,
        "item": next(iter(f["items"].values())) if one else f"{len(f['items'])} items",
        "branch": p.branch.name,
        "salesman": o.salesman.name if o.salesman_id else "",
        "picked": picked,
        "waiting": (today - picked).days if picked else None,
        "delivery": due,
        "late": (today - due).days if due and due < today else 0,
        "days": (due - today).days if due else None,
        "bags": len(f["bags"]),
        "qty": _plain(f["qty"]) if one else "",
        "unit": f["unit"] if one else "",
        "value": _money(f["value"]),
        "draft": p.draft,
    }


class PendingDespatchView(APIView):
    """GET companies/<id>/pending-despatch/?branch=&customer_id=&late=1&page=&sort= and a
    search per column. ?all=1 gives every row, for printing."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        if not any(request.user.can(c) for c in SEE_DESPATCH):
            _check(request, VIEW)
        company = _company(request, pk)
        today = timezone.localdate()
        params = request.query_params
        rows = pending_despatch(company, params, today)
        # The figures at the top cover every page.
        heads = list(rows.values("pk", "order__customer_id", "order__delivery_date", "draft"))
        figures = despatch_figures(h["pk"] for h in heads)
        late = sum(
            1 for h in heads if h["order__delivery_date"] and h["order__delivery_date"] < today
        )
        out = {
            "company_name": company.name,
            "branches": _branches(company),
            "totals": {
                "lists": len(heads),
                "customers": len({h["order__customer_id"] for h in heads}),
                "value": _money(sum((f["value"] for f in figures.values()), ZERO)),
                "late": late,
                "drafts": sum(1 for h in heads if h["draft"]),
            },
        }
        rows = _sorted(
            rows, params.get("sort", ""), sorts=DESPATCH_SORTS, then=("submitted_at", "pk")
        )
        return _answer(
            out,
            rows,
            len(heads),
            params,
            lambda p: _despatch_row(p, figures.get(p.pk), today),
            "pick lists",
        )
