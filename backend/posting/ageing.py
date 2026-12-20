"""Reports › Stock › Stock Ageing (Sidharth, 2026-12-19, preview
mockups/stock-ageing/1, approved "ok lets do it").

How old the stock is on a day ("As On"), valued at FIFO cost, for one store or
all, an item group (with its sub-groups) and a brand:

* Value and quantity per item, batch and store come from the stock ledger the
  same way as Stock Summary (moves and revaluations up to the day), so the
  total matches Stock Summary. Only our own stock: a customer's goods (quantity
  only, not valued) are left out.
* Age counts from the day the stock first came in to the company. An entry
  that brings goods in is any entry whose moves of an item (and batch) add up
  to more than nothing across the whole company: a Goods Receipt, Production
  Entry, Opening Stock, Material Return, a gain on Stock Adjustment. A Stock
  Transfer moves goods out of one store and into another, so it adds up to
  nothing and does not make the goods "new".
  - A batch's age is from the day the batch first came in.
  - Stock with no batch is dated oldest-out first: what is left is the newest
    of what came in, so it is split over the latest entries that brought it in
    (the company's stock of the item, shared over its stores in proportion).
* Buckets: 0–30, 31–60, 61–90, 91–180 and 180+ days (more than 180).
* Weighted average age: each piece's age weighted by its value.
* Last stock out: the last day the item left the store(s) shown: an entry whose
  moves of the item there add up to less than nothing (sale, issue to
  production, transfer out, return). Bin to bin moves add up to nothing.
* Slow moving: an item with stock that came in more than "Slow Moving After"
  days ago (90 to start) and nothing out in those days.

?page= gives 25 "Oldest Stock" lines a page, oldest first (sort=, searches
item_text, batch_text, store_text, status=, bucket=0..4); ?all=1 every line,
for Print, PDF and Excel.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Max, Min, Q, Sum
from django.http import HttpResponse
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed, _company
from core.models import Batch, Branch, Brand, Item, ItemGroup, WarehouseLocation
from posting.models import StockMove, StockRevaluation
from posting.reports import _see_stock, short_bin

ZERO = Decimal("0")
PAISE = Decimal("0.01")
ALL_LIMIT = 5000
# (label, highest age in the bucket); the last has no top.
BUCKETS = [("0–30", 30), ("31–60", 60), ("61–90", 90), ("91–180", 180), ("180+", None)]
OLD_AFTER = 180  # "Value Older Than 180 Days"
SLOW_DAYS = (30, 60, 90, 120, 180, 365)
BEST_BEFORE_SOON = 60  # days to the best-before date that make "Best Before Soon"
STATUS_NAMES = {
    "past": "Past Best Before",
    "soon": "Best Before Soon",
    "none": "No Stock Out",
    "slow": "Slow Moving",
}
SORTS = {
    "item": lambda r: (r["item_name"].lower(), -r["age"]),
    "batch": lambda r: (r["batch"].lower(), -r["age"]),
    "store": lambda r: (r["store"].lower(), -r["age"]),
    "received": lambda r: (r["received"], r["item_name"].lower()),
    "age": lambda r: (r["age"], r["value"]),
    "qty": lambda r: (r["qty"], r["age"]),
    "value": lambda r: (r["value"], r["age"]),
    "last_out": lambda r: (r["last_out"] or datetime.date.min, r["age"]),
    "best_before": lambda r: (r["best_before"] or datetime.date.max, r["age"]),
}


def bucket_of(age: int) -> int:
    for n, (_, top) in enumerate(BUCKETS):
        if top is None or age <= top:
            return n
    return len(BUCKETS) - 1


def _subtree(group_id: int) -> set[int]:
    kids = defaultdict(list)
    for pk, parent in ItemGroup.objects.values_list("id", "parent_id"):
        kids[parent].append(pk)
    out, todo = set(), [group_id]
    while todo:
        g = todo.pop()
        out.add(g)
        todo += kids[g]
    return out


def _day(params) -> datetime.date:
    raw = params.get("as_on", "")
    if not raw:
        return datetime.date.today()
    try:
        return datetime.date.fromisoformat(raw)
    except ValueError:
        raise ValidationError({"as_on": ["Give the day as YYYY-MM-DD."]}) from None


def _int(params, key: str) -> int | None:
    raw = params.get(key, "")
    return int(raw) if raw.isdigit() else None


def _slow_days(params) -> int:
    n = _int(params, "slow")
    return n if n in SLOW_DAYS else 90


def _held(company, as_on, branch, items_q) -> dict:
    """(item, batch, branch) -> {qty, value, bins} of our own stock on the day."""
    moves = StockMove.objects.filter(company=company, date__lte=as_on, valued=True)
    revals = StockRevaluation.objects.filter(company=company, date__lte=as_on)
    if branch is not None:
        moves = moves.filter(branch_id=branch)
        revals = revals.filter(branch_id=branch)
    if items_q is not None:
        moves = moves.filter(items_q)
        revals = revals.filter(items_q)
    cells: dict[tuple, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    for row in moves.values("item", "batch", "branch", "location").annotate(
        q=Sum("qty"), v=Sum("value")
    ):
        key = (row["item"], row["batch"], row["branch"], row["location"])
        cells[key][0] += row["q"] or ZERO
        cells[key][1] += row["v"] or ZERO
    for row in revals.values("item", "lot__move__batch", "branch", "lot__move__location").annotate(
        v=Sum("value")
    ):
        key = (row["item"], row["lot__move__batch"], row["branch"], row["lot__move__location"])
        cells[key][1] += row["v"] or ZERO
    held: dict[tuple, dict] = {}
    for (it, bt, br, loc), (q, v) in cells.items():
        if q <= 0:
            continue
        h = held.setdefault((it, bt, br), {"qty": ZERO, "value": ZERO, "bins": []})
        h["qty"] += q
        h["value"] += v
        h["bins"].append(loc)
    return held


def _ins(company, as_on, items: set[int]) -> tuple[dict, dict]:
    """When stock came in to the company, by entry: batch -> first day in, and
    item (no batch) -> [(day, qty)] newest first."""
    first: dict[int, datetime.date] = {}
    pieces: dict[int, list] = defaultdict(list)
    rows = (
        StockMove.objects.filter(company=company, date__lte=as_on, valued=True, item_id__in=items)
        .values("voucher_type", "voucher_id", "item", "batch")
        .annotate(q=Sum("qty"), d=Min("date", filter=Q(is_reversal=False)))
    )
    for r in rows:
        if (r["q"] or ZERO) <= 0 or r["d"] is None:
            continue
        if r["batch"]:
            if r["batch"] not in first or r["d"] < first[r["batch"]]:
                first[r["batch"]] = r["d"]
        else:
            pieces[r["item"]].append((r["d"], r["q"]))
    for item in pieces:
        pieces[item].sort(reverse=True)
    return first, pieces


def _company_qty(company, as_on, items: set[int]) -> dict[int, Decimal]:
    """Each item's own stock with no batch, in the whole company."""
    return {
        r["item"]: r["q"] or ZERO
        for r in StockMove.objects.filter(
            company=company, date__lte=as_on, valued=True, batch__isnull=True, item_id__in=items
        )
        .values("item")
        .annotate(q=Sum("qty"))
    }


