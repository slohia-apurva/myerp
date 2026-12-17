"""Reports › Sales › MIS › Sales MIS (Sidharth, 2026-12-16, preview mockups/sales-mis/1):
the twin of Purchase MIS (buying/purchase_mis.py).

One page for a period, against the same days last year (or the period before, or
nothing), for one branch, the company, or every company of the group:

* six figures: net sales (invoices less credit notes, before GST), gross margin
  (only for people who may see Gross Margin), orders booked, receivables and how many
  days of sales they are, returns as a share of sales, and customers buying (new ones);
* net sales by month against the comparison, by item group, the top ten customers,
  receivables by age, salesmen against target, GST and e-invoice;
* a Watch list and a month-by-month table.

Every figure comes from the same place as its own report: Sales Register (invoices and
credit notes), Gross Margin (cost of the goods sent), Accounts Receivable, Salesman-wise
Sales and Commission, E-invoice and E-way Bill Status, GSTR-1 Return and Customers Gone
Quiet. Each box's link opens that report.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import F, Min
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying import purchase_mis_years as py
from buying.api import _letterhead
from buying.payables import DUE_LABELS
from buying.purchase_mis import _n, _pct, _shift, _span, fy_start, months
from core import print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.companies import visible_companies
from selling import customers_quiet, einvoice_status, gross_margin, salesman_sales
from selling import sales_mis_years as sy
from selling.api import VIEW, _check, _company
from selling.item_analysis import _branch_q
from selling.models import CreditNote, Gstr1Filing, SalesInvoice, SalesOrder, SalesOrderLine

ZERO = Decimal("0")
COMPARES = {"last_year", "previous", "none"}
TOP = 10
GROUP_SLICES = 5  # item groups shown in the pie; the rest is "Others"
MARGIN_DROP = Decimal("1")  # margin points below the comparison that "Watch" names
BOOKED = (
    SalesOrder.ON_HOLD,
    SalesOrder.ORDERED,
    SalesOrder.PART_DELIVERED,
    SalesOrder.DELIVERED,
    SalesOrder.CLOSED,
)
_money = ia._money
_dmy = ia._dmy


# One company ------------------------------------------------------------------------------


def _docs(company, start, end, branch):
    invoices = SalesInvoice.objects.filter(
        company=company,
        status=SalesInvoice.SUBMITTED,
        invoice_date__gte=start,
        invoice_date__lte=end,
    )
    notes = CreditNote.objects.filter(
        company=company, status=CreditNote.SUBMITTED, note_date__gte=start, note_date__lte=end
    )
    if branch:
        invoices = invoices.filter(_branch_q(str(branch), ""))
        notes = notes.filter(_branch_q(str(branch), ""))
    return invoices, notes


def _sales(company, start, end, branch) -> dict:
    """Invoices and credit notes in the dates, before GST, by month and by customer."""
    invoices, notes = _docs(company, start, end, branch)
    gst = F("cgst_total") + F("sgst_total") + F("igst_total")
    by_month: dict = defaultdict(
        lambda: {"sales": ZERO, "notes": ZERO, "count": 0, "gst": ZERO, "gst_back": ZERO}
    )
    customers: dict = defaultdict(lambda: ZERO)
    names: dict[int, str] = {}
    for day, taxable, tax, cust, name in invoices.annotate(gst=gst).values_list(
        "invoice_date", "taxable_total", "gst", "customer_id", "customer__name"
    ):
        m = by_month[day.replace(day=1)]
        m["sales"] += taxable
        m["gst"] += tax
        m["count"] += 1
        customers[cust] += taxable
        names[cust] = name
    for day, taxable, tax, cust, name in notes.annotate(gst=gst).values_list(
        "note_date", "taxable_total", "gst", "customer_id", "customer__name"
    ):
        m = by_month[day.replace(day=1)]
        m["notes"] += taxable
        m["gst_back"] += tax
        customers[cust] -= taxable
        names[cust] = name
    buyers = set(invoices.values_list("customer_id", flat=True))
    return {
        "months": by_month,
        "customers": {names[k]: v for k, v in customers.items()},
        "buyers": buyers,
        "invoices": invoices,
    }


def _margin(company, start, end, branch) -> dict:
    """Sales and cost of the goods (Gross Margin's own lines) by month and item group."""
    facts = gross_margin.facts(company, start, end, {"branch": str(branch or "")})
    by_month: dict = defaultdict(lambda: [ZERO, ZERO])
    groups: dict = defaultdict(lambda: ZERO)
    for f in facts:
        m = by_month[f["date"].replace(day=1)]
        m[0] += f["sales"]
        m[1] += f["cost"]
        groups[f.get("group") or "No group"] += f["sales"]
    return {"months": by_month, "groups": groups}


def _new_buyers(company, buyers, start) -> int:
    """Customers whose first invoice ever falls in the period."""
    firsts = (
        SalesInvoice.objects.filter(
            company=company, status=SalesInvoice.SUBMITTED, customer_id__in=buyers
        )
        .values("customer_id")
        .annotate(first=Min("invoice_date"))
        .values_list("first", flat=True)
    )
    return sum(1 for d in firsts if d >= start)


def _booked(company, start, end, branch) -> Decimal:
    orders = SalesOrder.objects.filter(
        company=company, status__in=BOOKED, order_date__gte=start, order_date__lte=end
    )
    if branch:
        orders = orders.filter(branch_id=branch)
    return sum(orders.values_list("taxable_total", flat=True), ZERO)


def _late_lines(company, end, branch) -> int:
    lines = SalesOrderLine.objects.filter(
        order__company=company,
        order__status__in=SalesOrder.OPEN,
        order__delivery_date__lt=end,
        closed_at__isnull=True,
        qty__gt=F("delivered_qty"),
    )
    if branch:
        lines = lines.filter(order__branch_id=branch)
    return lines.count()


def _receivables(company, end, branch) -> list[Decimal]:
    from selling.receivables import Asked, open_bills

    a = Asked(
        as_on=end,
        by_bill=False,
        branch=branch,
        salesman=None,
        customer=None,
        overdue=False,
        over_limit=False,
    )
    ages = [ZERO] * 5
    for b in open_bills(company, a):
        for k, v in enumerate(b.buckets):
            ages[k] += v
    return ages


def _gstr1(company, start, end) -> dict:
    """The latest month of the period marked as filed in GSTR-1 Return."""
    periods = {f"{m:%Y-%m}" for m in months(start, end)}
    filed = (
        Gstr1Filing.objects.filter(company=company, period__in=periods)
        .order_by("-period", "-filed_on")
        .first()
    )
    if filed is None:
        return {"period": "", "arn": ""}
    return {"period": filed.period, "arn": filed.arn}


def company_figures(company, start, end, span, branch, margin) -> dict:
    now = _sales(company, start, end, branch)
    before = _sales(company, *span, branch) if span else None
    m_now = _margin(company, start, end, branch)  # item groups for all; margin % if allowed
    m_was = _margin(company, *span, branch) if margin and span else None
    params = {"from": start.isoformat(), "to": end.isoformat()}
    if branch:
        params["branch"] = str(branch)
    people = salesman_sales.report_data(company, params)["rows"]
    einv = einvoice_status.summary(einvoice_status.report_data(company, {**params, "tab": "all"}))
    quiet = customers_quiet.report_data(company, {"as_on": end.isoformat()})
    return {
        "now": now["months"],
        "before": before["months"] if before else {},
        "customers": now["customers"],
        "customers_before": before["customers"] if before else {},
        "buyers": len(now["buyers"]),
        "new": _new_buyers(company, now["buyers"], start),
        "margin": m_now,
        "margin_before": m_was,
        "booked": _booked(company, start, end, branch),
        "booked_before": _booked(company, *span, branch) if span else None,
        "ages": _receivables(company, end, branch),
        "late": _late_lines(company, end, branch),
        "people": [(r["name"], r["net"], r["target"]) for r in people],
        "irn_missing": einv["irn_missing"],
        "gstr1": _gstr1(company, start, end),
        "quiet": len(quiet["every"]),
        "quiet_sales": sum((r["sales"] for r in quiet["every"]), ZERO),
    }


# The whole page ---------------------------------------------------------------------------


def may_see_margin(user) -> bool:
    return user.can("sales.view") and user.can("accounts.view")


def mis_data(request, company, params) -> dict:
    today = timezone.localdate()
    end = ia._day(params, "to") or today
    start = ia._day(params, "from") or fy_start(end)
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    how = params.get("compare", "last_year") or "last_year"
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
            c for c in visible_companies(request.user).order_by("name") if "sales" in c.modules
        ]
    base = {"start": start, "end": end, "how": how, "group": group, "companies": companies}
    if how in py.YEARS:  # Last 2 to 5 years, as on Purchase MIS
        years = py.years_summary(companies, start, end, py.YEARS[how], branch, year=sy.year)
        return {**base, "years": years}
    margin = may_see_margin(request.user)
    figs = [company_figures(c, start, end, span, branch, margin) for c in companies]
    return {
        "start": start,
        "end": end,
        "how": how,
        "span": span,
        "group": group,
        "companies": companies,
        "figs": figs,
        "margin": margin,
    }


