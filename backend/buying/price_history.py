"""Reports › Purchase › Purchase Price History (Sidharth, 2026-12-05, previews
mockups/purchase-price-history/1 and 2).

Every rate paid for one item, or for all the items of an item group (with its
sub-groups) together, over time, supplier by supplier, against the agreed price.

* Each submitted bill line of the item(s): against a goods receipt, or on a
  bill without one. Rates are in rupees per the item's stock unit, before GST,
  after rate debit notes ("Rate charged higher") and supplementary bills on the
  line. "Landed" adds the receipt's charges put to stock cost.
* An item group's figures are averages by quantity across its items; items whose
  stock unit differs from the group's (Nos among Kg) are listed in "By Item"
  but left out of the averages and the chart.
* The agreed line in the chart is the order rate of the goods-receipt bills of
  each period; "Agreed Price Changes" are the item's dated buying price-list
  lines and suppliers' own prices.
"""

from __future__ import annotations

import datetime
from collections import Counter, defaultdict
from decimal import Decimal

from django.db.models import Q, Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.api import VIEW, _check, _company, _letterhead
from buying.invoices import _receipt_rate
from buying.models import (
    DebitNote,
    DebitNoteLine,
    GoodsReceiptPutaway,
    PurchaseInvoice,
    PurchaseInvoiceExpenseLine,
    PurchaseInvoiceLine,
    PurchaseInvoiceRateLine,
)
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import Item, ItemGroup, ItemUnit, Ledger, PartyItemPrice, PriceList, PriceListLine
from core.price_lists import TYPED, is_locked

ZERO = Decimal("0")
ONE = Decimal("1")
SIX = Decimal("0.000001")
ALL_LIMIT = 5000
FORS = {"item", "group"}
RATES = {"bill", "landed"}
BYS = {"month", "week", "quarter"}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
_money = ia._money
_day = ia._day
_dmy = ia._dmy


def _rate(v) -> str | None:
    return None if v is None else str(Decimal(v).quantize(Decimal("0.01")))


