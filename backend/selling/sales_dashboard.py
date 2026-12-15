"""The sales home page (Sidharth, 2026-12-08, preview mockups/role-dashboards/1): the
first page after sign-in for anyone whose role works in sales; an Owner sees it as
the "Sales" tab beside "Purchase" and "Overview".

Six figures for today, a To Do list (each line opens the list that holds the work),
order lines due late, today and in the next 7 days, collections due this week,
sales of the last four months, this month by item group, shipments on the way, the
biggest customers this month and the person's latest notices.

Only the person's own records count (Sidharth, 2026-12-08: "by default show only the
data of the user"): orders whose Salesman (Masters › People) is linked to them, that
they made or that were shared with them (core/sharing.py), and the delivery notes, pick
lists and invoices of those orders, and invoices they made, that were shared with them
or of customers they are the salesman of. An Owner sees everyone's.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, F, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import sharing
from core.api import Signed
from core.models import ItemGroup, Notification, Party, SalesPerson
from selling import receivables as ar
from selling.api import VIEW, _check, _company
from selling.delivery import not_billed
from selling.models import (
    CreditNote,
    DeliveryNote,
    PickList,
    PickListLine,
    SalesInvoice,
    SalesInvoiceLine,
    SalesOrder,
    SalesOrderLine,
)
from shipping.models import CLOSED, NEEDS_ACTION, Shipment, Status

ZERO = Decimal("0")
AHEAD = 7  # orders due: late, today and the next 7 days
OVERDUE_DAYS = 30
ORDER_ROWS = 8
PAY_ROWS = 5
SHIP_ROWS = 5
CUSTOMER_ROWS = 5
GROUP_SLICES = 3  # the biggest item groups; the rest are "Others"
SHIPPED_DAYS = 3  # delivered shipments stay on the page this many days


def _money(v) -> str:
    return f"{Decimal(v or 0):.2f}"


def _n(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _branch(company, params) -> int | None:
    raw = params.get("branch", "")
    if not raw:
        return None
    if raw.isdigit() and company.branches.filter(pk=int(raw)).exists():
        return int(raw)
    raise ValidationError({"branch": ["Pick a branch of this company."]})


class Mine:
    """Whose records count: everyone's for an Owner, else the signed-in person's."""

    def __init__(self, user):
        self.everyone = bool(user.is_owner)
        self.user = user
        self.people = list(SalesPerson.objects.filter(user=user).values_list("pk", flat=True))
        # Shared with the person (the "Share With" box): an order counts with its pick
        # lists and notes, and a pick list or note shared brings its order in.
        self.shared_orders = (
            sharing.shared_ids(user, "sales_order")
            | set(
                PickList.objects.filter(pk__in=sharing.shared_ids(user, "pick_list")).values_list(
                    "order_id", flat=True
                )
            )
            | set(
                DeliveryNote.objects.filter(
                    pk__in=sharing.shared_ids(user, "delivery_note")
                ).values_list("order_id", flat=True)
            )
        )
        self.shared_invoices = sharing.shared_ids(user, "sales_invoice")
        # A customer shared with the person brings its orders and invoices in.
        self.shared_customers = sharing.shared_ids(user, "ledger")

    @property
    def linked(self) -> bool:
        return self.everyone or bool(self.people)

    def orders(self, rows, prefix: str = ""):
        if self.everyone:
            return rows
        return rows.filter(
            Q(**{f"{prefix}salesman_id__in": self.people})
            | Q(**{f"{prefix}created_by": self.user})
            | Q(**{f"{prefix}pk__in": self.shared_orders})
            | Q(**{f"{prefix}customer_id__in": self.shared_customers})
        )

    def invoices(self, rows):
        if self.everyone:
            return rows
        # Through a subquery, so sums are not counted once per delivery note.
        return rows.filter(
            pk__in=rows.filter(
                Q(created_by=self.user)
                | Q(customer__salesman_id__in=self.people)
                | Q(delivery_notes__order__salesman_id__in=self.people)
                | Q(delivery_notes__order__created_by=self.user)
                | Q(pk__in=self.shared_invoices)
                | Q(delivery_notes__order_id__in=self.shared_orders)
                | Q(customer_id__in=self.shared_customers)
            ).values("pk")
        )

    def customer(self, ledger) -> bool:
        return (
            self.everyone or ledger.salesman_id in self.people or ledger.pk in self.shared_customers
        )


def _open_lines(company, branch, mine: Mine):
    """Order lines still to send on submitted, open orders."""
    rows = (
        SalesOrderLine.objects.filter(
            order__company=company,
            order__status__in=SalesOrder.OPEN,
            closed_at__isnull=True,
            qty__gt=F("delivered_qty"),
        )
        .select_related("order__customer", "item", "unit")
        .order_by("order__delivery_date", "order__number", "position")
    )
    if branch:
        rows = rows.filter(order__branch_id=branch)
    return mine.orders(rows, "order__")


def _picks(order_ids) -> dict[int, str]:
    """Each order's live pick list: "picked" wins over "open"."""
    out: dict[int, str] = {}
    for oid, status in PickList.objects.filter(
        order_id__in=order_ids, status__in=PickList.HOLDING
    ).values_list("order_id", "status"):
        if out.get(oid) != PickList.PICKED:
            out[oid] = status
    return out


