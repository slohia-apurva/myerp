"""The manufacturing home page (Sidharth, 2026-12-09, preview
mockups/role-dashboards/5, "Preview now, add more later"): the first page after
sign-in for the production supervisor; others who may see production have it as the
"Manufacturing" tab.

Six figures for today, a To Do list (each line opens the list that holds the work),
orders due late, today and in the next 7 days, materials short with what planning did
for them, open orders by week and by status, and the person's latest notices.
"Made This Month" and the output box wait for Material Issue and Production Entry.

Own data: orders whose Supervisor (Masters › People) is linked to the person, that
they made or that were shared with them (core/sharing.py), and drafts nobody
supervises yet (made on a sales order's Submit, waiting for someone to check them).
An Owner sees every order.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.models import PurchaseOrder
from core import sharing
from core.api import Signed
from core.models import Item, Notification, SalesPerson
from manufacturing import picks as mo_picks
from manufacturing.models import Bom
from manufacturing.models import ManufacturingOrder as MO
from manufacturing.orders import _check, _company

ZERO = Decimal("0")
AHEAD = 7
ORDER_ROWS = 8
SHORT_ROWS = 6


def _plain(v) -> str:
    v = Decimal(v or 0)
    return format(v.quantize(Decimal("0.001")).normalize(), "f")


def _unit(u) -> str:
    return u.short_name or u.name


class Mine:
    def __init__(self, user):
        self.user = user
        self.everyone = bool(user.is_owner)
        self.people = list(SalesPerson.objects.filter(user=user).values_list("pk", flat=True))

    @property
    def linked(self) -> bool:
        return self.everyone or bool(self.people)

    def orders(self, rows):
        if self.everyone:
            return rows
        return rows.filter(
            Q(supervisor_id__in=self.people)
            | Q(created_by=self.user)
            | Q(pk__in=sharing.shared_ids(self.user, "manufacturing_order"))
            | Q(status=MO.DRAFT, supervisor__isnull=True)
        )


def _branch(company, params) -> int | None:
    raw = params.get("branch", "")
    if not raw:
        return None
    if raw.isdigit() and company.branches.filter(pk=int(raw)).exists():
        return int(raw)
    raise ValidationError({"branch": ["Pick a branch of this company."]})


def _done(mo: MO, item_id: int) -> dict:
    """What the sales order's Submit did for a material of this order."""
    so = mo.sales_order
    for n in (so.shortages or []) if so else []:
        if n.get("item") != item_id or not n.get("used_by"):
            continue
        action = n.get("action")
        if action == "po" and n.get("order"):
            po = PurchaseOrder.objects.filter(pk=n["order"]).first()
            if po:
                return {
                    "kind": "po",
                    "id": po.pk,
                    "number": po.number or f"Draft {po.pk}",
                    "status": po.get_status_display(),
                    "draft": po.status == PurchaseOrder.DRAFT,
                    "by": po.expected_date,
                }
        if action == "mo" and n.get("mo"):
            sub = MO.objects.filter(pk=n["mo"]).first()
            if sub:
                return {
                    "kind": "mo",
                    "id": sub.pk,
                    "number": sub.number or f"Draft {sub.pk}",
                    "status": sub.get_status_display(),
                    "draft": sub.status == MO.DRAFT,
                    "by": sub.due_date,
                }
        if action == "st" and n.get("transfer"):
            return {
                "kind": "st",
                "id": n["transfer"],
                "number": "Stock Transfer",
                "status": "",
                "draft": True,
                "by": None,
            }
    return {
        "kind": "",
        "id": None,
        "number": "",
        "status": "Nothing yet",
        "draft": False,
        "by": None,
    }


def _shorts(mo: MO) -> list[dict]:
    """Materials of an open order its picks do not cover, in the stock unit."""
    picked: dict[int, Decimal] = {}
    for p in mo.picks.all():
        picked[p.item_id] = picked.get(p.item_id, ZERO) + p.qty
    out = []
    for item_id, (item, need) in mo_picks.needs(mo).items():
        got = picked.get(item_id, ZERO)
        if need > got:
            out.append({"item": item, "need": need, "free": got})
    return out


def _week_end(d: datetime.date) -> datetime.date:
    return d + datetime.timedelta(days=6 - d.weekday())


