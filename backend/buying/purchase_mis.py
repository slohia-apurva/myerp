"""Reports › Purchase › MIS › Purchase MIS (Sidharth, 2026-12-06, preview
mockups/purchase-mis/1).

One page for a period, against the same days last year (or the period before, or
nothing), for one branch, the company, or every company of the group:

* six figures: net purchases (bills less debit notes, before GST), bills,
  GST input and how much of it GSTR-2B shows, payables and what is overdue,
  goods still on order, and what bills charged above the order rate;
* purchases by month against the comparison, by item group, the top ten
  suppliers and items, payables by age, GST input by month, supplier grades;
* a Watch list and a month-by-month table.

Every figure comes from the same place as its own report: Purchase Register
(bills and debit notes), Item-wise Purchase Analysis, Supplier-wise Purchase
Summary, Accounts Payable, GSTR-2B Reconciliation, Rate Variance, Supplier
Performance, Goods Due and Reorder.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import F
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying import payables, supplier_summary
from buying import rate_variance as rv
from buying import supplier_performance as sp
from buying.api import VIEW, _check, _company, _letterhead
from buying.models import (
    DebitNote,
    GoodsReceipt,
    GoodsReceiptLine,
    Gstr2bLine,
    PurchaseInvoice,
    PurchaseOrder,
    PurchaseOrderLine,
)
from core import print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.companies import visible_companies
from core.models import Ledger, PartyDocument

ZERO = Decimal("0")
COMPARES = {"last_year", "previous", "none"}
MSME_DAYS = 45
NOT_BILLED_DAYS = 15
TOP = 10
GROUP_SLICES = 5  # item groups shown in the pie; the rest is "Others"
AGES = ["Not Due", "1-30", "31-60", "61-90", "Over 90"]
_money = ia._money
_dmy = ia._dmy


def _n(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _pct(part: Decimal, whole: Decimal) -> str | None:
    return str((part * 100 / whole).quantize(Decimal("0.1"))) if whole else None


def fy_start(day: datetime.date) -> datetime.date:
    return datetime.date(day.year if day.month >= 4 else day.year - 1, 4, 1)


def months(start: datetime.date, end: datetime.date) -> list[datetime.date]:
    out, m = [], start.replace(day=1)
    while m <= end:
        out.append(m)
        m = (m + datetime.timedelta(days=32)).replace(day=1)
    return out


def _back(d: datetime.date) -> datetime.date:
    try:
        return d.replace(year=d.year - 1)
    except ValueError:  # 29 February
        return d.replace(year=d.year - 1, day=28)


def _span(start, end, how):
    if how == "none":
        return None
    if how == "last_year":
        return _back(start), _back(end)
    days = (end - start).days + 1
    return start - datetime.timedelta(days=days), start - datetime.timedelta(days=1)


def _shift(m: datetime.date, start, span) -> datetime.date:
    """The comparison month that lines up with month `m` of the period."""
    k = (m.year - start.year) * 12 + m.month - start.month
    base = span[0].replace(day=1)
    y, mo = divmod(base.month - 1 + k, 12)
    return datetime.date(base.year + y, mo + 1, 1)


# One company ------------------------------------------------------------------------------


def _purchases(company, start, end, branch) -> dict:
    """Bills and debit notes in the dates, before GST, by month."""
    bills = PurchaseInvoice.objects.filter(
        company=company,
        status=PurchaseInvoice.SUBMITTED,
        posting_date__gte=start,
        posting_date__lte=end,
    )
    notes = DebitNote.objects.filter(
        company=company, status=DebitNote.SUBMITTED, note_date__gte=start, note_date__lte=end
    )
    if branch:
        bills = bills.filter(branch_id=branch)
        notes = notes.filter(branch_id=branch)
    by_month: dict = defaultdict(lambda: {"bills": ZERO, "notes": ZERO, "count": 0, "gst": ZERO})
    suppliers = set()
    for day, taxable, sup in bills.values_list("posting_date", "taxable_total", "supplier_id"):
        m = by_month[day.replace(day=1)]
        m["bills"] += taxable
        m["count"] += 1
        suppliers.add(sup)
    for day, taxable in notes.values_list("note_date", "taxable_total"):
        by_month[day.replace(day=1)]["notes"] += taxable
    return {"months": by_month, "suppliers": suppliers, "bills_qs": bills}


def _two_b_out(day: datetime.date, end: datetime.date) -> bool:
    """A month's GSTR-2B comes out on the 14th of the next month."""
    nxt = (day.replace(day=1) + datetime.timedelta(days=32)).replace(day=14)
    return nxt <= end