def _period(d: datetime.date, by: str) -> tuple:
    if by == "week":
        monday = d - datetime.timedelta(days=d.weekday())
        return (monday.year, monday.month, monday.day)
    if by == "quarter":
        return (d.year, (d.month - 1) // 3)
    return (d.year, d.month)


def _label(p: tuple, by: str) -> str:
    if by == "week":
        return f"{p[2]:02d} {MONTHS[p[1] - 1]}"
    if by == "quarter":
        first = p[1] * 3
        return f"{MONTHS[first]}–{MONTHS[first + 2]} {p[0] % 100:02d}"
    return f"{MONTHS[p[1] - 1]} {p[0] % 100:02d}"


def _periods(start: datetime.date, end: datetime.date, by: str) -> list[tuple]:
    out, d = [], start
    while d <= end:
        p = _period(d, by)
        if not out or out[-1] != p:
            out.append(p)
        d += datetime.timedelta(days=1 if by == "week" else 7 if by == "month" else 28)
    if _period(end, by) not in out:
        out.append(_period(end, by))
    return out


def _items(params) -> tuple[list[Item], str]:
    """The items asked for, and how the report names them."""
    how = params.get("for", "item") or "item"
    if how not in FORS:
        raise ValidationError({"for": ["Pick item or group."]})
    if how == "item":
        raw = params.get("item", "")
        if not raw.isdigit():
            return [], ""
        item = Item.objects.filter(pk=int(raw)).select_related("stock_unit").first()
        if item is None:
            raise ValidationError({"item": ["No such item."]})
        return [item], f"{item.item_number} · {item.name}".strip(" ·")
    raw = params.get("group", "")
    if not raw.isdigit():
        return [], ""
    group = ItemGroup.objects.filter(pk=int(raw)).first()
    if group is None:
        raise ValidationError({"group": ["No such item group."]})
    items = Item.objects.filter(item_group_id__in=ia._subtree(group.pk)).select_related(
        "stock_unit"
    )
    return list(items), group.name


def _factors(item_ids) -> dict[tuple[int, int], Decimal]:
    return {
        (i, u): f
        for i, u, f in ItemUnit.objects.filter(item_id__in=item_ids).values_list(
            "item_id", "unit_id", "factor"
        )
    }


def facts(company, items: list[Item], end, params) -> list[dict]:
    """Every submitted bill line of the items up to `end`, oldest first, with
    `prev` (the rate of the line before it, from any supplier)."""
    by_id = {i.pk: i for i in items}
    if not by_id:
        return []
    factors = _factors(by_id)

    def factor(item: Item, unit_id) -> Decimal | None:
        if unit_id == item.stock_unit_id:
            return ONE
        return factors.get((item.pk, unit_id))

    base = {
        "invoice__company": company,
        "invoice__status": PurchaseInvoice.SUBMITTED,
        "invoice__posting_date__lte": end,
        "item_id__in": list(by_id),
    }
    if (b := params.get("branch", "")).isdigit():
        base["invoice__branch_id"] = int(b)
    lines = list(
        PurchaseInvoiceLine.objects.filter(**base)
        .exclude(invoice__kind=PurchaseInvoice.SUPPLEMENTARY)
        .select_related(
            "invoice",
            "invoice__supplier",
            "unit",
            "receipt_line",
            "receipt_line__order_line",
            "receipt_line__order_line__order",
        )  # fmt: skip
    )
    ids = [ln.pk for ln in lines]
    raised = dict(
        PurchaseInvoiceRateLine.objects.filter(
            original_line_id__in=ids, invoice__status=PurchaseInvoice.SUBMITTED
        )
        .values("original_line_id")
        .annotate(t=Sum("taxable"))
        .values_list("original_line_id", "t")
    )
    lowered = dict(
        DebitNoteLine.objects.filter(
            invoice_line_id__in=ids, note__status=DebitNote.SUBMITTED, note__reason="rate"
        )
        .values("invoice_line_id")
        .annotate(t=Sum("taxable"))
        .values_list("invoice_line_id", "t")
    )
    batches: dict[int, list] = defaultdict(list)
    for rl, bid, number in GoodsReceiptPutaway.objects.filter(
        line_id__in={ln.receipt_line_id for ln in lines}, batch__isnull=False
    ).values_list("line_id", "batch_id", "batch__number"):
        if (bid, number) not in batches[rl]:
            batches[rl].append((bid, number))
    out = []
    for ln in lines:
        item = by_id[ln.item_id]
        f = factor(item, ln.unit_id)
        inv, rl = ln.invoice, ln.receipt_line
        ol = rl.order_line
        qty = ln.qty * f if f else None
        value = ln.taxable + raised.get(ln.pk, ZERO) - lowered.get(ln.pk, ZERO)
        charges = rl.charges_value * ln.qty / rl.accepted_qty if rl.accepted_qty else ZERO
        out.append(
            {
                "line": f"bill:{ln.pk}",
                "invoice_id": inv.pk,
                "number": inv.number,
                "bill_no": inv.bill_no,
                "bill_date": inv.bill_date,
                "date": inv.posting_date,
                "supplier_id": inv.supplier_id,
                "supplier": inv.supplier.name,
                "item_id": item.pk,
                "code": item.item_number,
                "item": item.name,
                "unit_id": item.stock_unit_id,
                "unit": item.stock_unit.short_name or item.stock_unit.name,
                "qty": qty,
                "value": value,
                "rate": (value / qty).quantize(SIX) if qty else None,
                "landed": ((value + charges) / qty).quantize(SIX) if qty else None,
                "agreed": (_receipt_rate(rl) / f).quantize(SIX) if f else None,
                "order_id": ol.order_id,
                "order": ol.order.number,
                "source": ol.rate_source or TYPED,
                "locked": is_locked(ol.rate_source),
                "batches": batches.get(rl.pk, []),
            }
        )
    for ln in (
        PurchaseInvoiceExpenseLine.objects.filter(**base, unit__isnull=False)
        .select_related("invoice", "invoice__supplier")
    ):  # fmt: skip
        item = by_id[ln.item_id]
        f = factor(item, ln.unit_id)
        inv = ln.invoice
        qty = ln.qty * f if f else None
        out.append(
            {
                "line": f"direct:{ln.pk}",
                "invoice_id": inv.pk,
                "number": inv.number,
                "bill_no": inv.bill_no,
                "bill_date": inv.bill_date,
                "date": inv.posting_date,
                "supplier_id": inv.supplier_id,
                "supplier": inv.supplier.name,
                "item_id": item.pk,
                "code": item.item_number,
                "item": item.name,
                "unit_id": item.stock_unit_id,
                "unit": item.stock_unit.short_name or item.stock_unit.name,
                "qty": qty,
                "value": ln.taxable,
                "rate": (ln.taxable / qty).quantize(SIX) if qty else None,
                "landed": (ln.taxable / qty).quantize(SIX) if qty else None,
                "agreed": None,
                "order_id": None,
                "order": "",
                "source": "Bill without GRN",
                "locked": False,
                "batches": [],
            }
        )
    out.sort(key=lambda x: (x["date"], x["invoice_id"], x["line"]))
    last: dict[int, Decimal] = {}
    for x in out:
        x["prev"] = last.get(x["item_id"])
        if x["rate"] is not None:
            last[x["item_id"]] = x["rate"]
    return out


def _avg(rows, key="rate") -> Decimal | None:
    qty = sum((x["qty"] for x in rows), ZERO)
    if not qty:
        return None
    return (sum((x[key] * x["qty"] for x in rows), ZERO) / qty).quantize(SIX)


def _agreed_changes(items: list[Item]) -> list[dict]:
    """The item's dated buying prices: price-list lines and suppliers' own
    prices, newest first, each with its change from the one before it."""
    if len(items) != 1:
        return []
    item = items[0]
    rows = []
    for pl in PriceListLine.objects.filter(
        item=item, price_list__kind=PriceList.BUYING, unit_id=item.stock_unit_id
    ).select_related("price_list"):
        rows.append(
            {"key": f"list:{pl.price_list_id}:{pl.min_qty}", "from": pl.from_date,
             "price": f"Price list: {pl.price_list.name}", "supplier": "All",
             "min_qty": pl.min_qty, "rate": pl.rate}
        )  # fmt: skip
    for pp in PartyItemPrice.objects.filter(
        item=item, side=PriceList.BUYING, unit_id=item.stock_unit_id
    ).select_related("party"):
        rows.append(
            {"key": f"party:{pp.party_id}:{pp.min_qty}", "from": pp.from_date,
             "price": "Supplier's own price", "supplier": pp.party.name,
             "min_qty": pp.min_qty, "rate": pp.rate}
        )  # fmt: skip
    rows.sort(key=lambda r: r["from"])
    before: dict[str, Decimal] = {}
    for r in rows:
        p = before.get(r["key"])
        r["change"] = ia._change(r["rate"], p) if p else None
        before[r["key"]] = r["rate"]
    return list(reversed(rows))


def _agreed_today(items: list[Item]) -> tuple[Decimal | None, Decimal | None, str]:
    """The lowest and highest buying price in force today for the items, and its source."""
    today = timezone.localdate()
    rates, names = [], set()
    for item in items:
        latest: dict[str, tuple] = {}
        for key, d, r, name in [
            (f"list:{pl.price_list_id}", pl.from_date, pl.rate, f"Price list: {pl.price_list.name}")
            for pl in PriceListLine.objects.filter(
                item=item, price_list__kind=PriceList.BUYING, price_list__is_active=True,
                unit_id=item.stock_unit_id, from_date__lte=today,
            ).select_related("price_list")
        ] + [
            (f"party:{pp.party_id}", pp.from_date, pp.rate, "Supplier's own price")
            for pp in PartyItemPrice.objects.filter(
                item=item, side=PriceList.BUYING, unit_id=item.stock_unit_id, from_date__lte=today
            )
        ]:  # fmt: skip
            if key not in latest or d > latest[key][0]:
                latest[key] = (d, r, name)
        for _d, r, name in latest.values():
            rates.append(r)
            names.add(name)
    if not rates:
        return None, None, ""
    return min(rates), max(rates), ", ".join(sorted(names)[:2])


SEARCHES = {
    "invoice": ("number", "bill_no"),
    "supplier_text": ("supplier",),
    "item_text": ("code", "item"),
    "order": ("order", "source"),
    "batch": ("batch_text",),
}
SORTS = {
    "date": "date",
    "invoice": "number",
    "supplier": "supplier",
    "item": "item",
    "order": "order",
    "qty": "qty",
    "rate": "rate",
    "landed": "landed",
    "prev": "change",
    "batch": "batch_text",
}


def history_data(company, params) -> dict:
    today = timezone.localdate()
    end = _day(params, "to") or today
    start = _day(params, "from") or (end.replace(day=1) - datetime.timedelta(days=330)).replace(
        day=1
    )
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    shown = params.get("rate", "bill") or "bill"
    if shown not in RATES:
        raise ValidationError({"rate": ["Pick bill or landed."]})
    by = params.get("by", "month") or "month"
    if by not in BYS:
        raise ValidationError({"by": ["Pick month, week or quarter."]})
    items, name = _items(params)
    every = [x for x in facts(company, items, end, params) if x["date"] >= start]
    sup = params.get("supplier", "")
    if sup.isdigit():
        every = [x for x in every if x["supplier_id"] == int(sup)]
    key = "landed" if shown == "landed" else "rate"
    for x in every:
        x["shown"] = x[key]
        x["change"] = (
            ((x["shown"] - x["prev"]) * 100 / x["prev"]).quantize(Decimal("0.1"))
            if x["shown"] is not None and x["prev"]
            else None
        )
        x["batch_text"] = " ".join(n for _i, n in x["batches"])
    units = Counter(x["unit_id"] for x in every if x["qty"])
    unit_id = units.most_common(1)[0][0] if units else (items[0].stock_unit_id if items else None)
    counted = [x for x in every if x["qty"] and x["unit_id"] == unit_id]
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
        "shown": shown,
        "every": every,
        "counted": counted,
        "unit": next((x["unit"] for x in counted), ""),
        "rows": rows,
    }


