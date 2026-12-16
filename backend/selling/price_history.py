"""Reports › Sales › Item-wise › Sales Price History (Sidharth, 2026-12-16,
preview mockups/sales-price-history/1).

The rates one item (or all the items of an item group, with its sub-groups) was
sold at over time, customer by customer, against the price list and the
customers' own prices. Like Purchase Price History (buying/price_history.py),
whose period and item helpers it shares.

* Each submitted sales invoice line of the item(s), by invoice date. Rates are
  in rupees per the item's stock unit, before GST, after rate-difference credit
  notes on the line.
* "Rate From" is where the order line's rate came from: the customer's own
  price or a price list (both locked on the order), or "Typed" (no price found).
  "List Rate" is that locked rate; for a typed line, the rate the customer's
  price list gave on the invoice date, if any. "vs List" compares the two.
* An item group's figures are averages by quantity across its items; items in a
  stock unit other than the group's most common one are left out of the
  averages and the chart, but listed in "By Item".
"""

from __future__ import annotations

import datetime
from collections import Counter, defaultdict
from decimal import Decimal

from django.db.models import Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying import price_history as ph
from buying.api import _letterhead
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import Item, ItemGroup, Ledger, PartyItemPrice, PriceList, PriceListLine
from core.price_lists import TYPED, find_price, is_locked
from selling.api import VIEW, _check, _company
from selling.item_analysis import _branch_q
from selling.models import CreditNote, CreditNoteLine, SalesInvoice, SalesInvoiceLine

ZERO = Decimal("0")
ONE = Decimal("1")
SIX = Decimal("0.000001")
ALL_LIMIT = 5000
_rate = ph._rate
_avg = ph._avg
_dmy = ia._dmy


def _source(rate_source: str) -> str:
    """Party price, Price list or Typed, as the screen names them."""
    if not rate_source or not is_locked(rate_source):
        return "Typed"
    return "Party price" if rate_source.startswith("Customer") else "Price list"


def facts(company, items: list[Item], start, end, params) -> list[dict]:
    """Every submitted invoice line of the items in the dates, oldest first, with
    `prev` (the rate of the sale before it, to any customer)."""
    by_id = {i.pk: i for i in items}
    if not by_id:
        return []
    factors = ph._factors(by_id)

    def factor(item: Item, unit_id) -> Decimal | None:
        if unit_id == item.stock_unit_id:
            return ONE
        return factors.get((item.pk, unit_id))

    q = SalesInvoiceLine.objects.filter(
        invoice__company=company,
        invoice__status=SalesInvoice.SUBMITTED,
        invoice__invoice_date__gte=start,
        invoice__invoice_date__lte=end,
        item_id__in=list(by_id),
    )
    if (b := params.get("branch", "")).isdigit():
        q = q.filter(_branch_q(b, "invoice__"))
    if (c := params.get("customer", "")).isdigit():
        q = q.filter(invoice__customer_id=int(c))
    lines = list(
        q.select_related(
            "invoice",
            "invoice__customer",
            "invoice__customer__party",
            "unit",
            "note_line__order_line",
            "note_line__order_line__order__salesman",
        )
    )
    lowered = dict(
        CreditNoteLine.objects.filter(
            invoice_line_id__in=[ln.pk for ln in lines],
            note__status=CreditNote.SUBMITTED,
            note__kind=CreditNote.RATE,
        )
        .values("invoice_line_id")
        .annotate(t=Sum("taxable"))
        .values_list("invoice_line_id", "t")
    )
    found: dict = {}
    out = []
    for ln in lines:
        item = by_id[ln.item_id]
        f = factor(item, ln.unit_id)
        inv = ln.invoice
        ol = ln.note_line.order_line
        qty = ln.qty * f if f else None
        value = ln.taxable - lowered.get(ln.pk, ZERO)
        source = _source(ol.rate_source)
        if source != "Typed":
            listed = ol.rate
        else:
            party = inv.customer.party
            key = (party.pk if party else None, item.pk, ln.unit_id, inv.invoice_date, ln.qty)
            if key not in found:
                price = find_price(party, item, ln.unit, ln.qty, inv.invoice_date)
                found[key] = price.rate or None
            listed = found[key]
        salesman = ol.order.salesman
        out.append(
            {
                "line": ln.pk,
                "invoice_id": inv.pk,
                "number": inv.number,
                "date": inv.invoice_date,
                "customer_id": inv.customer_id,
                "customer": inv.customer.name,
                "salesman": salesman.name if salesman else "",
                "item_id": item.pk,
                "code": item.item_number,
                "item": item.name,
                "unit_id": item.stock_unit_id,
                "unit": item.stock_unit.short_name or item.stock_unit.name,
                "qty": qty,
                "value": value,
                "rate": (value / qty).quantize(SIX) if qty else None,
                "list": (listed / f).quantize(SIX) if listed is not None and f else None,
                "source": source,
                "rate_source": ol.rate_source or TYPED,
            }
        )
    out.sort(key=lambda x: (x["date"], x["invoice_id"], x["line"]))
    last: dict[int, Decimal] = {}
    for x in out:
        x["prev"] = last.get(x["item_id"])
        if x["rate"] is not None:
            last[x["item_id"]] = x["rate"]
        x["vs_list"] = (
            ((x["rate"] - x["list"]) * 100 / x["list"]).quantize(Decimal("0.1"))
            if x["rate"] is not None and x["list"]
            else None
        )
    return out


