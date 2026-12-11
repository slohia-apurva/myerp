"""Reports › Stock › Item Setup Check (Sidharth, 2026-12-08, previews
mockups/item-setup-check/1 and 2).

Items whose setup is not complete, so that planning, draft orders, posting or
GST cannot run on their own. One row per item for the company picked at the
top right, with a mark for each thing missing:

* red: the automatic step stops or skips the item;
* amber: it runs, but with a guess (expected date = order date, rate 0).

By default only items "in use" are checked: stock on hand in the company, or a
stock move, purchase order or sales order in it in the last 12 months. An Owner
may say a mark is not needed for an item ("Mark Not Needed", ItemSetupSkip);
it is then hidden unless ?skipped=1.

GET companies/<id>/item-setup-check/?items=in_use|all&branch=&check=&area=
&group=&fulfilment=&skipped=1&page=&sort= and a search per column (q_code, q_name,
q_group, q_fulfilment, q_missing). ?all=1 gives every row, for Print, PDF and Excel.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from dataclasses import dataclass

from django.db.models import Q, Sum
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import paging
from core.api import Signed, _company
from core.models import (
    Item,
    ItemAccount,
    ItemGroup,
    ItemGroupAccount,
    ItemGstRate,
    ItemPlan,
    Ledger,
    LedgerGroup,
    PartyItemPrice,
    PriceList,
    PriceListLine,
)
from posting.models import StockMove
from posting.reports import _see_stock
from stock.models import ItemSetupSkip

ALL_LIMIT = 5000
IN_USE_DAYS = 365

PLANNING, MAKING, CUSTOMER, LEDGERS, GST = "planning", "manufacturing", "customer", "ledgers", "gst"
AREAS = {
    PLANNING: "Planning",
    MAKING: "Manufacturing",
    CUSTOMER: "Customer Goods",
    LEDGERS: "Ledgers",
    GST: "GST",
}


@dataclass(frozen=True)
class Check:
    code: str
    area: str
    label: str
    applies: str  # "Checked On" in the What Is Checked box
    stops: str  # "What Stops Without It"
    amber: bool = False


CHECKS = [
    Check("P1", PLANNING, "No Main Fulfilment", "Items that keep stock",
          "Sales Order Submit cannot tell whether to buy, make or transfer; the item is left "
          "out of planning."),
    Check("P2", PLANNING, "No Stock Planning",
          "Items that keep stock, with no Stock Planning line at any branch of this company "
          "(or the branch picked)",
          "Stock Check and the Daily Run never look at it, so no shortage is ever raised."),
    Check("P3", PLANNING, "No Transfer From Branch", "A Stock Planning line set to Transfer",
          "No draft Stock Transfer can be made."),
    Check("P4", PLANNING, "No Preferred Supplier", "Purchased items",
          "No draft Purchase Order is made for a shortage."),
    Check("P5", PLANNING, "Supplier Has No Ledger Here",
          "Preferred Supplier without an active supplier ledger in this company",
          "The draft Purchase Order cannot be made."),
    Check("P6", PLANNING, "No Lead Time", "Purchased items",
          "The draft Purchase Order's Expected Delivery is the order date.", amber=True),
    Check("P7", PLANNING, "No Buying Rate",
          "Purchased items: no supplier price or buying price list rate valid today",
          "The draft order line comes at rate 0; an expired price stops Submit.", amber=True),
    Check("M1", MAKING, "No Default BOM", "Manufactured items",
          "No Manufacturing Order or material plan can be made."),
    Check("M2", MAKING, "No Best Before", "Manufactured items with batches",
          "The Manufacturing Order cannot work out the best-before date.", amber=True),
    Check("C1", CUSTOMER, "No Customer", "Customer Provided items",
          "Stock Receipt and Delivery cannot pick the item under its customer."),
    Check("C2", CUSTOMER, "Twin Not Customer Provided",
          "Bill and Hold items whose twin is not a Customer Provided item with a customer",
          "Goods Receipt Submit cannot make the customer's Stock Receipt."),
    Check("A1", LEDGERS, "Item Group: No Stock Ledger", "Our own goods that keep stock",
          "Goods Receipt and stock entries stop at Submit."),
    Check("A2", LEDGERS, "Item Group: No COGS/Expense Ledger",
          "Our own items (an item's own Expense Account is enough for one that keeps no stock)",
          "Delivery, Own Use, Stock Adjustment and bills without receipt stop."),
    Check("A3", LEDGERS, "Item Group: No Sales Ledger", "Our own items allowed for sale",
          "Sales Invoice stops at Submit."),
    Check("T1", GST, "No GST Rate", "All items, a rate in force today",
          "Orders and bills cannot work out GST."),
    Check("T2", GST, "No Delivery HSN", "Services that keep stock (job work)",
          "The delivery challan and e-way bill have no goods code."),
]  # fmt: skip
BY_CODE = {c.code: c for c in CHECKS}
# Where "Fix ›" takes the person for each mark: a section of the item form,
# its main item group (at its ledgers), its preferred supplier's ledger here, or a new BOM.
SECTIONS = {
    "P1": "general", "P2": "stock", "P3": "stock", "P4": "purchase", "P6": "purchase",
    "P7": "purchase", "M2": "manufacturing", "C1": "customer-provided", "C2": "sales",
    "T1": "gst", "T2": "general",
}  # fmt: skip
FULFILMENTS = dict(Item.REQUEST_TYPES)
NO_GROUP = {"kind": "item", "section": "general"}
SORTS = {
    "code": lambda r: r["item_number"].lower(),
    "name": lambda r: r["name"].lower(),
    "group": lambda r: r["group"].lower(),
    "fulfilment": lambda r: r["fulfilment"].lower(),
    "missing": lambda r: " ".join(m["label"] for m in r["marks"]).lower(),
    "count": lambda r: r["count"],
}
# Column searches, named apart from the filters ("group", "fulfilment"), which take ids and codes.
SEARCHES = {
    "q_code": lambda r: r["item_number"],
    "q_name": lambda r: r["name"],
    "q_group": lambda r: r["group"],
    "q_fulfilment": lambda r: r["fulfilment"],
    "q_missing": lambda r: " ".join(m["label"] for m in r["marks"]),
}


def _choice(params, name: str, allowed, default: str) -> str:
    value = params.get(name, "") or default
    if value not in allowed:
        raise ValidationError({name: [f"Pick one of {', '.join(sorted(allowed))}."]})
    return value


def in_use(company, today: datetime.date) -> set[int]:
    """Items with stock on hand in the company, or a stock move, purchase order
    or sales order in it in the last 12 months (drafts too)."""
    from buying.models import PurchaseOrderLine
    from selling.models import SalesOrderLine

    since = today - datetime.timedelta(days=IN_USE_DAYS)
    moves = StockMove.objects.filter(company=company)
    used = set(moves.filter(date__gte=since).values_list("item_id", flat=True).distinct())
    held = moves.values("item_id").annotate(q=Sum("qty")).exclude(q=0)
    used |= {r["item_id"] for r in held}
    for model in (PurchaseOrderLine, SalesOrderLine):
        rows = model.objects.filter(order__company=company, order__order_date__gte=since)
        used |= set(rows.values_list("item_id", flat=True).distinct())
    return used


def _group_tree():
    groups = {g.pk: g for g in ItemGroup.objects.all()}

    def top(pk):
        while pk is not None and groups[pk].parent_id is not None:
            pk = groups[pk].parent_id
        return pk

    def path(pk) -> str:
        names = []
        while pk is not None:
            names.append(groups[pk].name)
            pk = groups[pk].parent_id
        return " › ".join(reversed(names))

    def under(pk) -> set[int]:
        out, todo = set(), [pk]
        while todo:
            g = todo.pop()
            out.add(g)
            todo += [c.pk for c in groups.values() if c.parent_id == g]
        return out

    return groups, top, path, under


def _rated(items, ledgers, today) -> set[int]:
    """Items with a buying rate in force today from their preferred supplier:
    the supplier's own Item Prices, else its buying price list."""

    def live(rows):
        return rows.filter(from_date__lte=today).filter(
            Q(valid_upto__isnull=True) | Q(valid_upto__gte=today)
        )

    want = [i for i in items if i.preferred_supplier_id in ledgers]
    if not want:
        return set()
    ids = [i.pk for i in want]
    own_rows = PartyItemPrice.objects.filter(side=PriceList.BUYING, item_id__in=ids)
    has_own = set(own_rows.values_list("party_id", "item_id"))
    own_live = set(live(own_rows).values_list("party_id", "item_id"))
    lists = {i.preferred_supplier.buying_price_list_id for i in want} - {None}
    list_live = set(
        live(PriceListLine.objects.filter(price_list_id__in=lists, item_id__in=ids)).values_list(
            "price_list_id", "item_id"
        )
    )
    out = set()
    for i in want:
        key = (i.preferred_supplier_id, i.pk)
        if key in has_own:
            # A supplier's own price decides alone (core.price_lists.find_price).
            if key in own_live:
                out.add(i.pk)
        elif (i.preferred_supplier.buying_price_list_id, i.pk) in list_live:
            out.add(i.pk)
    return out


