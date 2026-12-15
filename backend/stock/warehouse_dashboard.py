"""The warehouse home page (Sidharth, 2026-12-09, preview mockups/role-dashboards/4,
"Warehouse dashboard ok"): the first page after sign-in for the stock keeper; others
who may see stock have it as the "Warehouse" tab.

Six figures for today, a To Do list (each line opens the list that holds the work),
goods coming in late, today and in the next 3 days, pick lists to pick, transfers on
the way and customers' goods, bags in and out over the last 7 days, bags in stock by
item group, and batches expiring or held.

Own data: a stock keeper's work is by place, so it shows the stores picked on their
People record ("Stores", Masters › People), plus the entries they made or that were
shared with them (core/sharing.py). An Owner sees every store of the company.
"""

from __future__ import annotations

import datetime
from collections import Counter, defaultdict
from decimal import Decimal

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.models import GoodsReceipt, GoodsReceiptLine, PurchaseOrder, PurchaseOrderLine
from core import sharing
from core.api import Signed
from core.models import Batch, Branch, Notification, Package, SalesPerson
from manufacturing.models import ManufacturingOrder, ManufacturingOrderPick, MaterialIssue
from posting.models import StockMove
from selling.models import DeliveryNote, DeliveryNoteBin, PickList
from selling.sales_dashboard import GROUP_SLICES, _root_names
from stock.models import CustomerStock, CustomerStockBin, OwnUseBin, StockTransfer, StockTransferBin
from stock.transfers import _check, _company

ZERO = Decimal("0")
AHEAD = 3  # goods coming in: late, today and the next 3 days
EXPIRING = 30  # batches expiring within this many days
QUARANTINE_DAYS = 7  # a batch held longer than this goes on the To Do list
DAYS = 7  # bags in and out
GOODS_ROWS = 8
PICK_ROWS = 8
MO_ROWS = 8
MOVE_ROWS = 6
BATCH_ROWS = 6