def _gst(company, bills, end) -> dict:
    """GST input on the bills by month, and how much of it a GSTR-2B shows. Reverse
    charge bills are left out: the supplier files nothing for them. A bill whose
    month's GSTR-2B is not out yet is "awaited", not missing."""
    rows = list(
        bills.filter(reverse_charge=False)
        .exclude(cgst_total=0, sgst_total=0, igst_total=0)
        .annotate(gst=F("cgst_total") + F("sgst_total") + F("igst_total"))
        .values_list("id", "posting_date", "gst")
    )
    found = set(
        Gstr2bLine.objects.filter(
            ret__company=company, invoice_id__in=[r[0] for r in rows]
        ).values_list("invoice_id", flat=True)
    )
    out: dict = defaultdict(lambda: {"in": ZERO, "out": ZERO, "awaited": ZERO})
    missing = {"bills": 0, "gst": ZERO, "oldest": None}
    for pk, day, gst in rows:
        m = out[day.replace(day=1)]
        if pk in found:
            m["in"] += gst
        elif not _two_b_out(day, end):
            m["awaited"] += gst
        else:
            m["out"] += gst
            missing["bills"] += 1
            missing["gst"] += gst
            missing["oldest"] = min(missing["oldest"] or day, day)
    return {"months": out, "missing": missing}


def _payables(company, end, branch, msme) -> dict:
    ages = [ZERO] * 5
    late = {"bills": 0, "amount": ZERO, "names": defaultdict(lambda: [0, ZERO])}
    for b in payables.open_bills(company, end, branch=branch):
        for k, v in enumerate(b.buckets):
            ages[k] += v
        s = b.supplier
        if s.party_id in msme and b.balance > 0 and (end - b.bill_date).days > MSME_DAYS:
            late["bills"] += 1
            late["amount"] += b.balance
            late["names"][s.name][0] += 1
            late["names"][s.name][1] += b.balance
    return {"ages": ages, "msme": late}


def _orders(company, end, branch) -> dict:
    lines = PurchaseOrderLine.objects.filter(
        order__company=company,
        order__status__in=PurchaseOrder.OPEN,
        order__currency="INR",
        closed_at__isnull=True,
        qty__gt=F("received_qty"),
    ).select_related("order")
    if branch:
        lines = lines.filter(order__branch_id=branch)
    value, orders, late = ZERO, set(), set()
    for ol in lines:
        gross = ol.taxable + ol.cgst + ol.sgst + ol.igst
        value += (ol.qty - ol.received_qty) * gross / ol.qty
        orders.add(ol.order_id)
        if ol.order.expected_date and ol.order.expected_date < end:
            late.add(ol.order_id)
    return {"value": value, "orders": len(orders), "late": len(late)}


def _not_billed(company, end, branch) -> dict:
    rows = GoodsReceiptLine.objects.filter(
        receipt__company=company,
        receipt__status=GoodsReceipt.SUBMITTED,
        receipt__receipt_date__lt=end - datetime.timedelta(days=NOT_BILLED_DAYS),
        accepted_qty__gt=F("billed_qty") + F("returned_qty"),
    ).select_related("order_line")
    if branch:
        rows = rows.filter(receipt__branch_id=branch)
    receipts, value = set(), ZERO
    for rl in rows:
        ol = rl.order_line
        gross = (ol.taxable + ol.cgst + ol.sgst + ol.igst) / ol.qty if ol.qty else ZERO
        value += (rl.accepted_qty - rl.billed_qty - rl.returned_qty) * gross
        receipts.add(rl.receipt_id)
    return {"receipts": len(receipts), "value": value}


