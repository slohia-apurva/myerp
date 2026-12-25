"""Stock reports, read straight from the stock ledger (design rule 1): the
Stock Summary (what is on hand as on a day, by item, batch and bin, with its
value) and the Stock Ledger of one item (every move in and out, with a running
balance). Asked by Sidharth on 2026-11-18 to check his first goods receipt.

Values are the rupee values the moves were posted at, plus any change made
later by a supplier's bill at another rate (a stock revaluation), which is
counted at the bin and batch the revalued lot came in to."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import Signed, _company
from core.companies import visible_companies
from core.models import Batch, Branch, Item, WarehouseLocation
from posting.models import StockMove, StockRevaluation

ZERO = Decimal("0")
SEE_STOCK = "stock.view"

# Where each kind of entry opens, for the links in the reports.
PAGES = {
    "goods_receipt": "goods-receipts",
    "purchase_invoice": "purchase-invoices",
    "purchase_return": "purchase-returns",
    "debit_note": "debit-notes",
    "bill_of_entry": "bills-of-entry",
    "supplier_complaint": "supplier-complaints",
    "transaction_certificate": "transaction-certificates",
    "quality_inspection": "quality-inspections",
    "material_request": "material-requests",
    "bill_of_entry_out": "bills-of-entry",
    "tds_adjustment": "tds-adjustments",
    "payment": "payments",
    "receipt": "receipts",
    "tds_payment": "tds-payments",
    "contra": "contra-entries",
    "journal": "journal-entries",
    "credit_note": "credit-notes",
    "purchase_order": "purchase-orders",
    "sales_order": "sales-orders",
    "pick_list": "pick-lists",
    "delivery_note": "delivery-notes",
    "sales_invoice": "sales-invoices",
    "stock_transfer": "stock-transfers",
    "stock_transfer_in": "stock-transfers",
    "stock_transfer_receipt": "stock-transfers",
    "stock_receipt": "stock-receipts",
    "stock_delivery": "stock-deliveries",
    "own_use": "own-use",
    "opening_stock": "opening-stock",
    "stock_adjustment": "stock-adjustments",
    "manufacturing_order": "manufacturing-orders",
    "material_issue": "material-issues",
    "material_return": "material-returns",
    "production_entry": "production-entries",
    "production_closing": "production-entries",
    "production_plan": "production-plans",
    "erpnext_entry": "erpnext-entries",
    "erpnext_entry_in": "erpnext-entries",
}
NAMES = {
    "goods_receipt": "Goods Receipt",
    "purchase_invoice": "Purchase Invoice",
    "purchase_return": "Purchase Return",
    "debit_note": "Debit Note",
    "bill_of_entry": "Bill of Entry",
    "supplier_complaint": "Supplier Complaint",
    "transaction_certificate": "Transaction Certificate",
    "quality_inspection": "Quality Inspection",
    "material_request": "Material Request",
    "bill_of_entry_out": "Bill of Entry (out of bond)",
    "tds_adjustment": "TDS Adjustment",
    "payment": "Payment",
    "receipt": "Receipt",
    "tds_payment": "TDS Payment",
    "contra": "Contra Entry",
    "journal": "Journal Entry",
    "credit_note": "Credit Note",
    "purchase_order": "Purchase Order",
    "sales_order": "Sales Order",
    "pick_list": "Pick List",
    "delivery_note": "Delivery Note",
    "sales_invoice": "Sales Invoice",
    "stock_transfer": "Stock Transfer",
    "stock_transfer_in": "Stock Transfer (dispatched)",
    "stock_transfer_receipt": "Stock Transfer (received)",
    "stock_receipt": "Stock Receipt",
    "stock_delivery": "Stock Delivery",
    "own_use": "Own Use",
    "opening_stock": "Opening Stock",
    "stock_adjustment": "Stock Adjustment",
    "manufacturing_order": "Manufacturing Order",
    "material_issue": "Material Issue",
    "material_return": "Material Return",
    "production_entry": "Production Entry",
    "production_closing": "Order Closing",
    "production_plan": "Production Plan",
    "erpnext_entry": "ERPNext Entry",
    "erpnext_entry_in": "ERPNext Entry (second branch)",
    "stock_recost": "Stock Re-cost",
    "stock_recost_swap": "Stock Re-cost",
}


def _see_stock(request) -> None:
    if not request.user.can(SEE_STOCK):
        raise PermissionDenied("Your role does not allow seeing stock.")


def _day(request, key: str, default: date | None) -> date | None:
    raw = request.query_params.get(key, "")
    if not raw:
        return default
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationError({key: "Give the date as YYYY-MM-DD."}) from exc


def _id(request, key: str) -> int | None:
    raw = request.query_params.get(key, "")
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError as exc:
        raise ValidationError({key: "Not a valid choice."}) from exc


def short_bin(loc) -> str:
    """The bin or area alone (see WarehouseLocation.__str__)."""
    return str(loc)


def _place(loc) -> str:
    """The bin or area alone; the warehouse has its own filter."""
    return short_bin(loc)


def entry(voucher_type: str, voucher_id: int, voucher_no: str) -> dict:
    if voucher_type in ("stock_recost", "stock_recost_swap"):
        # A re-cost opens the issue it costed again, whose Stock Entries box shows it.
        from posting.models import StockRecost

        rc = StockRecost.objects.select_related("issue").filter(pk=voucher_id).first()
        if rc is not None:
            return {
                "type": voucher_type,
                "type_label": NAMES[voucher_type],
                "id": rc.issue.voucher_id,
                "number": voucher_no,
                "page": PAGES.get(rc.issue.voucher_type, ""),
            }
    return {
        "type": voucher_type,
        "type_label": NAMES.get(voucher_type, voucher_type.replace("_", " ").title()),
        "id": voucher_id,
        "number": voucher_no,
        "page": PAGES.get(voucher_type, ""),
    }


def holds(company, keys) -> dict[tuple, list[dict]]:
    """Stock kept aside today (Sidharth, 2026-12-14, preview
    mockups/stock-summary/13-stock-summary-held-preview.png): what manufacturing
    orders (draft and open) and sales pick lists still holding have picked or
    chosen, by (item, batch, location), one entry per holder with its quantity
    in the stock unit and its number of bags."""
    from manufacturing.models import ManufacturingOrder, ManufacturingOrderPick
    from selling.models import PickList, PickListLine

    items = {k[0] for k in keys}
    out: dict[tuple, dict[tuple, dict]] = defaultdict(dict)

    def add(key, holder, label, page, pk, qty, package):
        if key not in keys:
            return
        row = out[key].setdefault(
            holder, {"label": label, "page": page, "id": pk, "qty": ZERO, "bags": set()}
        )
        row["qty"] += qty
        if package:
            row["bags"].add(package)

    lists = PickListLine.objects.filter(
        pick_list__company=company, pick_list__status__in=PickList.HOLDING, item__in=items
    ).select_related("pick_list")
    for ln in lists:
        key = (ln.item_id, ln.batch_id, ln.location_id)
        pl = ln.pick_list
        label = f"Pick List {pl.number}"
        add(key, ("pl", pl.pk), label, "pick-lists", pl.pk, ln.qty, ln.package_id)
    picks = ManufacturingOrderPick.objects.filter(
        order__company=company,
        order__status__in=[ManufacturingOrder.DRAFT, *ManufacturingOrder.OPEN],
        item__in=items,
    ).select_related("order__item")
    for p in picks:
        mo = p.order
        label = mo.number or f"Draft order of {mo.item.name}"
        key = (p.item_id, p.batch_id, p.location_id)
        add(key, ("mo", mo.pk), label, "manufacturing-orders", mo.pk, p.qty, p.package_id)
    return {
        key: [
            {**h, "qty": str(h["qty"]), "bags": len(h["bags"])}
            for h in sorted(rows.values(), key=lambda h: h["label"])
        ]
        for key, rows in out.items()
    }


def ledger_holds(company, item, branch=None, batch=None, location=None) -> list[dict]:
    """The Stock Ledger's "Held Today" lines (Sidharth, 2026-12-18, preview
    mockups/stock-ledger/1): each sales pick list still holding the item ("Open":
    made, not yet picked; "Picked": goods picked, waiting for the delivery note)
    and each draft or open manufacturing order that chose it, one line per
    holder, batch and bin, with its bags and quantity in the stock unit. Follows
    the ledger's Warehouse, Batch and Bin filters."""
    from manufacturing.models import ManufacturingOrder, ManufacturingOrderPick
    from selling.models import PickList, PickListLine

    def narrow(qs):
        if branch is not None:
            qs = qs.filter(location__branch_id=branch)
        if batch is not None:
            qs = qs.filter(batch_id=batch)
        if location is not None:
            qs = qs.filter(location_id=location)
        return qs

    rows: dict[tuple, dict] = {}

    def add(key, base, ln):
        row = rows.get(key)
        if row is None:
            row = rows[key] = {
                **base,
                "batch": ln.batch.number if ln.batch_id else "",
                "batch_id": ln.batch_id,
                "place": _place(ln.location),
                "_q": ZERO,
                "_bags": set(),
            }
        row["_q"] += ln.qty
        if ln.package_id:
            row["_bags"].add(ln.package_id)

    lines = narrow(
        PickListLine.objects.filter(
            item=item, pick_list__company=company, pick_list__status__in=PickList.HOLDING
        )
    ).select_related(
        "pick_list__order__customer",
        "batch",
        "location__parent",
        "location__branch__company",
    )
    for ln in lines:
        pl = ln.pick_list
        o = pl.order
        add(
            ("pl", pl.pk, ln.batch_id, ln.location_id),
            {
                "date": timezone.localdate(pl.created_at),
                "entry": entry("pick_list", pl.pk, pl.number),
                "status": pl.get_status_display(),
                "for_entry": entry("sales_order", o.pk, o.number) if o.number else None,
                "party": o.customer.name,
            },
            ln,
        )
    picks = narrow(
        ManufacturingOrderPick.objects.filter(
            item=item,
            order__company=company,
            order__status__in=[ManufacturingOrder.DRAFT, *ManufacturingOrder.OPEN],
        )
    ).select_related("order__item", "batch", "location__parent", "location__branch__company")
    for p in picks:
        mo = p.order
        add(
            ("mo", mo.pk, p.batch_id, p.location_id),
            {
                "date": timezone.localdate(mo.created_at),
                "entry": {
                    **entry("manufacturing_order", mo.pk, mo.number),
                    "number": mo.number or f"Draft order of {mo.item.name}",
                },
                "status": mo.get_status_display(),
                "for_entry": None,
                "party": "",
            },
            p,
        )
    out = sorted(
        rows.values(), key=lambda r: (r["date"], r["entry"]["number"], r["batch"], r["place"])
    )
    for r in out:
        r["qty"] = str(r.pop("_q"))
        r["bags"] = len(r.pop("_bags"))
    return out


