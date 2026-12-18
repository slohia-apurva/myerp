"""Production Entry (Sidharth, 2026-12-12, preview 6 in mockups/manufacturing,
approved "Ok then proceed with this"; one cost per order decided the same day).

Finished goods made on a submitted manufacturing order, one entry per day on a
long order ("Create ▾ › Production Entry" on the order, as often as needed).

Each entry has its own batch: the first takes the order's Batch No, later ones
are offered the next number. Pkd Date is the production date and Expiry follows
from the order's Best Before; MRP and USP stay the order's. The goods go into
bins as Packages × Qty per Package and get package numbers (PK-…) on Submit.

Materials used each day are simply the BOM quantity for what was made (nobody
types them), at what each material cost when it went out to the order (the
average of its issues less its returns). By-products of the BOM come in at the
BOM's rate. Submit: Dr the goods' stock ledger (and each by-product's), Cr Work
in Progress. A customer's goods (job work) are counted as quantity only.

"Complete The Order" on the last entry closes the order. The real use of each
material is what went out less what came back; the order's cost is the real
use less all its by-products; and every batch of the order is given the same
cost per unit, that cost over all that was made. Each batch's difference
follows its goods (posting/recost.py): what is still in stock is revalued, what
was sold goes to the ledger that booked the sale. Work in Progress for the
order ends at nil. This is posted as its own voucher ("production_closing")
under the entry's number. The order becomes Completed.

Cancel: a draft is set aside; a submitted entry is reversed (the closing first
when it closed the order). Owner only for a submitted one; refused while its
goods are used, and for an earlier entry of a completed order."""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import attachments, numbering, package_numbers, paging
from core.api import Signed
from core.batches import save_batch
from core.companies import visible_companies
from core.models import PACKAGE_TYPES, Batch, Item, Package, SalesPerson
from manufacturing import orders as mfg
from manufacturing.boms import factor
from manufacturing.issues import _company, _find_order, _short, may, owner_of
from manufacturing.models import (
    ManufacturingOrder,
    MaterialIssue,
    MaterialIssueRow,
    MaterialReturn,
    MaterialReturnRow,
    ProductionEntry,
    ProductionEntryByproduct,
    ProductionEntryPut,
    ProductionEntryUse,
)
from posting import accounts, recost, service
from posting import api as posting_api
from posting.service import GLLine, StockLine, Voucher, money
from selling import picking
from selling.stock import places
from tenancy.context import tenant_atomic

KIND = "production_entry"  # voucher type, series, attachments
CLOSING = "production_closing"  # the order closing, its own voucher under the entry's number
ZERO = Decimal("0")
MO = ManufacturingOrder
TYPES = dict(PACKAGE_TYPES)
Q6 = Decimal("0.000001")


def _plain(value) -> str:
    return picking.plain(value)


def _check(request, action: str) -> None:
    if not may(request.user, action):
        raise PermissionDenied("Your role may not do this.")


def _open_order(mo: MO) -> None:
    if mo.status not in MO.OPEN:
        raise ValidationError(
            {"detail": f"{mo.number or 'The order'} is {mo.get_status_display()}: "
             "only an open order gets production entries."}
        )  # fmt: skip


def stock_factor(item: Item, unit_id: int) -> Decimal:
    return factor(item, unit_id) or Decimal(1)


def in_order_unit(mo: MO, stock_qty: Decimal) -> Decimal:
    """A quantity of the order's item, from its stock unit into the order's unit."""
    return stock_qty / stock_factor(mo.item, mo.unit_id)


# What the order has had and made ---------------------------------------------------------


def material_totals(mo: MO) -> dict[int, dict]:
    """Per material (stock unit): what went out to the order and came back, and
    their value, from submitted issues and returns."""
    out: dict[int, dict] = {}

    def row(item):
        return out.setdefault(
            item.pk,
            {"item": item, "issued": ZERO, "issued_value": ZERO, "returned": ZERO,
             "returned_value": ZERO},
        )  # fmt: skip

    for r in MaterialIssueRow.objects.filter(
        issue__order=mo, issue__status=MaterialIssue.SUBMITTED
    ).select_related("item__stock_unit"):
        x = row(r.item)
        x["issued"] += r.qty
        x["issued_value"] += r.cost
    for r in MaterialReturnRow.objects.filter(
        ret__order=mo, ret__status=MaterialReturn.SUBMITTED
    ).select_related("item__stock_unit"):
        x = row(r.item)
        x["returned"] += r.qty
        x["returned_value"] += r.cost
    return out


def rate_for(x: dict | None) -> Decimal | None:
    """What one stock unit of a material cost the order: what is still out over
    its quantity; if all came back, what the issues cost on average."""
    if not x or x["issued"] <= 0:
        return None
    net = x["issued"] - x["returned"]
    if net > 0:
        return (x["issued_value"] - x["returned_value"]) / net
    return x["issued_value"] / x["issued"]


def bom_uses(mo: MO, made: Decimal) -> list[dict]:
    """The materials `made` (stock unit of the item) takes at the order's BOM
    quantities, loss included, in each material's stock unit."""
    if mo.qty <= 0:
        return []
    share = in_order_unit(mo, made) / mo.qty
    out: dict[int, dict] = {}
    for ln in mo.lines.select_related("item__stock_unit").order_by("position", "id"):
        if not ln.item.maintain_stock:
            continue
        qty = ln.required * share * stock_factor(ln.item, ln.unit_id)
        x = out.setdefault(ln.item_id, {"item": ln.item, "qty": ZERO})
        x["qty"] += qty
    for x in out.values():
        x["qty"] = x["qty"].quantize(Q6)
    return list(out.values())