def _merge(figs, key) -> dict:
    out: dict = defaultdict(
        lambda: {"sales": ZERO, "notes": ZERO, "count": 0, "gst": ZERO, "gst_back": ZERO}
    )
    for f in figs:
        for m, v in f[key].items():
            for k in out[m]:
                out[m][k] += v[k]
    return out


def _merge_margin(figs, key) -> dict | None:
    if not figs or figs[0][key] is None:
        return None
    months_: dict = defaultdict(lambda: [ZERO, ZERO])
    groups: dict = defaultdict(lambda: ZERO)
    for f in figs:
        for m, (s, c) in f[key]["months"].items():
            months_[m][0] += s
            months_[m][1] += c
        for g, v in f[key]["groups"].items():
            groups[g] += v
    return {"months": months_, "groups": groups}


def _margin_pct(m: dict | None, only=None) -> str | None:
    if m is None:
        return None
    rows = [v for k, v in m["months"].items() if only is None or k == only]
    sales = sum((s for s, _ in rows), ZERO)
    cost = sum((c for _, c in rows), ZERO)
    return _pct(sales - cost, sales)


def summary(a: dict) -> dict:
    figs, start, end, span = a["figs"], a["start"], a["end"], a["span"]
    now = _merge(figs, "now")
    before = _merge(figs, "before")
    net = sum((v["sales"] - v["notes"] for v in now.values()), ZERO)
    was = sum((v["sales"] - v["notes"] for v in before.values()), ZERO) if span else None
    gross = sum((v["sales"] for v in now.values()), ZERO)
    notes = sum((v["notes"] for v in now.values()), ZERO)
    invoices = sum((v["count"] for v in now.values()), 0)
    gst = sum((v["gst"] for v in now.values()), ZERO)
    gst_back = sum((v["gst_back"] for v in now.values()), ZERO)
    margin = _merge_margin(figs, "margin") if a["margin"] else None
    margin_was = _merge_margin(figs, "margin_before")
    rows = []
    period = months(start, end)
    for m in period:
        v = now.get(m, {"sales": ZERO, "notes": ZERO, "count": 0, "gst": ZERO})
        b = before.get(_shift(m, start, span)) if span else None
        value = v["sales"] - v["notes"]
        then = (b["sales"] - b["notes"]) if b else (ZERO if span else None)
        last = m == period[-1] and end < (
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
                "gst": _money(v["gst"]),
                "invoices": v["count"],
                "margin": _margin_pct(margin, m) if margin else None,
                "part": last,
            }
        )
    # Item groups (from the invoice lines), customers.
    groups: dict = defaultdict(lambda: ZERO)
    for f in figs:
        for g, v in f["margin"]["groups"].items():
            groups[g] += v
    goods = sum(groups.values(), ZERO)
    ranked = sorted(((k, v) for k, v in groups.items() if v > 0), key=lambda kv: -kv[1])
    slices = ranked[:GROUP_SLICES]
    rest = sum((v for _, v in ranked[GROUP_SLICES:]), ZERO)
    if rest:
        slices.append(("Others", rest))
    by_group = [{"name": k, "value": _money(v), "share": _pct(v, goods) or "0"} for k, v in slices]
    custs: dict = defaultdict(lambda: ZERO)
    custs_was: dict = defaultdict(lambda: ZERO)
    for f in figs:
        for name, v in f["customers"].items():
            custs[name] += v
        for name, v in f["customers_before"].items():
            custs_was[name] += v
    top = sorted(((k, v) for k, v in custs.items() if v > 0), key=lambda kv: (-kv[1], kv[0]))
    top_customers = [
        {
            "name": k,
            "value": _money(v),
            "share": _pct(v, net) or "0",
            "change": (_pct(v - custs_was[k], custs_was[k]) if custs_was.get(k) else None)
            if span
            else None,
            "new": bool(span) and not custs_was.get(k),
        }
        for k, v in top[:TOP]
    ]
    ages = [ZERO] * 5
    people: dict = defaultdict(lambda: [ZERO, ZERO])
    booked = ZERO
    booked_was = ZERO if span else None
    late = buyers = new = irn = quiet = 0
    quiet_sales = ZERO
    filed = []
    for f in figs:
        for k in range(5):
            ages[k] += f["ages"][k]
        for name, v, target in f["people"]:
            people[name][0] += v
            people[name][1] += target or ZERO
        booked += f["booked"]
        if span:
            booked_was += f["booked_before"]
        late += f["late"]
        buyers += f["buyers"]
        new += f["new"]
        irn += f["irn_missing"]
        quiet += f["quiet"]
        quiet_sales += f["quiet_sales"]
        if f["gstr1"]["period"]:
            filed.append(f["gstr1"])
    owed = sum(ages, ZERO)
    days = (end - start).days + 1
    days_of_sales = int((owed * days / net).quantize(Decimal("1"))) if net > 0 else None
    salesmen = [
        {
            "name": name,
            "net": _money(v),
            "target": _money(t) if t else None,
            "achieved": _pct(v, t) if t else None,
        }
        for name, (v, t) in sorted(people.items(), key=lambda kv: -kv[1][0])
        if v or t
    ]
    m_pct = _margin_pct(margin)
    m_was = _margin_pct(margin_was)
    watch = []
    if m_pct is not None and m_was is not None and Decimal(m_was) - Decimal(m_pct) >= MARGIN_DROP:
        watch.append(
            {
                "kind": "margin",
                "label": "Margin",
                "report": "gross-margin",
                "text": f"Gross margin {m_pct}% against {m_was}% before",
            }
        )
    if quiet:
        watch.append(
            {
                "kind": "quiet",
                "label": "Quiet",
                "report": "customers-gone-quiet",
                "text": f"{_n(quiet, 'customer')} gone quiet "
                f"(₹{printout.indian(_money(quiet_sales))} in the last 12 months)",
            }
        )
    if late:
        watch.append(
            {
                "kind": "late",
                "label": "Late orders",
                "report": "pending-sales-orders",
                "text": f"{_n(late, 'order line')} past Delivery By with goods still to send",
            }
        )
    if ages[4] > 0:
        watch.append(
            {
                "kind": "overdue",
                "label": "Overdue",
                "report": "accounts-receivable",
                "text": f"₹{printout.indian(_money(ages[4]))} more than 90 days past due",
            }
        )
    if irn:
        watch.append(
            {
                "kind": "irn",
                "label": "IRN missing",
                "report": "einvoice-eway-status",
                "text": f"{_n(irn, 'document')} without an e-invoice",
            }
        )
    if was is not None and was > 0 and net < was:
        watch.append(
            {
                "kind": "down",
                "label": "Sales down",
                "report": "customer-sales-summary",
                "text": f"Net sales {_pct(net - was, was)}% on the period compared",
            }
        )
    latest = max(filed, key=lambda x: x["period"]) if filed else None
    return {
        "start": start,
        "end": end,
        "compare": a["how"],
        "span_label": f"{_dmy(span[0])} to {_dmy(span[1])}" if span else "",
        "companies": [c.name for c in a["companies"]],
        "net": _money(net),
        "was": _money(was) if was is not None else None,
        "change": _pct(net - was, was) if was else None,
        "sales": _money(gross),
        "notes": _money(notes),
        "invoices": invoices,
        "margin": m_pct,
        "margin_was": m_was,
        "show_margin": a["margin"],
        "booked": _money(booked),
        "booked_change": _pct(booked - booked_was, booked_was) if booked_was else None,
        "owed": _money(owed),
        "overdue": _money(owed - ages[0]),
        "days_of_sales": days_of_sales,
        "returns": _pct(notes, gross) if gross else None,
        "buyers": buyers,
        "new": new,
        "late": late,
        "gst": _money(gst),
        "gst_back": _money(gst_back),
        "irn_missing": irn,
        "gstr1": latest,
        "months": rows,
        "by_group": by_group,
        "top_customers": top_customers,
        "ages": [{"label": k, "value": _money(v)} for k, v in zip(DUE_LABELS, ages, strict=True)],
        "salesmen": salesmen[:TOP],
        "watch": watch[:8],
    }