class StockSummaryView(APIView):
    """GET companies/<id>/stock-summary/?as_on=&branch=&item=&origin=&certification=

    Every item with stock on the day, its batches, and the bins or areas each
    batch is in: quantity in the item's stock unit and rupee value."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see_stock(request)
        company = _company(request, pk)
        as_on = _day(request, "as_on", date.today())
        branch = _id(request, "branch")
        item = _id(request, "item")
        # Only the items of one origin, or carrying one certification (Sidharth, 2026-12-24).
        kinds = {"origin": _id(request, "origin"), "certification": _id(request, "certification")}
        # "All Companies" (Sidharth, 2026-12-21): every company this person may
        # work in, each line saying whose it is.
        every = request.query_params.get("companies") == "all"
        companies = list(visible_companies(request.user).order_by("name")) if every else [company]
        lines = []
        for c in companies:
            lines += _summary_lines(c, as_on, None if every else branch, item, named=every, **kinds)
        lines.sort(
            key=lambda r: (
                r["item_name"].lower(),
                r["batch"].lower(),
                r.get("company_abbr", "").lower(),
                r["warehouse"].lower(),
                r["bin"].lower(),
            )
        )
        return Response(
            {
                "company_name": "All Companies" if every else company.name,
                "all_companies": every,
                "as_on": as_on,
                "holds": as_on == date.today(),
                "lines": lines,
                "total_value": str(sum((Decimal(r["value"]) for r in lines), ZERO)),
            }
        )


def _summary_lines(
    company, as_on: date, branch, item, named: bool, origin=None, certification=None
) -> list[dict]:
    """The Stock Summary's lines of one company: one per item, batch and bin;
    with `named` each also carries its company (the All Companies view).
    `origin` and `certification` keep only the items of that origin or with
    that certification ticked."""
    moves = StockMove.objects.filter(company=company, date__lte=as_on)
    revals = StockRevaluation.objects.filter(company=company, date__lte=as_on)
    if branch is not None:
        moves = moves.filter(branch_id=branch)
        revals = revals.filter(branch_id=branch)
    if item is not None:
        moves = moves.filter(item_id=item)
        revals = revals.filter(item_id=item)
    if origin is not None:
        moves = moves.filter(item__origin_id=origin)
        revals = revals.filter(item__origin_id=origin)
    if certification is not None:
        moves = moves.filter(item__certifications=certification)
        revals = revals.filter(item__certifications=certification)

    # (item, batch, location) -> [qty, value]
    cells: dict[tuple, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    for row in moves.values("item", "batch", "location").annotate(
        q=Sum("qty"), v=Sum("value", filter=Q(valued=True))
    ):
        key = (row["item"], row["batch"], row["location"])
        cells[key][0] += row["q"] or ZERO
        cells[key][1] += row["v"] or ZERO
    for row in revals.values("item", "lot__move__batch", "lot__move__location").annotate(
        v=Sum("value")
    ):
        key = (row["item"], row["lot__move__batch"], row["lot__move__location"])
        cells[key][1] += row["v"] or ZERO
    cells = {k: v for k, v in cells.items() if v[0] != 0 or v[1] != 0}

    items = Item.objects.select_related("stock_unit", "item_group", "brand", "origin").in_bulk(
        {k[0] for k in cells}
    )
    batches = Batch.objects.in_bulk({k[1] for k in cells if k[1]})
    places = WarehouseLocation.objects.select_related("parent", "branch__company").in_bulk(
        {k[2] for k in cells}
    )

    # Held and Free (Sidharth, 2026-12-14, preview 13): holds are live, so
    # only for today.
    live = as_on == date.today()
    kept = holds(company, set(cells)) if live else {}

    # One flat line per item, batch and bin (Sidharth, 2026-11-18, preview
    # mockups/reports/3-stock-summary-flat-preview.png).
    lines = []
    for (it, bt, loc), (q, v) in cells.items():
        held_for = kept.get((it, bt, loc), [])
        held = sum((Decimal(h["qty"]) for h in held_for), ZERO)
        item_obj, place = items[it], places[loc]
        lines.append(
            {
                "item": it,
                "item_number": item_obj.item_number,
                "item_name": item_obj.name,
                # Item Group and Brand columns (Sidharth, 2026-12-04, preview
                # mockups/stock-summary/1-group-brand-and-filtered-preview.png).
                "item_group": item_obj.item_group.name if item_obj.item_group else "",
                "brand": item_obj.brand.name if item_obj.brand else "",
                "origin": item_obj.origin.name if item_obj.origin else "",
                "batch": batches[bt].number if bt else "",
                "batch_id": bt or None,
                "warehouse": place.branch.name,
                "bin": short_bin(place),
                # So the Quantity link opens the Stock Ledger for this batch and bin.
                "branch_id": place.branch_id,
                "location_id": loc,
                "unit": item_obj.stock_unit.short_name,
                "qty": str(q),
                "held": str(held),
                "free": str(q - held),
                "held_for": held_for,
                "rate": str((v / q).quantize(Decimal("0.01"))) if q else "",
                "value": str(v),
                # Links on the line (Stock Ledger, held-for entries) open in its company.
                "company_id": company.pk,
                **({"company_abbr": company.abbr} if named else {}),
            }
        )
    return lines


class StockLedgerView(APIView):
    """GET companies/<id>/stock-ledger/?item=&from=&to=&branch=&batch=&location=

    Every move of one item in the period, oldest first, with the opening
    balance before it and the balance after each move. A stock revaluation
    shows as a row with no quantity that changes the value only."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see_stock(request)
        company = _company(request, pk)
        item_id = _id(request, "item")
        if item_id is None:
            raise ValidationError({"item": "Pick an item."})
        item = Item.objects.select_related("stock_unit").filter(pk=item_id).first()
        if item is None:
            raise NotFound("No such item.")
        start = _day(request, "from", None)
        end = _day(request, "to", date.today())
        if start and end and start > end:
            raise ValidationError({"from": "From is after To."})

        moves = StockMove.objects.filter(company=company, item=item, date__lte=end)
        revals = StockRevaluation.objects.filter(company=company, item=item, date__lte=end)
        every = moves  # for the batch and bin choices
        for key, field, rfield in (
            ("branch", "branch_id", "branch_id"),
            ("batch", "batch_id", "lot__move__batch_id"),
            ("location", "location_id", "lot__move__location_id"),
        ):
            value = _id(request, key)
            if value is not None:
                moves = moves.filter(**{field: value})
                revals = revals.filter(**{rfield: value})

        open_q = open_v = ZERO
        if start:
            before = moves.filter(date__lt=start).aggregate(
                q=Sum("qty"), v=Sum("value", filter=Q(valued=True))
            )
            open_v = (before["v"] or ZERO) + (
                revals.filter(date__lt=start).aggregate(v=Sum("value"))["v"] or ZERO
            )
            open_q = before["q"] or ZERO
            moves = moves.filter(date__gte=start)
            revals = revals.filter(date__gte=start)

        rows = []
        for m in moves.select_related("batch", "location__parent", "location__branch__company"):
            rows.append(
                (
                    m.date,
                    m.created_at,
                    m.pk,
                    {
                        "date": m.date,
                        "entry": entry(m.voucher_type, m.voucher_id, m.voucher_no),
                        "cancel": m.is_reversal,
                        "batch": m.batch.number if m.batch_id else "",
                        "batch_id": m.batch_id,
                        "place": _place(m.location),
                        "qty_in": str(m.qty) if m.qty > 0 else "",
                        "qty_out": str(-m.qty) if m.qty < 0 else "",
                        "_q": m.qty,
                        "_v": m.value if m.valued else ZERO,
                    },
                )
            )
        for r in revals.select_related(
            "lot__move__batch",
            "lot__move__location__parent",
            "lot__move__location__branch__company",
        ):
            mv = r.lot.move
            rows.append(
                (
                    r.date,
                    r.created_at,
                    r.pk,
                    {
                        "date": r.date,
                        "entry": entry(r.voucher_type, r.voucher_id, r.voucher_no),
                        "cancel": r.is_reversal,
                        "batch": mv.batch.number if mv.batch_id else "",
                        "batch_id": mv.batch_id,
                        "place": _place(mv.location),
                        "qty_in": "",
                        "qty_out": "",
                        "revaluation": True,
                        "_q": ZERO,
                        "_v": r.value,
                    },
                )
            )
        rows.sort(key=lambda r: (r[0], r[1], r[2]))
        q, v = open_q, open_v
        out = []
        for *_, row in rows:
            q += row.pop("_q")
            moved = row.pop("_v")
            v += moved
            row.update(value=str(moved), balance_qty=str(q), balance_value=str(v))
            out.append(row)

        # "Show Held Stock" (Sidharth, 2026-12-18, preview mockups/stock-ledger/1):
        # holds are live, so only when the ledger runs to today.
        held_live = end == date.today()
        held = None
        if held_live and request.query_params.get("held") == "1":
            held = ledger_holds(
                company,
                item,
                branch=_id(request, "branch"),
                batch=_id(request, "batch"),
                location=_id(request, "location"),
            )
            left = q
            for h in held:
                left -= Decimal(h["qty"])
                h["balance_qty"] = str(left)

        options = every.select_related("batch", "location__parent", "location__branch__company")
        batch_opts = {m.batch_id: m.batch.number for m in options if m.batch_id}
        place_opts = {m.location_id: _place(m.location) for m in options}
        return Response(
            {
                "company_name": company.name,
                "item": item.pk,
                "item_number": item.item_number,
                "item_name": item.name,
                "unit": item.stock_unit.short_name,
                "from": start,
                "to": end,
                "opening_qty": str(open_q),
                "opening_value": str(open_v),
                "rows": out,
                "closing_qty": str(q),
                "closing_value": str(v),
                "held_live": held_live,
                "held": held,
                "held_qty": str(sum((Decimal(h["qty"]) for h in held), ZERO)) if held else "0",
                "free_qty": str(q - sum((Decimal(h["qty"]) for h in held or []), ZERO)),
                "batches": [
                    {"id": k, "number": n}
                    for k, n in sorted(batch_opts.items(), key=lambda x: x[1].lower())
                ],
                "places": [
                    {"id": k, "name": n}
                    for k, n in sorted(place_opts.items(), key=lambda x: x[1].lower())
                ],
            }
        )


