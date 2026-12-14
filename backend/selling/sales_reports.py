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
from rest_framework.views import APIView

from buying.api import _plain
from buying.reports import _answer, _branches, _dmy, _money, _sorted
from core import paging
from core.api import Signed
from selling.api import VIEW, _check, _company
from selling.models import PickList, PickListLine, SalesOrder, SalesOrderLine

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
