"""Reports › Purchase › Supplier-wise › Supplier Complaints (Sidharth, 2026-12-06,
preview mockups/supplier-complaints/3 v2): the complaints raised in a period
(sent, not drafts), shown by supplier, complaint type, item, item group or
month, with how many, how many still open, the value affected (before GST), what
was recovered and how long they took to settle. By supplier and by month the
bills of the period are counted too, to give complaints as a share of bills.

Complaint types are typed, so they are put together ignoring capitals and
extra spaces, under the spelling used most. By item and item group a
complaint's value is its lines' values, and what was recovered is shared out
in the same proportion.
"""

from __future__ import annotations

import datetime
from collections import Counter, defaultdict
from decimal import Decimal

from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.api import VIEW, _check, _company
from buying.models import PurchaseInvoice, SupplierComplaint
from core.api import Signed

C = SupplierComplaint
ZERO = Decimal("0")
OPEN = (C.SENT, C.REPLIED)
BY = {
    "supplier": "Supplier",
    "type": "Complaint Type",
    "item": "Item",
    "group": "Item Group",
    "month": "Month",
}
_money = ia._money
_day = ia._day


def type_key(text: str) -> str:
    return " ".join((text or "").split()).lower()


def complaints(company, start, end, params):
    rows = (
        C.objects.filter(company=company, complaint_date__range=(start, end))
        .exclude(status=C.DRAFT)
        .select_related("supplier")
        .prefetch_related("lines__item__item_group")
    )
    if (s := str(params.get("supplier", ""))).isdigit():
        rows = rows.filter(supplier_id=int(s))
    wanted = type_key(params.get("type", ""))
    out = list(rows.order_by("complaint_date", "pk"))
    if wanted:
        out = [c for c in out if type_key(c.complaint_type) == wanted]
    return out


def bills(company, start, end, params) -> dict:
    """The bills of the period: per supplier, per month and in all."""
    rows = PurchaseInvoice.objects.filter(
        company=company, status=PurchaseInvoice.SUBMITTED, bill_date__range=(start, end)
    ).exclude(kind=PurchaseInvoice.SUPPLEMENTARY)
    if (s := str(params.get("supplier", ""))).isdigit():
        rows = rows.filter(supplier_id=int(s))
    by_supplier: Counter = Counter()
    by_month: Counter = Counter()
    value: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for sid, day, taxable in rows.values_list("supplier_id", "bill_date", "taxable_total"):
        by_supplier[sid] += 1
        by_month[day.strftime("%Y-%m")] += 1
        value[sid] += taxable
    return {
        "supplier": by_supplier,
        "month": by_month,
        "all": sum(by_supplier.values()),
        "value": value,
    }


def _settle_days(c) -> int | None:
    if c.resolved_at is None:
        return None
    return max(0, (timezone.localtime(c.resolved_at).date() - c.complaint_date).days)


def _parts(c, by: str, labels: dict) -> list[tuple[str, str, Decimal]]:
    """(key, label, share of the complaint 0-1) for each group the complaint falls in."""
    if by == "supplier":
        return [(f"s{c.supplier_id}", c.supplier.name, Decimal(1))]
    if by == "type":
        return [(type_key(c.complaint_type), labels[type_key(c.complaint_type)], Decimal(1))]
    if by == "month":
        return [
            (c.complaint_date.strftime("%Y-%m"), c.complaint_date.strftime("%b %Y"), Decimal(1))
        ]
    lines = list(c.lines.all())
    total = sum((ln.value for ln in lines), ZERO)
    got: dict[str, list] = {}
    for ln in lines:
        if by == "item":
            key, label = f"i{ln.item_id}", ln.item.name
        else:
            g = ln.item.item_group
            key, label = (f"g{g.pk}", g.name) if g else ("g0", "(No group)")
        share = ln.value / total if total else Decimal(1) / len(lines)
        if key in got:
            got[key][2] += share
        else:
            got[key] = [key, label, share]
    return [tuple(x) for x in got.values()] or [("none", "(No lines)", Decimal(1))]


