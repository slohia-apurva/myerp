"""Reports › Stock › Customer Item Stock Report (Sidharth, 2026-12-05,
mockups/customer-stock-report, approved grouped by Item Group).

Some items we buy and own are white-label packs for one customer
(Item.stock_report_customer); "Customer Provided" items are the customer's own
goods held with us (Item.customer). For one customer this report lists the
stock of all of them on a day, in all group companies together, one line per
item and batch, grouped by Item Group. Mailing it on a schedule is left to the
report scheduler (Sidharth, 2026-12-05: one scheduler for every report), so
`sheets` builds the tables on the server too.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import printout
from core.api import Signed
from core.models import Item, Party, PartyItemName
from posting.models import StockMove
from posting.reports import _see_stock

TITLE = "Customer Item Stock Report"
COLUMNS = ["Item Code", "Item Name", "Customer Item Code", "Item Group", "Batch No", "Qty", "Unit"]


def items_of(party: Party):
    """Every item marked with the customer: their white-label packs and their own goods."""
    return Item.objects.filter(
        Q(stock_report_customer=party)
        | Q(customer=party, default_request_type=Item.CUSTOMER_PROVIDED)
    )


def customer(pk: int) -> Party:
    party = Party.objects.filter(pk=pk).first()
    if party is None:
        raise NotFound("No such party.")
    if not party.customer_number:
        raise ValidationError({"customer": [f"{party.name} is not a customer."]})
    return party


def qty(q: Decimal) -> str:
    text = f"{q:.6f}".rstrip("0").rstrip(".")
    return printout.indian(text or "0")


def their_codes(party: Party, ids) -> dict[int, str]:
    """The customer's own code for each item (the item's "Customer and supplier names")."""
    return dict(
        PartyItemName.objects.filter(party=party, item__in=ids)
        .exclude(code="")
        .values_list("item_id", "code")
    )


def stock(party: Party, on: datetime.date) -> list[dict]:
    """Groups by Item Group name, each with its item-and-batch lines (qty as Decimal)."""
    items = {i.pk: i for i in items_of(party).select_related("item_group", "stock_unit").order_by()}
    if not items:
        return []
    codes = their_codes(party, items.keys())
    held = (
        StockMove.objects.filter(item__in=items.keys(), date__lte=on)
        .values("item", "batch", "batch__number")
        .annotate(q=Sum("qty"))
        .exclude(q=0)
    )
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in held:
        item = items[row["item"]]
        group = item.item_group.name if item.item_group else "No Item Group"
        groups[group].append(
            {
                "id": item.pk,
                "item_number": item.item_number,
                "name": item.name,
                "customer_code": codes.get(item.pk, ""),
                "group": group,
                "batch_id": row["batch"],
                "batch": row["batch__number"] or "",
                "qty": row["q"],
                "unit": item.stock_unit.short_name if item.stock_unit else "",
            }
        )
    return [
        {"group": g, "lines": sorted(groups[g], key=lambda r: (r["name"].lower(), r["batch"]))}
        for g in sorted(groups, key=str.lower)
    ]


def sheets(party: Party, on: datetime.date) -> list[dict]:
    """The report as print / Excel tables (core/printout.py), one per Item Group."""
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
                    r["batch"],
                    qty(r["qty"]),
                    r["unit"],
                ]
                for r in g["lines"]
            ],
            "text": [0, 2, 4],
        }
        for g in stock(party, on)
    ]


def day(params, key: str, default: datetime.date | None = None) -> datetime.date:
    raw = params.get(key, "")
    if not raw and default is not None:
        return default
    try:
        return datetime.date.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationError({key: ["Give a date."]}) from exc


def picked_customer(params) -> Party:
    if not params.get("customer", "").isdigit():
        raise ValidationError({"customer": ["Pick a customer."]})
    return customer(int(params["customer"]))


class StockView(APIView):
    """GET customer-item-stock/?customer=<party id>&on=<date, default today>"""

    permission_classes = [Signed]

    def get(self, request):
        _see_stock(request)
        party = picked_customer(request.query_params)
        on = day(request.query_params, "on", timezone.localdate())
        groups = stock(party, on)
        for g in groups:
            for r in g["lines"]:
                r["qty"] = qty(r["qty"])
        return Response({"customer": party.name, "on": on, "groups": groups})
