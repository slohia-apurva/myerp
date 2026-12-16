"""Reports › Sales › Customer-wise › Customer-wise Sales Summary (Sidharth,
2026-12-16, preview mockups/customer-wise-sales-summary/1; fold-out lines under
the main column headings).

What each customer bought in a period: invoices, taxable value, GST, credit
notes, net sales and share, set against an earlier period, what the customer
still owes today and the overdue part (from Accounts Receivable, whatever the
invoices' dates), the last invoice, and a grade.

One line per customer ledger; "Same PAN as One Customer" joins the ledgers whose
parties share a PAN. The salesman is the one on the customer's ledger.

Grade (out of 100, A at 80 and over, B at 60, else C):
* 50 for paying on time: the share of what is owed that is not overdue;
* 30 for returns: full at 1% of sales or less, none at 5% or more;
* 20 for growth on the earlier period: full when not falling (or new), none at
  30% down or worse.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import F, Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.api import _letterhead
from core import india, paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import ItemGroup, Ledger, SalesPerson
from selling.api import VIEW, _check, _company
from selling.models import CreditNote, CreditNoteLine, SalesInvoice, SalesInvoiceLine

ZERO = Decimal("0")
HUNDRED = Decimal("100")
ALL_LIMIT = 5000
ONE_CUSTOMER = Decimal("20")  # % of sales one customer may hold before "Watch" names it
FALLING = Decimal("-15")  # % fall on the earlier period that "Watch" names
_money = ia._money
_dmy = ia._dmy


def _within(q, params, prefix: str = ""):
    if (b := params.get("branch", "")).isdigit():
        from django.db.models import Q

        q = q.filter(
            Q(**{f"{prefix}bill_from_id": int(b)})
            | Q(**{f"{prefix}bill_from__isnull": True, f"{prefix}branch_id": int(b)})
        )
    if (s := params.get("state", "")) and s in india.STATES:
        q = q.filter(**{f"{prefix}customer__party__state_code": s})
    if (m := params.get("salesman", "")).isdigit():
        q = q.filter(**{f"{prefix}customer__salesman_id": int(m)})
    return q


def figures(company, start, end, params) -> dict[int, dict]:
    """Per customer ledger: invoices, taxable, GST, credit notes, last invoice."""
    out: dict[int, dict] = defaultdict(
        lambda: {"invoices": set(), "taxable": ZERO, "gst": ZERO, "notes": ZERO, "last": None}
    )
    invoices = _within(
        SalesInvoice.objects.filter(
            company=company,
            status=SalesInvoice.SUBMITTED,
            invoice_date__gte=start,
            invoice_date__lte=end,
        ),
        params,
    )
    group = params.get("group", "")
    within = ia._subtree(int(group)) if group.isdigit() else None
    if within is None:
        for r in invoices.values(
            "id", "customer_id", "invoice_date", "taxable_total", "cgst_total", "sgst_total",
            "igst_total",
        ):  # fmt: skip
            f = out[r["customer_id"]]
            f["invoices"].add(r["id"])
            f["taxable"] += r["taxable_total"]
            f["gst"] += r["cgst_total"] + r["sgst_total"] + r["igst_total"]
            f["last"] = max(f["last"] or r["invoice_date"], r["invoice_date"])
    else:
        gst = F("cgst") + F("sgst") + F("igst")
        lines = SalesInvoiceLine.objects.filter(
            invoice__in=invoices, item__item_group_id__in=within
        ).values("invoice__customer_id", "invoice_id", "invoice__invoice_date")
        for r in lines.annotate(taxable=Sum("taxable"), gst=Sum(gst)):
            f = out[r["invoice__customer_id"]]
            f["invoices"].add(r["invoice_id"])
            f["taxable"] += r["taxable"]
            f["gst"] += r["gst"]
            day = r["invoice__invoice_date"]
            f["last"] = max(f["last"] or day, day)
    if params.get("notes", "1") == "1":
        notes = _within(
            CreditNote.objects.filter(
                company=company,
                status=CreditNote.SUBMITTED,
                note_date__gte=start,
                note_date__lte=end,
            ),
            params,
        )
        if within is None:
            for pk, taxable in notes.values_list("customer_id", "taxable_total"):
                out[pk]["notes"] += taxable
        else:
            lines = CreditNoteLine.objects.filter(
                note__in=notes, item__item_group_id__in=within
            ).values("note__customer_id")
            for r in lines.annotate(taxable=Sum("taxable")):
                out[r["note__customer_id"]]["notes"] += r["taxable"]
    return dict(out)


def _key(ledger: Ledger, same_pan: bool) -> str:
    from buying.tds import pan_of

    if same_pan and (pan := pan_of(ledger)):
        return f"pan:{pan}"
    return f"ledger:{ledger.pk}"


def _roll(figs: dict[int, dict], same_pan: bool) -> dict[str, dict]:
    ledgers = (
        Ledger.objects.filter(pk__in=figs).select_related("party", "salesman").order_by("name")
    )
    out: dict[str, dict] = {}
    for led in ledgers:
        f = figs[led.pk]
        if not f["invoices"] and not f["notes"]:
            continue
        k = _key(led, same_pan)
        party = led.party
        g = out.get(k)
        if g is None:
            g = out[k] = {
                "key": k,
                "ids": [],
                "names": [],
                "gstin": (party.gstin if party else "") or "",
                "pan": (party.pan if party else "") or "",
                "state_code": (party.state_code if party else "") or "",
                "salesman": led.salesman.name if led.salesman_id else "",
                "invoices": set(),
                "taxable": ZERO,
                "gst": ZERO,
                "notes": ZERO,
                "last": None,
            }
        g["ids"].append(led.pk)
        g["names"].append(led.name)
        if not g["gstin"] and party and party.gstin:
            g["gstin"] = party.gstin
        g["invoices"] |= f["invoices"]
        for n in ("taxable", "gst", "notes"):
            g[n] += f[n]
        if f["last"]:
            g["last"] = max(g["last"] or f["last"], f["last"])
    for g in out.values():
        g["net"] = g["taxable"] - g["notes"]
        more = len(g["names"]) - 1
        g["name"] = g["names"][0] + (f" + {more} more" if more else "")
        g["state"] = india.STATES.get(g["state_code"], "")
    return out


def _owed(company, params) -> dict[int, tuple[Decimal, Decimal]]:
    from selling.receivables import Asked, open_bills

    branch = params.get("branch", "")
    a = Asked(
        as_on=timezone.localdate(),
        by_bill=False,
        branch=int(branch) if branch.isdigit() else None,
        salesman=None,
        customer=None,
        overdue=False,
        over_limit=False,
    )
    out: dict[int, list] = defaultdict(lambda: [ZERO, ZERO])
    for b in open_bills(company, a):
        out[b.supplier.pk][0] += b.balance
        if b.balance > 0:
            out[b.supplier.pk][1] += b.overdue
    return {k: (v[0], v[1]) for k, v in out.items()}


def grade(g: dict) -> tuple[str, int, str]:
    owed, overdue = g["owed"], g["overdue"]
    pay = Decimal(50) if owed <= 0 else Decimal(50) * max(ZERO, owed - overdue) / owed
    returns = g["notes"] * HUNDRED / g["taxable"] if g["taxable"] > 0 else ZERO
    ret = Decimal(30) * min(Decimal(1), max(ZERO, (Decimal(5) - returns) / Decimal(4)))
    change = g["change"]
    if change is None or change >= 0:
        grow = Decimal(20)
    else:
        grow = Decimal(20) * max(ZERO, (Decimal(30) + change) / Decimal(30))
    score = int((pay + ret + grow).quantize(Decimal("1")))
    letter = "A" if score >= 80 else "B" if score >= 60 else "C"
    note = (
        f"{score}/100: paying on time {pay:.0f}/50, returns {returns:.1f}% → {ret:.0f}/30, "
        f"growth {grow:.0f}/20"
    )
    return letter, score, note


SEARCHES = {
    "customer": ("name", "gstin", "state", "pan"),
    "salesman_name": ("salesman",),
    "last": ("last_text",),
    "grade_text": ("grade",),
}
SORTS = {
    "customer": "name",
    "salesman": "salesman",
    "invoices": "invoice_count",
    "taxable": "taxable",
    "gst": "gst",
    "notes": "notes",
    "net": "net",
    "share": "net",
    "change": "change",
    "owed": "owed",
    "overdue": "overdue",
    "last": "last",
    "grade": "score",
}


def summary_data(company, params) -> dict:
    today = timezone.localdate()
    start = ia._day(params, "from") or today.replace(day=1)
    end = ia._day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    how = params.get("compare", "last_year") or "last_year"
    if how not in ia.COMPARES:
        raise ValidationError({"compare": [f"Pick one of {', '.join(sorted(ia.COMPARES))}."]})
    same_pan = params.get("same_pan") == "1"
    rolled = _roll(figures(company, start, end, params), same_pan)
    span = ia._earlier(start, end, how)
    before = _roll(figures(company, *span, params), same_pan) if span else {}
    owed = _owed(company, params)
    total = sum((g["net"] for g in rolled.values()), ZERO)
    rows = []
    for k, g in rolled.items():
        p = before.get(k)
        g["prev_net"] = p["net"] if p else None
        g["change"] = ia._change(g["net"], g["prev_net"])
        g["new"] = bool(span) and not p
        g["share"] = (g["net"] * 100 / total).quantize(Decimal("0.1")) if total else ZERO
        g["invoice_count"] = len(g["invoices"])
        g["owed"] = sum((owed.get(i, (ZERO, ZERO))[0] for i in g["ids"]), ZERO)
        g["overdue"] = sum((owed.get(i, (ZERO, ZERO))[1] for i in g["ids"]), ZERO)
        g["grade"], g["score"], g["grade_note"] = grade(g)
        g["last_text"] = g["last"].strftime("%d-%m-%Y") if g["last"] else ""
        rows.append(g)
    dropped = [p for k, p in before.items() if k not in rolled]
    every = list(rows)
    for name, keys in SEARCHES.items():
        for word in paging.words(params.get(name, "")):
            w = word.lower()
            rows = [g for g in rows if any(w in str(g[k] or "").lower() for k in keys)]
    rows.sort(key=lambda g: (-g["net"], g["name"].lower()))
    key = params.get("sort", "")
    if field := SORTS.get(key.removeprefix("-")):

        def value(g):
            v = g[field]
            return v.lower() if isinstance(v, str) else v

        have = [g for g in rows if g[field] not in (None, "")]
        empty = [g for g in rows if g[field] in (None, "")]
        have.sort(key=value, reverse=key.startswith("-"))
        rows = have + empty
    return {
        "start": start,
        "end": end,
        "span": span,
        "every": every,
        "rows": rows,
        "total": total,
        "prev_total": sum((g["net"] for g in before.values()), ZERO),
        "dropped": dropped,
        "home": company.state_code,
    }


def summary(a: dict) -> dict:
    every, total = a["every"], a["total"]
    ranked = sorted(every, key=lambda g: -g["net"])
    top10 = sum((g["net"] for g in ranked[:10]), ZERO)
    states: dict = defaultdict(lambda: {"customers": 0, "net": ZERO})
    for g in every:
        s = states[g["state_code"]]
        s["customers"] += 1
        s["net"] += g["net"]
    by_state = [
        {
            "state": india.STATES.get(code, "") or "No state",
            "home": code == a["home"],
            "customers": s["customers"],
            "net": _money(s["net"]),
            "share": str((s["net"] * 100 / total).quantize(Decimal("0.1"))) if total else "0",
        }
        for code, s in sorted(states.items(), key=lambda kv: -kv[1]["net"])
    ]
    watch = []
    for g in sorted(every, key=lambda g: g["change"] if g["change"] is not None else 0):
        if g["change"] is not None and g["change"] <= FALLING:
            watch.append(
                {
                    "kind": "falling",
                    "label": "Falling",
                    "name": g["name"],
                    "note": f"{g['change']}% on {ia._label(a['span'])}",
                }
            )
    for g in sorted(every, key=lambda g: -g["overdue"]):
        if g["overdue"] > 0:
            watch.append(
                {
                    "kind": "overdue",
                    "label": "Overdue",
                    "name": g["name"],
                    "note": f"₹{printout.indian(_money(g['overdue']))} past its due date",
                }
            )
    if ranked and total and ranked[0]["share"] > ONE_CUSTOMER and len(ranked) > 1:
        watch.append(
            {
                "kind": "big",
                "label": "One customer",
                "name": ranked[0]["name"],
                "note": f"{ranked[0]['share']}% of the sales in these dates",
            }
        )
    b2c = [g for g in every if not g["gstin"]]
    if b2c:
        watch.append(
            {
                "kind": "unregistered",
                "label": "Unregistered",
                "name": f"{len(b2c)} customer{'s' if len(b2c) != 1 else ''}",
                "note": f"₹{printout.indian(_money(sum((g['net'] for g in b2c), ZERO)))} "
                "sold without a GSTIN (B2C)",
            }
        )
    if a["dropped"]:
        names = ", ".join(p["name"] for p in a["dropped"][:3])
        more = f" and {len(a['dropped']) - 3} more" if len(a["dropped"]) > 3 else ""
        watch.append(
            {
                "kind": "dropped",
                "label": "Not bought",
                "name": f"{len(a['dropped'])} from {ia._label(a['span'])}",
                "note": f"{names}{more}: nothing in these dates",
            }
        )
    overdue = [g for g in every if g["overdue"] > 0]
    return {
        "customers": len(every),
        "new": sum(1 for g in every if g["new"]),
        "net": _money(total),
        "notes": _money(sum((g["notes"] for g in every), ZERO)),
        "taxable": _money(sum((g["taxable"] for g in every), ZERO)),
        "gst": _money(sum((g["gst"] for g in every), ZERO)),
        "prev_net": _money(a["prev_total"]),
        "change": str(ia._change(total, a["prev_total"])) if a["prev_total"] else None,
        "compare_label": ia._label(a["span"]),
        "top10": str((top10 * 100 / total).quantize(Decimal("1"))) if total else "0",
        "owed": _money(sum((g["owed"] for g in every), ZERO)),
        "overdue": _money(sum((g["overdue"] for g in every), ZERO)),
        "overdue_customers": len(overdue),
        "invoices": sum(g["invoice_count"] for g in every),
        "grades": {x: sum(1 for g in every if g["grade"] == x) for x in "ABC"},
        "by_state": by_state,
        "watch": watch[:8],
    }


def out(g: dict) -> dict:
    return {
        "key": g["key"],
        "ledger_id": g["ids"][0],
        "ids": g["ids"],
        "name": g["name"],
        "names": g["names"],
        "gstin": g["gstin"],
        "state": g["state"],
        "salesman": g["salesman"],
        "invoices": g["invoice_count"],
        "taxable": _money(g["taxable"]),
        "gst": _money(g["gst"]),
        "notes": _money(-g["notes"]),
        "net": _money(g["net"]),
        "share": str(g["share"]),
        "prev_net": None if g["prev_net"] is None else _money(g["prev_net"]),
        "change": None if g["change"] is None else str(g["change"]),
        "new": g["new"],
        "owed": _money(g["owed"]),
        "overdue": _money(g["overdue"]),
        "last": g["last"],
        "grade": g["grade"],
        "score": g["score"],
        "grade_note": g["grade_note"],
    }


def items_of(company, a: dict, key: str, params) -> list[dict]:
    """The items one line's customer(s) bought, biggest net value first."""
    g = next((x for x in a["every"] if x["key"] == key), None)
    if g is None:
        return []
    group = params.get("group", "")
    within = ia._subtree(int(group)) if group.isdigit() else None
    rows: dict[tuple, dict] = {}

    def add(item_id, code, name, unit, invoice, qty, taxable, note):
        k = (item_id, unit)
        r = rows.setdefault(
            k,
            {"item_id": item_id, "code": code, "name": name, "unit": unit, "invoices": set(),
             "qty": ZERO, "taxable": ZERO, "notes": ZERO},
        )  # fmt: skip
        if invoice:
            r["invoices"].add(invoice)
        r["qty"] += qty
        if note:
            r["notes"] += taxable
        else:
            r["taxable"] += taxable

    lines = SalesInvoiceLine.objects.filter(
        invoice__company=company,
        invoice__status=SalesInvoice.SUBMITTED,
        invoice__invoice_date__gte=a["start"],
        invoice__invoice_date__lte=a["end"],
        invoice__customer_id__in=g["ids"],
    )
    lines = _within(lines, params, "invoice__")
    if within is not None:
        lines = lines.filter(item__item_group_id__in=within)
    for r in lines.values(
        "item_id", "item__item_number", "item__name", "unit__short_name", "invoice_id", "qty",
        "taxable",
    ):  # fmt: skip
        add(r["item_id"], r["item__item_number"], r["item__name"], r["unit__short_name"],
            r["invoice_id"], r["qty"], r["taxable"], False)  # fmt: skip
    if params.get("notes", "1") == "1":
        notes = CreditNoteLine.objects.filter(
            note__company=company,
            note__status=CreditNote.SUBMITTED,
            note__note_date__gte=a["start"],
            note__note_date__lte=a["end"],
            note__customer_id__in=g["ids"],
        )
        notes = _within(notes, params, "note__")
        if within is not None:
            notes = notes.filter(item__item_group_id__in=within)
        for r in notes.values(
            "item_id", "item__item_number", "item__name", "unit__short_name", "qty", "taxable",
            "note__kind",
        ):  # fmt: skip
            back = -r["qty"] if r["note__kind"] != CreditNote.RATE else ZERO
            add(r["item_id"], r["item__item_number"], r["item__name"], r["unit__short_name"],
                None, back, r["taxable"], True)  # fmt: skip
    total = sum((r["taxable"] - r["notes"] for r in rows.values()), ZERO)
    out = []
    for r in sorted(rows.values(), key=lambda r: -(r["taxable"] - r["notes"])):
        net = r["taxable"] - r["notes"]
        q = f"{r['qty']:f}"
        out.append(
            {
                "item_id": r["item_id"],
                "code": r["code"],
                "name": r["name"],
                "invoices": len(r["invoices"]),
                "qty": q.rstrip("0").rstrip(".") if "." in q else q,
                "unit": r["unit"],
                "taxable": _money(r["taxable"]),
                "notes": _money(-r["notes"]),
                "net": _money(net),
                "share": str((net * 100 / total).quantize(Decimal("0.1"))) if total else "0",
            }
        )
    return out