def _line_picks(line_ids) -> dict[int, str]:
    """Each order line's place on a live pick list: "picked" wins over "open";
    "balance" is a picked list holding what a delivery note did not send
    (Sidharth, 2026-12-14, preview mockups/so-pending/3)."""
    out: dict[int, str] = {}
    rank = {PickList.OPEN: 0, PickList.PICKED: 1, "balance": 2}
    for line_id, status, balance in PickListLine.objects.filter(
        order_line_id__in=line_ids, pick_list__status__in=PickList.HOLDING
    ).values_list("order_line_id", "pick_list__status", "pick_list__balance_of_id"):
        state = "balance" if balance and status == PickList.PICKED else status
        if rank[state] >= rank.get(out.get(line_id, ""), -1):
            out[line_id] = state
    return out


def _line_value(ln: SalesOrderLine) -> Decimal:
    if not ln.qty:
        return ZERO
    return (ln.qty - ln.delivered_qty) * ln.amount / ln.qty


def _sold(invoices, notes, start, end) -> Decimal:
    got = invoices.filter(invoice_date__range=(start, end)).aggregate(v=Sum("taxable_total"))
    back = notes.filter(note_date__range=(start, end)).aggregate(v=Sum("taxable_total"))
    return (got["v"] or ZERO) - (back["v"] or ZERO)


def _months(today: datetime.date, count: int = 4) -> list[datetime.date]:
    first = today.replace(day=1)
    out = [first]
    while len(out) < count:
        out.insert(0, (out[0] - datetime.timedelta(days=1)).replace(day=1))
    return out


def _month_end(m: datetime.date) -> datetime.date:
    return (m.replace(day=28) + datetime.timedelta(days=4)).replace(day=1) - datetime.timedelta(
        days=1
    )


def _root_names() -> dict[int, str]:
    """Each item group's top group, by name (the pie shows main groups)."""
    groups = {g["id"]: g for g in ItemGroup.objects.values("id", "name", "parent_id")}
    out = {}
    for gid in groups:
        g, seen = groups[gid], set()
        while g["parent_id"] and g["parent_id"] in groups and g["id"] not in seen:
            seen.add(g["id"])
            g = groups[g["parent_id"]]
        out[gid] = g["name"]
    return out


def _groups(invoices, start, end) -> list[dict]:
    rows = (
        SalesInvoiceLine.objects.filter(
            invoice__in=invoices.filter(invoice_date__range=(start, end))
        )
        .values("item__item_group_id")
        .annotate(v=Sum("taxable"))
    )
    roots = _root_names()
    by: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for r in rows:
        by[roots.get(r["item__item_group_id"], "Others")] += r["v"] or ZERO
    ranked = sorted(((k, v) for k, v in by.items() if v > 0), key=lambda kv: -kv[1])
    total = sum((v for _, v in ranked), ZERO)
    if not total:
        return []
    top = ranked[:GROUP_SLICES]
    rest = sum((v for _, v in ranked[GROUP_SLICES:]), ZERO)
    if rest:
        top.append(("Others", rest))
    return [
        {"name": k, "value": _money(v), "share": int((v * 100 / total).quantize(Decimal("1")))}
        for k, v in top
    ]