def rows_for(company, params, today: datetime.date) -> dict:
    """Every item's row with its marks, and the tiles, before the check, area,
    sort and page choices narrow the list."""
    from manufacturing.models import Bom

    which = _choice(params, "items", {"in_use", "all"}, "in_use")
    show_skipped = params.get("skipped") == "1"
    branches = list(company.branches.order_by("name", "pk"))
    branch = None
    raw = params.get("branch", "")
    if raw:
        branch = next((b for b in branches if str(b.pk) == raw), None)
        if branch is None:
            raise ValidationError({"branch": ["Pick a branch of this company."]})
    groups, top, path, under = _group_tree()

    items = Item.objects.filter(is_active=True).select_related(
        "preferred_supplier", "customer_item"
    )
    if raw_item := params.get("item", ""):
        # One item: its own form's "Setup Check" panel, in use or not.
        if not raw_item.isdigit():
            raise ValidationError({"item": ["Pick an item."]})
        items = items.filter(pk=int(raw_item))
    elif which == "in_use":
        items = items.filter(pk__in=in_use(company, today))
    if raw_group := params.get("group", ""):
        if not raw_group.isdigit() or int(raw_group) not in groups:
            raise ValidationError({"group": ["Pick an item group."]})
        items = items.filter(item_group_id__in=under(int(raw_group)))
    fulfilment = params.get("fulfilment", "")
    if fulfilment:
        if fulfilment != "none" and fulfilment not in FULFILMENTS:
            raise ValidationError({"fulfilment": ["Pick a Main Fulfilment."]})
        items = items.filter(default_request_type="" if fulfilment == "none" else fulfilment)
    items = list(items.order_by("item_number"))
    ids = [i.pk for i in items]

    plans = ItemPlan.objects.filter(branch__company=company, item_id__in=ids)
    if branch is not None:
        plans = plans.filter(branch=branch)
    plans_of: dict[int, list] = defaultdict(list)
    for p in plans.values("item_id", "fulfilment", "transfer_from_id"):
        plans_of[p["item_id"]].append(p)
    ledgers = {
        lg.party_id: lg
        for lg in Ledger.objects.filter(
            company=company, party_side="supplier", party__isnull=False, is_active=True
        )
    }
    # Where "Fix ›" on "Supplier Has No Ledger Here" goes: its disabled supplier ledger, if any.
    idle = dict(
        Ledger.objects.filter(
            company=company, party_side="supplier", party__isnull=False, is_active=False
        ).values_list("party_id", "pk")
    )
    creditors = (
        LedgerGroup.objects.filter(company=company, code="sundry_creditors")
        .values_list("pk", flat=True)
        .first()
    )
    rated = _rated(items, ledgers, today)
    boms = set(
        Bom.objects.filter(
            item_id__in=ids, is_default=True, is_active=True, status=Bom.ACTIVE
        ).values_list("item_id", flat=True)
    )
    accounts = {a.group_id: a for a in ItemGroupAccount.objects.filter(company=company)}
    own_expense = set(
        ItemAccount.objects.filter(company=company, item_id__in=ids).values_list(
            "item_id", flat=True
        )
    )
    gst = set(
        ItemGstRate.objects.filter(item_id__in=ids, valid_from__lte=today).values_list(
            "item_id", flat=True
        )
    )
    skips = {
        (s.item_id, s.check_code): s.reason
        for s in ItemSetupSkip.objects.filter(company=company, item_id__in=ids)
    }

    rows = []
    for item in items:
        lines = plans_of.get(item.pk, [])
        how = {p["fulfilment"] for p in lines} if lines else {item.planned_as} - {""}
        cp = Item.CUSTOMER_PROVIDED
        own = item.default_request_type != cp and cp not in how
        goods = item.item_type == Item.GOODS
        main = top(item.item_group_id)
        acc = accounts.get(main)
        found = []
        # A charge (freight, packing) is billed, never stocked or planned.
        stocked = item.maintain_stock and not (item.purchase_charge or item.sales_charge)
        if stocked and not item.default_request_type:
            found.append("P1")
        if stocked and not lines:
            found.append("P2")
        if any(p["fulfilment"] == ItemPlan.TRANSFER and not p["transfer_from_id"] for p in lines):
            found.append("P3")
        if Item.PURCHASE in how:
            if not item.preferred_supplier_id:
                found.append("P4")
            elif item.preferred_supplier_id not in ledgers:
                found.append("P5")
            if item.lead_time_days is None:
                found.append("P6")
            if item.preferred_supplier_id in ledgers and item.pk not in rated:
                found.append("P7")
        if Item.MANUFACTURE in how:
            if item.pk not in boms:
                found.append("M1")
            if item.batch_tracked and item.best_before_value is None:
                found.append("M2")
        if (item.default_request_type == cp or cp in how) and not item.customer_id:
            found.append("C1")
        twin = item.customer_item
        if twin is not None and (twin.default_request_type != cp or not twin.customer_id):
            found.append("C2")
        if own:
            # A consumable needs no stock ledger.
            valued = item.maintain_stock and not item.consumable
            if valued and goods and (acc is None or not acc.stock_ledger_id):
                found.append("A1")
            no_cogs = acc is None or not acc.cogs_ledger_id
            if no_cogs and (valued or item.pk not in own_expense):
                found.append("A2")
            if item.allow_sales and (acc is None or not acc.sales_ledger_id):
                found.append("A3")
        if item.pk not in gst:
            found.append("T1")
        if item.item_type == Item.SERVICE and stocked and not item.delivery_hsn:
            found.append("T2")

        marks = []
        for code in found:
            skipped = (item.pk, code) in skips
            if skipped and not show_skipped:
                continue
            c = BY_CODE[code]
            if code.startswith("A"):
                fix = {"kind": "group", "id": main} if main else NO_GROUP
            elif code == "P5":
                # Its disabled supplier ledger here, or a new one under Sundry Creditors
                # with the supplier already picked.
                fix = {
                    "kind": "party",
                    "id": item.preferred_supplier_id,
                    "ledger": idle.get(item.preferred_supplier_id),
                    "group": creditors,
                }
            elif code == "M1":
                fix = {"kind": "bom"}
            else:
                fix = {"kind": "item", "section": SECTIONS[code]}
            marks.append(
                {
                    "code": code,
                    "label": c.label,
                    "area": c.area,
                    "amber": c.amber,
                    "skipped": skipped,
                    "reason": skips.get((item.pk, code), ""),
                    "fix": fix,
                }
            )
        default = item.default_request_type
        rows.append(
            {
                "id": item.pk,
                "item_number": item.item_number,
                "name": item.name,
                "group": path(item.item_group_id) if item.item_group_id else "",
                "group_id": main,
                "fulfilment": FULFILMENTS.get(default, "Not Set"),
                "fulfilment_code": default,
                "supplier": item.preferred_supplier.name if item.preferred_supplier_id else "",
                "marks": marks,
                "count": sum(1 for m in marks if not m["skipped"]),
            }
        )
    for name, value in SEARCHES.items():
        for word in paging.words(params.get(name, "").lower()):
            rows = [r for r in rows if word in value(r).lower()]
    tiles = {
        "checked": len(rows),
        "complete": sum(1 for r in rows if r["count"] == 0),
        "areas": {
            a: sum(1 for r in rows if any(m["area"] == a and not m["skipped"] for m in r["marks"]))
            for a in AREAS
        },
    }
    return {
        "rows": rows,
        "tiles": tiles,
        "which": which,
        "branch": branch,
        "branches": branches,
    }


