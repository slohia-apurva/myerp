"""Reports › Sales › Salesman-wise › Salesman-wise Sales and Commission (Sidharth,
2026-12-16, preview mockups/salesman-sales-commission/2; fold-out customers under
the main column headings).

Each salesman's sales, credit notes, target, collections and commission for the
period. A report only: it posts nothing.

* The salesman of an invoice is the one on its sales order; a credit note goes to
  its invoice's salesman. Invoices whose order has none are "No salesman".
* "Commission %" and the monthly "Target ₹" are on the People record, each from a
  date (SalesPersonTerm). Commission uses the rate in force on each invoice's or
  credit note's date; the target for the period adds each month's target, part
  months by their days.
* "Commission On": "Net Sales" (sales less credit notes, before GST) or
  "Collected". "Collected" (2026-12-19, now that receipts exist) is what
  submitted receipts dated in the period settled on the salesman's invoices:
  money in, the customer's TDS and earlier advances set against them. Opening
  bills from the old books go to the customer ledger's salesman. Commission on
  collected is on the pre-GST share of it (the invoice's taxable value over its
  total), at the rate in force on the invoice's date, like Net Sales.
* Watch "Uncollected": a salesman's invoices more than 30 days past due today.
"""

from __future__ import annotations

import calendar
import datetime
from collections import defaultdict
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.api import _letterhead
from buying.purchase_mis import months
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import SalesPerson, SalesPersonTerm
from selling.api import VIEW, _check, _company
from selling.item_analysis import _branch_q
from selling.models import (
    CreditNote,
    CreditNoteLine,
    Receipt,
    ReceiptLine,
    SalesInvoice,
    SalesInvoiceLine,
)

ZERO = Decimal("0")
HUNDRED = Decimal("100")
NONE_KEY = "none"
BASES = ("net", "collected")
HIGH_RETURNS = Decimal("5")
_money = ia._money
_dmy = ia._dmy
SEARCHES = {"name": ["name"]}
SORTS = {
    "name": "name",
    "customers": "customers",
    "invoices": "invoices",
    "sales": "sales",
    "notes": "notes",
    "net": "net",
    "target": "target",
    "achieved": "achieved",
    "commission": "commission",
    "last_year": "last_year",
}


def _pct(part, whole) -> Decimal | None:
    if not whole:
        return None
    return (part * HUNDRED / whole).quantize(Decimal("0.1"))


def _back(d: datetime.date) -> datetime.date:
    try:
        return d.replace(year=d.year - 1)
    except ValueError:  # 29 February
        return d.replace(year=d.year - 1, day=28)


def _salesman_of(invoice_ids) -> dict[int, int]:
    """The salesman on each invoice's sales order (the first one found)."""
    out: dict[int, int] = {}
    rows = SalesInvoice.objects.filter(pk__in=set(invoice_ids)).values_list(
        "pk", "delivery_notes__order__salesman_id"
    )
    for pk, person in rows.order_by("pk", "delivery_notes__order_id"):
        if person and pk not in out:
            out[pk] = person
    return out


