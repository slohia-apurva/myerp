"""The Owner's home page (Sidharth, 2026-12-09, preview mockups/role-dashboards/3): the
whole business on one page, with everyone's data. "This Company" or "All Group
Companies" (every company the Owner may see, added up).

Six figures (sold and bought this month, what customers owe and what we owe, stock
value, cash and bank), each department today (Sales, Purchase, Warehouse,
Manufacturing), what needs the Owner's attention (with the setup warnings of the old
"Overview"), sales and purchases by month, money owed by age, this month by item
group, the top customers and suppliers, and the people who made entries this month.
Every figure is read from the same place as its own report.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from buying import payables
from buying import purchase_dashboard as pd
from buying import purchase_mis as mis
from buying.cash_outflow import msme_parties
from buying.models import GoodsReceipt, PurchaseInvoice, PurchaseOrder
from core.api import Signed
from core.api import _company as _visible_company
from core.companies import visible_companies
from core.models import (
    Certificate,
    Company,
    Item,
    Ledger,
    LedgerGroup,
    PartyVerification,
)
from posting.models import GLEntry, StockMove, StockRevaluation
from selling import receivables as ar
from selling import sales_dashboard as sd
from selling.models import (
    CreditNote,
    DeliveryNote,
    PickList,
    SalesInvoice,
    SalesOrder,
)

ZERO = Decimal("0")
LATE_DAYS = 60  # "n customers over 60 days"
RENEW_DAYS = 90
TOP_ROWS = 5
_money = sd._money


def _companies(request, company, params) -> list[Company]:
    scope = params.get("scope", "company")
    if scope == "company":
        return [company]
    if scope != "group":
        raise ValidationError({"scope": ["Pick This Company or All Group Companies."]})
    return list(visible_companies(request.user).order_by("name"))


def _month_sales(company, start, end) -> tuple[Decimal, Decimal]:
    """Taxable value sold less credit notes, and its cost, in the dates."""
    inv = SalesInvoice.objects.filter(
        company=company, status=SalesInvoice.SUBMITTED, invoice_date__range=(start, end)
    ).aggregate(v=Sum("taxable_total"), c=Sum("cost_total"))
    back = CreditNote.objects.filter(
        company=company, status=CreditNote.SUBMITTED, note_date__range=(start, end)
    ).aggregate(v=Sum("taxable_total"), c=Sum("cost_total"))
    return (
        (inv["v"] or ZERO) - (back["v"] or ZERO),
        (inv["c"] or ZERO) - (back["c"] or ZERO),
    )


def _month_bought(company, start, end) -> Decimal:
    got = mis._purchases(company, start, end, None)["months"]
    return sum((v["bills"] - v["notes"] for v in got.values()), ZERO)


def _stock_value(company, today) -> Decimal:
    moves = StockMove.objects.filter(company=company, date__lte=today, valued=True)
    revals = StockRevaluation.objects.filter(company=company, date__lte=today)
    return (moves.aggregate(v=Sum("value"))["v"] or ZERO) + (
        revals.aggregate(v=Sum("value"))["v"] or ZERO
    )


def _cash(company, today) -> Decimal:
    groups: set[int] = set()
    for g in LedgerGroup.objects.filter(
        company=company, code__in=["cash_in_hand", "bank_accounts"]
    ):
        groups |= g.descendant_ids() | {g.pk}
    ledgers = list(Ledger.objects.filter(company=company, group_id__in=groups))
    moved = GLEntry.objects.filter(company=company, date__lte=today, ledger__in=ledgers).aggregate(
        d=Sum("debit"), c=Sum("credit")
    )
    return (
        sum((x.opening_signed for x in ledgers), ZERO) + (moved["d"] or ZERO) - (moved["c"] or ZERO)
    )


def _receivables(company, today) -> list:
    if "sales" not in company.modules:
        return []
    a = ar.Asked(
        as_on=today,
        by_bill=False,
        branch=None,
        salesman=None,
        customer=None,
        overdue=False,
        over_limit=False,
    )
    return ar.open_bills(company, a)


def _payables(company, today) -> list:
    if "purchase" not in company.modules:
        return []
    return payables.open_bills(company, today)


class _Fake:
    """An Owner's request for the department pages (everyone's data)."""

    def __init__(self, user):
        self.user = user


def _departments(request, company, today) -> dict:
    """Each department's counts today, everyone's."""
    out: dict = {}
    if "sales" in company.modules:
        f = sd.dashboard(_Fake(request.user), company, {})["figures"]
        out["sales"] = {
            "today": f["today_orders"],
            "to_bill": f["not_billed_notes"],
            "late": f["late_orders"],
            "waiting": f["waiting_orders"],
        }
    if "purchase" in company.modules:
        d = pd.dashboard(_Fake(request.user), company, {})
        f = d["figures"]
        out["purchase"] = {
            "today": f["today_lines"],
            "receipts": f["receipts"],
            "recover": f["recover_lines"],
            "late": f["late_orders"],
        }
    if "stock" in company.modules or "sales" in company.modules:
        from stock.models import StockTransfer

        out["warehouse"] = {
            "picks": PickList.objects.filter(company=company, status=PickList.OPEN).count(),
            "despatch": PickList.objects.filter(company=company, status=PickList.PICKED).count(),
            "transfers": StockTransfer.objects.filter(
                company=company, status=StockTransfer.IN_TRANSIT
            ).count(),
            "receipts": GoodsReceipt.objects.filter(
                company=company, status=GoodsReceipt.DRAFT
            ).count(),
            "notes": DeliveryNote.objects.filter(
                company=company, status=DeliveryNote.DRAFT
            ).count(),
        }
    if "production" in company.modules:
        from manufacturing.models import ManufacturingOrder as MO

        live = MO.objects.filter(company=company, status__in=MO.OPEN)
        out["manufacturing"] = {
            "open": live.count(),
            "drafts": MO.objects.filter(company=company, status=MO.DRAFT).count(),
            "late": live.filter(due_date__lt=today).count(),
        }
    return out


def _add(a: dict, b: dict) -> dict:
    for k, v in b.items():
        if isinstance(v, dict):
            _add(a.setdefault(k, {}), v)
        else:
            a[k] = a.get(k, 0) + v
    return a


def _attention(company, today, bills_in) -> dict:
    """Counts for the Owner, for one company."""
    soon = today + datetime.timedelta(days=RENEW_DAYS)
    gst = {"bills": 0}
    if "purchase" in company.modules:
        bills = mis._purchases(company, mis.fy_start(today), today, None)
        gst = mis._gst(company, bills["bills_qs"], today)["missing"]
    opening = sum((x.opening_signed for x in Ledger.objects.filter(company=company)), ZERO)
    return {
        "hold": SalesOrder.objects.filter(company=company, status=SalesOrder.ON_HOLD).count()
        if "sales" in company.modules
        else 0,
        "certificates": Certificate.objects.filter(
            company=company, valid_until__isnull=False, valid_until__lte=soon
        ).count(),
        "gstr2b": gst["bills"],
        "overdue_long": len(
            {b.supplier.pk for b in bills_in if b.balance > 0 and b.late > LATE_DAYS}
        ),
        "opening": 1 if opening != 0 else 0,
        # Pending Despatch (Sidharth, 2026-12-15): picked pick lists not yet sent.
        "despatch": PickList.objects.filter(company=company, status=PickList.PICKED).count()
        if "sales" in company.modules
        else 0,
    }


def _people(companies, start, today) -> list[dict]:
    """Who made entries this month (submitted), and the value of their invoices."""
    counts: dict[int, int] = defaultdict(int)
    value: dict[int, Decimal] = defaultdict(lambda: ZERO)
    since = timezone.make_aware(datetime.datetime.combine(start, datetime.time()))
    for model in (
        SalesOrder,
        DeliveryNote,
        SalesInvoice,
        PurchaseOrder,
        GoodsReceipt,
        PurchaseInvoice,
    ):
        rows = (
            model.objects.filter(company__in=companies, submitted_at__gte=since)
            .exclude(submitted_by__isnull=True)
            .values("submitted_by")
            .annotate(n=Count("pk"))
        )
        for r in rows:
            counts[r["submitted_by"]] += r["n"]
    for model in (SalesInvoice, PurchaseInvoice):
        rows = (
            model.objects.filter(
                company__in=companies, submitted_at__gte=since, status=model.SUBMITTED
            )
            .exclude(submitted_by__isnull=True)
            .values("submitted_by")
            .annotate(v=Sum("taxable_total"))
        )
        for r in rows:
            value[r["submitted_by"]] += r["v"] or ZERO
    users = User.objects.prefetch_related("roles").in_bulk(list(counts))
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], users[kv[0]].display_name.lower()))
    return [
        {
            "id": uid,
            "name": users[uid].display_name,
            "roles": ", ".join(r.name for r in users[uid].roles.all()),
            "entries": n,
            "value": _money(value.get(uid, ZERO)),
        }
        for uid, n in ranked[:TOP_ROWS]
    ]


def dashboard(request, company, params) -> dict:
    today = timezone.localdate()
    companies = _companies(request, company, params)
    month = today.replace(day=1)
    last = (month - datetime.timedelta(days=1)).replace(day=1)
    last_end = month - datetime.timedelta(days=1)
    months = sd._months(today)
    try:
        year_ago = today.replace(year=today.year - 1)
    except ValueError:  # 29 February
        year_ago = today.replace(year=today.year - 1, day=28)

    f = defaultdict(lambda: ZERO)
    counts: dict = {}
    sales_m = defaultdict(lambda: ZERO)
    bought_m = defaultdict(lambda: ZERO)
    ages_in = [ZERO] * 5
    ages_out = [ZERO] * 5
    groups: dict[str, Decimal] = defaultdict(lambda: ZERO)
    customers: dict[tuple, dict] = {}
    suppliers: dict[str, dict] = {}
    departments: dict = {}
    late_customers: set = set()
    msme = 0
    msme_ids = msme_parties()
    for c in companies:
        sold, cost = _month_sales(c, month, today)
        f["sold"] += sold
        f["cost"] += cost
        f["sold_last"] += _month_sales(c, last, last_end)[0]
        f["sold_last_year"] += _month_sales(c, month.replace(year=month.year - 1), year_ago)[0]
        if "purchase" in c.modules:
            f["bought"] += _month_bought(c, month, today)
            f["bought_last"] += _month_bought(c, last, last_end)
        f["stock"] += _stock_value(c, today)
        f["cash"] += _cash(c, today)
        bills_in = _receivables(c, today)
        for b in bills_in:
            f["owed_in"] += b.balance
            f["overdue_in"] += b.overdue
            if b.balance > 0 and b.late > LATE_DAYS:
                late_customers.add((c.pk, b.supplier.pk))
            for i in range(5):
                ages_in[i] += b.buckets[i]
        bills_out = _payables(c, today)
        msme_late = set()
        for b in bills_out:
            f["owed_out"] += b.balance
            f["overdue_out"] += b.overdue
            for i in range(5):
                ages_out[i] += b.buckets[i]
            if b.late and b.balance > 0 and b.supplier.party_id in msme_ids:
                msme_late.add(b.supplier.pk)
        msme += len(msme_late)
        for m in months:
            end = min(sd._month_end(m), today)
            sales_m[m] += _month_sales(c, m, end)[0]
            if "purchase" in c.modules:
                bought_m[m] += _month_bought(c, m, end)
        invoices = SalesInvoice.objects.filter(company=c, status=SalesInvoice.SUBMITTED)
        for g in sd._groups(invoices, month, today):
            groups[g["name"]] += Decimal(g["value"])
        overdue_of: dict[int, Decimal] = defaultdict(lambda: ZERO)
        for b in bills_in:
            if b.balance > 0 and b.late > 0:
                overdue_of[b.supplier.pk] += b.overdue
        for row in (
            invoices.filter(invoice_date__range=(month, today))
            .values("customer_id", "customer__name", "customer__salesman__name")
            .annotate(v=Sum("taxable_total"))
        ):
            key = row["customer__name"].lower()
            got = customers.setdefault(
                key,
                {
                    "name": row["customer__name"],
                    "value": ZERO,
                    "overdue": ZERO,
                    "salesman": row["customer__salesman__name"] or "",
                },
            )
            got["value"] += row["v"] or ZERO
            got["overdue"] += overdue_of.get(row["customer_id"], ZERO)
        if "purchase" in c.modules:
            for s in pd._suppliers(c, None, today):
                got = suppliers.setdefault(s["name"].lower(), {**s, "value": ZERO})
                got["value"] += Decimal(s["value"])
        _add(departments, _departments(request, c, today))
        _add(counts, _attention(c, today, bills_in))

    # Tenant-wide: parties and items are shared by every company.
    counts["parties"] = PartyVerification.objects.filter(
        status__in=[PartyVerification.ON_HOLD, PartyVerification.TO_CALL]
    ).count()
    counts["no_brand"] = Item.objects.filter(is_active=True, brand__isnull=True).count()
    counts["overdue_customers"] = len(late_customers)

    total_groups = sum(groups.values(), ZERO)
    ranked = sorted(((k, v) for k, v in groups.items() if v > 0), key=lambda kv: -kv[1])
    slices = ranked[: sd.GROUP_SLICES]
    rest = sum((v for _, v in ranked[sd.GROUP_SLICES :]), ZERO)
    if rest:
        slices.append(("Others", rest))
    top_c = sorted(customers.values(), key=lambda r: -r["value"])[:TOP_ROWS]
    top_s = sorted(suppliers.values(), key=lambda r: -r["value"])[:TOP_ROWS]
    one = companies[0] if len(companies) == 1 else None
    return {
        "today": today,
        "scope": "company" if one else "group",
        "companies": len(companies),
        "modules": sorted({m for c in companies for m in c.modules}),
        "figures": {
            "sold": _money(f["sold"]),
            "sold_last": _money(f["sold_last"]),
            "sold_last_year": _money(f["sold_last_year"]),
            "last_month": f"{last:%b}",
            "bought": _money(f["bought"]),
            "bought_last": _money(f["bought_last"]),
            "owed_in": _money(f["owed_in"]),
            "overdue_in": _money(f["overdue_in"]),
            "overdue_customers": len(late_customers),
            "owed_out": _money(f["owed_out"]),
            "overdue_out": _money(f["overdue_out"]),
            "msme": msme,
            "stock": _money(f["stock"]),
            "cash": _money(f["cash"]),
        },
        "departments": departments,
        "attention": counts,
        "months": [
            {
                "short": f"{m:%b}",
                "sold": _money(sales_m[m]),
                "bought": _money(bought_m[m]),
                "part": m == month,
            }
            for m in months
        ],
        "ages": {
            "labels": payables.DUE_LABELS,
            "in": [_money(v) for v in ages_in],
            "out": [_money(v) for v in ages_out],
        },
        "groups": [
            {
                "name": k,
                "value": _money(v),
                "share": int((v * 100 / total_groups).quantize(Decimal("1"))),
            }
            for k, v in slices
        ],
        "margin": str(((f["sold"] - f["cost"]) * 100 / f["sold"]).quantize(Decimal("0.1")))
        if f["sold"] > 0
        else None,
        "customers": [
            {
                "name": r["name"],
                "value": _money(r["value"]),
                "overdue": _money(r["overdue"]),
                "salesman": r["salesman"],
            }
            for r in top_c
        ],
        "suppliers": [
            {
                "name": r["name"],
                "value": _money(r["value"]),
                "on_time": r["on_time"],
                "grade": r["grade"],
            }
            for r in top_s
        ],
        "people": _people(companies, month, today),
    }


class OwnerDashboardView(APIView):
    """GET companies/<id>/owner-dashboard/?scope=company|group (Owners only)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        if not request.user.is_owner:
            raise PermissionDenied("Only an Owner sees this page.")
        company = _visible_company(request, pk)
        data = dashboard(request, company, request.query_params)
        data["company_name"] = company.name
        return Response(data)