def company_figures(company, start, end, span, branch, msme) -> dict:
    params = {"from": start.isoformat(), "to": end.isoformat(), "by": "item"}
    params["compare"] = "previous"
    if branch:
        params["branch"] = str(branch)
    now = _purchases(company, start, end, branch)
    before = _purchases(company, *span, branch) if span else None
    items = ia.analysis(company, params)
    item_watch = ia.summary(items)
    sups = defaultdict(lambda: ZERO)
    for pk, f in supplier_summary.figures(
        company, start, end, {"branch": str(branch) if branch else ""}
    ).items():
        sups[pk] += f["taxable"] - f["notes"]
    names = dict(Ledger.objects.filter(pk__in=list(sups)).values_list("pk", "name"))
    variance = rv.summary(
        rv.variance_data(company, {**params, "compare": "order", "show": "all", "by": "line"})
    )
    perf = sp.performance_data(
        company,
        {
            "from": (end - datetime.timedelta(days=89)).isoformat(),
            "to": end.isoformat(),
            "compare": "none",
            **({"branch": str(branch)} if branch else {}),
        },
    )
    grades = defaultdict(int)
    for s in perf["rated"]:
        if s["score"] is not None:
            grades[sp.grade(s["score"])] += 1
    return {
        "now": now["months"],
        "before": before["months"] if before else {},
        "suppliers": now["suppliers"],
        "gst": _gst(company, now["bills_qs"], end),
        "items": [(g["name"], g["value"], g["supplier_count"]) for g in items["every"]],
        "groups": [(x["group"], Decimal(x["value"])) for x in item_watch["by_group"]],
        "item_count": len(items["every"]),
        "rate_watch": [w for w in item_watch["watch"] if w["kind"] == "up"],
        "single": item_watch["single_supplier"],
        "top_supplier_items": [
            g for g in items["every"] if g["supplier_count"] == 1 and g["value"] > 0
        ],
        "supplier_values": {names.get(pk, ""): v for pk, v in sups.items()},
        "payables": _payables(company, end, branch, msme),
        "orders": _orders(company, end, branch),
        "variance": variance,
        "grades": grades,
        "grade_c_names": [s["name"] for s in perf["rated"] if sp.grade(s["score"]) == "C"],
        "not_billed": _not_billed(company, end, branch),
    }


# The whole page ---------------------------------------------------------------------------


def mis_data(request, company, params) -> dict:
    today = timezone.localdate()
    end = ia._day(params, "to") or today
    start = ia._day(params, "from") or fy_start(end)
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    how = params.get("compare", "last_year") or "last_year"
    from buying import purchase_mis_years as py

    if how not in COMPARES and how not in py.YEARS:
        allowed = sorted(COMPARES | set(py.YEARS))
        raise ValidationError({"compare": [f"Pick one of {', '.join(allowed)}."]})
    span = None if how in py.YEARS else _span(start, end, how)
    group = params.get("group_companies") == "1"
    branch = None
    if not group and (b := params.get("branch", "")):
        if not b.isdigit() or not company.branches.filter(pk=int(b)).exists():
            raise ValidationError({"branch": ["Pick a branch of this company."]})
        branch = int(b)
    companies = [company]
    if group:
        companies = [
            c for c in visible_companies(request.user).order_by("name") if "purchase" in c.modules
        ]
    msme = set(
        PartyDocument.objects.filter(kind="udyam", is_active=True).values_list(
            "party_id", flat=True
        )
    )
    base = {"start": start, "end": end, "how": how, "group": group, "companies": companies}
    if how in py.YEARS:  # Last 2 to 5 years (Sidharth, 2026-12-07)
        return {**base, "years": py.years_summary(companies, start, end, py.YEARS[how], branch)}
    figs = [company_figures(c, start, end, span, branch, msme) for c in companies]
    return {
        "start": start,
        "end": end,
        "how": how,
        "span": span,
        "group": group,
        "companies": companies,
        "figs": figs,
    }