def bom_byproducts(mo: MO, made: Decimal) -> list[dict]:
    """The order's BOM by-products and scrap for `made`, with the BOM's rate, in
    each one's stock unit."""
    bom = mo.bom
    if made <= 0 or not bom.makes_qty:
        return []
    lots = mfg.batches(bom, mo.item, made, mo.item.stock_unit_id)
    out = []
    for b in bom.byproducts.select_related("item__stock_unit", "unit"):
        f = stock_factor(b.item, b.unit_id)
        out.append(
            {"item": b.item, "kind": b.kind, "kind_label": b.get_kind_display(),
             "qty": (b.qty * lots * f).quantize(Q6), "rate": (b.rate / f) if f else ZERO}
        )  # fmt: skip
    return out


def made_before(mo: MO, leave_out: ProductionEntry | None = None) -> Decimal:
    rows = ProductionEntry.objects.filter(order=mo, status=ProductionEntry.SUBMITTED)
    if leave_out is not None and leave_out.pk:
        rows = rows.exclude(pk=leave_out.pk)
    return rows.aggregate(s=Sum("qty"))["s"] or ZERO


def used_before(mo: MO, leave_out: ProductionEntry | None = None) -> dict[int, Decimal]:
    rows = ProductionEntryUse.objects.filter(
        entry__order=mo, entry__status=ProductionEntry.SUBMITTED
    )
    if leave_out is not None and leave_out.pk:
        rows = rows.exclude(entry=leave_out)
    out: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for item_id, qty in rows.values_list("item_id", "qty"):
        out[item_id] += qty
    return out


def next_batch(mo: MO, leave_out: ProductionEntry | None = None) -> str:
    """The first entry takes the order's Batch No; each later one the next
    number (DG-2612-14 → DG-2612-15), or the order's with "-2", "-3"."""
    last = (
        ProductionEntry.objects.filter(order=mo, status=ProductionEntry.SUBMITTED)
        .exclude(pk=leave_out.pk if leave_out is not None and leave_out.pk else 0)
        .exclude(batch_no="")
        .order_by("-entry_date", "-id")
        .first()
    )
    if last is None:
        return mo.batch_no
    m = re.search(r"(\d+)(\D*)$", last.batch_no)
    if m:
        n = str(int(m.group(1)) + 1).zfill(len(m.group(1)))
        return last.batch_no[: m.start(1)] + n + m.group(2)
    count = ProductionEntry.objects.filter(order=mo, status=ProductionEntry.SUBMITTED).count()
    return f"{mo.batch_no or last.batch_no}-{count + 1}"


# Working out a day ------------------------------------------------------------------------


def work_out(mo: MO, made: Decimal, byproducts: list[dict], leave_out=None) -> dict:
    """The day's materials at BOM and their cost, the by-products' value and
    the cost of the goods made. `byproducts`: [{item, qty}] in stock units.
    Materials nothing of which went out to the order are listed in `problems`."""
    totals = material_totals(mo)
    uses, problems = [], []
    for u in bom_uses(mo, made):
        item = u["item"]
        theirs = owner_of(mo, item) is not None
        rate = ZERO if theirs else rate_for(totals.get(item.pk))
        if rate is None:
            problems.append(
                f"Nothing of {item.name} has been issued to {mo.number}: issue it first."
            )
            rate = ZERO
        uses.append({**u, "rate": rate, "cost": money(u["qty"] * rate), "customer_goods": theirs})
    rates = {b["item"].pk: b["rate"] for b in bom_byproducts(mo, max(made, Decimal(1)))}
    bp = []
    for b in byproducts:
        rate = rates.get(b["item"].pk, ZERO)
        bp.append({**b, "rate": rate, "value": money(b["qty"] * rate)})
    materials = sum((u["cost"] for u in uses), ZERO)
    bp_value = sum((b["value"] for b in bp), ZERO)
    if materials - bp_value < 0:
        problems.append("The by-products are worth more than the materials used: check them.")
    return {
        "uses": uses,
        "byproducts": bp,
        "materials": materials,
        "byproduct_value": bp_value,
        "value": materials - bp_value,
        "problems": problems,
    }


def closing_of(mo: MO, this: dict | None, this_entry: ProductionEntry | None) -> dict:
    """The order closing: real use against what the days took at BOM, and one
    cost per unit for every batch. `this` is the closing day as `work_out` gave
    it (with "qty" and "batch_no"); None when it is already posted."""
    totals = material_totals(mo)
    entries = list(
        ProductionEntry.objects.filter(order=mo, status=ProductionEntry.SUBMITTED)
        .exclude(pk=this_entry.pk if this_entry is not None and this_entry.pk else 0)
        .order_by("entry_date", "id")
    )
    days = [
        {"entry": e.pk, "number": e.number, "batch_no": e.batch_no, "qty": e.qty,
         "value": e.value, "bp": e.byproduct_value}
        for e in entries
    ]  # fmt: skip
    taken: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for item_id, qty in ProductionEntryUse.objects.filter(entry__in=entries).values_list(
        "item_id", "qty"
    ):
        taken[item_id] += qty
    if this is not None:
        days.append(
            {"entry": this_entry.pk if this_entry is not None else None, "number": "This entry",
             "batch_no": this["batch_no"], "qty": this["qty"], "value": this["value"],
             "bp": this["byproduct_value"]}
        )  # fmt: skip
        for u in this["uses"]:
            taken[u["item"].pk] += u["qty"]
    issued = sum((x["issued_value"] - x["returned_value"] for x in totals.values()), ZERO)
    bp = sum((d["bp"] for d in days), ZERO)
    made = sum((d["qty"] for d in days), ZERO)
    order_cost = money(issued - bp)
    materials = []
    items = {x["item"].pk: x["item"] for x in totals.values()}
    for item_id in list(items) + [i for i in taken if i not in items]:
        x = totals.get(item_id)
        item = items.get(item_id) or Item.objects.get(pk=item_id)
        real = (x["issued"] - x["returned"]) if x else ZERO
        diff = real - taken[item_id]
        theirs = owner_of(mo, item) is not None
        rate = ZERO if theirs else (rate_for(x) or ZERO)
        materials.append(
            {"item": item_id, "item_name": item.name, "unit_name": _short(item.stock_unit),
             "real": _plain(real), "taken": _plain(taken[item_id]), "difference": _plain(diff),
             "said": "Extra use" if diff > 0 else "Gain" if diff < 0 else "",
             "rate": str(money(rate)), "value": str(money(diff * rate)),
             "customer_goods": theirs}
        )  # fmt: skip
    rows = []
    given = ZERO
    for n, d in enumerate(days):
        last = n == len(days) - 1
        target = (
            (order_cost - given) if last else money(order_cost * d["qty"] / made if made else 0)
        )
        given += target
        rows.append(
            {"entry": d["entry"], "number": d["number"], "batch_no": d["batch_no"],
             "qty": _plain(d["qty"]), "cost_before": str(d["value"]), "cost_after": str(target),
             "adjustment": str(target - d["value"]),
             "per_unit_before": str(money(d["value"] / d["qty"])) if d["qty"] else "0.00",
             "per_unit_after": str(money(target / d["qty"])) if d["qty"] else "0.00"}
        )  # fmt: skip
    adjust = sum((Decimal(r["adjustment"]) for r in rows), ZERO)
    return {
        "materials": materials,
        "batches": rows,
        "order_cost": str(order_cost),
        "byproducts": str(bp),
        "made": _plain(made),
        "unit_name": _short(mo.item.stock_unit),
        "per_unit": str(money(order_cost / made)) if made else "0.00",
        "adjustment": str(adjust),
    }


