"""Reports › Sales › Receivables › Payment Due and Cash Inflow (Sidharth, 2026-12-16,
preview mockups/payment-due-cash-inflow/1; fold-out lines under the main column
headings). The sales twin of Payment Due and Cash Outflow (buying/cash_outflow.py).

The money customers should pay, week by week from a day ("As On") for a number of
weeks ahead, in three kinds:

* Invoices due: what is still owed on submitted sales invoices and opening bills
  from the old books, on the dates of their credit term's parts (the same figures
  as Accounts Receivable, selling/receivables.py).
* Delivered, not billed: delivery note lines not yet invoiced, at the order rate
  with GST, due the customer's credit days after the delivery note date.
* Orders to bill ("Include Open Orders"): what is still to deliver on open sales
  orders, valued the same way, due the credit days after "Delivery By".

Invoices whose date has passed are "Overdue"; an estimate whose date has passed
falls in the first week. Lines due after the weeks asked for are "Later". Money
received (selling/receipts.py, with the customer's TDS) comes off the invoices
as on Accounts Receivable. Advances already received come off (2026-12-30):
one against an order off that order's not-billed deliveries, then its open
lines; a plain On Account one off the customer's invoices, then deliveries,
then orders (cash_outflow.take_advances). "Pays In (avg)" (2026-12-19) is how many days each
customer actually took over the last 12 months: from the invoice (or opening
bill) date to the date of each receipt that settled it, weighted by the amount
settled (money, TDS and advances set); "Avg Days to Pay" is the same over all
customers. "Slow payer" in Watch: paying 15 days or more beyond the credit days.

One row per customer against the weeks (25 a page, searches, sorts, ?all=1 for
Print, PDF and Excel); ?lines=<customer> gives that customer's lines.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.db.models import F, Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import cash_outflow as co
from buying import item_analysis as ia
from buying.api import _letterhead
from core import print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import CreditTermPart, Ledger, SalesPerson
from selling import order_advances
from selling import receivables as rc
from selling.api import VIEW, _check, _company
from selling.models import (
    DeliveryNote,
    DeliveryNoteLine,
    SalesInvoice,
    SalesInvoiceLine,
    SalesOrder,
    SalesOrderLine,
)

ZERO = Decimal("0")
INVOICE, UNBILLED, ORDER = "invoice", "unbilled", "order"
KINDS = (INVOICE, UNBILLED, ORDER)
KIND_NAMES = {INVOICE: "Invoices due", UNBILLED: "Delivered, not billed", ORDER: "Orders to bill"}
KIND_HOW = {
    INVOICE: "invoice due date (credit term)",
    UNBILLED: "DN date + customer's credit days",
    ORDER: "Delivery By + credit days",
}
SHOWN_WEEKS = 6  # weeks shown one by one in the table; the rest add up
SEARCHES = {"name": ("name",)}
SORTS = {
    "name": "name",
    "overdue": "overdue",
    "total": "total",
    "days": "days",
    "pays_in": "pays_in",
}
SLOW_BY = 15  # days beyond the credit days that make a slow payer
_money = ia._money
_dmy = ia._dmy


def paying_days(company, customers, as_on) -> dict:
    """Per customer: (amount-weighted days from bill to receipt, amount) over the
    receipts of the 12 months to `as_on`; key None holds everyone together."""
    from selling.models import Receipt, ReceiptLine

    rows = ReceiptLine.objects.filter(
        receipt__company=company,
        receipt__status=Receipt.SUBMITTED,
        receipt__receipt_date__lte=as_on,
        receipt__receipt_date__gt=as_on - datetime.timedelta(days=365),
    )
    if customers is not None:
        rows = rows.filter(receipt__customer_id__in=list(customers))
    weight: dict = {}
    for cid, day, inv_day, ob_day, amount, tds in rows.values_list(
        "receipt__customer_id",
        "receipt__receipt_date",
        "invoice__invoice_date",
        "opening_bill__bill_date",
        "amount",
        "tds",
    ):
        got = amount + tds
        took = max((day - (inv_day or ob_day)).days, 0)
        for k in (cid, None):
            w = weight.setdefault(k, [ZERO, ZERO])
            w[0] += got * took
            w[1] += got
    return {k: (round(d / a) if a else None, a) for k, (d, a) in weight.items()}


def _credit_days(term) -> int:
    """The days a customer's credit term gives after the bill (its longest part)."""
    parts = [p for p in co._parts(term) if p.event != CreditTermPart.ORDER]
    return max((p.days for p in parts), default=0)


def _gross(line) -> Decimal:
    total = line.taxable + line.cgst + line.sgst + line.igst
    return total / line.qty if line.qty else ZERO