def _last_out(company, as_on, branch, items: set[int]) -> dict[int, datetime.date]:
    moves = StockMove.objects.filter(
        company=company, date__lte=as_on, valued=True, item_id__in=items
    )
    if branch is not None:
        moves = moves.filter(branch_id=branch)
    out: dict[int, datetime.date] = {}
    for r in moves.values("voucher_type", "voucher_id", "item", "branch").annotate(
        q=Sum("qty"), d=Max("date", filter=Q(is_reversal=False))
    ):
        if (r["q"] or ZERO) < 0 and r["d"] is not None:
            if r["item"] not in out or r["d"] > out[r["item"]]:
                out[r["item"]] = r["d"]
    return out


def _dated(qty: Decimal, newest_first: list) -> list[tuple[datetime.date | None, Decimal]]:
    """Share `qty` over the latest entries that brought it in, newest first.
    What is older than every entry found (none left) has no day."""
    left, out = qty, []
    for day, q in newest_first:
        if left <= 0:
            break
        take = min(q, left)
        out.append((day, take))
        left -= take
    if left > 0:
        out.append((None, left))
    return out


def ageing_data(company, params) -> dict:
    as_on = _day(params)
    branch = _int(params, "branch")
    slow_days = _slow_days(params)
    items_q = None
    if (g := _int(params, "group")) is not None:
        items_q = Q(item__item_group_id__in=_subtree(g))
    if (b := _int(params, "brand")) is not None:
        items_q = (items_q & Q(item__brand_id=b)) if items_q else Q(item__brand_id=b)

    held = _held(company, as_on, branch, items_q)
    item_ids = {k[0] for k in held}
    first, pieces = _ins(company, as_on, item_ids)
    whole = _company_qty(company, as_on, item_ids)
    last_out = _last_out(company, as_on, branch, item_ids)
    items = Item.objects.select_related("stock_unit", "item_group", "brand").in_bulk(item_ids)
    batches = Batch.objects.in_bulk({k[1] for k in held if k[1]})
    branches = Branch.objects.in_bulk({k[2] for k in held})
    places = WarehouseLocation.objects.in_bulk({loc for h in held.values() for loc in h["bins"]})

    # Each piece: one line of "Oldest Stock".
    lines = []
    for (it, bt, br), h in held.items():
        if bt:
            parts = [(first.get(bt), h["qty"])]
        else:
            # The company's stock with no batch, dated newest first, then this
            # store's share of each piece.
            dated = _dated(whole.get(it, h["qty"]) or h["qty"], pieces.get(it, []))
            total = sum((q for _, q in dated), ZERO)
            parts = [(day, h["qty"] * q / total) for day, q in dated] if total else []
        value_left, qty_left = h["value"], h["qty"]
        for n, (day, q) in enumerate(parts):
            last = n == len(parts) - 1
            v = value_left if last else (h["value"] * q / h["qty"]).quantize(PAISE)
            value_left -= v
            qty_left -= q
            age = (as_on - day).days if day else 0
            lines.append(
                {
                    "item": it,
                    "batch": bt,
                    "branch": br,
                    "bins": h["bins"],
                    "received": day,
                    "age": max(age, 0),
                    "qty": q if not last else q + qty_left,
                    "value": v,
                }
            )

    # Per item: the oldest day its stock came in, and slow moving.
    oldest: dict[int, int] = {}
    for x in lines:
        oldest[x["item"]] = max(oldest.get(x["item"], 0), x["age"])
    slow = {
        it
        for it, age in oldest.items()
        if age > slow_days and (it not in last_out or (as_on - last_out[it]).days > slow_days)
    }

    for x in lines:
        it, bt = items[x["item"]], batches.get(x["batch"])
        best = bt.expiry_date if bt else None
        if best and best < as_on:
            status = "past"
        elif best and (best - as_on).days <= BEST_BEFORE_SOON:
            status = "soon"
        elif x["item"] in slow:
            status = "none" if x["item"] not in last_out else "slow"
        else:
            status = ""
        bins = [short_bin(places[loc]) for loc in x["bins"]]
        x.update(
            {
                "item_number": it.item_number,
                "item_name": it.name,
                "item_group": it.item_group.name if it.item_group else "",
                "brand": it.brand.name if it.brand else "",
                "unit": it.stock_unit.short_name,
                "batch_no": bt.number if bt else "",
                "store": branches[x["branch"]].name,
                "bin": ", ".join(sorted(bins)[:2]) + (f" +{len(bins) - 2}" if bins[2:] else ""),
                "bucket": bucket_of(x["age"]),
                "last_out": last_out.get(x["item"]),
                "best_before": best,
                "status": status,
            }
        )
        x["batch"] = x.pop("batch_no")
        x["batch_id"] = bt.pk if bt else None
    return {
        "as_on": as_on,
        "slow_days": slow_days,
        "lines": lines,
        "slow": slow,
        "last_out": last_out,
    }