def _n(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _qty(v) -> str:
    v = Decimal(v or 0)
    return str(v.quantize(Decimal(1)) if v == v.to_integral() else v.normalize())


class Mine:
    """Whose work counts: every store for an Owner, else the stores on the person's
    People record, plus entries they made or that were shared with them."""

    def __init__(self, user, company, params):
        self.user = user
        self.everyone = bool(user.is_owner)
        branches = Branch.objects.filter(company=company, is_active=True)
        if self.everyone:
            mine = list(branches.order_by("name"))
        else:
            person = SalesPerson.objects.filter(user=user, is_stores=True).first()
            ids = set(person.stores.values_list("pk", flat=True)) if person else set()
            mine = [b for b in branches.order_by("name") if b.pk in ids]
        self.choices = mine
        self.linked = self.everyone or bool(mine)
        raw = params.get("store", "")
        if raw:
            if not raw.isdigit() or int(raw) not in {b.pk for b in mine}:
                raise ValidationError({"store": ["Pick one of your stores."]})
            self.branches = [int(raw)]
        else:
            self.branches = [b.pk for b in mine]
        self.picked = bool(raw)

    def entries(self, rows, record_type: str, field: str = "branch_id"):
        """Entries in the stores, made by the person or shared with them."""
        if self.everyone and not self.picked:
            return rows
        match = Q(**{f"{field}__in": self.branches})
        if not self.picked:
            match |= Q(created_by=self.user) | Q(pk__in=sharing.shared_ids(self.user, record_type))
        return rows.filter(match)


def _goods(company, mine: Mine, today):
    """Open purchase order lines due by the next 3 days, late first."""
    rows = PurchaseOrderLine.objects.filter(
        order__company=company,
        order__status__in=PurchaseOrder.OPEN,
        closed_at__isnull=True,
        order__expected_date__lte=today + datetime.timedelta(days=AHEAD),
    )
    if not (mine.everyone and not mine.picked):
        match = Q(order__branch_id__in=mine.branches)
        if not mine.picked:
            match |= Q(order_id__in=sharing.shared_ids(mine.user, "purchase_order"))
        rows = rows.filter(match)
    rows = rows.select_related("order", "order__supplier", "item", "unit").order_by(
        "order__expected_date", "order_id", "position"
    )
    return [ln for ln in rows if ln.qty > ln.received_qty]


def _bags_out(company, branches, start, end) -> Counter:
    """Bags that left the stores each day: on delivery notes, transfers sent, own use
    and customers' goods given back."""
    out: Counter = Counter()
    sources = [
        (
            DeliveryNoteBin.objects.filter(
                line__note__company=company,
                line__note__status="submitted",
                line__note__branch_id__in=branches,
                line__note__note_date__range=(start, end),
            ),
            "line__note__note_date",
        ),
        (
            StockTransferBin.objects.filter(
                line__transfer__company=company,
                line__transfer__status__in=[StockTransfer.IN_TRANSIT, StockTransfer.RECEIVED],
                line__transfer__from_branch_id__in=branches,
                line__transfer__transfer_date__range=(start, end),
            ),
            "line__transfer__transfer_date",
        ),
        (
            OwnUseBin.objects.filter(
                line__entry__company=company,
                line__entry__status="submitted",
                line__entry__branch_id__in=branches,
                line__entry__entry_date__range=(start, end),
            ),
            "line__entry__entry_date",
        ),
        (
            CustomerStockBin.objects.filter(
                line__entry__company=company,
                line__entry__kind=CustomerStock.DELIVERY,
                line__entry__status=CustomerStock.SUBMITTED,
                line__entry__branch_id__in=branches,
                line__entry__entry_date__range=(start, end),
            ),
            "line__entry__entry_date",
        ),
    ]
    for rows, day in sources:
        for r in rows.exclude(package=None).values(day).annotate(n=Count("package", distinct=True)):
            out[r[day]] += r["n"]
    return out


def _bags(company, branches, today) -> list[dict]:
    start = today - datetime.timedelta(days=DAYS - 1)
    made = (
        Package.objects.filter(company=company, location__branch_id__in=branches)
        .exclude(status=Package.CANCELLED)
        .filter(created_at__date__gte=start - datetime.timedelta(days=1))
        .values_list("created_at", flat=True)
    )
    came: Counter = Counter()
    for at in made:
        day = timezone.localdate(at)
        if start <= day <= today:
            came[day] += 1
    went = _bags_out(company, branches, start, today)
    return [
        {
            "day": start + datetime.timedelta(days=i),
            "short": f"{start + datetime.timedelta(days=i):%a}",
            "in": came[start + datetime.timedelta(days=i)],
            "out": went[start + datetime.timedelta(days=i)],
            "part": i == DAYS - 1,
        }
        for i in range(DAYS)
    ]


def _groups(company, branches) -> list[dict]:
    """Bags in stock by main item group: the biggest, the rest "Others"."""
    rows = (
        Package.objects.filter(
            company=company,
            location__branch_id__in=branches,
            status__in=[Package.IN_STOCK, Package.PART_USED],
        )
        .values("item__item_group_id")
        .annotate(n=Count("pk"))
    )
    roots = _root_names()
    by: Counter = Counter()
    for r in rows:
        by[roots.get(r["item__item_group_id"], "Others")] += r["n"]
    total = sum(by.values())
    if not total:
        return []
    top = by.most_common(GROUP_SLICES)
    rest = total - sum(n for _, n in top)
    out = [{"name": name, "bags": n} for name, n in top if name != "Others"]
    rest += by["Others"] if any(name == "Others" for name, _ in top) else 0
    if rest:
        out.append({"name": "Others", "bags": rest})
    for g in out:
        g["share"] = round(g["bags"] * 100 / total)
    return out


def _batches(company, branches, today):
    """Batches with stock in the stores that expire within 30 days (or have), or are
    held in Quarantine or Rejected."""
    held = defaultdict(lambda: ZERO)
    rows = (
        StockMove.objects.filter(company=company, branch_id__in=branches, batch__isnull=False)
        .filter(
            Q(batch__expiry_date__lte=today + datetime.timedelta(days=EXPIRING))
            | Q(batch__status__in=[Batch.QUARANTINE, Batch.REJECTED])
        )
        .values_list("batch_id", "qty")
    )
    for batch_id, qty in rows:
        held[batch_id] += qty
    ids = [b for b, q in held.items() if q > 0]
    out = []
    for b in Batch.objects.filter(pk__in=ids).select_related("item"):
        days = (b.expiry_date - today).days if b.expiry_date else None
        if b.status in (Batch.QUARANTINE, Batch.REJECTED):
            since = (today - timezone.localdate(b.created_at)).days
            kind = "bad"
            label = f"{b.get_status_display()} {_n(since, 'day')}"
            rank = 0
        elif days is not None and days < 0:
            since, kind, label, rank = None, "bad", "Expired", 0
        else:
            since = None
            kind = "bad" if days <= 15 else "warn"
            label = "today" if days == 0 else _n(days, "day")
            rank = 1
        out.append(
            {
                "id": b.pk,
                "number": b.number,
                "item": b.item.name,
                "expiry": b.expiry_date,
                "days": days,
                "status": b.status,
                "held_days": since,
                "kind": kind,
                "label": label,
                "_rank": (rank, days if days is not None else 10**6),
            }
        )
    out.sort(key=lambda r: r.pop("_rank"))
    return out


def _everyone(mine: Mine) -> bool:
    return mine.everyone and not mine.picked


def _transfers(company, mine: Mine, user):
    """Transfers coming to the stores, or going out of them (drafts to send)."""
    rows = StockTransfer.objects.filter(company=company)
    if _everyone(mine):
        return rows.filter(status=StockTransfer.IN_TRANSIT), rows.filter(status=StockTransfer.DRAFT)
    extra = Q(pk__in=[])
    if not mine.picked:
        extra = Q(created_by=user) | Q(pk__in=sharing.shared_ids(user, "stock_transfer"))
    arriving = rows.filter(status=StockTransfer.IN_TRANSIT).filter(
        Q(to_branch_id__in=mine.branches) | extra
    )
    to_send = rows.filter(status=StockTransfer.DRAFT).filter(
        Q(from_branch_id__in=mine.branches) | extra
    )
    return arriving, to_send


def _customer_goods(company, mine: Mine, user):
    rows = CustomerStock.objects.filter(company=company, status=CustomerStock.DRAFT)
    if not _everyone(mine):
        match = Q(branch_id__in=mine.branches)
        if not mine.picked:
            match |= (
                Q(created_by=user)
                | Q(kind=CustomerStock.RECEIPT, pk__in=sharing.shared_ids(user, "stock_receipt"))
                | Q(kind=CustomerStock.DELIVERY, pk__in=sharing.shared_ids(user, "stock_delivery"))
            )
        rows = rows.filter(match)
    return list(rows.select_related("customer").order_by("entry_date", "id"))


def _way(c: CustomerStock) -> str:
    return "in" if c.kind == CustomerStock.RECEIPT else "out"


def _bag_count(rows) -> int:
    return rows.exclude(package=None).values("package").distinct().count()


def dashboard(request, company, params) -> dict:
    today = timezone.localdate()
    user = request.user
    mine = Mine(user, company, params)
    branches = mine.branches

    goods = _goods(company, mine, today)
    late = [ln for ln in goods if ln.order.expected_date < today]
    # "Open Saved Draft" in place of "Receive" when a draft receipt waits for the order.
    drafts = dict(
        GoodsReceiptLine.objects.filter(
            receipt__status=GoodsReceipt.DRAFT,
            order_line__order_id__in={ln.order_id for ln in goods[:GOODS_ROWS]},
        ).values_list("order_line__order_id", "receipt_id")
    )
    due_today = [ln for ln in goods if ln.order.expected_date == today]

    picks = mine.entries(PickList.objects.filter(company=company), "pick_list")
    to_pick = list(picks.filter(status=PickList.OPEN).select_related("order"))
    picked = picks.filter(status=PickList.PICKED)
    pick_today = [p for p in to_pick if p.order.delivery_date and p.order.delivery_date <= today]
    receipts = mine.entries(GoodsReceipt.objects.filter(company=company), "goods_receipt")

    arriving, to_send = _transfers(company, mine, user)
    arriving = list(arriving.select_related("from_branch", "to_branch").order_by("transfer_date"))
    to_send = list(to_send.select_related("from_branch", "to_branch").order_by("transfer_date"))
    arriving_bags = _bag_count(
        StockTransferBin.objects.filter(line__transfer_id__in=[t.pk for t in arriving])
    )

    mos = mine.entries(ManufacturingOrder.objects.filter(company=company), "manufacturing_order")
    mo_waiting = [
        mo
        for mo in mos.filter(status__in=ManufacturingOrder.OPEN)
        .select_related("item")
        .prefetch_related("lines")
        .order_by("start_date", "id")
        if any(ln.issued < ln.required for ln in mo.lines.all())
    ]

    customer = _customer_goods(company, mine, user)
    batches = _batches(company, branches, today)
    expiring = [b for b in batches if b["days"] is not None and b["days"] <= EXPIRING]
    quarantine = [b for b in batches if b["status"] == Batch.QUARANTINE]
    held_long = [b for b in quarantine if (b["held_days"] or 0) > QUARANTINE_DAYS]

    todo = [
        (
            "grn_drafts",
            receipts.filter(status=GoodsReceipt.DRAFT).count(),
            "Draft goods receipts",
            "goods-receipts?show=draft",
            "Open Drafts",
        ),
        (
            "to_pick",
            len(to_pick),
            f"Pick lists to pick, {len(pick_today)} due today",
            "scan-picking",
            "Scan Picking",
        ),
        (
            "picked",
            picked.count(),
            "Pending Despatch: picked, no delivery note",
            "pick-lists?show=picked",
            "Make Delivery Notes",
        ),
        (
            "arriving",
            len(arriving),
            "Transfers to receive",
            "stock-transfers?show=in_transit",
            "Receive",
        ),
        (
            "to_send",
            len(to_send),
            "Transfers to send",
            "stock-transfers?show=draft",
            "Open",
        ),
        (
            "mo",
            len(mo_waiting),
            "MOs waiting for materials",
            "manufacturing-orders?show=open",
            "MO Picking",
        ),
        (
            "customer_in",
            sum(c.kind == CustomerStock.RECEIPT for c in customer),
            "Customer goods in, drafts",
            "stock-receipts?show=draft",
            "Open",
        ),
        (
            "customer_out",
            sum(c.kind == CustomerStock.DELIVERY for c in customer),
            "Customer goods out, drafts",
            "stock-deliveries?show=draft",
            "Open",
        ),
        (
            "quarantine",
            len(held_long),
            f"Batches in Quarantine over {QUARANTINE_DAYS} days",
            "#/batches",
            "Batches",
        ),
    ]

    # Production picking kept apart from despatch pick lists (Sidharth 2026-12-15), so
    # different people can take each: one row per manufacturing order short of materials.
    mo_shown = [mo.pk for mo in mo_waiting[:MO_ROWS]]
    mo_picked = set(
        ManufacturingOrderPick.objects.filter(order_id__in=mo_shown).values_list(
            "order_id", flat=True
        )
    )
    issue_drafts = dict(
        MaterialIssue.objects.filter(status=MaterialIssue.DRAFT, order_id__in=mo_shown).values_list(
            "order_id", "pk"
        )
    )
    production = [
        {
            "id": mo.pk,
            "number": mo.number,
            "item": mo.item.name,
            "short": sum(ln.issued < ln.required for ln in mo.lines.all()),
            "lines": len(mo.lines.all()),
            "start": mo.start_date,
            "days": (mo.start_date - today).days,
            "picked": mo.pk in mo_picked,
            "draft": issue_drafts.get(mo.pk),
        }
        for mo in mo_waiting[:MO_ROWS]
    ]

    def goods_status(ln) -> str:
        if ln.order.expected_date < today:
            return "late"
        return "today" if ln.order.expected_date == today else "soon"

    pick_rows = list(
        picks.filter(status__in=PickList.HOLDING)
        .select_related("order", "order__customer")
        .annotate(line_count=Count("lines"))
        .order_by("order__delivery_date", "id")[:PICK_ROWS]
    )
    # Pending Despatch (Sidharth 2026-12-15): a picked pick list's row carries
    # "Make Delivery Note", or "Open Saved Draft" when a draft note already waits.
    note_drafts = dict(
        DeliveryNote.objects.filter(
            status=DeliveryNote.DRAFT, pick_list_id__in=[p.pk for p in pick_rows]
        ).values_list("pick_list_id", "pk")
    )
    moving = [
        {
            "key": f"t{t.pk}",
            "id": t.pk,
            "number": t.number or f"Draft {t.pk}",
            "page": "stock-transfers",
            "from": f"{t.from_branch.name} → {t.to_branch.name}",
            "bags": _bag_count(StockTransferBin.objects.filter(line__transfer=t)),
            "status": "On the Way" if t.status == StockTransfer.IN_TRANSIT else "Draft",
            "pill": "info" if t.status == StockTransfer.IN_TRANSIT else "warn",
            "note": f"sent {t.transfer_date:%d-%m}" if t.status == StockTransfer.IN_TRANSIT else "",
        }
        for t in [*arriving, *to_send]
    ] + [
        {
            "key": f"c{c.pk}",
            "id": c.pk,
            "number": c.number or f"Draft {c.pk}",
            "page": "stock-receipts" if c.kind == CustomerStock.RECEIPT else "stock-deliveries",
            "from": f"{c.customer.name} (customer's goods {_way(c)})",
            "bags": _bag_count(CustomerStockBin.objects.filter(line__entry=c)),
            "status": "Draft",
            "pill": "warn",
            "note": "",
        }
        for c in customer
    ]
    notices = Notification.objects.filter(user=user).filter(
        Q(company=company) | Q(company__isnull=True)
    )[:3]
    return {
        "today": today,
        "everyone": mine.everyone,
        "linked": mine.linked,
        "stores": [{"id": b.pk, "name": b.name} for b in mine.choices],
        "figures": {
            "goods_today": len(due_today) + len(late),
            "goods_late": len(late),
            "to_pick": len(to_pick),
            "pick_today": len(pick_today),
            "picked": picked.count(),
            "arriving": len(arriving),
            "arriving_from": sorted({t.from_branch.name for t in arriving}),
            "arriving_bags": arriving_bags,
            "mo": len(mo_waiting),
            "expiring": len(expiring),
            "quarantine": len(quarantine),
        },
        "todo": [
            {"key": k, "count": n, "text": t, "link": link, "button": b}
            for k, n, t, link, b in todo
        ],
        "goods": [
            {
                "order_id": ln.order_id,
                "number": ln.order.number,
                "supplier": ln.order.supplier.name,
                "item": ln.item.name,
                "pending": _qty(ln.qty - ln.received_qty),
                "unit": ln.unit.short_name or ln.unit.name,
                "expected": ln.order.expected_date,
                "late": max(0, (today - ln.order.expected_date).days),
                "days": (ln.order.expected_date - today).days,
                "status": goods_status(ln),
                "draft": drafts.get(ln.order_id),
            }
            for ln in goods[:GOODS_ROWS]
        ],
        "goods_more": max(0, len(goods) - GOODS_ROWS),
        "picks": [
            {
                "id": p.pk,
                "number": p.number,
                "order_id": p.order_id,
                "order": p.order.number,
                "customer": p.order.customer.name,
                "lines": p.line_count,
                "delivery": p.order.delivery_date,
                "late": max(0, (today - p.order.delivery_date).days)
                if p.order.delivery_date
                else 0,
                "days": (p.order.delivery_date - today).days if p.order.delivery_date else None,
                "status": p.status,
                "draft": note_drafts.get(p.pk),
            }
            for p in pick_rows
        ],
        "production": production,
        "production_more": max(0, len(mo_waiting) - MO_ROWS),
        "moving": moving[:MOVE_ROWS],
        "moving_more": max(0, len(moving) - MOVE_ROWS),
        "bags": _bags(company, branches, today),
        "groups": _groups(company, branches),
        "batches": batches[:BATCH_ROWS],
        "batches_more": max(0, len(batches) - BATCH_ROWS),
        "notices": [
            {"id": x.pk, "at": x.created_at, "title": x.title, "link": x.link} for x in notices
        ],
    }


class WarehouseDashboardView(APIView):
    """GET companies/<id>/warehouse-dashboard/?store="""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        company = _company(request, pk)
        data = dashboard(request, company, request.query_params)
        data["company_name"] = company.name
        return Response(data)