def facts(company, start, end, params) -> list[dict]:
    """One fact per invoice and per credit note in the dates: who, what, how much."""
    branch = params.get("branch", "")
    out: list[dict] = []
    q = SalesInvoiceLine.objects.filter(
        invoice__company=company,
        invoice__status=SalesInvoice.SUBMITTED,
        invoice__invoice_date__gte=start,
        invoice__invoice_date__lte=end,
    )
    if branch.isdigit():
        q = q.filter(_branch_q(branch, "invoice__"))
    for r in q.values(
        "invoice_id",
        "invoice__invoice_date",
        "invoice__customer_id",
        "invoice__customer__name",
        "taxable",
    ):
        out.append(
            {
                "invoice": r["invoice_id"],
                "kind": "invoice",
                "date": r["invoice__invoice_date"],
                "customer_id": r["invoice__customer_id"],
                "customer": r["invoice__customer__name"],
                "sales": r["taxable"],
                "notes": ZERO,
            }
        )
    q = CreditNoteLine.objects.filter(
        note__company=company,
        note__status=CreditNote.SUBMITTED,
        note__note_date__gte=start,
        note__note_date__lte=end,
    )
    if branch.isdigit():
        q = q.filter(_branch_q(branch, "note__"))
    for r in q.values(
        "note__invoice_id",
        "note__note_date",
        "note__customer_id",
        "note__customer__name",
        "taxable",
    ):
        out.append(
            {
                "invoice": r["note__invoice_id"],
                "kind": "note",
                "date": r["note__note_date"],
                "customer_id": r["note__customer_id"],
                "customer": r["note__customer__name"],
                "sales": ZERO,
                "notes": r["taxable"],
            }
        )
    out += _collected(company, start, end, branch)
    who = _salesman_of(f["invoice"] for f in out if f["invoice"])
    for f in out:
        f["person"] = f["person"] if "person" in f else who.get(f["invoice"])
    if (m := params.get("salesman", "")).isdigit():
        out = [f for f in out if f["person"] == int(m)]
    elif m == NONE_KEY:
        out = [f for f in out if f["person"] is None]
    return out


def _collected(company, start, end, branch: str) -> list[dict]:
    """One fact per receipt line dated in the period: what settled the invoice
    (money in, TDS and advances set), and its pre-GST share."""
    q = ReceiptLine.objects.filter(
        receipt__company=company,
        receipt__status=Receipt.SUBMITTED,
        receipt__receipt_date__gte=start,
        receipt__receipt_date__lte=end,
    )
    if branch.isdigit():
        q = q.filter(_branch_q(branch, "invoice__"))  # opening bills have no branch
    out = []
    for r in q.values(
        "invoice_id",
        "invoice__invoice_date",
        "invoice__taxable_total",
        "invoice__total",
        "receipt__receipt_date",
        "receipt__customer_id",
        "receipt__customer__name",
        "receipt__customer__salesman_id",
        "amount",
        "tds",
    ):
        got = r["amount"] + r["tds"]
        total = r["invoice__total"]
        fact = {
            "invoice": r["invoice_id"],
            "kind": "collected",
            "date": r["invoice__invoice_date"] or r["receipt__receipt_date"],
            "customer_id": r["receipt__customer_id"],
            "customer": r["receipt__customer__name"],
            "sales": ZERO,
            "notes": ZERO,
            "collected": got,
            "collected_taxable": got * r["invoice__taxable_total"] / total if total else got,
        }
        if r["invoice_id"] is None:  # an opening bill: the ledger's salesman
            fact["person"] = r["receipt__customer__salesman_id"]
        out.append(fact)
    return out


class Terms:
    """The dated commission rates and targets of the salesmen."""

    def __init__(self, people):
        self.by: dict[int, list[SalesPersonTerm]] = defaultdict(list)
        for t in SalesPersonTerm.objects.filter(person_id__in=set(people)).order_by("from_date"):
            self.by[t.person_id].append(t)

    def on(self, person, day: datetime.date) -> SalesPersonTerm | None:
        found = None
        for t in self.by.get(person, []):
            if t.from_date <= day:
                found = t
        return found

    def rate(self, person, day) -> Decimal:
        t = self.on(person, day)
        return t.commission_pct if t else ZERO

    def target(self, person, start: datetime.date, end: datetime.date) -> Decimal:
        total = ZERO
        for m in months(start, end):
            last = m.replace(day=calendar.monthrange(m.year, m.month)[1])
            first, upto = max(m, start), min(last, end)
            t = self.on(person, first)
            if t is None or not t.monthly_target:
                continue
            days = Decimal((upto - first).days + 1)
            total += t.monthly_target * days / Decimal(last.day)
        return total.quantize(Decimal("0.01"))

    def has(self, person) -> bool:
        return bool(self.by.get(person))