def _pickers(company) -> dict:
    states = (
        Ledger.objects.filter(company=company, sales_invoices__status=SalesInvoice.SUBMITTED)
        .exclude(party__state_code="")
        .values_list("party__state_code", flat=True)
        .distinct()
    )
    return {
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
        "groups": [
            {"id": g.pk, "name": g.name}
            for g in ItemGroup.objects.filter(is_active=True).order_by("name")
        ],
        "salesmen": [
            {"id": p.pk, "name": p.name}
            for p in SalesPerson.objects.filter(is_salesman=True).order_by("name", "pk")
        ],
        "states": sorted(
            ({"id": c, "name": india.STATES[c]} for c in set(states) if c in india.STATES),
            key=lambda s: s["name"],
        ),
    }


class CustomerSummaryView(APIView):
    """GET companies/<id>/customer-sales-summary/?from=&to=&compare=last_year|previous|none
    &salesman=&state=&group=&branch=&notes=1&same_pan=1&page=&sort= and the searches.
    ?all=1: every row. ?items=<key>: the items of one line."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        a = summary_data(company, params)
        if key := params.get("items", ""):
            return Response({"results": items_of(company, a, key, params)})
        rows = a["rows"]
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "to": a["end"],
            "summary": summary(a),
            "totals": {
                **{
                    k: _money(sum((g[k] for g in rows), ZERO))
                    for k in ("taxable", "gst", "net", "owed", "overdue")
                },
                "notes": _money(-sum((g["notes"] for g in rows), ZERO)),
                "invoices": sum(g["invoice_count"] for g in rows),
            },
        }
        return ia.paging_response(params, head, rows, out)


# The print -------------------------------------------------------------------------


def summary_pdf(company, params) -> bytes:
    from reportlab.platypus import Spacer

    from buying.payables_pdf import DEEP, INK, LEAF, RED, SUB, _build, _grid, _heading, _Kit, _width

    a = summary_data(company, params)
    rows = a["rows"]
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    shown = [f"Compared with {s['compare_label']}" if s["compare_label"] else "No comparison"]
    shown.append(
        "Less credit notes" if params.get("notes", "1") == "1" else "Credit notes left out"
    )
    if params.get("same_pan") == "1":
        shown.append("Same PAN as one customer")
    story = [
        _heading(
            kit,
            _letterhead(company),
            "CUSTOMER-WISE SALES SUMMARY",
            [period, " · ".join(shown), f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]

    def cell(main, note="", right=False, ink=INK, note_ink=SUB):
        text = kit.t(main)
        if note:
            text += f'<br/><font size="{S.NOTE}" color="{note_ink}">{kit.t(note)}</font>'
        align = "right" if right else "left"
        return kit.p(text, size=kit.size, lead=kit.size * 1.25, colour=ink, align=align)

    def amt(v) -> str:
        return printout.indian(_money(v)) if v else ""

    compare = bool(s["compare_label"])
    heads = [("Customer · GSTIN · State", False), ("Salesman", False), ("Invoices", True)]
    heads += [("Taxable ₹", True), ("GST ₹", True), ("Credit Notes ₹", True)]
    heads += [("Net Sales ₹", True), ("Share", True)]
    if compare:
        heads.append((f"vs {s['compare_label']}", True))
    heads += [("Still Owed ₹", True), ("Overdue ₹", True), ("Last Invoice", False)]
    heads.append(("Grade", False))
    body = []
    for g in rows:
        ch = g["change"]
        row = [
            cell(g["name"], " · ".join(x for x in (g["gstin"], g["state"]) if x)),
            cell(g["salesman"]),
            cell(str(g["invoice_count"]), right=True),
            cell(amt(g["taxable"]), right=True),
            cell(amt(g["gst"]), right=True),
            cell(amt(-g["notes"]), right=True, ink=RED),
            cell(amt(g["net"]), right=True),
            cell(f"{g['share']}%", right=True),
        ]
        if compare:
            text = "new" if g["new"] else "" if ch is None else f"{'+' if ch >= 0 else ''}{ch}%"
            row.append(cell(text, right=True, ink=RED if ch is not None and ch < 0 else LEAF))
        row += [
            cell(amt(g["owed"]), right=True),
            cell(amt(g["overdue"]), right=True, ink=RED),
            cell(_dmy(g["last"])),
            cell(g["grade"], f"{g['score']}/100", ink=DEEP if g["grade"] == "A" else RED),
        ]
        body.append(row)
    total = [kit.cell(f"Total: {len(rows)} customer{'s' if len(rows) != 1 else ''}", bold=True)]
    total += [kit.cell(""), kit.cell(str(sum(g["invoice_count"] for g in rows)), right=True)]
    for k in ("taxable", "gst"):
        total.append(kit.cell(amt(sum((g[k] for g in rows), ZERO)), right=True, bold=True))
    total.append(kit.cell(amt(-sum((g["notes"] for g in rows), ZERO)), right=True, bold=True))
    total.append(kit.cell(amt(sum((g["net"] for g in rows), ZERO)), right=True, bold=True))
    total.append(kit.cell(""))
    if compare:
        total.append(kit.cell("" if s["change"] is None else f"{s['change']}%", right=True))
    for k in ("owed", "overdue"):
        total.append(kit.cell(amt(sum((g[k] for g in rows), ZERO)), right=True, bold=True))
    total += [kit.cell(""), kit.cell("")]
    body.append(total)
    shares = [0.19, 0.07, 0.05, 0.09, 0.07, 0.08, 0.09, 0.05]
    if compare:
        shares.append(0.06)
    shares += [0.08, 0.07, 0.06]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    return _build(
        story,
        landscape=True,
        footer_text=f"Customer-wise Sales Summary · {company.name} · {period}",
        mark=print_mark.mark(company),
        title="Customer-wise Sales Summary",
    )


class CustomerSummaryPdfView(APIView):
    """GET companies/<id>/customer-sales-summary/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = summary_pdf(company, params)
        stem = printout._slug(
            f"customer-sales-summary-{params.get('from', '')}-to-{params.get('to', '')}"
        )
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