def analysis(company, params) -> dict:
    today = timezone.localdate()
    start = _day(params, "from") or datetime.date(
        today.year if today.month >= 4 else today.year - 1, 4, 1
    )
    end = _day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    by = params.get("by", "supplier") or "supplier"
    if by not in BY:
        raise ValidationError({"by": ["Pick supplier, type, item, group or month."]})
    found = complaints(company, start, end, params)
    billed = bills(company, start, end, params)
    # The spelling used most for each type.
    spellings: dict[str, Counter] = defaultdict(Counter)
    for c in found:
        spellings[type_key(c.complaint_type)][" ".join(c.complaint_type.split())] += 1
    labels = {k: v.most_common(1)[0][0] for k, v in spellings.items()}
    groups: dict[str, dict] = {}
    for c in found:
        days = _settle_days(c)
        late = c.status in OPEN and c.reply_by is not None and c.reply_by < today
        for key, label, share in _parts(c, by, labels):
            g = groups.get(key)
            if g is None:
                g = groups[key] = {
                    "key": key,
                    "label": label,
                    "id": None,
                    "complaints": 0,
                    "open": 0,
                    "late": 0,
                    "value": ZERO,
                    "recovered": ZERO,
                    "days": [],
                    "last": None,
                    "kinds": Counter(),
                }
            if by == "supplier":
                g["id"] = c.supplier_id
            elif by in ("item", "group") and key[1:].isdigit():
                g["id"] = int(key[1:])
            g["complaints"] += 1
            g["open"] += c.status in OPEN
            g["late"] += late
            if by in ("item", "group"):
                g["value"] += sum((ln.value for ln in c.lines.all() if _in(ln, by, key)), ZERO)
            else:
                g["value"] += c.value_affected
            g["recovered"] += (c.amount_recovered * share).quantize(Decimal("0.01"))
            if days is not None:
                g["days"].append(days)
            g["last"] = max(g["last"] or c.complaint_date, c.complaint_date)
            if by == "type":
                g["kinds"][c.supplier.name] += 1
            else:
                g["kinds"][labels[type_key(c.complaint_type)]] += 1
    rows = []
    for g in groups.values():
        n_bills = None
        if by == "supplier":
            n_bills = billed["supplier"].get(g["id"], 0)
        elif by == "month":
            n_bills = billed["month"].get(g["key"], 0)
        main, times = g["kinds"].most_common(1)[0] if g["kinds"] else ("", 0)
        rows.append(
            {
                "key": g["key"],
                "id": g["id"],
                "label": g["label"],
                "bills": n_bills,
                "complaints": g["complaints"],
                "pct": _pct(g["complaints"], n_bills),
                "main": f"{main} ({times})" if main else "",
                "open": g["open"],
                "late": g["late"],
                "value": _money(g["value"]),
                "recovered": _money(g["recovered"]),
                "avg_days": _avg(g["days"]),
                "last": g["last"],
            }
        )
    if by == "month":
        rows.sort(key=lambda r: r["key"])
    else:
        rows.sort(key=lambda r: (-r["complaints"], -Decimal(r["value"]), r["label"].lower()))
    value = sum((c.value_affected for c in found), ZERO)
    recovered = sum((c.amount_recovered for c in found), ZERO)
    settled = [d for c in found if (d := _settle_days(c)) is not None]
    return {
        "company_name": company.name,
        "from": start,
        "to": end,
        "by": by,
        "by_label": BY[by],
        "has_bills": by in ("supplier", "month"),
        "main_label": "Main Supplier" if by == "type" else "Main Type",
        "summary": {
            "complaints": len(found),
            "bills": billed["all"],
            "pct": _pct(len(found), billed["all"]),
            "open": sum(c.status in OPEN for c in found),
            "late": sum(
                c.status in OPEN and c.reply_by is not None and c.reply_by < today for c in found
            ),
            "value": _money(value),
            "recovered": _money(recovered),
            "recovered_pct": _pct(recovered, value),
            "avg_days": _avg(settled),
        },
        "rows": rows,
        "types": sorted(labels.values(), key=str.lower),
        "suppliers": _suppliers(company),
    }


def _in(line, by: str, key: str) -> bool:
    if by == "item":
        return key == f"i{line.item_id}"
    g = line.item.item_group
    return key == (f"g{g.pk}" if g else "g0")


def _pct(part, whole) -> str | None:
    if not whole:
        return None
    return f"{(Decimal(part) * 100 / Decimal(whole)).quantize(Decimal('0.1'))}"


def _avg(days: list[int]) -> str | None:
    if not days:
        return None
    return f"{(Decimal(sum(days)) / len(days)).quantize(Decimal('0.1'))}"


def _suppliers(company) -> list[dict]:
    from core.models import Ledger

    used = C.objects.filter(company=company).exclude(status=C.DRAFT).values("supplier_id")
    return [
        {"id": s.pk, "name": s.name} for s in Ledger.objects.filter(pk__in=used).order_by("name")
    ]


class ComplaintAnalysisView(APIView):
    """GET companies/<id>/supplier-complaints-analysis/?from=&to=&by=supplier|type|item|
    group|month&type=&supplier="""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        return Response(analysis(company, request.query_params))


def per_supplier(company, start, end) -> dict[int, dict]:
    """For Supplier Performance: per supplier, the complaints raised in the period
    that count against them (all but "Explanation Accepted"), their value, and
    that value as a share (%) of the supplier's bills (before GST) in the period."""
    found = (
        C.objects.filter(company=company, complaint_date__range=(start, end))
        .exclude(status=C.DRAFT)
        .exclude(outcome="explanation")
    )
    out: dict[int, dict] = {}
    for sid, value in found.values_list("supplier_id", "value_affected"):
        s = out.setdefault(sid, {"count": 0, "value": ZERO})
        s["count"] += 1
        s["value"] += value
    if not out:
        return out
    billed = bills(company, start, end, {})["value"]
    for sid, s in out.items():
        whole = billed.get(sid, ZERO)
        s["billed"] = whole
        s["pct"] = (s["value"] * 100 / whole).quantize(Decimal("0.01")) if whole else None
    return out