def _shares(entry_id: int, item_id: int) -> tuple[Decimal, Decimal]:
    """How much of an entry's goods is still in stock and how much has gone."""
    lots = recost.receipt_lots(KIND, entry_id, item_id)
    left = sum((lot.qty_left for lot in lots), ZERO)
    went = sum((q for lot in lots for _m, q in recost.live_uses(lot)), ZERO)
    return left, went


def with_shares(mo: MO, closing: dict) -> dict:
    """Each batch's adjustment split, by quantity, into what goes to its goods
    still in stock and what goes to goods already used or sold."""
    for r in closing["batches"]:
        adj = Decimal(r["adjustment"])
        left = went = ZERO
        if r["entry"]:
            left, went = _shares(r["entry"], mo.item_id)
        else:
            left = Decimal(r["qty"])
        whole = left + went
        to_stock = money(adj * left / whole) if whole else adj
        r.update(
            in_stock=_plain(left), gone=_plain(went), to_stock=str(to_stock),
            to_used=str(adj - to_stock),
        )  # fmt: skip
    return closing


# Reading --------------------------------------------------------------------------------


def _put_out(p) -> dict:
    return {
        "id": p.pk,
        "position": p.position,
        "location": p.location_id,
        "location_name": p.location.name,
        "packages": p.packages,
        "package_type": p.package_type,
        "package_type_label": TYPES.get(p.package_type, ""),
        "package_qty": _plain(p.package_qty),
        "qty": _plain(p.qty),
    }


def packages_of(e: ProductionEntry) -> list[dict]:
    """The packages a submitted entry numbered, for the Packages box and labels."""
    rows = Package.objects.filter(voucher_type=KIND, voucher_id=e.pk).select_related(
        "item__stock_unit", "batch", "location"
    )
    return [
        {
            "id": k.id, "seq": k.seq, "number": k.number, "kind": k.kind,
            "kind_label": k.get_kind_display(), "item_name": k.item.name,
            "item_number": k.item.item_number, "batch": k.batch.number if k.batch_id else "",
            "expiry_date": k.batch.expiry_date if k.batch_id else None,
            "location": k.location_id, "location_name": str(k.location),
            "qty": _plain(k.qty), "left_qty": _plain(k.left_qty),
            "unit_name": _short(k.item.stock_unit), "status": k.status,
            "status_label": k.get_status_display(), "position": k.position,
            "of_count": k.of_count,
        }
        for k in rows
    ]  # fmt: skip


def _order_head(mo: MO) -> dict:
    return {
        "order": mo.pk,
        "order_number": mo.number,
        "order_status": mo.status,
        "order_status_label": mo.get_status_display(),
        "order_item": mo.item_id,
        "order_item_name": mo.item.name,
        "order_item_number": mo.item.item_number,
        "order_qty": _plain(mo.qty),
        "order_unit_name": _short(mo.unit),
        "stock_unit_name": _short(mo.item.stock_unit),
        "stock_per_order_unit": _plain(stock_factor(mo.item, mo.unit_id)),
        "batch_tracked": mo.item.batch_tracked,
        "customer_name": mo.customer.name if mo.customer_id else "",
        "mrp": str(mo.mrp) if mo.mrp is not None else "",
        "usp": str(mo.usp) if mo.usp is not None else "",
        "usp_per_name": _short(mo.usp_per) if mo.usp_per_id else "",
        "best_before_value": mo.best_before_value,
        "best_before_unit": mo.best_before_unit,
        "goods_to": mo.goods_to_id,
    }