def _invoice_lines(company, start, a: rc.Asked, seen=None) -> list[dict]:
    out = []
    bills = rc.open_bills(company, a)
    if seen is not None:
        seen.extend(bills)
    terms = dict(
        SalesInvoice.objects.filter(
            pk__in=[b.invoice_id for b in bills if b.invoice_id]
        ).values_list("pk", "credit_term__name")
    )
    for b in bills:
        c = b.supplier
        parts = [(d, amt) for d, amt in b.open_parts if amt > 0]
        for n, (due, amount) in enumerate(parts):
            how = [
                f"{terms.get(b.invoice_id) or 'due on the invoice date'}"
                if b.invoice_id
                else "old books"
            ]
            if len(parts) > 1:
                how.append(f"part {n + 1} of {len(parts)}")
            out.append(
                {
                    "id": f"{b.key}-{n}",
                    "kind": INVOICE,
                    "customer_id": c.pk,
                    "customer": c.name,
                    "doc": b.bill_no,
                    "doc_page": "sales-invoices" if b.invoice_id else "",
                    "doc_id": b.invoice_id,
                    "date": b.bill_date,
                    "due": due,
                    "amount": amount,
                    "how": " · ".join(how),
                }
            )
    return out


def _scope(q, prefix, a: rc.Asked):
    if a.branch:
        q = q.filter(**{f"{prefix}branch_id": a.branch})
    if a.customer:
        q = q.filter(**{f"{prefix}customer_id": a.customer})
    if a.salesman:
        q = q.filter(**{f"{prefix}customer__salesman_id": a.salesman})
    return q


def _unbilled_lines(company, start, a: rc.Asked) -> list[dict]:
    lines = _scope(
        DeliveryNoteLine.objects.filter(
            note__company=company, note__status=DeliveryNote.SUBMITTED, note__note_date__lte=start
        ),
        "note__",
        a,
    ).select_related("note__customer__party__credit_term", "order_line")
    billed = dict(
        SalesInvoiceLine.objects.filter(
            note_line__in=lines,
            invoice__status=SalesInvoice.SUBMITTED,
            invoice__invoice_date__lte=start,
        )
        .values("note_line_id")
        .annotate(t=Sum("qty"))
        .values_list("note_line_id", "t")
    )
    by: dict[int, dict] = {}
    for ln in lines.prefetch_related("note__customer__party__credit_term__parts"):
        left = ln.qty - (billed.get(ln.pk) or ZERO)
        if left <= 0:
            continue
        n = ln.note
        g = by.setdefault(n.pk, {"note": n, "value": ZERO})
        g["value"] += left * _gross(ln)
    out = []
    for g in by.values():
        n = g["note"]
        c = n.customer
        days = _credit_days(c.party.credit_term if c.party_id else None)
        out.append(
            {
                "id": f"dn-{n.pk}",
                "kind": UNBILLED,
                "customer_id": c.pk,
                "customer": c.name,
                "doc": n.number,
                "doc_page": "delivery-notes",
                "doc_id": n.pk,
                "order_id": n.order_id,
                "date": n.note_date,
                "due": n.note_date + datetime.timedelta(days=days),
                "amount": co._round(g["value"]),
                "how": f"est. · {days} days from delivery" if days else "est. · on delivery",
            }
        )
    return out


def _order_lines(company, start, a: rc.Asked) -> list[dict]:
    lines = _scope(
        SalesOrderLine.objects.filter(
            order__company=company,
            order__status__in=SalesOrder.OPEN,
            order__order_date__lte=start,
            closed_at__isnull=True,
            qty__gt=F("delivered_qty"),
        ),
        "order__",
        a,
    ).select_related("order__customer__party__credit_term", "order__credit_term")
    by: dict[int, dict] = {}
    for ol in lines.prefetch_related(
        "order__credit_term__parts", "order__customer__party__credit_term__parts"
    ):
        g = by.setdefault(ol.order_id, {"order": ol.order, "value": ZERO})
        g["value"] += (ol.qty - ol.delivered_qty) * _gross(ol)
    out = []
    for g in by.values():
        o = g["order"]
        c = o.customer
        term = o.credit_term or (c.party.credit_term if c.party_id else None)
        days = _credit_days(term)
        sent = o.delivery_date or start
        out.append(
            {
                "id": f"so-{o.pk}",
                "kind": ORDER,
                "customer_id": c.pk,
                "customer": c.name,
                "doc": o.number,
                "doc_page": "sales-orders",
                "doc_id": o.pk,
                "order_id": o.pk,
                "date": o.delivery_date,
                "due": sent + datetime.timedelta(days=days),
                "amount": co._round(g["value"]),
                "how": f"est. · {days} days from Delivery By"
                + ("" if o.delivery_date else " · no Delivery By"),
            }
        )
    return out