def _collections(company, branch, today, mine: Mine) -> tuple[dict, list]:
    """Bills due by the end of this week (overdue ones too), and every open bill."""
    a = ar.Asked(
        as_on=today,
        by_bill=False,
        branch=branch,
        salesman=None,
        customer=None,
        overdue=False,
        over_limit=False,
    )
    bills = ar.open_bills(company, a)
    if not mine.everyone:
        made = set(
            mine.invoices(SalesInvoice.objects.filter(company=company)).values_list("pk", flat=True)
        )
        bills = [b for b in bills if mine.customer(b.supplier) or b.invoice_id in made]
    week_end = today + datetime.timedelta(days=(6 - today.weekday()))
    payers: dict[int, dict] = {}
    total = overdue = ZERO
    count = 0
    for b in bills:
        if b.balance <= 0:
            continue
        due = [(d, amt) for d, amt in b.open_parts if d <= week_end]
        if not due:
            continue
        count += 1
        amount = sum((amt for _, amt in due), ZERO)
        late = sum((amt for d, amt in due if d < today), ZERO)
        total += amount
        overdue += late
        p = payers.setdefault(
            b.supplier.pk,
            {"name": b.supplier.name, "amount": ZERO, "bills": 0, "first": due[0][0]},
        )
        p["amount"] += amount
        p["bills"] += 1
        p["first"] = min(p["first"], due[0][0])
    rows = []
    for p in sorted(payers.values(), key=lambda p: (-p["amount"], p["name"].lower()))[:PAY_ROWS]:
        late = (today - p["first"]).days
        when = (
            f"Bill overdue {_n(late, 'day')}"
            if late > 0
            else "Due today"
            if late == 0
            else f"Due {p['first']:%a %d-%m}"
        )
        rows.append(
            {
                "name": p["name"],
                "note": f"{when} · {_n(p['bills'], 'bill')}",
                "amount": _money(p["amount"]),
            }
        )
    late_customers = {b.supplier.pk for b in bills if b.balance > 0 and b.late > 0}
    return (
        {
            "total": _money(total),
            "overdue": _money(overdue),
            "count": count,
            "customers": len(payers),
            "late_customers": len(late_customers),
            "rows": rows,
        },
        bills,
    )


def _shipments(invoices, today) -> list[dict]:
    since = timezone.now() - datetime.timedelta(days=SHIPPED_DAYS)
    rows = (
        Shipment.objects.filter(cancelled=False, invoices__in=invoices)
        .filter(~Q(status__in=CLOSED) | Q(status=Status.DELIVERED, delivered_at__gte=since))
        .select_related("account", "party")
        .prefetch_related("invoices__customer")
        .distinct()
    )
    out = []
    for s in rows:
        inv = next(iter(s.invoices.all()), None)
        late = s.is_open and s.expected_on and s.expected_on < today
        if s.status in NEEDS_ACTION:
            kind, label = "bad", s.get_status_display()
        elif late:
            kind, label = "bad", "Delayed"
        elif s.status == Status.DELIVERED:
            kind, label = "on", "Delivered"
        else:
            kind, label = "info", s.get_status_display()
        if s.status == Status.DELIVERED and s.delivered_at:
            note = f"{timezone.localtime(s.delivered_at):%d-%m}"
        elif late:
            note = f"{_n((today - s.expected_on).days, 'day')} past due date"
        else:
            note = s.last_place
        out.append(
            {
                "invoice_id": inv.pk if inv else None,
                "invoice": inv.number if inv else s.reference,
                "customer": inv.customer.name if inv else (s.party.name if s.party else ""),
                "transporter": s.account.name,
                "awb": s.awb,
                "kind": kind,
                "status": label,
                "note": note,
            }
        )
    order = {"bad": 0, "info": 1, "on": 2}
    out.sort(key=lambda r: order[r["kind"]])
    return out[:SHIP_ROWS]