def summary(a: dict, params) -> dict:
    counted = a["counted"]
    ranked = sorted(counted, key=lambda x: (x["date"], x["invoice_id"], x["line"]))
    last = ranked[-1] if ranked else None
    low = min(counted, key=lambda x: x["shown"], default=None)
    high = max(counted, key=lambda x: x["shown"], default=None)
    first = ranked[0] if ranked else None
    avg = _avg(counted, "shown")
    lo, hi, source = _agreed_today(a["items"])
    # Chart: per period, per supplier, the average by quantity; the agreed line
    # is the average order rate of the goods-receipt bills in the period.
    periods = _periods(a["start"], a["end"], a["by"])
    cells: dict = defaultdict(list)
    agreed: dict = defaultdict(list)
    for x in counted:
        p = _period(x["date"], a["by"])
        cells[(x["supplier_id"], p)].append(x)
        if x["agreed"] is not None:
            agreed[p].append({**x, "agreed_rate": x["agreed"]})
    suppliers: dict[int, dict] = {}
    for x in counted:
        s = suppliers.setdefault(
            x["supplier_id"], {"id": x["supplier_id"], "name": x["supplier"], "rows": []}
        )
        s["rows"].append(x)
    own = {}
    if len(a["items"]) == 1:
        today = timezone.localdate()
        item = a["items"][0]
        party_of = dict(Ledger.objects.filter(pk__in=suppliers).values_list("pk", "party_id"))
        for pp in PartyItemPrice.objects.filter(
            item=item, side=PriceList.BUYING, unit_id=item.stock_unit_id,
            party_id__in=[p for p in party_of.values() if p], from_date__lte=today,
        ).order_by("from_date"):  # fmt: skip
            own[pp.party_id] = pp.rate
        own = {lid: own.get(pid) for lid, pid in party_of.items()}
    by_supplier = []
    for s in sorted(suppliers.values(), key=lambda s: -sum((x["qty"] for x in s["rows"]), ZERO)):
        latest = max(s["rows"], key=lambda x: (x["date"], x["invoice_id"], x["line"]))
        by_supplier.append(
            {
                "id": s["id"],
                "name": s["name"],
                "bills": len({x["invoice_id"] for x in s["rows"]}),
                "qty": f"{sum((x['qty'] for x in s['rows']), ZERO).normalize():f}",
                "avg": _rate(_avg(s["rows"], "shown")),
                "last": _rate(latest["shown"]),
                "last_date": latest["date"],
                "own": _rate(own.get(s["id"])),
            }
        )
    series = [
        {
            "name": s["name"],
            "points": [
                _rate(_avg(cells[(s["id"], p)], "shown")) if cells.get((s["id"], p)) else None
                for p in periods
            ],
        }
        for s in sorted(suppliers.values(), key=lambda s: -sum((x["qty"] for x in s["rows"]), ZERO))
    ][:6]
    agreed_line = [
        _rate(_avg(agreed[p], "agreed_rate")) if agreed.get(p) else None for p in periods
    ]
    by_item = []
    if a["for"] == "group":
        per: dict[int, list] = defaultdict(list)
        for x in a["every"]:
            per[x["item_id"]].append(x)
        for rows in per.values():
            ok = [x for x in rows if x["qty"]]
            ranked_i = sorted(ok, key=lambda x: (x["date"], x["invoice_id"], x["line"]))
            agreed_i = [x for x in ok if x["agreed"] is not None]
            by_item.append(
                {
                    "id": rows[0]["item_id"],
                    "code": rows[0]["code"],
                    "name": rows[0]["item"],
                    "bills": len({x["invoice_id"] for x in rows}),
                    "qty": f"{sum((x['qty'] for x in ok), ZERO).normalize():f}" if ok else None,
                    "unit": rows[0]["unit"],
                    "avg": _rate(_avg(ok, "shown")),
                    "last": _rate(ranked_i[-1]["shown"]) if ranked_i else None,
                    "agreed": _rate(ranked_i[-1]["agreed"])
                    if ranked_i and ranked_i[-1]["agreed"] is not None
                    else (_rate(agreed_i[-1]["agreed"]) if agreed_i else None),
                    "change": str(ia._change(ranked_i[-1]["shown"], ranked_i[0]["shown"]))
                    if len(ranked_i) > 1
                    else None,
                    "counted": rows[0]["unit_id"] == (counted[0]["unit_id"] if counted else None),
                }
            )
        by_item.sort(key=lambda r: -Decimal(r["qty"] or 0))
    return {
        "unit": a["unit"],
        "bills": len({x["invoice_id"] for x in counted}),
        "items": len({x["item_id"] for x in counted}),
        "qty": f"{sum((x['qty'] for x in counted), ZERO).normalize():f}",
        "last": None
        if not last
        else {"rate": _rate(last["shown"]), "date": last["date"], "supplier": last["supplier"]},
        "avg": _rate(avg),
        "low": None
        if not low
        else {"rate": _rate(low["shown"]), "date": low["date"], "supplier": low["supplier"]},
        "high": None
        if not high
        else {"rate": _rate(high["shown"]), "date": high["date"], "supplier": high["supplier"]},
        "change": str(ia._change(last["shown"], first["shown"]))
        if first and last and first is not last
        else None,
        "first_rate": _rate(first["shown"]) if first else None,
        "agreed_low": _rate(lo),
        "agreed_high": _rate(hi),
        "agreed_source": source,
        "chart": {
            "labels": [_label(p, a["by"]) for p in periods],
            "series": series,
            "agreed": agreed_line if params.get("agreed", "1") == "1" else [],
        },
        "by_supplier": by_supplier,
        "by_item": by_item,
        "agreed_changes": [
            {
                "from": r["from"],
                "price": r["price"],
                "supplier": r["supplier"],
                "min_qty": f"{r['min_qty'].normalize():f}",
                "rate": _rate(r["rate"]),
                "change": None if r["change"] is None else str(r["change"]),
            }
            for r in _agreed_changes(a["items"])[:12]
        ],
    }