def _group(fs, terms: Terms, basis: str, key) -> dict:
    groups: dict = {}
    for f in fs:
        g = groups.setdefault(
            key(f),
            {
                "customers": set(),
                "invoices": set(),
                "sales": ZERO,
                "notes": ZERO,
                "collected": ZERO,
                "collected_taxable": ZERO,
                "commission": ZERO,
                "rates": set(),
            },
        )
        g["sales"] += f["sales"]
        g["notes"] += f["notes"]
        if f["kind"] == "collected":
            g["collected"] += f["collected"]
            g["collected_taxable"] += f["collected_taxable"]
        else:
            g["customers"].add(f["customer_id"])
        if f["kind"] == "invoice":
            g["invoices"].add(f["invoice"])
        if f["person"] is not None:
            rate = terms.rate(f["person"], f["date"])
            if f["kind"] != "collected":
                g["rates"].add(rate)
            if basis == "net":
                g["commission"] += (f["sales"] - f["notes"]) * rate / HUNDRED
            elif f["kind"] == "collected":
                g["commission"] += f["collected_taxable"] * rate / HUNDRED
    return groups


def report_data(company, params) -> dict:
    today = timezone.localdate()
    start = ia._day(params, "from") or today.replace(day=1)
    end = ia._day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    basis = params.get("basis", "net") or "net"
    if basis not in BASES:
        raise ValidationError({"basis": ["Pick net or collected."]})
    every = facts(company, start, end, params)
    wants_last = params.get("last_year") == "1"
    then = facts(company, _back(start), _back(end), params) if wants_last else []
    people_ids = {f["person"] for f in every + then if f["person"]}
    if (m := params.get("salesman", "")).isdigit():
        people_ids.add(int(m))
    else:
        people_ids |= set(
            SalesPerson.objects.filter(
                is_salesman=True, is_active=True, terms__isnull=False
            ).values_list("pk", flat=True)
        )
    terms = Terms(people_ids)
    names = dict(SalesPerson.objects.filter(pk__in=people_ids).values_list("pk", "name"))
    groups = _group(every, terms, basis, lambda f: f["person"])
    before = _group(then, terms, basis, lambda f: f["person"])
    rows = []
    for person in sorted(
        set(groups) | {p for p in people_ids if terms.has(p)},
        key=lambda p: (p is None, names.get(p, "")),
    ):
        if person is None and params.get("salesman", "").isdigit():
            continue
        g = groups.get(person) or {
            "customers": set(),
            "invoices": set(),
            "sales": ZERO,
            "notes": ZERO,
            "collected": ZERO,
            "collected_taxable": ZERO,
            "commission": ZERO,
            "rates": set(),
        }
        net = g["sales"] - g["notes"]
        target = terms.target(person, start, end) if person else ZERO
        rate = terms.rate(person, end) if person else None
        last = before.get(person)
        rows.append(
            {
                "key": str(person) if person else NONE_KEY,
                "id": person,
                "name": names.get(person, "") if person else "No salesman",
                "customers": len(g["customers"]),
                "invoices": len(g["invoices"]),
                "sales": g["sales"],
                "notes": g["notes"],
                "net": net,
                "target": target if person else None,
                "achieved": _pct(net, target) if target else None,
                "collected": g["collected"],
                "collected_taxable": g["collected_taxable"],
                "rate": rate,
                "rates_changed": len(g["rates"]) > 1,
                "commission": g["commission"].quantize(Decimal("0.01")) if person else None,
                "last_year": None
                if not wants_last
                else (last["sales"] - last["notes"] if last else ZERO),
                "returns_pct": _pct(g["notes"], g["sales"]),
            }
        )
    shown = list(rows)
    for field, keys in SEARCHES.items():
        for word in paging.words(params.get(field, "")):
            w = word.lower()
            shown = [x for x in shown if any(w in str(x[k] or "").lower() for k in keys)]
    sort = params.get("sort", "")
    if f := SORTS.get(sort.removeprefix("-")):

        def value(x):
            v = x[f]
            return v.lower() if isinstance(v, str) else v

        have = [x for x in shown if x[f] not in (None, "")]
        empty = [x for x in shown if x[f] in (None, "")]
        have.sort(key=value, reverse=sort.startswith("-"))
        shown = have + empty
    return {
        "start": start,
        "end": end,
        "today": today,
        "basis": basis,
        "company": company,
        "every": every,
        "rows": rows,
        "shown": shown,
        "terms": terms,
    }