def summary(a: dict) -> dict:
    lines = a["lines"]
    total = sum((x["value"] for x in lines), ZERO)
    buckets = [ZERO] * len(BUCKETS)
    stores: dict[str, dict] = {}
    weight = ZERO
    for x in lines:
        buckets[x["bucket"]] += x["value"]
        weight += x["value"] * x["age"]
        s = stores.setdefault(
            x["store"], {"buckets": [ZERO] * len(BUCKETS), "weight": ZERO, "id": x["branch"]}
        )
        s["buckets"][x["bucket"]] += x["value"]
        s["weight"] += x["value"] * x["age"]

    def avg(w, v):
        return int((w / v).quantize(Decimal("1"))) if v > 0 else 0

    def share(part, whole):
        return str((part * 100 / whole).quantize(Decimal("0.1"))) if whole > 0 else "0.0"

    old = [x for x in lines if x["age"] > OLD_AFTER]
    slow_value = sum((x["value"] for x in lines if x["item"] in a["slow"]), ZERO)
    by_store = []
    for name in sorted(stores, key=str.lower):
        s = stores[name]
        v = sum(s["buckets"], ZERO)
        by_store.append(
            {
                "id": s["id"],
                "name": name,
                "buckets": [_money(b) for b in s["buckets"]],
                "total": _money(v),
                "avg_age": avg(s["weight"], v),
                "old_share": share(s["buckets"][-1], v),
            }
        )
    return {
        "total": _money(total),
        "items": len({x["item"] for x in lines}),
        "batches": len({x["batch_id"] for x in lines if x["batch_id"]}),
        "stores": len(stores),
        "old_value": _money(sum((x["value"] for x in old), ZERO)),
        "old_share": share(sum((x["value"] for x in old), ZERO), total),
        "old_lines": len(old),
        "avg_age": avg(weight, total),
        "oldest": max((x["age"] for x in lines), default=0),
        "slow_items": len(a["slow"]),
        "slow_value": _money(slow_value),
        "slow_days": a["slow_days"],
        "buckets": [
            {"label": label, "value": _money(v), "share": share(v, total)}
            for (label, _), v in zip(BUCKETS, buckets, strict=True)
        ],
        "by_store": by_store,
        "totals": {
            "buckets": [_money(b) for b in buckets],
            "total": _money(total),
            "avg_age": avg(weight, total),
            "old_share": share(buckets[-1], total),
        },
    }