def all_lines(company, start, weeks, params) -> list[dict]:
    a = rc.Asked(
        as_on=start,
        by_bill=False,
        branch=co._int(params, "branch"),
        salesman=co._int(params, "salesman"),
        customer=co._int(params, "customer"),
        overdue=False,
        over_limit=False,
    )
    bills: list = []
    lines = _invoice_lines(company, start, a, bills) + _unbilled_lines(company, start, a)
    if params.get("orders", "1") != "0":
        lines += _order_lines(company, start, a)
    # Advances already received come off (2026-12-30): those against an order
    # off that order, plain On Account ones off the customer's invoices first.
    tagged = order_advances.left_on_orders(company, start)
    lines = co.take_advances(
        lines, tagged, co.free_advances(bills, tagged, "rv-"), INVOICE, "customer_id"
    )
    for x in lines:
        x["late"] = 0
        if x["due"] < start and x["kind"] == INVOICE:
            x["late"] = (start - x["due"]).days
            x["band"] = -1
        else:
            x["band"] = max(0, co.band_of(x["due"], start, weeks))
            if x["due"] < start:
                x["how"] += " · date passed"
    order = {k: n for n, k in enumerate(KINDS)}
    lines.sort(
        key=lambda x: (x["band"], x["due"], order[x["kind"]], x["customer"].lower(), x["id"])
    )
    return lines


def customer_rows(company, lines: list[dict], weeks: int, start) -> list[dict]:
    shown = min(weeks, SHOWN_WEEKS)
    by: dict[int, dict] = {}
    for x in lines:
        r = by.setdefault(
            x["customer_id"],
            {
                "id": x["customer_id"],
                "name": x["customer"],
                "overdue": ZERO,
                "weeks": [ZERO] * shown,
                "rest": ZERO,
                "later": ZERO,
                "total": ZERO,
                "lines": 0,
            },
        )
        r["lines"] += 1
        if x["band"] < 0:
            r["overdue"] += x["amount"]
        elif x["band"] < shown:
            r["weeks"][x["band"]] += x["amount"]
        elif x["band"] < weeks:
            r["rest"] += x["amount"]
        else:
            r["later"] += x["amount"]
            continue
        r["total"] += x["amount"]
    ledgers = Ledger.objects.filter(pk__in=list(by)).select_related("party__credit_term")
    limits = {}
    for led in ledgers.prefetch_related("party__credit_term__parts"):
        by[led.pk]["days"] = _credit_days(led.party.credit_term if led.party_id else None)
        limits[led.pk] = led.credit_limit or ZERO
    paid = paying_days(company, list(by), start)
    for r in by.values():
        r.setdefault("days", 0)
        r["limit"] = limits.get(r["id"]) or ZERO
        r["pays_in"] = paid.get(r["id"], (None, ZERO))[0]
    return sorted(by.values(), key=lambda r: (-r["total"], r["name"].lower()))


def report_data(company, params) -> dict:
    weeks = co.WEEKS[co._choice(params, "weeks", co.WEEKS, "13")]
    start = ia._day(params, "as_on") or timezone.localdate()
    lines = all_lines(company, start, weeks, params)
    customers = customer_rows(company, lines, weeks, start)
    rows = co._sort(co._search(customers, params, SEARCHES), params, SORTS)
    return {
        "company": company,
        "weeks": weeks,
        "start": start,
        "lines": lines,
        "customers": customers,
        "rows": rows,
    }


def _lakh(v: Decimal) -> str:
    return f"₹{(v / Decimal('100000')).quantize(Decimal('0.1'))} lakh"


