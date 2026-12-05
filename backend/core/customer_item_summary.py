"""Reports › Stock › Customer Item Summary (Sidharth, 2026-12-05,
mockups/customer-stock-report/8-customer-item-summary-preview.png).

For one customer and a period, every item marked with them (see
core/customer_item_stock.py), in all group companies together, grouped by
Item Group: Opening Stock, Inwards, Outwards, Closing Stock. Moves inside the
group are left out of Inwards and Outwards (Sidharth): transfers between our
stores and branches, ex-bond moves and any other entry whose moves of an item
add up to nothing, and Goods Stay in Place sales between group companies. Each
entry counts once, by what it moved in all: a cancelled entry and its reversal
in the same period count nothing.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import Signed
from core.customer_item_stock import day, items_of, picked_customer, qty, their_codes
from posting.models import StockMove
from posting.reports import _see_stock

ZERO = Decimal("0")
TITLE = "Customer Item Summary"
COLUMNS = [
    "Item Code",
    "Item Name",
    "Customer Item Code",
    "Item Group",
    "Opening Stock",
    "Inwards",
    "Outwards",
    "Closing Stock",
    "Unit",
]
# The parts of one entry posted under more than one voucher type.
SUFFIXES = ("_in", "_out", "_receipt")


def _entry(voucher_type: str) -> str:
    for suffix in SUFFIXES:
        if voucher_type.endswith(suffix):
            return voucher_type.removesuffix(suffix)
    return voucher_type


def _in_place() -> set[tuple[str, int]]:
    """Goods Stay in Place sales between group companies: the delivery note out
    of one and the goods receipt into the other."""
    from selling.models import DeliveryNote, InPlaceTransfer

    notes = DeliveryNote.objects.filter(in_place=True).values_list("pk", flat=True)
    pairs = {("delivery_note", pk) for pk in notes}
    pairs |= {
        ("goods_receipt", pk)
        for pk in InPlaceTransfer.objects.values_list("goods_receipt_id", flat=True)
    }
    return pairs


def summary(party, start: datetime.date, end: datetime.date) -> list[dict]:
    """Groups by Item Group name, each with its item lines (numbers as Decimal)."""
    items = {
        i.pk: i
        for i in items_of(party)
        .filter(maintain_stock=True)
        .select_related("item_group", "stock_unit")
    }
    if not items:
        return []
    codes = their_codes(party, items.keys())
    opening = dict(
        StockMove.objects.filter(item__in=items.keys(), date__lt=start)
        .values("item")
        .annotate(q=Sum("qty"))
        .values_list("item", "q")
    )
    by_entry: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    moves = StockMove.objects.filter(item__in=items.keys(), date__gte=start, date__lte=end)
    for row in moves.values("item", "voucher_type", "voucher_id").annotate(q=Sum("qty")):
        key = (row["item"], _entry(row["voucher_type"]), row["voucher_id"])
        by_entry[key] += row["q"]
    skip = _in_place()
    inwards: dict[int, Decimal] = defaultdict(lambda: ZERO)
    outwards: dict[int, Decimal] = defaultdict(lambda: ZERO)
    moved: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for (item, kind, vid), q in by_entry.items():
        moved[item] += q
        if (kind, vid) in skip:
            continue
        if q > 0:
            inwards[item] += q
        elif q < 0:
            outwards[item] -= q
    groups: dict[str, list[dict]] = defaultdict(list)
    for pk, item in items.items():
        first = opening.get(pk) or ZERO
        last = first + moved[pk]
        if not (first or inwards[pk] or outwards[pk] or last):
            continue
        group = item.item_group.name if item.item_group else "No Item Group"
        groups[group].append(
            {
                "id": pk,
                "item_number": item.item_number,
                "name": item.name,
                "customer_code": codes.get(pk, ""),
                "group": group,
                "opening": first,
                # In-place pairs add up to nothing in the group, so closing still adds up.
                "inwards": inwards[pk],
                "outwards": outwards[pk],
                "closing": last,
                "unit": item.stock_unit.short_name if item.stock_unit else "",
            }
        )
    return [
        {"group": g, "lines": sorted(groups[g], key=lambda r: r["name"].lower())}
        for g in sorted(groups, key=str.lower)
    ]


def sheets(party, start, end) -> list[dict]:
    """The summary as print / Excel tables, one per Item Group."""
    return [
        {
            "title": g["group"],
            "columns": COLUMNS,
            "rows": [
                [
                    r["item_number"],
                    r["name"],
                    r["customer_code"],
                    r["group"],
                    qty(r["opening"]),
                    qty(r["inwards"]),
                    qty(r["outwards"]),
                    qty(r["closing"]),
                    r["unit"],
                ]
                for r in g["lines"]
            ],
            "text": [0, 2],
        }
        for g in summary(party, start, end)
    ]


class SummaryView(APIView):
    """GET customer-item-summary/?customer=<party id>&from=&to="""

    permission_classes = [Signed]

    def get(self, request):
        _see_stock(request)
        params = request.query_params
        party = picked_customer(params)
        start, end = day(params, "from"), day(params, "to")
        if start > end:
            raise ValidationError({"to": ["The To date is before the From date."]})
        groups = summary(party, start, end)
        for g in groups:
            for r in g["lines"]:
                for k in ("opening", "inwards", "outwards", "closing"):
                    r[k] = qty(r[k])
        return Response({"customer": party.name, "from": start, "to": end, "groups": groups})