def _money(v) -> str:
    return str(Decimal(v).quantize(PAISE))


def oldest_lines(a: dict, params) -> list[dict]:
    rows = a["lines"]
    if (b := _int(params, "bucket")) is not None:
        rows = [x for x in rows if x["bucket"] == b]
    if (st := _int(params, "store")) is not None:
        rows = [x for x in rows if x["branch"] == st]
    if (status := params.get("status", "")) in STATUS_NAMES:
        rows = [x for x in rows if x["status"] == status]
    for name, fields in (
        ("item_text", ("item_number", "item_name", "item_group", "brand")),
        ("batch_text", ("batch",)),
        ("store_text", ("store", "bin")),
    ):
        for word in paging.words(params.get(name, "")):
            w = word.lower()
            rows = [x for x in rows if any(w in str(x[f]).lower() for f in fields)]
    key = params.get("sort", "")
    by = SORTS.get(key.lstrip("-"))
    if by is None:
        return sorted(rows, key=lambda r: (-r["age"], -r["value"], r["item_name"].lower()))
    return sorted(rows, key=by, reverse=key.startswith("-"))


def line_out(x: dict) -> dict:
    return {
        "key": f"{x['item']}-{x['batch_id'] or 0}-{x['branch']}-{x['received'] or ''}",
        "item": x["item"],
        "item_number": x["item_number"],
        "item_name": x["item_name"],
        "item_group": x["item_group"],
        "brand": x["brand"],
        "batch": x["batch"],
        "batch_id": x["batch_id"],
        "store": x["store"],
        "branch": x["branch"],
        "bin": x["bin"],
        "received": x["received"],
        "age": x["age"],
        "bucket": x["bucket"],
        "qty": str(x["qty"].quantize(Decimal("0.001"))),
        "unit": x["unit"],
        "value": _money(x["value"]),
        "last_out": x["last_out"],
        "best_before": x["best_before"],
        "status": x["status"],
        "status_label": STATUS_NAMES.get(x["status"], ""),
    }


def _pickers(company) -> dict:
    return {
        "branches": [
            {"id": b.pk, "name": b.name}
            for b in company.branches.filter(no_stock=False).order_by("name")
        ],
        "groups": [
            {"id": g.pk, "name": g.name}
            for g in ItemGroup.objects.filter(is_active=True).order_by("name")
        ],
        "brands": [{"id": b.pk, "name": b.name} for b in Brand.objects.order_by("name")],
    }