def entry_out(e: ProductionEntry, rows: bool = True) -> dict:
    mo = e.order
    data = {
        "id": e.pk,
        "company": e.company_id,
        "company_name": e.company.name,
        "number": e.number,
        "status": e.status,
        "status_label": e.get_status_display(),
        "branch": e.branch_id,
        "branch_name": e.branch.name,
        **_order_head(mo),
        "date": e.entry_date,
        "person": e.made_by_id,
        "person_name": e.made_by.name if e.made_by_id else "",
        "batch_no": e.batch_no,
        "batch": e.batch_id,
        "pkd_date": e.pkd_date,
        "expiry_date": e.expiry_date,
        "qty": _plain(e.qty),
        "complete": e.complete,
        "notes": e.notes,
        "value": str(e.value),
        "byproduct_value": str(e.byproduct_value),
        "closing_value": str(e.closing_value),
        "cancel_reason": e.cancel_reason,
        "created_by_name": e.created_by.display_name if e.created_by else "",
        "created_at": e.created_at,
        "submitted_at": e.submitted_at,
        "submitted_by_name": e.submitted_by.display_name if e.submitted_by else "",
    }
    if not rows:
        return data
    data["puts"] = [_put_out(p) for p in e.puts.select_related("location")]
    data["byproducts"] = [
        {**_put_out(b), "item": b.item_id, "item_name": b.item.name,
         "unit_name": _short(b.item.stock_unit), "rate": str(money(b.rate)), "value": str(b.value)}
        for b in e.byproducts.select_related("item__stock_unit", "location")
    ]  # fmt: skip
    if e.status == ProductionEntry.DRAFT:
        data["work"] = _work_view(e)
    else:
        data["work"] = {
            "uses": [
                {"item": u.item_id, "item_name": u.item.name,
                 "unit_name": _short(u.item.stock_unit), "qty": _plain(u.qty),
                 "rate": str(money(u.rate)), "cost": str(u.cost),
                 "customer_goods": owner_of(mo, u.item) is not None}
                for u in e.uses.select_related("item__stock_unit")
            ],
            "materials": str(e.value + e.byproduct_value),
            "byproduct_value": str(e.byproduct_value),
            "value": str(e.value),
            "problems": [],
        }  # fmt: skip
        data["closing"] = e.closing or None
    data["packages"] = packages_of(e) if e.status != ProductionEntry.DRAFT else []
    data["others"] = [
        {"id": x.pk, "number": x.number, "date": x.entry_date, "batch_no": x.batch_no,
         "qty": _plain(x.qty)}
        for x in ProductionEntry.objects.filter(order=mo, status=ProductionEntry.SUBMITTED)
        .exclude(pk=e.pk).order_by("entry_date", "id")
    ]  # fmt: skip
    data["made_before"] = _plain(made_before(mo, e))
    data["company_title"] = e.company.name
    return data


def _materials_table(mo: MO, uses: list[dict], leave_out=None) -> list[dict]:
    totals = material_totals(mo)
    before = used_before(mo, leave_out)
    rows = []
    for u in uses:
        item = u["item"]
        x = totals.get(item.pk) or {"issued": ZERO, "returned": ZERO}
        left = x["issued"] - x["returned"] - before.get(item.pk, ZERO) - u["qty"]
        rows.append(
            {"item": item.pk, "item_name": item.name, "item_number": item.item_number,
             "unit_name": _short(item.stock_unit), "issued": _plain(x["issued"]),
             "returned": _plain(x["returned"]), "used_before": _plain(before.get(item.pk, ZERO)),
             "qty": _plain(u["qty"]), "left": _plain(left), "rate": str(money(u["rate"])),
             "cost": str(u["cost"]), "customer_goods": u["customer_goods"]}
        )  # fmt: skip
    return rows


def preview(mo: MO, made: Decimal, byproducts: list[dict], complete: bool, batch_no: str,
            e: ProductionEntry | None = None) -> dict:  # fmt: skip
    w = work_out(mo, made, byproducts, e)
    out = {
        "uses": _materials_table(mo, w["uses"], e),
        "materials": str(w["materials"]),
        "byproduct_value": str(w["byproduct_value"]),
        "value": str(w["value"]),
        "per_unit": str(money(w["value"] / made)) if made > 0 else "0.00",
        "problems": w["problems"],
    }
    if complete and made > 0:
        closing = closing_of(mo, {**w, "qty": made, "batch_no": batch_no}, e)
        out["closing"] = with_shares(mo, closing)
    return out


def _work_view(e: ProductionEntry) -> dict:
    bps = [{"item": b.item, "qty": b.qty} for b in e.byproducts.select_related("item")]
    return preview(e.order, e.qty, bps, e.complete, e.batch_no, e)


def now_view(mo: MO, leave_out: ProductionEntry | None = None) -> dict:
    """For a new entry of the order: what it is, what is made so far, the next
    batch, the bins, the BOM's by-products, and its materials now."""
    made = made_before(mo, leave_out)
    one = stock_factor(mo.item, mo.unit_id)
    return {
        **_order_head(mo),
        "supervisor": mo.supervisor_id,
        "supervisor_name": mo.supervisor.name if mo.supervisor_id else "",
        "made_before": _plain(made),
        "to_make": _plain(max(mo.qty * one - made, ZERO)),
        "ordered": _plain(mo.qty * one),
        "next_batch": next_batch(mo, leave_out),
        "bins": [
            {"id": x.pk, "name": x.name, "kind": x.kind}
            for x in places(mo.branch, None).filter(is_active=True).order_by("name")
        ],
        "byproducts": [
            {"item": b["item"].pk, "item_name": b["item"].name, "kind_label": b["kind_label"],
             "unit_name": _short(b["item"].stock_unit), "per_unit": _plain(b["qty"]),
             "rate": str(money(b["rate"]))}
            for b in bom_byproducts(mo, Decimal(1))
        ],
        "others": [
            {"id": x.pk, "number": x.number, "date": x.entry_date, "batch_no": x.batch_no,
             "qty": _plain(x.qty)}
            for x in ProductionEntry.objects.filter(order=mo, status=ProductionEntry.SUBMITTED)
            .order_by("entry_date", "id")
        ],
    }  # fmt: skip


# Saving -----------------------------------------------------------------------------------


class PutSerializer(serializers.Serializer):
    location = serializers.IntegerField()
    packages = serializers.IntegerField(min_value=0)
    package_type = serializers.CharField(allow_blank=True, default="")
    package_qty = serializers.DecimalField(max_digits=18, decimal_places=6)


class ByproductSerializer(PutSerializer):
    item = serializers.IntegerField()