class SalesMisView(APIView):
    """GET companies/<id>/sales-mis/?from=&to=&compare=last_year|previous|none|years_2..years_5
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
            years = {
                **a["years"],
                "start": a["start"],
                "end": a["end"],
                "companies": [c.name for c in a["companies"]],
            }
            return Response({**head, "summary": None, "years": years})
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

    from buying.payables_pdf import CARD, INK, LEAF, RED, SUB, _build, _grid, _heading, _Kit, _width

    a = mis_data(request, company, params)
    if "years" in a:
        return py.years_pdf(company, a, sy.WORDS)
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
            "SALES MIS",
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
        t = Table(body, colWidths=[None, 120])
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

    change = f" ({s['change']}%)" if s["change"] else ""
    figures = [
        ("Net sales", money(s["net"]) + change),
        (f"Compared with {COMPARE_LABELS[s['compare']]}", money(s["was"]) if s["was"] else "-"),
    ]
    if s["show_margin"]:
        figures.append(("Gross margin", f"{s['margin'] or '-'}% (was {s['margin_was'] or '-'}%)"))
    figures += [
        ("Orders booked", money(s["booked"])),
        ("Receivables · overdue", f"{money(s['owed'])} · {money(s['overdue'])}"),
        ("Returns of sales", f"{s['returns'] or 0}%"),
        ("Customers buying · new", f"{s['buyers']:,} · {s['new']:,}"),
        ("Output GST · credit notes GST back", f"{money(s['gst'])} · {money(s['gst_back'])}"),
        ("IRN missing", f"{s['irn_missing']}"),
    ]
    box1 = [kit.p("FIGURES ₹", **cap), pairs(figures)]
    box2 = [kit.p("BY ITEM GROUP", **cap)]
    box2.append(
        pairs(
            [(g["name"], f"{money(g['value'])} · {g['share']}%") for g in s["by_group"]]
            or [("No goods sold", "")]
        )
    )
    box3 = [kit.p("RECEIVABLES BY AGE ₹ (DAYS PAST DUE)", **cap)]
    box3.append(pairs([(x["label"], money(x["value"])) for x in s["ages"]]))
    box3.append(kit.p("SALESMEN", **cap))
    box3.append(
        pairs(
            [
                (p["name"], money(p["net"]) + (f" · {p['achieved']}%" if p["achieved"] else ""))
                for p in s["salesmen"]
            ]
            or [("No sales", "")]
        )
    )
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

    heads = [("Month", False), ("Net Sales ₹", True), ("Compared ₹", True), ("Change", True)]
    heads += [("Credit Notes ₹", True), ("Output GST ₹", True), ("Invoices", True)]
    if s["show_margin"]:
        heads.append(("Margin", True))
    body = []
    for r in s["months"]:
        ch = r["change"]
        row = [
            cell(r["label"]),
            cell(money(r["value"]), True),
            cell(money(r["was"]) if r["was"] is not None else "", True),
            cell(f"{ch}%" if ch else "", True, RED if ch and ch.startswith("-") else INK),
            cell(money(r["notes"]) if Decimal(r["notes"]) else "", True),
            cell(money(r["gst"]), True),
            cell(f"{r['invoices']:,}", True),
        ]
        if s["show_margin"]:
            row.append(cell(f"{r['margin']}%" if r["margin"] else "", True))
        body.append(row)
    total = [
        cell("Total", bold=True),
        cell(money(s["net"]), True, bold=True),
        cell(money(s["was"]) if s["was"] else "", True, bold=True),
        cell(f"{s['change']}%" if s["change"] else "", True, bold=True),
        cell(money(s["notes"]), True, bold=True),
        cell(money(s["gst"]), True, bold=True),
        cell(f"{s['invoices']:,}", True, bold=True),
    ]
    if s["show_margin"]:
        total.append(cell(f"{s['margin']}%" if s["margin"] else "", True, bold=True))
    body.append(total)
    shares = [0.16, 0.15, 0.15, 0.1, 0.14, 0.14]
    if s["show_margin"]:
        shares.append(0.08)
    shares.append(1 - sum(shares))
    story += [_grid(kit, heads, body, [width * x for x in shares]), Spacer(1, S.GAP)]
    h = [("Top Customers", False), ("Net Sales ₹", True), ("Share", True), ("Change", True)]
    b = [
        [
            cell(r["name"]),
            cell(money(r["value"]), True),
            cell(f"{r['share']}%", True),
            cell("new" if r["new"] else (f"{r['change']}%" if r["change"] else ""), True),
        ]
        for r in s["top_customers"]
    ] or [[cell("No sales"), cell(""), cell(""), cell("")]]
    half = width / 2
    story.append(_grid(kit, h, b, [half * 0.55, half * 0.2, half * 0.1, half * 0.15]))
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
        footer_text=f"Sales MIS · {who} · {day}",
        mark=print_mark.mark(company),
        title="Sales MIS",
    )


class SalesMisPdfView(APIView):
    """GET companies/<id>/sales-mis/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = mis_pdf(request, company, params)
        stem = printout._slug(f"sales-mis-{params.get('to', '') or timezone.localdate()}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