def _price_changes(items: list[Item]) -> list[dict]:
    """The item's dated selling prices: price-list lines and customers' own
    prices, newest first, each with its change from the one before it."""
    if len(items) != 1:
        return []
    item = items[0]
    rows = []
    for pl in PriceListLine.objects.filter(
        item=item, price_list__kind=PriceList.SELLING, unit_id=item.stock_unit_id
    ).select_related("price_list"):
        rows.append(
            {"key": f"list:{pl.price_list_id}:{pl.min_qty}", "from": pl.from_date,
             "price": pl.price_list.name, "min_qty": pl.min_qty, "rate": pl.rate}
        )  # fmt: skip
    for pp in PartyItemPrice.objects.filter(
        item=item, side=PriceList.SELLING, unit_id=item.stock_unit_id
    ).select_related("party"):
        rows.append(
            {"key": f"party:{pp.party_id}:{pp.min_qty}", "from": pp.from_date,
             "price": f"{pp.party.name} party price", "min_qty": pp.min_qty, "rate": pp.rate}
        )  # fmt: skip
    rows.sort(key=lambda r: r["from"])
    before: dict[str, Decimal] = {}
    for r in rows:
        p = before.get(r["key"])
        r["change"] = ia._change(r["rate"], p) if p else None
        before[r["key"]] = r["rate"]
    return list(reversed(rows))


SEARCHES = {
    "invoice": ("number",),
    "customer_text": ("customer",),
    "salesman_text": ("salesman",),
    "item_text": ("code", "item"),
    "source_text": ("source",),
}
SORTS = {
    "date": "date",
    "invoice": "number",
    "customer": "customer",
    "salesman": "salesman",
    "item": "item",
    "qty": "qty",
    "rate": "rate",
    "list": "list",
    "vs_list": "vs_list",
}


def history_data(company, params) -> dict:
    today = timezone.localdate()
    end = ia._day(params, "to") or today
    start = ia._day(params, "from") or (end.replace(day=1) - datetime.timedelta(days=330)).replace(
        day=1
    )
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    by = params.get("by", "month") or "month"
    if by not in ph.BYS:
        raise ValidationError({"by": ["Pick month, week or quarter."]})
    items, name = ph._items(params)
    every = facts(company, items, start, end, params)
    units = Counter(x["unit_id"] for x in every if x["qty"])
    unit_id = units.most_common(1)[0][0] if units else (items[0].stock_unit_id if items else None)
    counted = [x for x in every if x["qty"] and x["rate"] is not None and x["unit_id"] == unit_id]
    rows = list(every)
    for field, keys in SEARCHES.items():
        for word in paging.words(params.get(field, "")):
            w = word.lower()
            rows = [x for x in rows if any(w in str(x[k] or "").lower() for k in keys)]
    rows.sort(key=lambda x: (x["date"], x["invoice_id"], x["line"]), reverse=True)
    sort = params.get("sort", "")
    if f := SORTS.get(sort.removeprefix("-")):

        def value(x):
            v = x[f]
            return v.lower() if isinstance(v, str) else v

        have = [x for x in rows if x[f] not in (None, "")]
        empty = [x for x in rows if x[f] in (None, "")]
        have.sort(key=value, reverse=sort.startswith("-"))
        rows = have + empty
    return {
        "start": start,
        "end": end,
        "for": params.get("for", "item") or "item",
        "name": name,
        "items": items,
        "by": by,
        "every": every,
        "counted": counted,
        "unit": next((x["unit"] for x in counted), ""),
        "rows": rows,
    }


def _qty(v) -> str:
    return f"{v.normalize():f}"


