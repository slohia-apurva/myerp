"""How much a customer uses MyERP, for the Owner Console (Sidharth, 2026-12-01,
previews mockups/owner-console/2 and 3). Read inside the customer's own
database; nothing here changes it.

"Entries" are submitted entries (vouchers, orders, receipts, invoices, stock
entries), counted on the day they were submitted. A stock transfer has no
submit time, so it counts on its transfer date once it is past draft."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from django.db import connections
from django.db.models import Count, F, Max, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone

from tenancy.context import require_tenant, use_tenant


def _models():
    from buying.models import (
        BillOfEntry,
        DebitNote,
        GoodsReceipt,
        Payment,
        PurchaseInvoice,
        PurchaseOrder,
        PurchaseReturn,
        TdsAdjustment,
    )
    from manufacturing.models import (
        ManufacturingOrder,
        MaterialIssue,
        MaterialReturn,
        ProductionEntry,
    )
    from selling.models import CreditNote, DeliveryNote, PickList, SalesInvoice, SalesOrder
    from stock.models import (
        CustomerStock,
        OpeningStock,
        OwnUse,
        StockAdjustment,
        StockTransfer,
    )

    # (group label, [(model, date field, filter for "submitted")])
    submitted = Q(submitted_at__isnull=False)
    return [
        ("Purchase Orders", [(PurchaseOrder, "submitted_at", submitted)]),
        ("Goods Receipts", [(GoodsReceipt, "submitted_at", submitted)]),
        ("Purchase Invoices", [(PurchaseInvoice, "submitted_at", submitted)]),
        ("Payments", [(Payment, "submitted_at", submitted)]),
        (
            "Sales Orders, Pick Lists, Delivery Notes, Sales Invoices",
            [
                (m, "submitted_at", submitted)
                for m in (SalesOrder, PickList, DeliveryNote, SalesInvoice)
            ],
        ),
        (
            "Returns, Debit and Credit Notes, TDS Adjustments",
            [
                (m, "submitted_at", submitted)
                for m in (PurchaseReturn, DebitNote, CreditNote, TdsAdjustment, BillOfEntry)
            ],
        ),
        (
            "Stock Entries (transfer, receipt, delivery, own use, opening, adjustment)",
            [
                (StockTransfer, "transfer_date", ~Q(status=StockTransfer.DRAFT)),
                (CustomerStock, "submitted_at", submitted),
                (OwnUse, "submitted_at", submitted),
                (OpeningStock, "submitted_at", submitted),
                (StockAdjustment, "submitted_at", submitted),
            ],
        ),
        (
            "Manufacturing Orders, Material Issues, Returns and Production",
            [
                (m, "submitted_at", submitted)
                for m in (ManufacturingOrder, MaterialIssue, MaterialReturn, ProductionEntry)
            ],
        ),
    ]


GST_GROUPS = [
    ("Make e-invoice", ("make_einvoice",)),
    ("Fetch e-invoice and e-way bill", ("get_einvoice", "get_eway")),
    ("e-Invoice and e-Way bill PDFs", ("einvoice_pdf", "eway_pdf")),
    ("Sign in (GSP and portal)", ("gsp_sign_in", "portal_sign_in")),
    (
        "Update, extend, cancel",
        ("update_eway", "update_transporter", "extend_eway", "cancel_eway", "cancel_einvoice"),
    ),
]


def month_start(day: date, back: int = 0) -> date:
    y, m = day.year, day.month - back
    while m < 1:
        y, m = y - 1, m + 12
    return date(y, m, 1)


def _start(day: date) -> datetime:
    return timezone.make_aware(datetime.combine(day, time.min))


def _since(model, field: str, since: date):
    if field.endswith("_at"):
        return Q(**{f"{field}__gte": _start(since)})
    return Q(**{f"{field}__gte": since})


def _entries_since(since: date, company=None) -> list[tuple[str, list[tuple[date, int]]]]:
    """Per group, (day, count) pairs of entries from `since` on."""
    out = []
    for label, parts in _models():
        days: dict[date, int] = {}
        for model, field, done in parts:
            rows = model.objects.filter(done & _since(model, field, since))
            if company is not None:
                rows = rows.filter(company=company)
            rows = rows.annotate(day=TruncDate(field) if field.endswith("_at") else F(field))
            for row in rows.values("day").annotate(n=Count("id")):
                days[row["day"]] = days.get(row["day"], 0) + row["n"]
        out.append((label, sorted(days.items())))
    return out


def _db_size() -> int:
    alias = require_tenant().db_alias
    with connections[alias].cursor() as cursor:
        cursor.execute("SELECT pg_database_size(current_database())")
        return int(cursor.fetchone()[0])


def summary(tenant, today: date | None = None) -> dict:
    """The figures on the Customers list, for one customer."""
    from accounts.models import User
    from core.models import Attachment, Company, GstApiCall

    today = today or timezone.localdate()
    this, last = month_start(today), month_start(today, 1)
    with use_tenant(tenant):
        entries = _entries_since(last)
        users = User.objects.all()
        latest = users.filter(last_login__isnull=False).order_by("-last_login").first()
        files = Attachment.objects.aggregate(size=Sum("size"), n=Count("id"))
        gst = GstApiCall.objects.filter(at__gte=_start(last)).aggregate(
            this=Count("id", filter=Q(at__gte=_start(this))),
            last=Count("id", filter=Q(at__lt=_start(this))),
        )
        return {
            "companies": Company.objects.count(),
            "users": users.count(),
            "active_users": users.filter(is_active=True).count(),
            "signed_in_this_month": users.filter(last_login__gte=_start(this)).count(),
            "last_sign_in": latest.last_login.isoformat() if latest else None,
            "last_sign_in_by": latest.display_name if latest else "",
            "entries_this_month": sum(n for _, days in entries for d, n in days if d >= this),
            "entries_last_month": sum(n for _, days in entries for d, n in days if d < this),
            "database_bytes": _db_size(),
            "attachment_bytes": int(files["size"] or 0),
            "attachments": files["n"],
            "gst_calls_this_month": gst["this"],
            "gst_calls_last_month": gst["last"],
        }


def detail(tenant, today: date | None = None) -> dict:
    """Everything on one customer's page."""
    from accounts.models import User
    from core import modules
    from core.models import Company, GstApiCall

    today = today or timezone.localdate()
    months = [month_start(today, back) for back in (2, 1, 0)]
    first_day = today - timedelta(days=13)
    with use_tenant(tenant):
        entries = _entries_since(min(months[0], first_day))

        def month_of(day: date) -> date:
            return date(day.year, day.month, 1)

        by_month = [
            {
                "label": label,
                "months": [sum(n for d, n in days if month_of(d) == m) for m in months],
            }
            for label, days in entries
        ]
        per_day: dict[date, int] = {}
        for _, days in entries:
            for d, n in days:
                per_day[d] = per_day.get(d, 0) + n
        daily = [
            {
                "date": (first_day + timedelta(days=i)).isoformat(),
                "count": per_day.get(first_day + timedelta(days=i), 0),
            }
            for i in range(14)
        ]
        companies = []
        for company in Company.objects.annotate(n_branches=Count("branches")).order_by("name"):
            mine = _entries_since(months[2], company=company)
            companies.append(
                {
                    "name": company.name,
                    "gstin": company.gstin,
                    "modules": [modules._LABELS.get(c, c) for c in company.modules],
                    "branches": company.n_branches,
                    "entries_this_month": sum(n for _, days in mine for _d, n in days),
                }
            )
        users = [
            {
                "name": u.display_name,
                "email": u.email,
                "roles": ", ".join(r.name for r in u.roles.all()),
                "last_sign_in": u.last_login.isoformat() if u.last_login else None,
                "is_active": u.is_active,
            }
            for u in User.objects.prefetch_related("roles").order_by(
                "-is_active", "full_name", "email"
            )
        ]
        calls = (
            GstApiCall.objects.filter(at__gte=_start(months[0]))
            .annotate(month=TruncMonth("at"))
            .values("kind", "month")
            .annotate(n=Count("id"))
        )
        counts: dict[tuple[str, date], int] = {}
        for row in calls:
            m = (
                timezone.localtime(row["month"]).date()
                if isinstance(row["month"], datetime)
                else row["month"]
            )
            key = (row["kind"], date(m.year, m.month, 1))
            counts[key] = counts.get(key, 0) + row["n"]
        gst = [
            {"label": label, "months": [sum(counts.get((k, m), 0) for k in kinds) for m in months]}
            for label, kinds in GST_GROUPS
        ]
        last_login = User.objects.aggregate(at=Max("last_login"))["at"]
    return {
        "months": [m.isoformat() for m in months],
        "daily": daily,
        "entries_by_month": by_month,
        "companies": companies,
        "users": users,
        "gst_by_month": gst,
        "last_sign_in": last_login.isoformat() if last_login else None,
    }