def summary(a: dict) -> dict:
    rows, every, today, end = a["rows"], a["every"], a["today"], a["end"]
    named = [r for r in rows if r["id"]]
    net = sum((r["net"] for r in rows), ZERO)
    target = sum((r["target"] or ZERO for r in named), ZERO)
    commission = sum((r["commission"] or ZERO for r in named), ZERO)
    collected = sum((r["collected"] for r in rows), ZERO)
    # Against net sales (before GST), so the share of it that came in, before GST.
    collected_taxable = sum((r["collected_taxable"] for r in rows), ZERO)
    top = max(named, key=lambda r: r["net"], default=None)
    nobody = next((r for r in rows if r["id"] is None), None)
    watch = []
    left = (end - today).days if a["start"] <= today <= end else None
    for r in named:
        if r["achieved"] is not None and r["achieved"] < HUNDRED:
            note = f"{r['name']} {r['achieved']}% of target"
            if left is not None:
                note += f" with {left} day{'s' if left != 1 else ''} left"
            watch.append({"kind": "below", "label": "Below target", "note": note})
    for r in named:
        if r["returns_pct"] is not None and r["returns_pct"] > HIGH_RETURNS:
            by: dict[str, Decimal] = defaultdict(lambda: ZERO)
            for f in every:
                if f["person"] == r["id"]:
                    by[f["customer"]] += f["notes"]
            worst = max(by.items(), key=lambda x: x[1])[0] if by else ""
            watch.append(
                {
                    "kind": "returns",
                    "label": "High returns",
                    "note": f"{r['name']}: credit notes {r['returns_pct']}% of sales"
                    + (f" ({worst})" if worst else ""),
                }
            )
    if nobody and nobody["invoices"]:
        watch.append(
            {
                "kind": "nobody",
                "label": "No salesman",
                "note": f"{nobody['invoices']} invoice{'s' if nobody['invoices'] != 1 else ''} "
                "from orders with no salesman",
            }
        )
    for name, late in _uncollected(a, named):
        watch.append(
            {
                "kind": "uncollected",
                "label": "Uncollected",
                "note": f"{name}: ₹{_money(late)} of sales overdue over {LATE_DAYS} days",
            }
        )
    missing = [r["name"] for r in named if r["net"] and not a["terms"].has(r["id"])]
    if missing:
        watch.append(
            {
                "kind": "terms",
                "label": "No commission set",
                "note": ", ".join(missing[:5]) + (" and others" if len(missing) > 5 else ""),
            }
        )
    return {
        "net": _money(net),
        "target": _money(target),
        "vs_target": None if not target else str(_pct(net, target)),
        "collected": _money(collected),
        "collected_pct": None if not net else str(_pct(collected_taxable, net)),
        "commission": _money(commission),
        "basis": a["basis"],
        "top": {"name": top["name"], "net": _money(top["net"])} if top and top["net"] else None,
        "nobody": {"net": _money(nobody["net"]), "invoices": nobody["invoices"]}
        if nobody
        else None,
        "months": _months(a),
        "watch": watch,
    }


LATE_DAYS = 30