def out(x: dict) -> dict:
    return {
        "key": x["line"],
        "invoice_id": x["invoice_id"],
        "number": x["number"],
        "bill_no": x["bill_no"],
        "bill_date": x["bill_date"],
        "date": x["date"],
        "supplier": x["supplier"],
        "item_id": x["item_id"],
        "code": x["code"],
        "item": x["item"],
        "qty": None if x["qty"] is None else f"{x['qty'].normalize():f}",
        "unit": x["unit"],
        "order_id": x["order_id"],
        "order": x["order"],
        "source": x["source"],
        "locked": x["locked"],
        "agreed": _rate(x["agreed"]),
        "rate": _rate(x["rate"]),
        "landed": _rate(x["landed"]),
        "above": x["agreed"] is not None
        and x["rate"] is not None
        and x["rate"] - x["agreed"] >= Decimal("0.005"),
        "change": None if x["change"] is None else str(x["change"]),
        "batches": [{"id": i, "number": n} for i, n in x["batches"]],
    }


def _pickers(company) -> dict:
    return {
        "groups": [
            {"id": g.pk, "name": g.name}
            for g in ItemGroup.objects.filter(is_active=True).order_by("name")
        ],
        "suppliers": [
            {"id": pk, "name": n}
            for pk, n in Ledger.objects.filter(
                company=company, purchase_invoices__status=PurchaseInvoice.SUBMITTED
            )
            .values_list("pk", "name")
            .distinct()
            .order_by("name")
        ],
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
    }