def _merge_months(figs, key) -> dict:
    out: dict = defaultdict(lambda: {"bills": ZERO, "notes": ZERO, "count": 0})
    for f in figs:
        for m, v in f[key].items():
            o = out[m]
            o["bills"] += v["bills"]
            o["notes"] += v["notes"]
            o["count"] += v["count"]
    return out


def summary(a: dict) -> dict:
    figs, start, end, span = a["figs"], a["start"], a["end"], a["span"]
    now = _merge_months(figs, "now")
    before = _merge_months(figs, "before")
    net = sum((v["bills"] - v["notes"] for v in now.values()), ZERO)
    was = sum((v["bills"] - v["notes"] for v in before.values()), ZERO) if span else None
    bills = sum((v["count"] for v in now.values()), 0)
    notes = sum((v["notes"] for v in now.values()), ZERO)
    suppliers = sum(len(f["suppliers"]) for f in figs)  # each company's own ledgers
    gst_months: dict = defaultdict(lambda: {"in": ZERO, "out": ZERO, "awaited": ZERO})
    missing = {"bills": 0, "gst": ZERO, "oldest": None}
    for f in figs:
        for m, v in f["gst"]["months"].items():
            gst_months[m]["in"] += v["in"]
            gst_months[m]["out"] += v["out"]
            gst_months[m]["awaited"] += v["awaited"]
        mm = f["gst"]["missing"]
        missing["bills"] += mm["bills"]
        missing["gst"] += mm["gst"]
        if mm["oldest"]:
            missing["oldest"] = min(missing["oldest"] or mm["oldest"], mm["oldest"])
    gst_due = sum((v["in"] + v["out"] for v in gst_months.values()), ZERO)
    gst_awaited = sum((v["awaited"] for v in gst_months.values()), ZERO)
    gst_total = gst_due + gst_awaited
    gst_in = sum((v["in"] for v in gst_months.values()), ZERO)
    # The months: the period's, each with the comparison month that lines up with it.
    rows = []
    for m in months(start, end):
        v = now.get(m, {"bills": ZERO, "notes": ZERO, "count": 0})
        b = before.get(_shift(m, start, span)) if span else None
        value = v["bills"] - v["notes"]
        then = (b["bills"] - b["notes"]) if b else (ZERO if span else None)
        g = gst_months.get(m, {"in": ZERO, "out": ZERO, "awaited": ZERO})
        last = m == months(start, end)[-1] and end < (
            (m + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1)
        )
        rows.append(
            {
                "month": m,
                "label": f"{m:%b}" + (f" (to {end:%d-%m})" if last else ""),
                "short": f"{m:%b}",
                "value": _money(value),
                "was": _money(then) if then is not None else None,
                "change": _pct(value - then, then) if then else None,
                "notes": _money(v["notes"]),
                "gst": _money(g["in"] + g["out"] + g["awaited"]),
                "gst_awaited": _money(g["awaited"]),
                "gst_in": _money(g["in"]),
                "gst_out": _money(g["out"]),
                "bills": v["count"],
                "part": last,
            }
        )
    # Item groups, items, suppliers.
    groups: dict = defaultdict(lambda: ZERO)
    items: dict = defaultdict(lambda: ZERO)
    sups: dict = defaultdict(lambda: ZERO)
    for f in figs:
        for name, v in f["groups"]:
            groups[name] += v
        for name, v, _count in f["items"]:
            items[name] += v
        for name, v in f["supplier_values"].items():
            sups[name] += v
    goods = sum(groups.values(), ZERO)
    ranked = sorted(groups.items(), key=lambda kv: -kv[1])
    slices = ranked[:GROUP_SLICES]
    rest = sum((v for _, v in ranked[GROUP_SLICES:]), ZERO)
    if rest:
        slices.append(("Others", rest))
    by_group = [
        {"name": k, "value": _money(v), "share": _pct(v, goods) or "0"} for k, v in slices if v
    ]

    def top(d, whole):
        rows_ = sorted(((k, v) for k, v in d.items() if v > 0), key=lambda kv: (-kv[1], kv[0]))
        return [
            {"name": k, "value": _money(v), "share": _pct(v, whole) or "0"} for k, v in rows_[:TOP]
        ]

    ages = [ZERO] * 5
    msme = {"bills": 0, "amount": ZERO, "names": defaultdict(lambda: [0, ZERO])}
    orders = {"value": ZERO, "orders": 0, "late": 0}
    nb = {"receipts": 0, "value": ZERO}
    above = left = ZERO
    above_lines = 0
    grades = defaultdict(int)
    grade_c: list[str] = []
    rate_watch: list[dict] = []
    for f in figs:
        p = f["payables"]
        for k in range(5):
            ages[k] += p["ages"][k]
        msme["bills"] += p["msme"]["bills"]
        msme["amount"] += p["msme"]["amount"]
        for name, (c, v) in p["msme"]["names"].items():
            msme["names"][name][0] += c
            msme["names"][name][1] += v
        for k in orders:
            orders[k] += f["orders"][k]
        for k in nb:
            nb[k] += f["not_billed"][k]
        above += Decimal(f["variance"]["above"])
        left += Decimal(f["variance"]["left"])
        above_lines += f["variance"]["above_lines"]
        for g, c in f["grades"].items():
            grades[g] += c
        grade_c += f["grade_c_names"]
        rate_watch += f["rate_watch"]
    owed = sum(ages, ZERO)
    overdue = owed - ages[0]
    watch = []
    for name, (c, v) in sorted(msme["names"].items(), key=lambda kv: -kv[1][1])[:2]:
        watch.append(
            {
                "kind": "msme",
                "label": "MSME 45 days",
                "report": "payment-due-cash-outflow",
                "text": f"{name}: {_n(c, 'bill')} past 45 days, ₹{printout.indian(_money(v))}",
            }
        )
    for w in sorted(rate_watch, key=lambda w: -Decimal(w["change"]))[:2]:
        watch.append(
            {
                "kind": "rate",
                "label": "Rate up",
                "report": "purchase-price-history",
                "text": f"{w['name']}: average rate up {w['change']}% ({w['note']})",
            }
        )
    if missing["bills"]:
        watch.append(
            {
                "kind": "gstr2b",
                "label": "Not in GSTR-2B",
                "report": "gstr-2b",
                "text": f"{_n(missing['bills'], 'bill')}, "
                f"₹{printout.indian(_money(missing['gst']))} GST input, "
                f"oldest from {_dmy(missing['oldest'])}",
            }
        )
    if orders["late"]:
        watch.append(
            {
                "kind": "late",
                "label": "Late orders",
                "report": "goods-due-reorder",
                "text": f"{_n(orders['late'], 'order')} past the expected date "
                "with goods still to come",
            }
        )
    if grade_c:
        watch.append(
            {
                "kind": "grade",
                "label": "Grade C",
                "report": "supplier-performance",
                "text": f"{_n(len(grade_c), 'supplier')} scored under 70 in the last 90 days: "
                + ", ".join(sorted(grade_c)[:3])
                + ("…" if len(grade_c) > 3 else ""),
            }
        )
    if nb["receipts"]:
        watch.append(
            {
                "kind": "unbilled",
                "label": "Not billed",
                "report": "order-receipt-bill-match",
                "text": f"{_n(nb['receipts'], 'receipt')} over {NOT_BILLED_DAYS} days old "
                f"with no bill, ₹{printout.indian(_money(nb['value']))}",
            }
        )
    if Decimal(left) > 0:
        watch.append(
            {
                "kind": "recover",
                "label": "To recover",
                "report": "rate-variance",
                "text": f"₹{printout.indian(_money(left))} billed above the order rate, "
                "no debit note yet",
            }
        )
    span_label = ""
    if span:
        span_label = f"{_dmy(span[0])} to {_dmy(span[1])}"
    return {
        "start": start,
        "end": end,
        "compare": a["how"],
        "span_label": span_label,
        "companies": [c.name for c in a["companies"]],
        "net": _money(net),
        "was": _money(was) if was is not None else None,
        "change": _pct(net - was, was) if was else None,
        "notes": _money(notes),
        "bills": bills,
        "suppliers": suppliers,
        "items": sum(f["item_count"] for f in figs),
        "gst": _money(gst_total),
        "gst_in_pct": _pct(gst_in, gst_due),
        "gst_awaited": _money(gst_awaited),
        "gst_missing": _money(missing["gst"]),
        "owed": _money(owed),
        "overdue": _money(overdue),
        "msme": _money(msme["amount"]),
        "msme_bills": msme["bills"],
        "orders_value": _money(orders["value"]),
        "orders": orders["orders"],
        "orders_late": orders["late"],
        "above": _money(above),
        "above_lines": above_lines,
        "left": _money(left),
        "months": rows,
        "by_group": by_group,
        "top_suppliers": top(sups, net),
        "top_items": top(items, goods),
        "ages": [{"label": k, "value": _money(v)} for k, v in zip(AGES, ages, strict=True)],
        "grades": [
            {"grade": "A", "label": "A: 85 and over", "count": grades["A"]},
            {"grade": "B", "label": "B: 70 to 84", "count": grades["B"]},
            {"grade": "C", "label": "C: under 70", "count": grades["C"]},
        ],
        "watch": watch[:8],
    }


