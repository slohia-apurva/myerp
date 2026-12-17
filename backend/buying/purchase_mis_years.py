"""Purchase MIS over 2 to 5 years (Sidharth, 2026-12-07, preview
mockups/purchase-mis/5): "Compare With" "Last 2 years" to "Last 5 years".

Each year is the same days as the period picked (1 April to 6 December this year,
the same days of each year before), so a part year is compared fairly. Only what can
be compared year with year is here: net purchases, debit notes, GST input, bills,
suppliers, items and the average bill, by year and by month, and the biggest
suppliers by year. Payables, open orders and supplier grades are "as on today" and
stay on the normal MIS.

The figures are plain sums on the bills and debit notes (the same as the normal MIS's
"Net Purchases"), worked out afresh each time: old years can still change while the
old books are being brought in.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, F, Sum
from django.db.models.functions import TruncMonth

from buying.models import DebitNote, PurchaseInvoice, PurchaseInvoiceLine
from buying.purchase_mis import _back, _money, _pct, fy_start, months
from core import print_sizes as S

ZERO = Decimal("0")
YEARS = {f"years_{n}": n for n in range(2, 6)}
TOP = 10


def year_spans(start: datetime.date, end: datetime.date, n: int) -> list[tuple]:
    """The period and the same days of the n - 1 years before it, oldest first."""
    spans = [(start, end)]
    for _ in range(n - 1):
        a, b = spans[-1]
        spans.append((_back(a), _back(b)))
    return spans[::-1]


def year_label(start: datetime.date, end: datetime.date) -> str:
    fy = fy_start(start)
    if fy_start(end) == fy:
        return f"{fy.year}-{(fy.year + 1) % 100:02d}"
    return f"{start:%d-%m-%Y} to {end:%d-%m-%Y}"


def _year(company, start, end, branch) -> dict:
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
    by_month: dict = defaultdict(lambda: {"bills": ZERO, "notes": ZERO, "count": 0})
    for r in (
        bills.annotate(m=TruncMonth("posting_date"))
        .values("m")
        .annotate(v=Sum("taxable_total"), n=Count("id"))
    ):
        m = r["m"].date() if isinstance(r["m"], datetime.datetime) else r["m"]
        by_month[m]["bills"] += r["v"] or ZERO
        by_month[m]["count"] += r["n"]
    for r in notes.annotate(m=TruncMonth("note_date")).values("m").annotate(v=Sum("taxable_total")):
        m = r["m"].date() if isinstance(r["m"], datetime.datetime) else r["m"]
        by_month[m]["notes"] += r["v"] or ZERO
    gst = bills.aggregate(g=Sum(F("cgst_total") + F("sgst_total") + F("igst_total")))["g"]
    suppliers: dict = defaultdict(lambda: ZERO)
    for _pk, name, v in bills.values_list("supplier_id", "supplier__name").annotate(
        v=Sum("taxable_total")
    ):
        suppliers[name] += v or ZERO
    for name, v in notes.values_list("supplier__name").annotate(v=Sum("taxable_total")):
        suppliers[name] -= v or ZERO
    items = set(
        PurchaseInvoiceLine.objects.filter(invoice__in=bills)
        .values_list("item_id", flat=True)
        .distinct()
    )
    return {
        "months": by_month,
        "gst": gst or ZERO,
        "supplier_ids": set(bills.values_list("supplier_id", flat=True).distinct()),
        "suppliers": suppliers,
        "items": items,
    }


def _growth(first, last, years: int) -> str | None:
    """Compound growth a year from `first` to `last` over `years` years."""
    if not first or not last or years < 1 or first <= 0 or last <= 0:
        return None
    rate = (float(last) / float(first)) ** (1 / years) - 1
    return str(Decimal(rate * 100).quantize(Decimal("0.1")))


def years_summary(companies, start, end, n: int, branch, year=None) -> dict:
    """`year` gives one company's figures for one span (here bills and debit notes;
    Sales MIS passes its own for invoices and credit notes, with the same keys)."""
    year = year or _year
    spans = year_spans(start, end, n)
    years = []
    for a, b in spans:
        figs = [year(c, a, b, branch) for c in companies]
        months_: dict = defaultdict(lambda: {"bills": ZERO, "notes": ZERO, "count": 0})
        sups: dict = defaultdict(lambda: ZERO)
        for f in figs:
            for m, v in f["months"].items():
                for k in v:
                    months_[m][k] += v[k]
            for name, v in f["suppliers"].items():
                sups[name] += v
        bills_ = sum((v["bills"] for v in months_.values()), ZERO)
        notes_ = sum((v["notes"] for v in months_.values()), ZERO)
        count = sum((v["count"] for v in months_.values()), 0)
        years.append(
            {
                "start": a,
                "end": b,
                "label": year_label(a, b),
                "months": months_,
                "net": bills_ - notes_,
                "bills_value": bills_,
                "notes": notes_,
                "gst": sum((f["gst"] for f in figs), ZERO),
                "bills": count,
                "suppliers": sum(len(f["supplier_ids"]) for f in figs),
                "items": len(set().union(*(f["items"] for f in figs))) if figs else 0,
                "by_supplier": sups,
            }
        )
    # The first year with any bill: years before the books start show blank.
    first = next((k for k, y in enumerate(years) if y["bills"]), None)
    rows = []
    for k, y in enumerate(years):
        has = y["bills"] > 0
        prev = years[k - 1] if k else None
        rows.append(
            {
                "label": y["label"],
                "start": y["start"],
                "end": y["end"],
                "has": has,
                "net": _money(y["net"]) if has else None,
                "growth": _pct(y["net"] - prev["net"], prev["net"])
                if has and prev and prev["bills"] and prev["net"] > 0
                else None,
                "notes": _money(y["notes"]) if has else None,
                "notes_pct": _pct(y["notes"], y["bills_value"]) if has else None,
                "gst": _money(y["gst"]) if has else None,
                "bills": y["bills"] if has else None,
                "suppliers": y["suppliers"] if has else None,
                "items": y["items"] if has else None,
                "avg_bill": _money(y["bills_value"] / y["bills"]) if has else None,
            }
        )
    last = years[-1]
    span_years = len(years) - 1 - first if first is not None else 0

    def grow(key, fn=lambda v: v):
        if first is None or not span_years:
            return None
        return _growth(fn(years[first][key]), fn(last[key]), span_years)

    avg = lambda y: y["bills_value"] / y["bills"] if y["bills"] else ZERO  # noqa: E731
    growth = {
        "net": grow("net"),
        "gst": grow("gst"),
        "bills": grow("bills"),
        "suppliers": grow("suppliers"),
        "items": grow("items"),
        "avg_bill": _growth(avg(years[first]), avg(last), span_years)
        if first is not None and span_years
        else None,
    }
    # Month by month: each month of the period with the same month of each year before.
    month_rows = []
    period_months = months(start, end)
    for i, m in enumerate(period_months):
        values = []
        for y in years:
            mm = months(y["start"], y["end"])
            v = y["months"].get(mm[i]) if i < len(mm) else None
            values.append(
                _money(v["bills"] - v["notes"])
                if v and y["bills"]
                else (_money(ZERO) if y["bills"] else None)
            )
        part = i == len(period_months) - 1 and end < (
            (m + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1)
        )
        now, was = values[-1], values[-2]
        month_rows.append(
            {
                "short": f"{m:%b}",
                "label": f"{m:%b}" + (f" (to {end:%d-%m})" if part else ""),
                "values": values,
                "change": _pct(Decimal(now) - Decimal(was), Decimal(was))
                if now is not None and was is not None and Decimal(was) > 0
                else None,
            }
        )
    # The biggest suppliers of the period, with what each bought in every year.
    names = sorted(
        (name for name, v in last["by_supplier"].items() if v > 0),
        key=lambda name: (-last["by_supplier"][name], name.lower()),
    )[:TOP]
    top = []
    for name in names:
        values = [y["by_supplier"].get(name, ZERO) for y in years]
        since = next((k for k, v in enumerate(values) if v > 0), len(values) - 1)
        top.append(
            {
                "name": name,
                "values": [_money(v) if v else None for v in values],
                "growth": _growth(values[since], values[-1], len(values) - 1 - since),
                "since_first": since > (first or 0),
            }
        )
    return {
        "count": n,
        "labels": [y["label"] for y in years],
        "years": rows,
        "first": first,
        "growth": growth,
        "months": month_rows,
        "top_suppliers": top,
    }


PURCHASE_WORDS = {
    "title": "Purchase MIS",
    "money": "Purchases",
    "notes": "Debit Notes",
    "gst": "GST Input",
    "docs": "Bills",
    "parties": "Suppliers",
    "party": "Supplier",
    "avg": "Avg Bill",
    "none": "No bills in these dates",
    "up_is_good": False,
}


def years_pdf(company, a, words=None) -> bytes:
    """The 5-year page on paper: the year table, the month table and the top suppliers."""
    w = words or PURCHASE_WORDS
    from reportlab.platypus import Spacer

    from buying.api import _letterhead
    from buying.payables_pdf import INK, LEAF, RED, _build, _grid, _heading, _Kit, _width
    from buying.purchase_mis import _dmy
    from core import print_mark, printout

    y = a["years"]
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.6
    width = _width(True)
    money = printout.indian
    day = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    who = "All group companies" if a["group"] else company.name
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}

    def cell(text, right=False, ink=INK, bold=False):
        t = kit.t(text)
        if bold:
            t = f"<b>{t}</b>"
        return kit.p(
            t, size=kit.size, lead=kit.size * 1.25, colour=ink, align="right" if right else "left"
        )

    def pct(v):
        bad = v and (v.startswith("-") == w["up_is_good"])
        return cell(f"{v}%" if v else "", True, RED if bad else INK)

    def m(v):
        return money(v) if v is not None else ""

    story = [
        _heading(
            kit,
            _letterhead(company),
            f"{w['title'].upper()}, {y['count']} YEARS",
            [
                day,
                "and the same days of each year before",
                who,
                f"Printed {_dmy(datetime.date.today())}",
            ],
            width,
        ),
        Spacer(1, S.GAP),
        kit.p("YEAR BY YEAR ₹", **cap),
    ]
    heads = [("Year", False), (w["money"], True), ("Growth", True), (w["notes"], True)]
    heads += [(w["gst"], True), (w["docs"], True), (w["parties"], True), ("Items", True)]
    heads += [(w["avg"], True)]
    body = []
    for r in y["years"]:
        body.append(
            [
                cell(r["label"]),
                cell(m(r["net"]), True),
                pct(r["growth"]),
                cell(m(r["notes"]), True),
                cell(m(r["gst"]), True),
                cell(f"{r['bills']:,}" if r["bills"] is not None else "", True),
                cell(str(r["suppliers"] or ""), True),
                cell(str(r["items"] or ""), True),
                cell(m(r["avg_bill"]), True),
            ]
        )
    g = y["growth"]
    body.append(
        [
            cell("Growth a year", bold=True),
            cell(""),
            pct(g["net"]),
            cell(""),
            pct(g["gst"]),
            pct(g["bills"]),
            pct(g["suppliers"]),
            pct(g["items"]),
            pct(g["avg_bill"]),
        ]
    )
    story += [
        _grid(kit, heads, body, [width / 9] * 9),
        Spacer(1, S.GAP),
        kit.p("MONTH BY MONTH ₹", **cap),
    ]
    heads = [("Month", False)] + [(x, True) for x in y["labels"]] + [("vs Last Year", True)]
    body = [
        [cell(r["label"])] + [cell(m(v), True) for v in r["values"]] + [pct(r["change"])]
        for r in y["months"]
    ]
    body.append(
        [cell("Total", bold=True)]
        + [cell(m(r["net"]), True, bold=True) for r in y["years"]]
        + [pct(y["years"][-1]["growth"])]
    )
    cols = len(heads)
    story += [_grid(kit, heads, body, [width / cols] * cols), Spacer(1, S.GAP)]
    story.append(kit.p(f"TOP {w['parties'].upper()} ₹", **cap))
    heads = [(w["party"], False)] + [(x, True) for x in y["labels"]] + [("A Year", True)]
    body = [
        [cell(r["name"])] + [cell(m(v), True) for v in r["values"]] + [pct(r["growth"])]
        for r in y["top_suppliers"]
    ] or [[cell(w["none"])] + [cell("")] * (cols - 1)]
    widths = [width * 0.28] + [width * 0.72 / (cols - 1)] * (cols - 1)
    story.append(_grid(kit, heads, body, widths, total=False))
    return _build(
        story,
        landscape=True,
        footer_text=f"{w['title']}, {y['count']} years · {who} · {day}",
        mark=print_mark.mark(company),
        title=w["title"],
    )