def item_search(company, params) -> list[dict]:
    """The item picker: items this company has bought, searched on the server."""
    bought = PurchaseInvoiceLine.objects.filter(
        invoice__company=company, invoice__status=PurchaseInvoice.SUBMITTED
    ).values("item_id")
    direct = PurchaseInvoiceExpenseLine.objects.filter(
        invoice__company=company, invoice__status=PurchaseInvoice.SUBMITTED, item__isnull=False
    ).values("item_id")
    q = Item.objects.filter(Q(pk__in=bought) | Q(pk__in=direct))
    for word in paging.words(params.get("q", "")):
        q = q.filter(Q(name__icontains=word) | Q(item_number__icontains=word))
    found = list(q.order_by("name")[:50])
    ids = [int(i) for i in params.get("ids", "").split(",") if i.isdigit()]
    if ids:
        found += [i for i in Item.objects.filter(pk__in=ids) if i not in found]
    return [{"id": i.pk, "name": i.name, "item_number": i.item_number} for i in found]


class PriceHistoryView(APIView):
    """GET companies/<id>/purchase-price-history/?for=item&item=<id> | for=group&group=<id>
    &from=&to=&supplier=&branch=&rate=bill|landed&by=month|week|quarter&agreed=1
    &page=&sort= and the searches (invoice, supplier, item_text, order, batch). ?all=1: every
    line. ?search=1&q=&ids=: the item picker."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        if params.get("search") == "1":
            return Response(item_search(company, params))
        a = history_data(company, params)
        rows = a["rows"]
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "to": a["end"],
            "name": a["name"],
            "summary": summary(a, params),
        }
        count = len(rows)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError(
                    {"detail": f"{count:,} lines is too many to print. Narrow the dates."}
                )
            return Response({**head, "count": count, "results": [out(x) for x in rows]})
        size = paging.PAGE_SIZE
        last = max(1, -(-count // size))
        try:
            page = min(max(1, int(params.get("page", 1))), last)
        except ValueError:
            page = 1
        return Response(
            {
                **head,
                "count": count,
                "page": page,
                "pages": last,
                "page_size": size,
                "results": [out(x) for x in rows[(page - 1) * size : page * size]],
            }
        )


# The print -------------------------------------------------------------------------


def history_pdf(company, params) -> bytes:
    from reportlab.lib import colors
    from reportlab.platypus import Spacer, Table, TableStyle

    from buying.payables_pdf import (
        CARD,
        DEEP,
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

    a = history_data(company, params)
    if not a["items"]:
        raise ValidationError({"detail": "Pick an item or an item group first."})
    rows = a["rows"]
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(a, params)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.6
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "PURCHASE PRICE HISTORY",
            [a["name"], period, f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}
    unit = s["unit"]

    def pairs_table(pairs, last_bold=False):
        body = [
            [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
            for k, v in pairs
        ]
        if last_bold:
            k, v = pairs[-1]
            body[-1] = [
                kit.p(kit.t(k), size=S.GRAND, bold=True, colour=DEEP),
                kit.p(kit.t(v), size=S.GRAND, bold=True, colour=DEEP, align="right"),
            ]
        t = Table(body, colWidths=[None, 100])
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

    def at(x):
        return f"{x['rate']}  ({_dmy(x['date'])})" if x else "—"

    rates = [
        kit.p(f"RATES ₹ PER {unit.upper()}" if unit else "RATES ₹", **cap),
        pairs_table(
            [
                ("Last rate paid", at(s["last"])),
                ("Average (by qty)", s["avg"] or "—"),
                ("Lowest", at(s["low"])),
                ("Highest", at(s["high"])),
                ("Change in the dates", f"{s['change']}%" if s["change"] else "—"),
                (
                    "Agreed today",
                    "—"
                    if not s["agreed_low"]
                    else s["agreed_low"]
                    if s["agreed_low"] == s["agreed_high"]
                    else f"{s['agreed_low']} – {s['agreed_high']}",
                ),
            ]
        ),
    ]
    sup = [kit.p("BY SUPPLIER: AVERAGE · LAST", **cap)]
    sup.append(
        pairs_table(
            [(x["name"], f"{x['avg']} · {x['last']}") for x in s["by_supplier"][:7]]
            or [("No bills in these dates", "")]
        )
    )
    shown = [kit.p("SHOWN", **cap)] + [
        kit.p(kit.t(t), size=S.BODY)
        for t in (
            a["name"],
            "Landed rate (with stock charges)" if a["shown"] == "landed" else "Bill rate",
            f"{s['bills']} bills · {s['items']} item{'s' if s['items'] != 1 else ''}",
        )
    ]
    third = (width - 20) / 3
    boxes = Table([[shown, "", rates, "", sup]], colWidths=[third, 10, third, 10, third])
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

    def cell(main, note="", right=False, ink=INK, note_ink=SUB):
        text = kit.t(main)
        if note:
            text += f'<br/><font size="{S.NOTE}" color="{note_ink}">{kit.t(note)}</font>'
        return kit.p(
            text,
            size=kit.size,
            lead=kit.size * 1.25,
            colour=ink,
            align="right" if right else "left",
        )

    heads = [("Bill Date", False), ("Purchase Invoice", False), ("Supplier", False)]
    heads += [("Item", False), ("Order · Price", False), ("Qty", True), ("Order Rate ₹", True)]
    heads += [("Bill Rate ₹", True), ("Landed Rate ₹", True), ("vs Previous", True)]
    heads += [("Batch", False)]

    def qty_text(x) -> str:
        if x["qty"] is None:
            return ""
        return f"{printout.indian(f'{x["qty"]:.3f}')} {x['unit']}"

    body = []
    for x in rows:
        o = out(x)
        body.append(
            [
                cell(_dmy(x["bill_date"] or x["date"])),
                cell(x["number"], f"Bill {x['bill_no']}" if x["bill_no"] else ""),
                cell(x["supplier"]),
                cell(f"{x['code']} {x['item']}".strip()),
                cell(x["order"] or "—", ("Locked · " if x["locked"] else "") + x["source"]),
                cell(qty_text(x), right=True),
                cell(o["agreed"] or "—", right=True),
                cell(o["rate"] or "", right=True, ink=RED if o["above"] else INK),
                cell(o["landed"] or "", right=True),
                cell(
                    ""
                    if o["change"] is None
                    else f"{'+' if Decimal(o['change']) > 0 else ''}{o['change']}%",
                    right=True,
                ),
                cell(", ".join(b["number"] for b in o["batches"])),
            ]
        )
    shares = [0.07, 0.11, 0.14, 0.15, 0.12, 0.08, 0.065, 0.065, 0.065, 0.06]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    footer = f"Purchase Price History · {a['name']} · {company.name} · {period}"
    return _build(
        story,
        landscape=True,
        footer_text=footer,
        mark=print_mark.mark(company),
        title="Purchase Price History",
    )


class PriceHistoryPdfView(APIView):
    """GET companies/<id>/purchase-price-history/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = history_pdf(company, params)
        stem = printout._slug(
            f"purchase-price-history-{params.get('from', '')}-to-{params.get('to', '')}"
        )
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