def _uncollected(a: dict, named: list[dict]) -> list[tuple[str, Decimal]]:
    """Each salesman's invoices more than LATE_DAYS past due today, biggest first."""
    from selling import receivables

    company = a["company"]
    bills = receivables.open_bills(
        company,
        receivables.Asked(
            as_on=a["today"],
            by_bill=False,
            branch=None,
            salesman=None,
            customer=None,
            overdue=True,
            over_limit=False,
        ),
    )
    late = [b for b in bills if b.late > LATE_DAYS and b.balance > 0]
    who = _salesman_of(b.invoice_id for b in late if b.invoice_id)
    by: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for b in late:
        person = who.get(b.invoice_id) if b.invoice_id else b.supplier.salesman_id
        if person:
            by[person] += b.balance
    names = {r["id"]: r["name"] for r in named}
    return sorted(((names[p], v) for p, v in by.items() if p in names), key=lambda x: -x[1])[:3]


def _months(a: dict) -> dict:
    """Net sales by month for the five biggest salesmen."""
    rows = sorted((r for r in a["rows"] if r["id"]), key=lambda r: -r["net"])[:5]
    ids = [r["id"] for r in rows]
    spans = months(a["start"], a["end"])
    by: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    for f in a["every"]:
        if f["person"] in ids:
            by[(f["person"], f["date"].replace(day=1))] += f["sales"] - f["notes"]
    return {
        "people": [r["name"] for r in rows],
        "months": [
            {"short": m.strftime("%b"), "values": [_money(by[(p, m)]) for p in ids]}
            for m in spans[-12:]
        ],
    }


def _num(v) -> str | None:
    return None if v is None else _money(v)


def out(x: dict) -> dict:
    return {
        "key": x["key"],
        "id": x["id"],
        "name": x["name"],
        "customers": x["customers"],
        "invoices": x["invoices"],
        "sales": _money(x["sales"]),
        "notes": _money(x["notes"]),
        "net": _money(x["net"]),
        "target": _num(x["target"]),
        "achieved": None if x["achieved"] is None else str(x["achieved"]),
        "collected": _money(x["collected"]),
        "rate": None if x["rate"] is None else str(x["rate"]),
        "rates_changed": x["rates_changed"],
        "commission": _num(x["commission"]),
        "last_year": _num(x["last_year"]),
    }


def customers_of(a: dict, key: str) -> list[dict]:
    """The fold-out: one salesman's customers, biggest first."""
    person = None if key == NONE_KEY else (int(key) if key.isdigit() else -1)
    fs = [f for f in a["every"] if f["person"] == person]
    groups = _group(fs, a["terms"], a["basis"], lambda f: (f["customer_id"], f["customer"]))
    rows = []
    for (cid, name), g in groups.items():
        net = g["sales"] - g["notes"]
        rates = sorted(g["rates"])
        rows.append(
            {
                "id": cid,
                "name": name,
                "invoices": len(g["invoices"]),
                "sales": _money(g["sales"]),
                "notes": _money(g["notes"]),
                "net": _money(net),
                "collected": _money(g["collected"]),
                "rate": str(rates[-1]) if rates else None,
                "commission": _money(g["commission"]) if person else None,
                "_net": net,
            }
        )
    rows.sort(key=lambda r: (-r["_net"], r["name"]))
    for r in rows:
        del r["_net"]
    return rows