class EntrySerializer(serializers.Serializer):
    order = serializers.IntegerField(required=False)
    date = serializers.DateField()
    person = serializers.IntegerField(required=False, allow_null=True)
    batch_no = serializers.CharField(required=False, allow_blank=True, default="", max_length=60)
    pkd_date = serializers.DateField(required=False, allow_null=True)
    expiry_date = serializers.DateField(required=False, allow_null=True)
    complete = serializers.BooleanField(required=False, default=False)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    puts = PutSerializer(many=True)
    byproducts = ByproductSerializer(many=True, required=False, default=list)
    submit = serializers.BooleanField(required=False, default=False)


def _check_puts(mo: MO, rows: list[dict], what: str, where: dict) -> tuple[list[str], list[dict]]:
    errors, ready = [], []
    for n, r in enumerate(rows, start=1):
        if not r["packages"] and not r["package_qty"]:
            continue
        place = where.get(r["location"])
        if place is None:
            errors.append(f"{what} row {n}: pick a bin of {mo.branch}.")
            continue
        if r["packages"] <= 0 or r["package_qty"] <= 0:
            errors.append(f"{what} row {n}: type the Packages and the Qty per Package.")
            continue
        if r.get("package_type") not in TYPES:
            errors.append(f"{what} row {n}: pick the Package Type.")
            continue
        ready.append(
            {"location": place, "packages": r["packages"], "package_type": r["package_type"],
             "package_qty": r["package_qty"], "qty": r["package_qty"] * r["packages"]}
        )  # fmt: skip
    return errors, ready


def _save(e: ProductionEntry, data: dict) -> None:
    if not e.pk:
        mo = _find_order(e.company, data.get("order"))
        e.order, e.branch = mo, mo.branch
    mo = e.order
    _open_order(mo)
    e.entry_date = data["date"]
    person = data.get("person")
    e.made_by = SalesPerson.objects.filter(pk=person).first() if person else None
    e.batch_no = (data.get("batch_no") or "").strip()
    e.pkd_date = data.get("pkd_date") or e.entry_date
    e.expiry_date = data.get("expiry_date") or mfg.expiry(
        e.pkd_date, mo.best_before_value, mo.best_before_unit
    )
    if e.expiry_date and e.expiry_date < e.pkd_date:
        raise ValidationError({"expiry_date": ["The expiry cannot be before the Pkd Date."]})
    e.complete = data.get("complete", False)
    e.notes = (data.get("notes") or "").strip()
    where = {x.pk: x for x in places(mo.branch, None)}
    errors, puts = _check_puts(mo, data["puts"], "Goods", where)
    bp_errors, bps = _check_puts(mo, data.get("byproducts") or [], "By-product", where)
    known = {b["item"].pk: b["item"] for b in bom_byproducts(mo, Decimal(1))}
    for n, (row, raw) in enumerate(
        zip(bps, [r for r in data.get("byproducts") or [] if r["packages"] or r["package_qty"]],
            strict=False),
        start=1,
    ):  # fmt: skip
        item = known.get(raw["item"])
        if item is None:
            bp_errors.append(f"By-product row {n}: pick a by-product of the order's BOM.")
        row["item"] = item
    errors += bp_errors
    if errors:
        raise ValidationError({"rows": errors})
    e.qty = sum((p["qty"] for p in puts), ZERO)
    e.save()
    e.puts.all().delete()
    ProductionEntryPut.objects.bulk_create(
        [ProductionEntryPut(entry=e, position=n, **p) for n, p in enumerate(puts, start=1)]
    )
    e.byproducts.all().delete()
    ProductionEntryByproduct.objects.bulk_create(
        [ProductionEntryByproduct(entry=e, position=n, **b) for n, b in enumerate(bps, start=1)]
    )


def check_submit(e: ProductionEntry) -> list[str]:
    """Everything that stops Submit, as sentences."""
    mo = e.order
    problems = []
    if e.qty <= 0:
        problems.append("Put the goods made into a bin: Packages × Qty per Package.")
    if mo.item.batch_tracked and not e.batch_no:
        problems.append(f"{mo.item.name} keeps batches: type the Batch No.")
    if e.batch_no and mo.item.batch_tracked:
        used = (
            ProductionEntry.objects.filter(
                order__item=mo.item, batch_no__iexact=e.batch_no, status=ProductionEntry.SUBMITTED
            )
            .exclude(pk=e.pk)
            .first()
        )
        if used is not None:
            problems.append(f"Batch {e.batch_no} was made by {used.number}: give this day its own.")
    bps = [{"item": b.item, "qty": b.qty} for b in e.byproducts.select_related("item")]
    problems += work_out(mo, e.qty, bps, e)["problems"]
    return problems


def _refused(e: ProductionEntry, user) -> Response | None:
    if not may(user, "submit"):
        return None
    if found := attachments.refuse_submit(e, KIND):
        return found
    if errors := check_submit(e):
        return Response(
            {"detail": "This entry cannot be submitted yet.", "problems": errors, "id": e.pk},
            status=400,
        )
    items = [(0, e.order.item)] + [(b.position, b.item) for b in e.byproducts.all()]
    if found := accounts.accounts_refusal(e.company, user, items, needs=(accounts.STOCK,)):
        return Response({**found, "id": e.pk}, status=400)
    return None


# Submit -----------------------------------------------------------------------------------


def _batch(e: ProductionEntry, item: Item) -> Batch | None:
    if not item.batch_tracked or not e.batch_no:
        return None
    found = Batch.objects.filter(item=item, number__iexact=e.batch_no).first()
    if found is not None:
        return found
    return save_batch(
        Batch(),
        {"item": item, "number": e.batch_no, "mfg_date": e.pkd_date,
         "expiry_date": e.expiry_date, "status": Batch.RELEASED,
         "notes": f"Made by production entry {e.number} ({e.order.number})"},
    )  # fmt: skip