def summary(a: dict) -> dict:
    counted = a["counted"]
    ranked = sorted(counted, key=lambda x: (x["date"], x["invoice_id"], x["line"]))
    first = ranked[0] if ranked else None
    last = ranked[-1] if ranked else None
    low = min(counted, key=lambda x: x["rate"], default=None)
    high = max(counted, key=lambda x: x["rate"], default=None)
    listed = [x for x in ranked if x["list"] is not None]
    periods = ph._periods(a["start"], a["end"], a["by"])
    cells: dict = defaultdict(list)
    lists: dict = defaultdict(list)
    customers: dict[int, dict] = {}
    for x in counted:
        p = ph._period(x["date"], a["by"])
        cells[(x["customer_id"], p)].append(x)
        if x["list"] is not None:
            lists[p].append({**x, "list_rate": x["list"]})
        customers.setdefault(
            x["customer_id"], {"id": x["customer_id"], "name": x["customer"], "rows": []}
        )["rows"].append(x)
    ordered = sorted(customers.values(), key=lambda c: -sum((x["qty"] for x in c["rows"]), ZERO))
    by_customer = []
    for c in ordered:
        latest = max(c["rows"], key=lambda x: (x["date"], x["invoice_id"], x["line"]))
        by_customer.append(
            {
                "id": c["id"],
                "name": c["name"],
                "times": len(c["rows"]),
                "qty": _qty(sum((x["qty"] for x in c["rows"]), ZERO)),
                "avg": _rate(_avg(c["rows"])),
                "last": _rate(latest["rate"]),
                "last_date": latest["date"],
            }
        )
    series = [
        {
            "name": c["name"],
            "points": [
                _rate(_avg(cells[(c["id"], p)])) if cells.get((c["id"], p)) else None
                for p in periods
            ],
        }
        for c in ordered[:6]
    ]
    list_line = [_rate(_avg(lists[p], "list_rate")) if lists.get(p) else None for p in periods]
    by_item = []
    if a["for"] == "group":
        per: dict[int, list] = defaultdict(list)
        for x in a["every"]:
            per[x["item_id"]].append(x)
        unit_id = counted[0]["unit_id"] if counted else None
        for rows in per.values():
            ok = [x for x in rows if x["qty"] and x["rate"] is not None]
            r_i = sorted(ok, key=lambda x: (x["date"], x["invoice_id"], x["line"]))
            by_item.append(
                {
                    "id": rows[0]["item_id"],
                    "code": rows[0]["code"],
                    "name": rows[0]["item"],
                    "times": len(rows),
                    "qty": _qty(sum((x["qty"] for x in ok), ZERO)) if ok else None,
                    "unit": rows[0]["unit"],
                    "avg": _rate(_avg(ok)),
                    "last": _rate(r_i[-1]["rate"]) if r_i else None,
                    "list": _rate(r_i[-1]["list"]) if r_i else None,
                    "change": str(ia._change(r_i[-1]["rate"], r_i[0]["rate"]))
                    if len(r_i) > 1
                    else None,
                    "counted": rows[0]["unit_id"] == unit_id,
                }
            )
        by_item.sort(key=lambda r: -Decimal(r["qty"] or 0))
    below = [x for x in counted if x["vs_list"] is not None and x["vs_list"] < 0]
    return {
        "unit": a["unit"],
        "times": len(counted),
        "customers": len(customers),
        "items": len({x["item_id"] for x in counted}),
        "qty": _qty(sum((x["qty"] for x in counted), ZERO)),
        "avg": _rate(_avg(counted)),
        "low": _rate(low["rate"]) if low else None,
        "high": _rate(high["rate"]) if high else None,
        "last": None
        if not last
        else {"rate": _rate(last["rate"]), "date": last["date"], "customer": last["customer"]},
        "first_rate": _rate(first["rate"]) if first else None,
        "change": str(ia._change(last["rate"], first["rate"]))
        if first and last and first is not last
        else None,
        "list_change": str(ia._change(listed[-1]["list"], listed[0]["list"]))
        if len(listed) > 1
        else None,
        "below_list": len(below),
        "below_typed": sum(1 for x in below if x["source"] == "Typed"),
        "chart": {
            "labels": [ph._label(p, a["by"]) for p in periods],
            "series": series,
            "list": list_line,
        },
        "by_customer": by_customer,
        "by_item": by_item,
        "price_changes": [
            {
                "from": r["from"],
                "price": r["price"],
                "min_qty": _qty(r["min_qty"]),
                "rate": _rate(r["rate"]),
                "change": None if r["change"] is None else str(r["change"]),
            }
            for r in _price_changes(a["items"])[:12]
        ],
    }


def out(x: dict) -> dict:
    return {
        "key": x["line"],
        "invoice_id": x["invoice_id"],
        "number": x["number"],
        "date": x["date"],
        "customer": x["customer"],
        "salesman": x["salesman"],
        "item_id": x["item_id"],
        "code": x["code"],
        "item": x["item"],
        "qty": None if x["qty"] is None else _qty(x["qty"]),
        "unit": x["unit"],
        "rate": _rate(x["rate"]),
        "list": _rate(x["list"]),
        "source": x["source"],
        "vs_list": None if x["vs_list"] is None else str(x["vs_list"]),
    }


