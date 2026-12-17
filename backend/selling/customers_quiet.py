"""Reports › Sales › Customer-wise › Customers Gone Quiet (Sidharth, 2026-12-16, preview
mockups/customers-gone-quiet/1).

Customers who have not ordered for much longer than they usually do, with what they used
to buy and their salesman, so the salesman can call them before they are lost.

* "Usual Gap" is the median number of days between the customer's orders (submitted
  sales orders, one per day counted once) in the 12 months up to "As On"; a customer
  needs at least 3 order days there to have one.
* A customer has gone quiet when the days since the last order reach "Quiet When"
  (1.5, 2 or 3 times the usual gap); "Overdue By" is days since ÷ usual gap.
* "Last 12 Months" is what was invoiced to the customer in those 12 months less credit
  notes (taxable value); customers below "Min Yearly Sales" are left out.
* The salesman is the one on the customer's ledger, else the one on its latest order;
  the customer group is the ledger's group (or any group above it).

Beside the list ("Also"): customers slowing down (the last 3 months 40% or more below
the same 3 months a year earlier), items a customer stopped buying (bought in 3 or more
months, not in the last 90 days though the customer still buys other things), and
customers whose first order fell in this financial quarter.
"""

from __future__ import annotations

import datetime
import statistics
from collections import defaultdict
from decimal import Decimal

from django.db.models import Min, Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.api import _letterhead
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import Ledger, LedgerGroup, SalesPerson
from selling.api import VIEW, _check, _company
from selling.models import CreditNote, SalesInvoice, SalesInvoiceLine, SalesOrder

ZERO = Decimal("0")
TIMES = {"1.5": Decimal("1.5"), "2": Decimal("2"), "3": Decimal("3")}
MIN_SALES = Decimal("50000")
MIN_ORDERS = 3  # order days needed in the 12 months for a usual gap
RECENT = 90  # days: "the last 3 months" for Slowing and Lost Items
SLOWING = Decimal("-40")  # % on the same months last year
LOST_MONTHS = 3  # months an item was bought in before it counts as stopped
ORDERED = (
    SalesOrder.ON_HOLD,
    SalesOrder.ORDERED,
    SalesOrder.PART_DELIVERED,
    SalesOrder.DELIVERED,
    SalesOrder.CLOSED,
)
_money = ia._money
_dmy = ia._dmy

SEARCHES = {"customer_text": ("name",), "salesman_name": ("salesman",), "items_text": ("used",)}
SORTS = {
    "customer": "name",
    "salesman": "salesman",
    "last": "last",
    "days": "days",
    "gap": "gap",
    "overdue": "overdue",
    "orders": "orders",
    "sales": "sales",
    "used": "used",
}


def _year_before(day: datetime.date) -> datetime.date:
    try:
        return day.replace(year=day.year - 1)
    except ValueError:  # 29 February
        return day.replace(year=day.year - 1, day=28)


def _quarter_start(day: datetime.date) -> datetime.date:
    """The first day of the financial quarter (April-June, July-September, …)."""
    month = ((day.month - 4) % 12) // 3 * 3 + 4
    month = month - 12 if month > 12 else month
    year = day.year if month <= day.month else day.year - 1
    return datetime.date(year, month, 1)


def _choices(company, params) -> dict:
    as_on = ia._day(params, "as_on") or timezone.localdate()
    times = params.get("times", "2") or "2"
    if times not in TIMES:
        raise ValidationError({"times": [f"Pick one of {', '.join(TIMES)}."]})
    raw = (params.get("min", "") or "").replace(",", "").strip()
    try:
        least = MIN_SALES if raw == "" else Decimal(raw)
    except ArithmeticError:
        raise ValidationError({"min": ["Type an amount in rupees."]}) from None
    if least < 0:
        raise ValidationError({"min": ["Type an amount of 0 or more."]})
    salesman = params.get("salesman", "")
    group = params.get("group", "")
    return {
        "as_on": as_on,
        "start": _year_before(as_on) + datetime.timedelta(days=1),
        "times": times,
        "least": least,
        "salesman": int(salesman) if salesman.isdigit() else None,
        "group": int(group) if group.isdigit() else None,
    }