def _make_packages(e: ProductionEntry, rows: list[tuple[Item, Batch | None, object]]) -> None:
    """The goods and by-products made, each package numbered (PK-…) from the
    group's one series, as on the Goods Receipt."""
    seq = package_numbers.last_used()
    total = sum(r.packages for _i, _b, r in rows)
    made, n = [], 0
    for item, batch, r in rows:
        for _ in range(r.packages):
            seq += 1
            n += 1
            made.append(
                Package(
                    company=e.company, seq=seq, number=package_numbers.label(seq),
                    kind=r.package_type, item=item, batch=batch, location=r.location,
                    qty=r.package_qty, left_qty=r.package_qty, voucher_type=KIND,
                    voucher_id=e.pk, voucher_number=e.number, position=n, of_count=total,
                )
            )  # fmt: skip
    Package.objects.bulk_create(made)


def _submit(e: ProductionEntry, user) -> None:
    if not may(user, "submit"):
        raise PermissionDenied("Your role may save drafts but not submit them.")
    attachments.require_file(e, KIND)
    mo = MO.objects.select_for_update().select_related("item__stock_unit", "bom").get(pk=e.order_id)
    e.order = mo
    _open_order(mo)
    if problems := check_submit(e):
        raise ValidationError(
            {"detail": "This entry cannot be submitted yet.", "problems": problems}
        )
    puts = list(e.puts.select_related("location"))
    bp_rows = list(e.byproducts.select_related("item__item_group", "item__stock_unit", "location"))
    items = [(0, mo.item)] + [(b.position, b.item) for b in bp_rows]
    accounts.require_accounts(e.company, user, items, needs=(accounts.STOCK,))
    e.number = numbering.next_document_number(e.company, KIND, e.entry_date, e.branch, doc=e)
    w = work_out(mo, e.qty, [{"item": b.item, "qty": b.qty} for b in bp_rows], e)
    batch = _batch(e, mo.item)
    e.batch = batch
    goods = w["value"]
    shares = recost.split(goods, [p.qty for p in puts])
    lines = [
        StockLine(mo.item, p.location, p.qty, batch=batch, value=share)
        for p, share in zip(puts, shares, strict=True)
    ]
    for b, bw in zip(bp_rows, w["byproducts"], strict=True):
        bb = _batch(e, b.item)
        lines.append(StockLine(b.item, b.location, b.qty, batch=bb, value=bw["value"]))

    def gl(values):
        wip = accounts.system_ledger(e.company, accounts.WIP)
        dr: dict[int, list] = {}
        total = ZERO
        for ln, value in zip(lines, values, strict=True):
            if not value:
                continue
            stock = accounts.stock_ledger(e.company, ln.item)
            dr.setdefault(stock.pk, [stock, ZERO])[1] += value
            total += value
        if not total:
            return []
        note = f"Production entry {e.number} for {mo.number}"
        return [GLLine(ledger, debit=v, remarks=note) for ledger, v in dr.values() if v] + [
            GLLine(wip, credit=total, remarks=note)
        ]

    posted = service.post(
        Voucher(e.company, e.branch, e.entry_date, KIND, e.pk, e.number, user),
        stock=lines,
        gl=gl,
    )
    values = posted.stock_values
    for p, value in zip(puts, values[: len(puts)], strict=True):
        p.cost = value
        p.save(update_fields=["cost"])
    for b, bw, value in zip(bp_rows, w["byproducts"], values[len(puts) :], strict=True):
        b.rate, b.value = bw["rate"], value
        b.save(update_fields=["rate", "value"])
    e.uses.all().delete()
    ProductionEntryUse.objects.bulk_create(
        [
            ProductionEntryUse(entry=e, position=n, item=u["item"], qty=u["qty"], rate=u["rate"],
                               cost=u["cost"])
            for n, u in enumerate(w["uses"], start=1)
        ]
    )  # fmt: skip
    e.value = sum(values[: len(puts)], ZERO)
    e.byproduct_value = sum(values[len(puts) :], ZERO)
    e.status = ProductionEntry.SUBMITTED
    e.submitted_at = timezone.now()
    e.submitted_by = user
    e.save()
    _make_packages(
        e,
        [(mo.item, batch, p) for p in puts] + [(b.item, _batch(e, b.item), b) for b in bp_rows],
    )
    mo.made_qty += in_order_unit(mo, e.qty)
    if mo.status == MO.NOT_STARTED:
        mo.status = MO.IN_PROCESS
    mo.save(update_fields=["made_qty", "status"])
    if e.complete:
        _close(e, mo, user)
    picking.recheck(e.company, e.branch, user)


def _close(e: ProductionEntry, mo: MO, user) -> None:
    """The order closing: one cost per unit for all the order's batches, each
    batch's difference following its goods; Work in Progress for the order to nil."""
    closing = closing_of(mo, None, None)
    with_shares(mo, closing)
    effect = recost.Effect()
    total = ZERO
    for r in closing["batches"]:
        adj = Decimal(r["adjustment"])
        if not adj:
            continue
        lots = recost.receipt_lots(KIND, r["entry"], mo.item_id)
        recost.spread(lots, adj, effect, e.company)
        total += adj
    if total:
        wip = accounts.system_ledger(e.company, accounts.WIP)
        note = f"Order closing of {mo.number}: one cost per unit"
        gl = effect.lines() + [
            GLLine(wip, credit=total, remarks=note) if total > 0
            else GLLine(wip, debit=-total, remarks=note)
        ]  # fmt: skip
        service.post(
            Voucher(e.company, e.branch, e.entry_date, CLOSING, e.pk, e.number, user),
            gl=gl,
            revalue=effect.revalue,
        )
        recost.finish(CLOSING, e.pk, effect)
    e.closing = closing
    e.closing_value = total
    e.save(update_fields=["closing", "closing_value"])
    mo.status = MO.COMPLETED
    mo.closed_at = timezone.now()
    mo.save(update_fields=["status", "closed_at"])
    mo.picks.all().delete()