def summary(a: dict, user=None, company=None) -> dict:
    lines, start, weeks = a["lines"], a["start"], a["weeks"]
    within = [x for x in lines if x["band"] < weeks]
    over = [x for x in lines if x["band"] < 0]
    week = [x for x in lines if x["band"] == 0]
    next4 = [x for x in lines if 0 <= x["band"] < 4]
    by_kind = []
    for k in KINDS:
        amt = sum((x["amount"] for x in within if x["kind"] == k), ZERO)
        by_kind.append(
            {"kind": k, "label": KIND_NAMES[k], "amount": _money(amt), "how": KIND_HOW[k]}
        )
    total = sum((x["amount"] for x in within), ZERO)
    days = [r["days"] for r in a["customers"]]
    chart = []
    for band in range(-1, min(weeks, 13)):
        here = [x for x in lines if x["band"] == band]
        chart.append(
            {
                "label": co.week_head(band, start, weeks) if band < 0 else _week_label(band, start),
                "values": [
                    _money(sum((x["amount"] for x in here if x["kind"] == k), ZERO)) for k in KINDS
                ],
            }
        )
    watch = []
    old = [x for x in over if x["late"] > 90]
    if old:
        n = len({x["customer_id"] for x in old})
        amt = sum((x["amount"] for x in old), ZERO)
        watch.append(
            {
                "kind": "old",
                "label": "Overdue 90+",
                "note": f"₹{printout.indian(_money(amt))} from {n} customer{'s' if n != 1 else ''} "
                "over 90 days",
            }
        )
    for r in a["customers"]:
        owed = sum(
            (x["amount"] for x in lines if x["customer_id"] == r["id"] and x["kind"] == INVOICE),
            ZERO,
        )
        if r["limit"] and owed > r["limit"]:
            watch.append(
                {
                    "kind": "limit",
                    "label": "Over credit limit",
                    "note": f"{r['name']} {_lakh(owed)} vs {_lakh(r['limit'])} limit",
                }
            )
    slow = [
        r
        for r in a["customers"]
        if r["pays_in"] is not None and r["pays_in"] >= r["days"] + SLOW_BY
    ]
    for r in sorted(slow, key=lambda r: -(r["pays_in"] - r["days"]))[:3]:
        terms = f"{r['days']}-day terms" if r["days"] else "terms on delivery"
        watch.append(
            {
                "kind": "slow",
                "label": "Slow payer",
                "note": f"{r['name']} pays in {r['pays_in']} days on {terms}",
            }
        )
    weekly = [(c["label"], sum((Decimal(v) for v in c["values"]), ZERO)) for c in chart[1:]]
    if weekly:
        label, amt = max(weekly, key=lambda w: w[1])
        if amt > 0:
            watch.append(
                {"kind": "big", "label": "Big week", "note": f"{label} {_lakh(amt)} expected"}
            )
    payables = None
    if user is not None and user.can("purchase.view"):
        out = co.all_lines(company, start, weeks, {})[0]
        paid = sum((x["amount"] for x in out if x["band"] < weeks), ZERO)
        payables = {"outflow": _money(paid), "net": _money(total - paid)}
    return {
        "overdue": _money(sum((x["amount"] for x in over), ZERO)),
        "overdue_customers": len({x["customer_id"] for x in over}),
        "week": _money(sum((x["amount"] for x in week), ZERO)),
        "next4": _money(sum((x["amount"] for x in next4), ZERO)),
        "total": _money(total),
        "weeks": weeks,
        "terms_avg": round(sum(days) / len(days)) if days else None,
        "pays_avg": paying_days(a["company"], None, start).get(None, (None, ZERO))[0],
        "by_kind": by_kind,
        "chart": chart,
        "payables": payables,
        "watch": watch,
    }


def _week_label(band: int, start) -> str:
    lo = start + datetime.timedelta(days=7 * band)
    hi = lo + datetime.timedelta(days=6)
    if lo.month == hi.month:
        return f"{lo.day}–{hi.day} {hi:%b}"
    return f"{lo.day} {lo:%b}–{hi.day} {hi:%b}"


def week_heads(a: dict) -> list[str]:
    return [_week_label(b, a["start"]) for b in range(min(a["weeks"], SHOWN_WEEKS))]


def customer_out(r: dict) -> dict:
    return {
        "key": str(r["id"]),
        "id": r["id"],
        "name": r["name"],
        "overdue": _money(r["overdue"]),
        "weeks": [_money(v) for v in r["weeks"]],
        "rest": _money(r["rest"]),
        "total": _money(r["total"]),
        "later": _money(r["later"]),
        "days": r["days"],
        "pays_in": r["pays_in"],
        "lines": r["lines"],
    }


def line_out(x: dict) -> dict:
    return {
        "id": x["id"],
        "kind": x["kind"],
        "kind_label": KIND_NAMES[x["kind"]],
        "doc": x["doc"],
        "doc_page": x["doc_page"],
        "doc_id": x["doc_id"],
        "date": x["date"],
        "due": x["due"],
        "band": x["band"],
        "late": x["late"],
        "amount": _money(x["amount"]),
        "how": x["how"],
    }