def _customers(company, c: dict) -> dict[int, Ledger]:
    """The customer ledgers that ordered in the 12 months, within the salesman and group.
    Each gets `person`: the salesman on its ledger, else the one on its latest order."""
    orders = SalesOrder.objects.filter(
        company=company,
        status__in=ORDERED,
        order_date__gte=c["start"],
        order_date__lte=c["as_on"],
    ).order_by("order_date", "pk")
    latest = dict(orders.values_list("customer_id", "salesman_id"))
    people = SalesPerson.objects.in_bulk({p for p in latest.values() if p})
    out = {}
    for led in Ledger.objects.filter(pk__in=latest).select_related("salesman"):
        led.person = led.salesman if led.salesman_id else people.get(latest[led.pk])
        if c["salesman"] and (led.person is None or led.person.pk != c["salesman"]):
            continue
        out[led.pk] = led
    if c["group"]:
        parents = dict(LedgerGroup.objects.filter(company=company).values_list("pk", "parent_id"))

        def under(group_id):
            seen = set()
            while group_id and group_id not in seen:
                if group_id == c["group"]:
                    return True
                seen.add(group_id)
                group_id = parents.get(group_id)
            return False

        out = {k: led for k, led in out.items() if under(led.group_id)}
    return out


def _sales(company, ids, start, end) -> dict[int, Decimal]:
    """Invoiced taxable value less credit notes, per customer ledger, in the dates."""
    out: dict[int, Decimal] = defaultdict(lambda: ZERO)
    invoices = SalesInvoice.objects.filter(
        company=company,
        status=SalesInvoice.SUBMITTED,
        customer_id__in=ids,
        invoice_date__gte=start,
        invoice_date__lte=end,
    )
    for pk, v in (
        invoices.values("customer_id")
        .annotate(v=Sum("taxable_total"))
        .values_list("customer_id", "v")
    ):
        out[pk] += v or ZERO
    notes = CreditNote.objects.filter(
        company=company,
        status=CreditNote.SUBMITTED,
        customer_id__in=ids,
        note_date__gte=start,
        note_date__lte=end,
    )
    for pk, v in (
        notes.values("customer_id").annotate(v=Sum("taxable_total")).values_list("customer_id", "v")
    ):
        out[pk] -= v or ZERO
    return out