def dashboard(request, company, params) -> dict:
    today = timezone.localdate()
    branch = _branch(company, params)
    mine = Mine(request.user)
    orders = mine.orders(MO.objects.filter(company=company))
    if branch:
        orders = orders.filter(branch_id=branch)
    orders = orders.select_related(
        "item", "unit", "sales_order", "sales_order__customer", "customer"
    ).prefetch_related("picks", "lines__item")
    drafts = [mo for mo in orders.filter(status=MO.DRAFT)]
    open_ = [mo for mo in orders.filter(status__in=MO.OPEN)]
    short = {mo.pk: _shorts(mo) for mo in open_}

    def status(mo: MO) -> str:
        if mo.status == MO.DRAFT:
            return "draft"
        if mo.due_date < today:
            return "late"
        if short.get(mo.pk):
            return "waiting"
        return "in_process" if mo.status == MO.IN_PROCESS else "not_started"

    live = open_ + drafts
    week_end = _week_end(today)
    due_week = [mo for mo in open_ if today <= mo.due_date <= week_end]
    late = [mo for mo in open_ if mo.due_date < today]
    waiting = [mo for mo in open_ if short.get(mo.pk)]
    in_process = [mo for mo in open_ if mo.status == MO.IN_PROCESS]
    not_started = [mo for mo in open_ if mo.status == MO.NOT_STARTED]
    from_sales = [mo for mo in drafts if mo.sales_order_id]

    short_rows = []
    for mo in sorted(waiting, key=lambda m: m.due_date):
        for s in short[mo.pk]:
            short_rows.append(
                {
                    "mo_id": mo.pk,
                    "mo": mo.number or f"Draft {mo.pk}",
                    "item": s["item"].name,
                    "unit": _unit(s["item"].stock_unit),
                    "need": _plain(s["need"]),
                    "free": _plain(s["free"]),
                    "done": _done(mo, s["item"].pk),
                }
            )
    po_drafts = {
        r["done"]["id"] for r in short_rows if r["done"]["kind"] == "po" and r["done"]["draft"]
    }
    no_bom = (
        Item.objects.filter(default_request_type=Item.MANUFACTURE, is_active=True)
        .exclude(boms__in=Bom.objects.filter(status=Bom.ACTIVE, is_active=True))
        .count()
    )

    todo = [
        (
            "drafts",
            len(drafts),
            "Draft manufacturing orders (made from sales orders too) to check and submit",
            "manufacturing-orders?show=draft",
            "Open Drafts",
        ),
        (
            "late",
            len(late),
            "Orders past their Due Date, not completed",
            "manufacturing-orders?show=open",
            "Review",
        ),
        (
            "not_started",
            sum(1 for mo in not_started if mo.start_date < today),
            "Orders past their Start Date, not started",
            "manufacturing-orders?show=open",
            "Open",
        ),
        (
            "po_drafts",
            len(po_drafts),
            "Draft purchase orders for short materials, to submit",
            "purchase-orders?show=draft",
            "Purchase Orders",
        ),
        (
            "waiting",
            len(waiting),
            "Orders whose materials are not all picked yet (stores)",
            "manufacturing-orders?show=waiting",
            "MO Picking",
        ),
        (
            "no_bom",
            no_bom,
            "Items made here (Main Fulfilment Manufacture) with no active BOM",
            "#/boms",
            "BOMs",
        ),
    ]

    soon = [mo for mo in live if mo.due_date <= today + datetime.timedelta(days=AHEAD)]
    rank = {"late": 0, "waiting": 1, "in_process": 2, "not_started": 3, "draft": 4}
    soon.sort(key=lambda mo: (mo.due_date, rank[status(mo)], mo.pk))
    next_end = week_end + datetime.timedelta(days=7)
    weeks = [
        {"key": "late", "label": "Late", "count": len(late)},
        {"key": "week", "label": "This week", "count": len(due_week)},
        {
            "key": "next",
            "label": "Next week",
            "count": sum(1 for mo in open_ if week_end < mo.due_date <= next_end),
        },
        {
            "key": "later",
            "label": "Later",
            "count": sum(1 for mo in open_ if mo.due_date > next_end),
        },
    ]
    counts = {k: 0 for k in rank}
    for mo in live:
        counts[status(mo)] += 1
    notices = Notification.objects.filter(user=request.user).filter(
        Q(company=company) | Q(company__isnull=True)
    )[:3]
    return {
        "today": today,
        "everyone": mine.everyone,
        "linked": mine.linked,
        "figures": {
            "drafts": len(drafts),
            "drafts_from_sales": len(from_sales),
            "drafts_today": sum(1 for mo in drafts if mo.order_date == today),
            "due_week": len(due_week),
            "due_week_sales": sum(1 for mo in due_week if mo.sales_order_id),
            "late": len(late),
            "waiting": len(waiting),
            "ready": len(open_) - len(waiting),
            "materials_short": len(short_rows),
            "in_process": len(in_process),
            "not_started": len(not_started),
        },
        "todo": [
            {"key": k, "count": n, "text": t, "link": link, "button": b}
            for k, n, t, link, b in todo
        ],
        "orders": [
            {
                "id": mo.pk,
                "number": mo.number or f"Draft {mo.pk}",
                "item": mo.item.name,
                "qty": _plain(mo.qty),
                "unit": _unit(mo.unit),
                "for": (
                    f"{mo.sales_order.number} · {mo.sales_order.customer.name}"
                    if mo.sales_order_id
                    else (mo.customer.name if mo.customer_id else "Stock")
                ),
                "due": mo.due_date,
                "days": (mo.due_date - today).days,
                "status": status(mo),
            }
            for mo in soon[:ORDER_ROWS]
        ],
        "orders_more": max(0, len(soon) - ORDER_ROWS),
        "shorts": short_rows[:SHORT_ROWS],
        "shorts_more": max(0, len(short_rows) - SHORT_ROWS),
        "weeks": weeks,
        "statuses": [
            {"key": k, "count": counts[k]}
            for k in ("in_process", "waiting", "not_started", "late", "draft")
            if counts[k]
        ],
        "notices": [
            {"id": x.pk, "at": x.created_at, "title": x.title, "link": x.link} for x in notices
        ],
    }


class ManufacturingDashboardView(APIView):
    """GET companies/<id>/manufacturing-dashboard/?branch="""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        company = _company(request, pk)
        data = dashboard(request, company, request.query_params)
        data["company_name"] = company.name
        data["branches"] = [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")]
        return Response(data)