def _customers(company, invoices, notes, bills, start, today) -> list[dict]:
    sold: dict[int, Decimal] = defaultdict(lambda: ZERO)
    names: dict[int, str] = {}
    for cid, name, v in invoices.filter(invoice_date__range=(start, today)).values_list(
        "customer_id", "customer__name", "taxable_total"
    ):
        sold[cid] += v
        names[cid] = name
    for cid, v in notes.filter(note_date__range=(start, today)).values_list(
        "customer_id", "taxable_total"
    ):
        sold[cid] -= v
    top = sorted((kv for kv in sold.items() if kv[1] > 0), key=lambda kv: -kv[1])[:CUSTOMER_ROWS]
    orders = dict(
        SalesOrder.objects.filter(
            company=company,
            customer_id__in=[c for c, _ in top],
            order_date__range=(start, today),
        )
        .exclude(status__in=[SalesOrder.DRAFT, SalesOrder.CANCELLED])
        .values("customer_id")
        .annotate(n=Count("pk"))
        .values_list("customer_id", "n")
    )
    late: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for b in bills:
        if b.balance > 0 and b.late > 0:
            late[b.supplier.pk] += b.overdue
    return [
        {
            "id": cid,
            "name": names[cid],
            "value": _money(v),
            "orders": orders.get(cid, 0),
            "overdue": _money(late.get(cid, ZERO)),
        }
        for cid, v in top
    ]