def report_data(company, params) -> dict:
    c = _choices(company, params)
    as_on, start = c["as_on"], c["start"]
    customers = _customers(company, c)
    ids = list(customers)
    days: dict[int, set] = defaultdict(set)
    for pk, day in SalesOrder.objects.filter(
        company=company,
        status__in=ORDERED,
        customer_id__in=ids,
        order_date__gte=start,
        order_date__lte=as_on,
    ).values_list("customer_id", "order_date"):
        days[pk].add(day)
    sales = _sales(company, ids, start, as_on)

    # What each customer bought: item by item, with the months it was bought in.
    bought: dict[int, dict[int, dict]] = defaultdict(dict)
    lines = SalesInvoiceLine.objects.filter(
        invoice__company=company,
        invoice__status=SalesInvoice.SUBMITTED,
        invoice__customer_id__in=ids,
        invoice__invoice_date__gte=start,
        invoice__invoice_date__lte=as_on,
    ).values_list(
        "invoice__customer_id", "item_id", "item__name", "invoice__invoice_date", "taxable"
    )
    for pk, item, name, day, taxable in lines:
        b = bought[pk].setdefault(item, {"name": name, "value": ZERO, "months": set(), "last": day})
        b["value"] += taxable
        b["months"].add((day.year, day.month))
        b["last"] = max(b["last"], day)

    rows, quiet_ids = [], set()
    times = TIMES[c["times"]]
    for pk, led in customers.items():
        order_days = sorted(days[pk])
        if len(order_days) < MIN_ORDERS:
            continue
        gap = max(1, round(statistics.median(
            (b - a).days for a, b in zip(order_days, order_days[1:], strict=False)
        )))  # fmt: skip
        last = order_days[-1]
        since = (as_on - last).days
        if since < times * gap or sales[pk] < c["least"]:
            continue
        top = sorted(bought[pk].values(), key=lambda b: -b["value"])[:2]
        salesman = led.person
        rows.append(
            {
                "id": pk,
                "name": led.name,
                "salesman": salesman.name if salesman else "",
                "salesman_user": salesman.user_id if salesman else None,
                "last": last,
                "last_text": last.strftime("%d-%m-%Y"),
                "days": since,
                "gap": gap,
                "orders": len(order_days),
                "overdue": (Decimal(since) / gap).quantize(Decimal("0.1")),
                "sales": sales[pk],
                "used": ", ".join(b["name"] for b in top),
            }
        )
        quiet_ids.add(pk)
    every = sorted(rows, key=lambda r: (-r["sales"], r["name"].lower()))

    # Slowing: the last 3 months against the same 3 months a year earlier.
    recent_from = as_on - datetime.timedelta(days=RECENT - 1)
    now = _sales(company, ids, recent_from, as_on)
    then = _sales(company, ids, _year_before(recent_from), _year_before(as_on))
    slowing = []
    for pk, led in customers.items():
        before = then.get(pk, ZERO)
        if pk in quiet_ids or before <= 0:
            continue
        change = ((now.get(pk, ZERO) - before) * 100 / before).quantize(Decimal("1"))
        if change <= SLOWING:
            slowing.append({"name": led.name, "change": change})
    slowing.sort(key=lambda x: x["change"])

    # Lost items: bought in 3+ months, not in the last 90 days, though the customer
    # still buys other things.
    lost = []
    for pk, items in bought.items():
        if pk in quiet_ids or not any(b["last"] >= recent_from for b in items.values()):
            continue
        for b in items.values():
            if len(b["months"]) >= LOST_MONTHS and b["last"] < recent_from:
                lost.append(
                    {
                        "name": customers[pk].name,
                        "item": b["name"],
                        "months": len(b["months"]),
                        "last": b["last"],
                        "value": b["value"],
                    }
                )
    lost.sort(key=lambda x: -x["value"])

    # New: customers whose first order ever falls in this financial quarter.
    quarter = _quarter_start(as_on)
    new = [
        pk
        for pk, first in SalesOrder.objects.filter(
            company=company, status__in=ORDERED, customer_id__in=ids, order_date__lte=as_on
        )
        .values("customer_id")
        .annotate(first=Min("order_date"))
        .values_list("customer_id", "first")
        if first >= quarter
    ]

    shown = list(every)
    for name, keys in SEARCHES.items():
        for word in paging.words(params.get(name, "")):
            w = word.lower()
            shown = [r for r in shown if any(w in str(r[k] or "").lower() for k in keys)]
    key = params.get("sort", "")
    if field := SORTS.get(key.removeprefix("-")):

        def value(r):
            v = r[field]
            return v.lower() if isinstance(v, str) else v

        shown.sort(key=value, reverse=key.startswith("-"))
    return {
        **c,
        "customers": customers,
        "every": every,
        "rows": shown,
        "slowing": slowing,
        "lost": lost,
        "new": new,
        "quarter": quarter,
        "year_sales": sum((v for v in sales.values()), ZERO),
    }


def summary(a: dict) -> dict:
    every = a["every"]
    by: dict[str, dict] = defaultdict(lambda: {"customers": 0, "sales": ZERO})
    for r in every:
        b = by[r["salesman"]]
        b["customers"] += 1
        b["sales"] += r["sales"]
    also = []
    if a["slowing"]:
        names = ", ".join(x["name"] for x in a["slowing"][:3])
        more = f" and {len(a['slowing']) - 3} more" if len(a["slowing"]) > 3 else ""
        n = len(a["slowing"])
        also.append(
            {
                "kind": "slowing",
                "label": "Slowing",
                "note": f"{n} customer{'s' if n != 1 else ''} ordering {-SLOWING}% or more less "
                f"than the same months last year: {names}{more}",
            }
        )
    for x in a["lost"][:5]:
        also.append(
            {
                "kind": "lost",
                "label": "Lost item",
                "note": f"{x['name']} stopped {x['item']} (bought in {x['months']} months, "
                f"last on {_dmy(x['last'])})",
            }
        )
    if a["new"]:
        n = len(a["new"])
        also.append(
            {
                "kind": "new",
                "label": "New",
                "note": f"{n} customer{'s' if n != 1 else ''} ordered for the first time "
                "this quarter",
            }
        )
    return {
        "quiet": len(every),
        "buying": len(a["customers"]),
        "sales": _money(sum((r["sales"] for r in every), ZERO)),
        "slowing": len(a["slowing"]),
        "slowing_pct": str(SLOWING),
        "lost": len(a["lost"]),
        "new": len(a["new"]),
        "by_salesman": [
            {
                "salesman": k or "No salesman",
                "customers": v["customers"],
                "sales": _money(v["sales"]),
            }
            for k, v in sorted(by.items(), key=lambda kv: (-kv[1]["sales"], kv[0]))
        ],
        "also": also,
    }