# Cancel ------------------------------------------------------------------------------------


def _cancel(e: ProductionEntry, user, reason: str) -> None:
    if e.status == ProductionEntry.SUBMITTED:
        if not user.is_owner:
            raise PermissionDenied("Only the Owner may cancel a submitted production entry.")
        mo = MO.objects.select_for_update().get(pk=e.order_id)
        if mo.status == MO.COMPLETED and not e.complete:
            last = mo.entries.filter(status=ProductionEntry.SUBMITTED, complete=True).first()
            by = last.number if last else "a later entry"
            why = f"{mo.number} was completed by {by}: cancel that first."
            raise ValidationError({"detail": why})
        if mo.status not in (*MO.OPEN, MO.COMPLETED):
            raise ValidationError(
                {"detail": f"{mo.number} is {mo.get_status_display()}: its entries stay."}
            )
        made = Package.objects.filter(voucher_type=KIND, voucher_id=e.pk)
        for k in made:
            if k.left_qty < k.qty or k.status not in (Package.IN_STOCK,):
                raise ValidationError(
                    {"detail": f"{k.number} has been used since: cancel what used it first."}
                )
        if e.complete and e.closing_value:
            service.cancel(CLOSING, e.pk, user)
        service.cancel(KIND, e.pk, user)
        made.update(status=Package.CANCELLED, left_qty=ZERO)
        mo.made_qty -= in_order_unit(mo, e.qty)
        if mo.status == MO.COMPLETED:
            mo.status = MO.IN_PROCESS
            mo.closed_at = None
        mo.save(update_fields=["made_qty", "status", "closed_at"])
        if e.complete:
            from manufacturing import picks

            picks.fill(mo, None)
    e.status = ProductionEntry.CANCELLED
    e.cancel_reason = reason[:200]
    e.save()


# The "Ledger Posting" section -------------------------------------------------------------


def entry_posting(e: ProductionEntry) -> dict:
    if e.status != ProductionEntry.DRAFT:
        out = posting_api.posted(KIND, e.pk)
        if e.complete and e.closing_value:
            more = posting_api.posted(CLOSING, e.pk)
            out["rows"] = out["rows"] + more["rows"]
        return out
    mo = e.order
    w = work_out(mo, e.qty, [{"item": b.item, "qty": b.qty} for b in e.byproducts.all()], e)
    wip = accounts.system_ledger(e.company, accounts.WIP)
    pairs = [(mo.item, w["value"])] + [(b["item"], b["value"]) for b in w["byproducts"]]
    rows, total = [], ZERO
    for item, value in pairs:
        if not value:
            continue
        total += value
        try:
            rows.append(posting_api.ledger_row(accounts.stock_ledger(e.company, item), value))
        except ValidationError:
            group = accounts.main_group(item)
            rows.append(
                posting_api.ledger_row(None, value, missing=f"Stock Ledger of {group} not set")
            )
    if total:
        rows.append(posting_api.ledger_row(wip, ZERO, total))
    note = "Materials at BOM quantities, at what they cost the order. "
    if e.complete:
        note += "The order closing posts on Submit too (see Order Closing). "
    return posting_api.preview(rows, note)


# Views ---------------------------------------------------------------------------------------


def _entries(company):
    return ProductionEntry.objects.filter(company=company).select_related(
        "company", "branch", "order__item__stock_unit", "order__unit", "order__customer",
        "order__usp_per", "order__bom", "made_by", "created_by", "submitted_by",
    )  # fmt: skip


def _entry(request, pk: int, lock: bool = False) -> ProductionEntry:
    rows = ProductionEntry.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update()
    e = rows.select_related("order__item__stock_unit", "order__bom", "company", "branch").first()
    if e is None:
        raise NotFound()
    return e


def _fresh(e: ProductionEntry) -> dict:
    return entry_out(_entries(e.company).get(pk=e.pk))


SEARCHES = {
    "number": ["number", paging.draft_number],
    "date": [paging.date_search("entry_date")],
    "order": ["order__number", "order__item__name"],
    "batch": ["batch_no"],
    "person": ["made_by__name"],
    "value": [paging.amount_search("value")],
    "status": [paging.choice_search("status", ProductionEntry.STATUSES)],
}
SORTS = {
    "number": "number",
    "date": "entry_date",
    "order": "order__number",
    "batch": "batch_no",
    "qty": "qty",
    "person": "made_by__name",
    "value": "value",
    "status": "status",
}