def dashboard(request, company, params) -> dict:
    today = timezone.localdate()
    branch = _branch(company, params)
    mine = Mine(request.user)

    lines = list(_open_lines(company, branch, mine))
    picks = _picks({ln.order_id for ln in lines})
    on_list = _line_picks([ln.pk for ln in lines])
    ahead = today + datetime.timedelta(days=AHEAD)
    due_today = [ln for ln in lines if ln.order.delivery_date == today]
    late = [ln for ln in lines if ln.order.delivery_date and ln.order.delivery_date < today]
    # A line on no live pick list waits for stock (or for "Make Pick List").
    waiting = [ln for ln in lines if ln.pk not in on_list]
    part = [ln for ln in lines if ln.order.status == SalesOrder.PART_DELIVERED]

    orders = mine.orders(SalesOrder.objects.filter(company=company))
    if branch:
        orders = orders.filter(branch_id=branch)
    mine_orders = orders.values("pk")
    pick_lists = PickList.objects.filter(company=company, order__in=mine_orders)
    notes_out = DeliveryNote.objects.filter(company=company, order__in=mine_orders)
    invoices_all = mine.invoices(SalesInvoice.objects.filter(company=company))
    if branch:
        invoices_all = invoices_all.filter(branch_id=branch)
    invoices = invoices_all.filter(status=SalesInvoice.SUBMITTED)
    credit = CreditNote.objects.filter(
        company=company,
        status=CreditNote.SUBMITTED,
        invoice__in=invoices.values("pk"),
    )

    month = today.replace(day=1)
    last = (month - datetime.timedelta(days=1)).replace(day=1)
    collect, bills = _collections(company, branch, today, mine)
    overdue_long = {b.supplier.pk for b in bills if b.balance > 0 and b.late > OVERDUE_DAYS}
    irn_pending = invoices.filter(
        irn="", customer__party__gst_type__in=[*Party.NEEDS_GSTIN, Party.OVERSEAS]
    ).count()

    todo = [
        (
            "drafts",
            orders.filter(status=SalesOrder.DRAFT).count(),
            "Draft sales orders to check and submit",
            "sales-orders?show=draft",
            "Open Drafts",
        ),
        (
            "hold",
            orders.filter(status=SalesOrder.ON_HOLD).count(),
            "Orders On Hold (below Minimum Order Value, or customer On Hold)",
            "sales-orders?show=hold",
            "Review",
        ),
        (
            "picked",
            pick_lists.filter(status=PickList.PICKED).count(),
            "Pending Despatch: pick lists picked, delivery note not made yet",
            "pending-despatch",
            "Pending Despatch",
        ),
        (
            "not_billed",
            not_billed(notes_out).count(),
            "Delivery notes waiting for a sales invoice",
            "delivery-notes?show=not_billed",
            "Make Invoices",
        ),
        (
            "irn",
            irn_pending,
            "Submitted invoices waiting for their e-invoice (IRN)",
            "sales-invoices?col=einvoice&q=Pending",
            "Fill In",
        ),
        (
            "invoice_drafts",
            invoices_all.filter(status=SalesInvoice.DRAFT).count(),
            "Draft sales invoices to submit (Bill and Hold ones too)",
            "sales-invoices?show=draft",
            "Open",
        ),
        (
            "overdue",
            len(overdue_long),
            f"Customers with bills overdue more than {OVERDUE_DAYS} days",
            "accounts-receivable",
            "Accounts Receivable",
        ),
    ]

    soon = [ln for ln in lines if ln.order.delivery_date and ln.order.delivery_date <= ahead]

    def status(ln) -> str:
        """What is next for the line; the screen adds "Late" from `late`."""
        pick = on_list.get(ln.pk)
        if pick is None:
            return "waiting"
        if pick == PickList.OPEN:
            return "picking"
        return pick  # "picked" or "balance"

    rank = {"waiting": 0, "picking": 1, "picked": 2, "balance": 2}
    soon.sort(key=lambda ln: (ln.order.delivery_date, rank[status(ln)], ln.order.number))
    months = _months(today)
    notices = Notification.objects.filter(user=request.user).filter(
        Q(company=company) | Q(company__isnull=True)
    )[:3]
    return {
        "today": today,
        "everyone": mine.everyone,
        "linked": mine.linked,
        "figures": {
            "today_orders": len({ln.order_id for ln in due_today}),
            "today_value": _money(sum((_line_value(ln) for ln in due_today), ZERO)),
            "today_picked": len(
                {ln.order_id for ln in due_today if picks.get(ln.order_id) == PickList.PICKED}
            ),
            "late_orders": len({ln.order_id for ln in late}),
            "late_lines": len(late),
            "waiting_orders": len({ln.order_id for ln in waiting}),
            "waiting_lines": len(waiting),
            "part_orders": len({ln.order_id for ln in part}),
            "part_value": _money(sum((_line_value(ln) for ln in part), ZERO)),
            "not_billed": _money(
                not_billed(notes_out).aggregate(v=Sum("taxable_total"))["v"] or ZERO
            ),
            "not_billed_notes": not_billed(notes_out).count(),
            "collect": collect["total"],
            "collect_overdue": collect["overdue"],
            "collect_customers": collect["customers"],
            "sold": _money(_sold(invoices, credit, month, today)),
            "sold_last": _money(_sold(invoices, credit, last, month - datetime.timedelta(days=1))),
            "last_month": f"{last:%b}",
        },
        "todo": [
            {"key": k, "count": n, "text": t, "link": link, "button": b}
            for k, n, t, link, b in todo
        ],
        "orders": [
            {
                "order_id": ln.order_id,
                "number": ln.order.number,
                "customer": ln.order.customer.name,
                "item": ln.item.name,
                "pending": format((ln.qty - ln.delivered_qty).normalize(), "f"),
                "unit": ln.unit.short_name or ln.unit.name,
                "delivery": ln.order.delivery_date,
                "late": max(0, (today - ln.order.delivery_date).days),
                "days": (ln.order.delivery_date - today).days,
                "status": status(ln),
                "part": ln.order.status == SalesOrder.PART_DELIVERED,
                "ordered": format(ln.qty.normalize(), "f"),
            }
            for ln in soon[:ORDER_ROWS]
        ],
        "orders_more": max(0, len(soon) - ORDER_ROWS),
        "collections": collect,
        "months": [
            {
                "short": f"{m:%b}",
                "value": _money(_sold(invoices, credit, m, min(_month_end(m), today))),
                "part": m == month,
            }
            for m in months
        ],
        "groups": _groups(invoices, month, today),
        "shipments": _shipments(invoices_all.exclude(status=SalesInvoice.CANCELLED), today),
        "customers": _customers(company, invoices, credit, bills, month, today),
        "notices": [
            {"id": x.pk, "at": x.created_at, "title": x.title, "link": x.link} for x in notices
        ],
    }


class SalesDashboardView(APIView):
    """GET companies/<id>/sales-dashboard/?branch="""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        data = dashboard(request, company, request.query_params)
        data["company_name"] = company.name
        data["branches"] = [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")]
        return Response(data)