def _last_in(move: StockMove | None) -> dict | None:
    if move is None:
        return None
    return {"date": move.date, **entry(move.voucher_type, move.voucher_id, move.voucher_no)}


class ItemStockView(APIView):
    """GET companies/<id>/item-stock/            -> {"items": {item id: qty}}
    GET companies/<id>/item-stock/?item=<id>      -> that item's stock today

    For the Items master (Sidharth, 2026-11-18, preview
    mockups/reports/2-items-stock-preview.png): the "In Stock" column, and the
    "Stock" box beside an item with each warehouse's quantity and value, its
    batches and when it was last received."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see_stock(request)
        company = _company(request, pk)
        moves = StockMove.objects.filter(company=company)
        item_id = _id(request, "item")
        if item_id is None:
            rows = moves.values("item").annotate(q=Sum("qty"))
            return Response({"items": {r["item"]: str(r["q"]) for r in rows}})

        item = Item.objects.select_related("stock_unit").filter(pk=item_id).first()
        if item is None:
            raise NotFound("No such item.")
        moves = moves.filter(item=item)
        revals = StockRevaluation.objects.filter(company=company, item=item)
        per_branch: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
        for r in moves.values("branch", "branch__name").annotate(
            q=Sum("qty"), v=Sum("value", filter=Q(valued=True))
        ):
            per_branch[r["branch"]] = [r["q"] or ZERO, r["v"] or ZERO]
        names = {
            b.pk: b.name
            for b in Branch.objects.select_related("company").filter(pk__in=list(per_branch))
        }
        for r in revals.values("branch").annotate(v=Sum("value")):
            per_branch[r["branch"]][1] += r["v"] or ZERO
        branches = [
            {"branch": b, "name": names.get(b, ""), "qty": str(q), "value": str(v)}
            for b, (q, v) in sorted(per_branch.items(), key=lambda x: names.get(x[0], ""))
            if q != 0 or v != 0
        ]
        batches = [
            {
                "number": r["batch__number"],
                "expiry_date": r["batch__expiry_date"],
                "qty": str(r["q"]),
            }
            for r in moves.exclude(batch=None)
            .values("batch__number", "batch__expiry_date")
            .annotate(q=Sum("qty"))
            .exclude(q=0)
            .order_by("batch__expiry_date", "batch__number")
        ]
        last = moves.filter(qty__gt=0, is_reversal=False).order_by("-date", "-id").first()
        return Response(
            {
                "item": item.pk,
                "unit": item.stock_unit.short_name,
                "qty": str(sum((Decimal(b["qty"]) for b in branches), ZERO)),
                "value": str(sum((Decimal(b["value"]) for b in branches), ZERO)),
                "branches": branches,
                "batches": batches,
                "last_received": _last_in(last),
            }
        )