class ListView(APIView):
    """GET ?view=draft|submitted|cancelled|all&order=ID&page=N. POST a new draft
    (with "submit": true, submitted at once)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        company = _company(request, pk)
        rows = _entries(company)
        view = request.query_params.get("view", "all")
        if view in dict(ProductionEntry.STATUSES):
            rows = rows.filter(status=view)
        if order := request.query_params.get("order"):
            rows = rows.filter(order=order)
        for word in request.query_params.get("q", "").split():
            rows = rows.filter(
                Q(number__icontains=word)
                | Q(order__number__icontains=word)
                | Q(batch_no__icontains=word)
            )
        params = request.query_params
        if "page" in params:
            return Response(
                paging.entry_page(
                    rows,
                    params,
                    lambda shown: [entry_out(e, rows=False) for e in shown],
                    searches=SEARCHES,
                    sorts=SORTS,
                    then=("-entry_date", "-pk"),
                    totals={"value": "value"},
                )
            )
        return Response([entry_out(e, rows=False) for e in rows[:1000]])

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "create")
        company = _company(request, pk)
        serializer = EntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        e = ProductionEntry(company=company, created_by=request.user)
        _save(e, data)
        if data.get("submit"):
            if answer := _refused(e, request.user):
                return answer
            _submit(e, request.user)
        return Response(_fresh(e), status=status.HTTP_201_CREATED)


class DetailView(APIView):
    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        return Response(_fresh(_entry(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, "create")
        e = _entry(request, pk, lock=True)
        if e.status != ProductionEntry.DRAFT:
            raise ValidationError(
                {"detail": "A submitted entry cannot be changed. Cancel it and make a new one."}
            )
        serializer = EntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        _save(e, data)
        if data.get("submit"):
            if answer := _refused(e, request.user):
                return answer
            _submit(e, request.user)
        return Response(_fresh(e))


class SubmitView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "submit")
        e = _entry(request, pk, lock=True)
        if e.status != ProductionEntry.DRAFT:
            raise ValidationError({"detail": "Only a draft can be submitted."})
        if answer := _refused(e, request.user):
            return answer
        _submit(e, request.user)
        return Response(_fresh(e))


class CancelView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "create")
        e = _entry(request, pk, lock=True)
        if e.status == ProductionEntry.CANCELLED:
            raise ValidationError({"detail": "This entry is cancelled already."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(e, request.user, reason)
        return Response(_fresh(e))


class PostingView(APIView):
    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        return Response(entry_posting(_entry(request, pk)))


class PreviewSerializer(serializers.Serializer):
    qty = serializers.DecimalField(max_digits=18, decimal_places=6)
    complete = serializers.BooleanField(required=False, default=False)
    batch_no = serializers.CharField(required=False, allow_blank=True, default="")
    entry = serializers.IntegerField(required=False, allow_null=True)
    byproducts = serializers.ListField(child=serializers.DictField(), required=False, default=list)


class OrderNowView(APIView):
    """GET: for a new production entry of this order (made so far, next batch,
    bins, by-products). POST {qty, byproducts: [{item, qty}], complete}: the
    day's materials, cost and, when completing, the order closing."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        mo = mfg._order(request, pk)
        return Response(now_view(mo))

    def post(self, request, pk: int):
        _check(request, "view")
        mo = mfg._order(request, pk)
        s = PreviewSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        e = ProductionEntry.objects.filter(order=mo, pk=d.get("entry") or 0).first()
        items = {b["item"].pk: b["item"] for b in bom_byproducts(mo, Decimal(1))}
        bps = []
        for b in d["byproducts"]:
            item = items.get(int(b.get("item") or 0))
            try:
                qty = Decimal(str(b.get("qty") or "0"))
            except ArithmeticError:
                qty = ZERO
            if item is not None and qty > 0:
                bps.append({"item": item, "qty": qty})
        return Response(preview(mo, d["qty"], bps, d["complete"], d["batch_no"], e))


class PdfView(APIView):
    """The Production Sheet: the day's goods, packages, materials and costs."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from core import printout
        from posting import print_postings

        _check(request, "view")
        e = _entry(request, pk)
        data = _fresh(e)
        done = e.status == ProductionEntry.SUBMITTED
        scope = " · ".join(
            x
            for x in [
                e.branch.name,
                e.entry_date.strftime("%d-%m-%Y"),
                f"For {data['order_number']}: {data['order_item_name']} "
                f"{data['order_qty']} {data['order_unit_name']}",
                e.batch_no and f"Batch {e.batch_no}",
                e.pkd_date and f"Pkd {e.pkd_date.strftime('%d-%m-%Y')}",
                e.expiry_date and f"Exp {e.expiry_date.strftime('%d-%m-%Y')}",
                data["customer_name"] and f"Job work for {data['customer_name']}",
            ]
            if x
        )
        unit = data["stock_unit_name"]
        goods = [
            [str(p["position"]), p["location_name"],
             f"{p['packages']} × {p['package_type_label']} × {p['package_qty']} {unit}",
             f"{p['qty']} {unit}"]
            for p in data["puts"]
        ] + [
            [str(b["position"]), b["location_name"],
             f"{b['item_name']}: {b['packages']} × {b['package_type_label']} × {b['package_qty']}",
             f"{b['qty']} {b['unit_name']}"]
            for b in data["byproducts"]
        ]  # fmt: skip
        uses = [
            [u["item_name"], f"{u['qty']} {u['unit_name']}",
             "" if u["customer_goods"] else u["rate"], "" if u["customer_goods"] else u["cost"]]
            for u in data["work"]["uses"]
        ]  # fmt: skip
        if done:
            uses.append(["Cost of the goods made", "", "", data["value"]])
        sheets = [
            {"title": "Goods Made", "columns": ["#", "Bin", "Packages", "Qty"], "rows": goods},
            {"title": "Materials Used (BOM)", "columns": ["Material", "Qty", "Rate ₹", "Value ₹"],
             "rows": uses},
        ]  # fmt: skip
        closing = data.get("closing") or (data["work"].get("closing") if not done else None)
        if closing:
            sheets.append(
                {"title": "Order Closing: One Cost Per Unit",
                 "columns": ["Batch", "Made", "Cost Before ₹", "Order Cost ₹", "Adjustment ₹"],
                 "rows": [[r["batch_no"] or r["number"], r["qty"], r["cost_before"],
                           r["cost_after"], r["adjustment"]] for r in closing["batches"]]}
            )  # fmt: skip
        sheets.append(
            {"title": "Signatures", "columns": ["Made By", "Checked By"],
             "rows": [[f"\n\n{data['person_name']}", "\n\n"]]}
        )  # fmt: skip
        sheets += print_postings.sheets(
            entry_posting(e), e.company, [KIND, CLOSING], e.pk, e.status == "draft"
        )
        response = printout.pdf_response(
            f"Production Entry {data['number'] or 'Draft'}", scope, sheets, data["number"] or KIND
        )
        if request.query_params.get("download") != "1":
            response["Content-Disposition"] = response["Content-Disposition"].replace(
                "attachment", "inline"
            )
        return response