def _totals(a: dict) -> dict:
    rows = a["rows"]
    shown = min(a["weeks"], SHOWN_WEEKS)
    return {
        "overdue": _money(sum((r["overdue"] for r in rows), ZERO)),
        "weeks": [_money(sum((r["weeks"][k] for r in rows), ZERO)) for k in range(shown)],
        "rest": _money(sum((r["rest"] for r in rows), ZERO)),
        "total": _money(sum((r["total"] for r in rows), ZERO)),
        "later": _money(sum((r["later"] for r in rows), ZERO)),
    }


def _pickers(company) -> dict:
    return {
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
        "customers": [
            {"id": pk, "name": name}
            for pk, name in Ledger.objects.filter(company=company, party_side="customer")
            .order_by("name")
            .values_list("pk", "name")[:2000]
        ],
        "salesmen": [
            {"id": p.pk, "name": p.name}
            for p in SalesPerson.objects.filter(is_salesman=True).order_by("name", "pk")
        ],
    }


class CashInflowView(APIView):
    """GET companies/<id>/payment-due-cash-inflow/?as_on=&weeks=4|8|13|26&customer=
    &salesman=&branch=&orders=0|1&page=&sort=&name_text=. ?all=1: every customer.
    ?lines=<customer ledger id>: that customer's lines."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        a = report_data(company, params)
        if (key := params.get("lines", "")) != "":
            if not key.isdigit():
                raise ValidationError({"lines": ["Pick a customer."]})
            return Response(
                {"results": [line_out(x) for x in a["lines"] if x["customer_id"] == int(key)]}
            )
        head = {
            "company_name": company.name,
            **_pickers(company),
            "as_on": a["start"],
            "week_heads": week_heads(a),
            "summary": summary(a, request.user, company),
            "totals": _totals(a),
        }
        return ia.paging_response(params, head, a["rows"], customer_out)


# The print -------------------------------------------------------------------------------


def inflow_pdf(company, params) -> bytes:
    from reportlab.platypus import Spacer

    from buying.payables_pdf import RED, _build, _grid, _heading, _Kit, _width

    a = report_data(company, params)
    rows = a["rows"]
    if len(rows) > co.ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} customers is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    heads_w = week_heads(a)
    title = f"As on {_dmy(a['start'])} · {a['weeks']} weeks"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "PAYMENT DUE AND CASH INFLOW",
            [
                title,
                f"Overdue ₹{printout.indian(s['overdue'])}",
                f"{a['weeks']} weeks ₹{printout.indian(s['total'])}",
            ],
            width,
        ),
        Spacer(1, S.GAP),
    ]

    def amt(v, ink=None):
        text = printout.indian(_money(v)) if v else ""
        if ink:
            return kit.p(
                kit.t(text), size=kit.size, lead=kit.size * 1.25, colour=ink, align="right"
            )
        return kit.cell(text, right=True)

    rest = a["weeks"] > SHOWN_WEEKS
    heads = [("Customer", False), ("Overdue ₹", True)] + [(h, True) for h in heads_w]
    heads += ([("Rest ₹", True)] if rest else []) + [
        (f"{a['weeks']} Weeks ₹", True),
        ("Pays In (avg)", True),
    ]
    body = []
    for r in rows:
        body.append(
            [kit.cell(r["name"]), amt(r["overdue"], RED)]
            + [amt(v) for v in r["weeks"]]
            + ([amt(r["rest"])] if rest else [])
            + [
                kit.cell(printout.indian(_money(r["total"])), right=True, bold=True),
                kit.cell(
                    (f"{r['pays_in']} days" if r["pays_in"] is not None else "")
                    + f" (terms {r['days']})",
                    right=True,
                ),
            ]
        )
    t = _totals(a)
    body.append(
        [
            kit.cell("Total", bold=True),
            kit.cell(printout.indian(t["overdue"]), right=True, bold=True),
        ]
        + [kit.cell(printout.indian(v), right=True, bold=True) for v in t["weeks"]]
        + ([kit.cell(printout.indian(t["rest"]), right=True, bold=True)] if rest else [])
        + [kit.cell(printout.indian(t["total"]), right=True, bold=True), kit.cell("")]
    )
    n = len(heads)
    first = 0.22
    other = (1 - first) / (n - 1)
    story.append(_grid(kit, heads, body, [width * first] + [width * other] * (n - 1)))
    return _build(
        story,
        landscape=True,
        footer_text=f"Payment Due and Cash Inflow · {company.name} · {title}",
        mark=print_mark.mark(company),
        title="Payment Due and Cash Inflow",
    )


class CashInflowPdfView(APIView):
    """GET companies/<id>/payment-due-cash-inflow/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        pdf = inflow_pdf(company, params)
        stem = printout._slug(f"payment-due-cash-inflow-{params.get('as_on', '')}")
        response = HttpResponse(pdf, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