class SalesmanSalesView(APIView):
    """GET companies/<id>/salesman-sales/?from=&to=&basis=net|collected&salesman=
    &branch=&last_year=1&page=&sort=&name=. ?all=1: every row. ?lines=<salesman id or
    none>: that salesman's customers."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        a = report_data(company, params)
        if key := params.get("lines", ""):
            return Response({"results": customers_of(a, key)})
        rows = a["shown"]
        head = {
            "company_name": company.name,
            "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
            "salesmen": [
                {"id": p.pk, "name": p.name}
                for p in SalesPerson.objects.filter(is_salesman=True).order_by("name", "pk")
            ],
            "from": a["start"],
            "to": a["end"],
            "summary": summary(a),
            "totals": _totals(rows),
        }
        return ia.paging_response(params, head, rows, out)


def _totals(rows) -> dict:
    def total(k):
        return _money(sum((r[k] or ZERO for r in rows), ZERO))

    return {
        "customers": sum(r["customers"] for r in rows),
        "invoices": sum(r["invoices"] for r in rows),
        "sales": total("sales"),
        "notes": total("notes"),
        "net": total("net"),
        "target": total("target"),
        "collected": total("collected"),
        "commission": total("commission"),
        "last_year": total("last_year"),
    }


# The print -------------------------------------------------------------------------


def salesman_pdf(company, params) -> bytes:
    from reportlab.platypus import Spacer

    from buying.payables_pdf import INK, RED, _build, _grid, _heading, _Kit, _width

    a = report_data(company, params)
    rows = a["shown"]
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    basis = "Net Sales" if a["basis"] == "net" else "Collected"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "SALESMAN-WISE SALES AND COMMISSION",
            [period, f"Commission on: {basis}", f"Commission ₹{printout.indian(s['commission'])}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]

    def cell(main, right=False, ink=INK, bold=False):
        if ink is INK:
            return kit.cell(main or "", right=right, bold=bold)
        align = "right" if right else "left"
        return kit.p(
            kit.t(main or ""), size=kit.size, lead=kit.size * 1.25, colour=ink, align=align
        )

    def rupee(v):
        return printout.indian(v) if v not in (None, "") else ""

    heads = [("Salesman", False), ("Customers", True), ("Invoices", True), ("Sales ₹", True)]
    heads += [
        ("Credit Notes ₹", True),
        ("Net Sales ₹", True),
        ("Target ₹", True),
        ("Achieved", True),
    ]
    heads += [("Collected ₹", True), ("Commission %", True), ("Commission ₹", True)]
    body = []
    for x in rows:
        o = out(x)
        low = o["achieved"] is not None and Decimal(o["achieved"]) < HUNDRED
        body.append(
            [
                cell(o["name"]),
                cell(str(o["customers"]), right=True),
                cell(str(o["invoices"]), right=True),
                cell(rupee(o["sales"]), right=True),
                cell(rupee(o["notes"]), right=True),
                cell(rupee(o["net"]), right=True, bold=True),
                cell(rupee(o["target"]), right=True),
                cell(
                    f"{o['achieved']}%" if o["achieved"] else "",
                    right=True,
                    ink=RED if low else INK,
                ),
                cell(rupee(o["collected"]) if Decimal(o["collected"]) else "", right=True),
                cell(f"{o['rate']}%" if o["rate"] else "", right=True),
                cell(rupee(o["commission"]), right=True, bold=True),
            ]
        )
    t = _totals(rows)
    body.append(
        [kit.cell("Total", bold=True), kit.cell(str(t["customers"]), right=True, bold=True)]
        + [kit.cell(str(t["invoices"]), right=True, bold=True)]
        + [
            kit.cell(rupee(t[k]), right=True, bold=True)
            for k in ("sales", "notes", "net", "target")
        ]
        + [kit.cell(""), kit.cell(rupee(t["collected"]), right=True, bold=True), kit.cell("")]
        + [kit.cell(rupee(t["commission"]), right=True, bold=True)]
    )
    shares = [0.16, 0.07, 0.07, 0.1, 0.09, 0.1, 0.09, 0.07, 0.08, 0.07]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    return _build(
        story,
        landscape=True,
        footer_text=f"Salesman-wise Sales and Commission · {company.name} · {period}",
        mark=print_mark.mark(company),
        title="Salesman-wise Sales and Commission",
    )


class SalesmanSalesPdfView(APIView):
    """GET companies/<id>/salesman-sales/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        pdf = salesman_pdf(company, params)
        stem = printout._slug(f"salesman-sales-{params.get('from', '')}-to-{params.get('to', '')}")
        response = HttpResponse(pdf, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