class StockAgeingView(APIView):
    """GET companies/<id>/stock-ageing/?as_on=&branch=&group=&brand=&slow=
    &bucket=&store=&status=&page=&sort=&item_text=&batch_text=&store_text=.
    ?all=1: every line."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see_stock(request)
        company = _company(request, pk)
        params = request.query_params
        a = ageing_data(company, params)
        rows = oldest_lines(a, params)
        head = {
            "company_name": company.name,
            **_pickers(company),
            "as_on": a["as_on"],
            "summary": summary(a),
        }
        count = len(rows)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError(
                    {"detail": f"{count:,} lines is too many to print. Narrow the filters."}
                )
            return Response({**head, "count": count, "results": [line_out(x) for x in rows]})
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
                "results": [line_out(x) for x in rows[(page - 1) * size : page * size]],
            }
        )


# The print -------------------------------------------------------------------------


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def ageing_pdf(company, params) -> bytes:
    from reportlab.platypus import Spacer

    from buying.api import _letterhead
    from buying.payables_pdf import RED, _build, _grid, _heading, _Kit, _width

    a = ageing_data(company, params)
    rows = oldest_lines(a, params)
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.4
    width = _width(True)
    title = f"As on {_dmy(a['as_on'])}"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "STOCK AGEING",
            [
                title,
                f"FIFO value ₹{printout.indian(s['total'])}",
                f"Older than {OLD_AFTER} days ₹{printout.indian(s['old_value'])}",
                f"Weighted average age {s['avg_age']} days",
            ],
            width,
        ),
        Spacer(1, S.GAP),
    ]

    def amt(v):
        return kit.cell(printout.indian(v) if Decimal(v) else "", right=True)

    heads = [("Store", False)] + [(f"{label} ₹", True) for label, _ in BUCKETS]
    heads += [("Total ₹", True), ("Avg Age", True), ("180+ Share", True)]
    body = [
        [kit.cell(r["name"])]
        + [amt(v) for v in r["buckets"]]
        + [
            kit.cell(printout.indian(r["total"]), right=True, bold=True),
            kit.cell(f"{r['avg_age']} days", right=True),
            kit.cell(f"{r['old_share']}%", right=True),
        ]
        for r in s["by_store"]
    ]
    t = s["totals"]
    body.append(
        [kit.cell("Total", bold=True)]
        + [kit.cell(printout.indian(v), right=True, bold=True) for v in t["buckets"]]
        + [
            kit.cell(printout.indian(t["total"]), right=True, bold=True),
            kit.cell(f"{t['avg_age']} days", right=True, bold=True),
            kit.cell(f"{t['old_share']}%", right=True, bold=True),
        ]
    )
    n = len(heads)
    story += [
        _grid(kit, heads, body, [width * 0.2] + [width * 0.8 / (n - 1)] * (n - 1)),
        Spacer(1, S.GAP * 2),
    ]

    heads = [
        ("Item", False),
        ("Batch", False),
        ("Store", False),
        ("Received", False),
        ("Age (Days)", True),
        ("Qty", True),
        ("Unit", False),
        ("Value ₹", True),
        ("Last Stock Out", False),
        ("Best Before", False),
        ("Status", False),
    ]
    body = []
    for x in rows:
        age = kit.cell(str(x["age"]), right=True)
        if x["age"] > OLD_AFTER:
            age = kit.p(
                kit.t(str(x["age"])), size=kit.size, lead=kit.size * 1.25, colour=RED, align="right"
            )
        body.append(
            [
                kit.cell(f"{x['item_number']} {x['item_name']}", x["item_group"]),
                kit.cell(x["batch"]),
                kit.cell(x["store"], x["bin"]),
                kit.cell(_dmy(x["received"])),
                age,
                kit.cell(printout.indian(str(x["qty"].quantize(Decimal("0.001")))), right=True),
                kit.cell(x["unit"]),
                kit.cell(printout.indian(_money(x["value"])), right=True),
                kit.cell(_dmy(x["last_out"]) or "—"),
                kit.cell(_dmy(x["best_before"])),
                kit.cell(STATUS_NAMES.get(x["status"], "")),
            ]
        )
    widths = [0.24, 0.09, 0.11, 0.07, 0.06, 0.07, 0.04, 0.08, 0.08, 0.07, 0.09]
    story.append(_grid(kit, heads, body, [width * w for w in widths], total=False))
    return _build(
        story,
        landscape=True,
        footer_text=f"Stock Ageing · {company.name} · {title}",
        mark=print_mark.mark(company),
        title="Stock Ageing",
    )


class StockAgeingPdfView(APIView):
    """GET companies/<id>/stock-ageing/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see_stock(request)
        company = _company(request, pk)
        params = request.query_params
        pdf = ageing_pdf(company, params)
        stem = printout._slug(f"stock-ageing-{params.get('as_on', '')}")
        response = HttpResponse(pdf, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