def out(r: dict) -> dict:
    return {
        "id": r["id"],
        "name": r["name"],
        "salesman": r["salesman"],
        "salesman_user": r["salesman_user"],
        "last": r["last"],
        "days": r["days"],
        "gap": r["gap"],
        "orders": r["orders"],
        "overdue": str(r["overdue"]),
        "sales": _money(r["sales"]),
        "used": r["used"],
    }


def _pickers(company) -> dict:
    groups = (
        Ledger.objects.filter(company=company, sales_orders__isnull=False)
        .values_list("group_id", "group__name")
        .distinct()
    )
    return {
        "salesmen": [
            {"id": p.pk, "name": p.name}
            for p in SalesPerson.objects.filter(is_salesman=True).order_by("name", "pk")
        ],
        "groups": sorted(({"id": g, "name": n} for g, n in groups), key=lambda g: g["name"]),
    }


class CustomersQuietView(APIView):
    """GET companies/<id>/customers-gone-quiet/?as_on=&times=1.5|2|3&min=&salesman=&group=
    &page=&sort= and the searches. ?all=1: every row."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        a = report_data(company, params)
        head = {
            "company_name": company.name,
            **_pickers(company),
            "as_on": a["as_on"],
            "summary": summary(a),
            "totals": {"sales": _money(sum((r["sales"] for r in a["rows"]), ZERO))},
        }
        return ia.paging_response(params, head, a["rows"], out)


# The print -------------------------------------------------------------------------


def quiet_pdf(company, params) -> bytes:
    from reportlab.platypus import Spacer

    from buying.payables_pdf import RED, _build, _grid, _heading, _Kit, _width

    a = report_data(company, params)
    rows = a["rows"]
    if len(rows) > ia.ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} customers is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    shown = [f"As on {_dmy(a['as_on'])}", f"Quiet when {a['times']}× the usual gap"]
    shown.append(f"Yearly sales ₹{printout.indian(_money(a['least']))} and more")
    story = [
        _heading(
            kit,
            _letterhead(company),
            "CUSTOMERS GONE QUIET",
            [
                " · ".join(shown),
                f"{s['quiet']} of {s['buying']} buying customers gone quiet",
                f"Printed {_dmy(datetime.date.today())}",
            ],
            width,
        ),
        Spacer(1, S.GAP),
    ]

    def red(text: str):
        return kit.p(kit.t(text), size=kit.size, lead=kit.size * 1.25, colour=RED, align="right")

    heads = [("Customer", False), ("Salesman", False), ("Last Order", False)]
    heads += [("Days Since", True), ("Usual Gap (Days)", True), ("Overdue By", True)]
    heads += [("Last 12 Months ₹", True), ("Used to Buy", False)]
    body = [
        [
            kit.cell(r["name"]),
            kit.cell(r["salesman"]),
            kit.cell(_dmy(r["last"])),
            red(str(r["days"])),
            kit.cell(str(r["gap"]), right=True),
            kit.cell(f"{r['overdue']}×", right=True, bold=True),
            kit.cell(printout.indian(_money(r["sales"])), right=True),
            kit.cell(r["used"]),
        ]
        for r in rows
    ]
    total = [kit.cell(f"Total: {len(rows)} customer{'s' if len(rows) != 1 else ''}", bold=True)]
    total += [kit.cell("") for _ in range(5)]
    total.append(
        kit.cell(
            printout.indian(_money(sum((r["sales"] for r in rows), ZERO))), right=True, bold=True
        )
    )
    total.append(kit.cell(""))
    body.append(total)
    shares = [0.22, 0.1, 0.09, 0.07, 0.09, 0.08, 0.11]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    return _build(
        story,
        landscape=True,
        footer_text=f"Customers Gone Quiet · {company.name} · as on {_dmy(a['as_on'])}",
        mark=print_mark.mark(company),
        title="Customers Gone Quiet",
    )


class CustomersQuietPdfView(APIView):
    """GET companies/<id>/customers-gone-quiet/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = quiet_pdf(company, params)
        stem = printout._slug(f"customers-gone-quiet-{params.get('as_on', '')}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