def narrowed(rows: list[dict], params) -> list[dict]:
    """The items with a mark left, of the check or area picked, sorted."""
    check = params.get("check", "")
    if check and check not in BY_CODE:
        raise ValidationError({"check": ["Pick one of the checks."]})
    area = params.get("area", "")
    if area and area not in AREAS:
        raise ValidationError({"area": ["Pick one of the areas."]})

    def keep(m) -> bool:
        return (not check or m["code"] == check) and (not area or m["area"] == area)

    out = [r for r in rows if any(keep(m) for m in r["marks"])]
    key = params.get("sort", "")
    by = SORTS.get(key.removeprefix("-"))
    if by:
        out.sort(key=by, reverse=key.startswith("-"))
    return out


def checks_out() -> list[dict]:
    return [
        {
            "code": c.code,
            "area": c.area,
            "area_label": AREAS[c.area],
            "label": c.label,
            "applies": c.applies,
            "stops": c.stops,
            "amber": c.amber,
        }
        for c in CHECKS
    ]


class ItemSetupCheckView(APIView):
    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see_stock(request)
        company = _company(request, pk)
        params = request.query_params
        today = datetime.date.today()
        found = rows_for(company, params, today)
        rows = narrowed(found["rows"], params)
        out = {
            "company_name": company.name,
            "items": found["which"],
            "branches": [{"id": b.pk, "name": b.name} for b in found["branches"]],
            "branch_name": found["branch"].name if found["branch"] else "",
            "checks": checks_out(),
            "areas": [{"key": k, "label": v} for k, v in AREAS.items()],
            "tiles": found["tiles"],
            "may_skip": bool(request.user.is_owner),
        }
        if params.get("all") == "1":
            if len(rows) > ALL_LIMIT:
                raise ValidationError(
                    {"detail": f"{len(rows):,} items is too many to print. Pick a check or group."}
                )
            return Response({**out, "results": rows})
        size = paging.PAGE_SIZE
        last = max(1, -(-len(rows) // size))
        try:
            page = min(max(1, int(params.get("page", 1))), last)
        except ValueError:
            page = 1
        return Response(
            {
                **out,
                "count": len(rows),
                "page": page,
                "pages": last,
                "page_size": size,
                "results": rows[(page - 1) * size : page * size],
            }
        )


class ItemSetupSkipView(APIView):
    """POST {item, check, reason}: "Mark Not Needed"; DELETE ?item=&check=: undo.
    Owner only."""

    permission_classes = [Signed]

    def _start(self, request, pk: int):
        _see_stock(request)
        company = _company(request, pk)
        if not request.user.is_owner:
            raise PermissionDenied("Only an Owner can mark a check as not needed.")
        return company

    def _item_check(self, data) -> tuple[Item, str]:
        check = str(data.get("check", ""))
        if check not in BY_CODE:
            raise ValidationError({"check": ["Pick one of the checks."]})
        item = Item.objects.filter(pk=data.get("item") or 0).first()
        if item is None:
            raise ValidationError({"item": ["No such item."]})
        return item, check

    def post(self, request, pk: int):
        company = self._start(request, pk)
        item, check = self._item_check(request.data)
        reason = str(request.data.get("reason", "")).strip()[:200]
        ItemSetupSkip.objects.update_or_create(
            company=company,
            item=item,
            check_code=check,
            defaults={"reason": reason, "created_by": request.user},
        )
        out = {"item": item.pk, "check": check, "reason": reason}
        return Response(out, status.HTTP_201_CREATED)

    def delete(self, request, pk: int):
        company = self._start(request, pk)
        item, check = self._item_check(request.query_params)
        ItemSetupSkip.objects.filter(company=company, item=item, check_code=check).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