class PurchaseMisView(APIView):
    """GET companies/<id>/purchase-mis/?from=&to=&compare=last_year|previous|none
    &branch=&group_companies=1"""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        a = mis_data(request, company, request.query_params)
        head = {
            "company_name": company.name,
            "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
        }
        if "years" in a:
            y = a["years"]
            return Response(
                {
                    **head,
                    "summary": None,
                    "years": {
                        **y,
                        "start": a["start"],
                        "end": a["end"],
                        "companies": [c.name for c in a["companies"]],
                    },
                }
            )
        return Response({**head, "summary": summary(a), "years": None})


# The print ---------------------------------------------------------------------------------

COMPARE_LABELS = {
    "last_year": "same period last year",
    "previous": "the period before",
    "none": "nothing",
}


def mis_pdf(request, company, params) -> bytes:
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

    a = mis_data(request, company, params)
    if "years" in a:
        from buying.purchase_mis_years import years_pdf

        return years_pdf(company, a)
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.6
    width = _width(True)
    money = printout.indian
    day = f"{_dmy(s['start'])} to {_dmy(s['end'])}"
    who = "All group companies" if a["group"] else company.name
    story = [
        _heading(
            kit,
            _letterhead(company),
            "PURCHASE MIS",
            [day, who, f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}

    def pairs(rows):
        body = [
            [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
            for k, v in rows
        ]
        t = Table(body, colWidths=[None, 110])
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

    change = (
        f" ({'+' if s['change'] and not s['change'].startswith('-') else ''}{s['change']}%)"
        if s["change"]
        else ""
    )
    box1 = [
        kit.p("FIGURES ₹", **cap),
        pairs(
            [
                ("Net purchases", money(s["net"]) + change),
                (
                    f"Compared with {COMPARE_LABELS[s['compare']]}",
                    money(s["was"]) if s["was"] else "-",
                ),
                (
                    "Bills · suppliers · items",
                    f"{s['bills']:,} · {s['suppliers']:,} · {s['items']:,}",
                ),
                ("GST input", f"{money(s['gst'])} · {s['gst_in_pct'] or 0}% in GSTR-2B"),
                ("Payables · overdue", f"{money(s['owed'])} · {money(s['overdue'])}"),
                (
                    "Open orders",
                    f"{money(s['orders_value'])} · {s['orders']} ({s['orders_late']} late)",
                ),
                ("Above order rate · to recover", f"{money(s['above'])} · {money(s['left'])}"),
            ]
        ),
    ]
    box2 = [kit.p("BY ITEM GROUP", **cap)]
    box2.append(
        pairs(
            [(g["name"], f"{money(g['value'])} · {g['share']}%") for g in s["by_group"]]
            or [("Nothing bought", "")]
        )
    )
    box3 = [kit.p("PAYABLES BY AGE ₹ (DAYS PAST DUE)", **cap)]
    box3.append(pairs([(x["label"], money(x["value"])) for x in s["ages"]]))
    box3.append(kit.p("SUPPLIER GRADES, LAST 90 DAYS", **cap))
    box3.append(pairs([(g["label"], str(g["count"])) for g in s["grades"]]))
    third = (width - 20) / 3
    boxes = Table([[box1, "", box2, "", box3]], colWidths=[third, 10, third, 10, third])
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

    def cell(main, right=False, ink=INK, bold=False):
        text = kit.t(main)
        if bold:
            text = f"<b>{text}</b>"
        return kit.p(
            text,
            size=kit.size,
            lead=kit.size * 1.25,
            colour=ink,
            align="right" if right else "left",
        )

    heads = [("Month", False), ("Purchases ₹", True), ("Compared ₹", True), ("Change", True)]
    heads += [
        ("Debit Notes ₹", True),
        ("GST Input ₹", True),
        ("Not in GSTR-2B ₹", True),
        ("Bills", True),
    ]
    body = []
    for r in s["months"]:
        ch = r["change"]
        body.append(
            [
                cell(r["label"]),
                cell(money(r["value"]), True),
                cell(money(r["was"]) if r["was"] is not None else "", True),
                cell(f"{ch}%" if ch else "", True, RED if ch and not ch.startswith("-") else INK),
                cell(money(r["notes"]) if Decimal(r["notes"]) else "", True),
                cell(money(r["gst"]), True),
                cell(money(r["gst_out"]) if Decimal(r["gst_out"]) else "", True),
                cell(f"{r['bills']:,}", True),
            ]
        )
    body.append(
        [
            cell("Total", bold=True),
            cell(money(s["net"]), True, bold=True),
            cell(money(s["was"]) if s["was"] else "", True, bold=True),
            cell(f"{s['change']}%" if s["change"] else "", True, bold=True),
            cell(money(s["notes"]), True, bold=True),
            cell(money(s["gst"]), True, bold=True),
            cell(money(s["gst_missing"]), True, bold=True),
            cell(f"{s['bills']:,}", True, bold=True),
        ]
    )
    shares = [0.16, 0.13, 0.13, 0.09, 0.12, 0.13, 0.14]
    shares.append(1 - sum(shares))
    story += [_grid(kit, heads, body, [width * x for x in shares]), Spacer(1, S.GAP)]

    def ranked(title, rows):
        h = [(title, False), ("Value ₹", True), ("Share", True)]
        b = [
            [cell(r["name"]), cell(money(r["value"]), True), cell(f"{r['share']}%", True)]
            for r in rows
        ]
        return _grid(
            kit,
            h,
            b or [[cell("Nothing bought"), cell(""), cell("")]],
            [third * 0.6, third * 0.25, third * 0.15],
        )

    pair = Table(
        [
            [
                ranked("Top Suppliers", s["top_suppliers"]),
                "",
                ranked("Top Items", s["top_items"]),
                "",
                "",
            ]
        ],
        colWidths=[third, 10, third, 10, third],
    )
    pair.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story += [pair]
    if s["watch"]:
        story += [Spacer(1, S.GAP), kit.p("WATCH", **cap)]
        for w in s["watch"]:
            story.append(
                kit.p(
                    f"<b>{kit.t(w['label'])}</b> <font color='{SUB}'>{kit.t(w['text'])}</font>",
                    size=S.BODY,
                )
            )
    return _build(
        story,
        landscape=True,
        footer_text=f"Purchase MIS · {who} · {day}",
        mark=print_mark.mark(company),
        title="Purchase MIS",
    )


class PurchaseMisPdfView(APIView):
    """GET companies/<id>/purchase-mis/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = mis_pdf(request, company, params)
        stem = printout._slug(f"purchase-mis-{params.get('to', '') or timezone.localdate()}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