def _pickers(company) -> dict:
    return {
        "groups": [
            {"id": g.pk, "name": g.name}
            for g in ItemGroup.objects.filter(is_active=True).order_by("name")
        ],
        "customers": [
            {"id": pk, "name": n}
            for pk, n in Ledger.objects.filter(
                company=company, sales_invoices__status=SalesInvoice.SUBMITTED
            )
            .values_list("pk", "name")
            .distinct()
            .order_by("name")
        ],
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
    }


def item_search(company, params) -> list[dict]:
    """The item picker: items this company has sold, searched on the server."""
    from django.db.models import Q

    sold = SalesInvoiceLine.objects.filter(
        invoice__company=company, invoice__status=SalesInvoice.SUBMITTED
    ).values("item_id")
    q = Item.objects.filter(pk__in=sold)
    for word in paging.words(params.get("q", "")):
        q = q.filter(Q(name__icontains=word) | Q(item_number__icontains=word))
    found = list(q.order_by("name")[:50])
    ids = [int(i) for i in params.get("ids", "").split(",") if i.isdigit()]
    if ids:
        found += [i for i in Item.objects.filter(pk__in=ids) if i not in found]
    return [{"id": i.pk, "name": i.name, "item_number": i.item_number} for i in found]


class SalesPriceHistoryView(APIView):
    """GET companies/<id>/sales-price-history/?for=item&item=<id> | for=group&group=<id>
    &from=&to=&customer=&branch=&by=month|week|quarter&page=&sort= and the searches.
    ?all=1: every line. ?search=1&q=&ids=: the item picker."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        if params.get("search") == "1":
            return Response(item_search(company, params))
        a = history_data(company, params)
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "to": a["end"],
            "name": a["name"],
            "summary": summary(a),
        }
        return ia.paging_response(params, head, a["rows"], out)


# The print -------------------------------------------------------------------------


def history_pdf(company, params) -> bytes:
    from reportlab.platypus import Spacer

    from buying.payables_pdf import INK, LEAF, RED, SUB, _build, _grid, _heading, _Kit, _width

    a = history_data(company, params)
    rows = a["rows"]
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    unit = f" per {s['unit']}" if s["unit"] else ""
    facts_line = [
        f"Sold {s['times']} times to {s['customers']} customers",
        f"average ₹{s['avg'] or '—'}{unit}",
        f"low – high ₹{s['low'] or '—'} – {s['high'] or '—'}",
    ]
    story = [
        _heading(
            kit,
            _letterhead(company),
            "SALES PRICE HISTORY",
            [a["name"] or "No item picked", period, " · ".join(facts_line)],
            width,
        ),
        Spacer(1, S.GAP),
    ]

    def cell(main, note="", right=False, ink=INK):
        text = kit.t(main)
        if note:
            text += f'<br/><font size="{S.NOTE}" color="{SUB}">{kit.t(note)}</font>'
        align = "right" if right else "left"
        return kit.p(text, size=kit.size, lead=kit.size * 1.25, colour=ink, align=align)

    heads = [("Date", False), ("Invoice", False), ("Customer", False), ("Salesman", False)]
    heads += [("Item", False), ("Qty", True), ("Sold At ₹", True), ("List Rate ₹", True)]
    heads += [("Rate From", False), ("vs List", True)]
    body = []
    for x in rows:
        vs = x["vs_list"]
        body.append(
            [
                cell(_dmy(x["date"])),
                cell(x["number"]),
                cell(x["customer"]),
                cell(x["salesman"]),
                cell(f"{x['code']} {x['item']}".strip()),
                cell("" if x["qty"] is None else f"{_qty(x['qty'])} {x['unit']}", right=True),
                cell(_rate(x["rate"]) or "", right=True),
                cell(_rate(x["list"]) or "", right=True),
                cell(x["source"]),
                cell(
                    "" if vs is None else f"{'+' if vs > 0 else ''}{vs}%",
                    right=True,
                    ink=RED if vs is not None and vs < 0 else LEAF,
                ),
            ]
        )
    shares = [0.07, 0.11, 0.15, 0.08, 0.2, 0.08, 0.08, 0.08, 0.08]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    return _build(
        story,
        landscape=True,
        footer_text=f"Sales Price History · {company.name} · {period}",
        mark=print_mark.mark(company),
        title="Sales Price History",
    )


class SalesPriceHistoryPdfView(APIView):
    """GET companies/<id>/sales-price-history/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        pdf = history_pdf(company, params)
        stem = printout._slug(f"sales-price-history-{params.get('to', '')}")
        response = HttpResponse(pdf, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
