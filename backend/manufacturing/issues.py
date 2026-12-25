"""Material Issue and Material Return (Sidharth, 2026-12-12, previews
mockups/manufacturing/4-5, approved "Ok then proceed with this").

Material Issue: materials going out to a submitted Manufacturing Order, one
entry per day or trip on a long order (Create ▾ on the order, as often as
needed). The store keeper scans each package label (or types its number); the
server checks it against the order's picks and fills in item, bin, batch and
quantity. A package goes out whole unless a smaller quantity is typed. A
package of a material on the order but not on its picks is taken from free
stock as "Extra"; anything else is refused (not a material of the order, held
for another order or pick list, outside Materials From). There is no limit on
how much is issued: what is over comes back with a Material Return.

Submit gives the number (series "material_issue", MI/…); each row leaves its
bin at its batch's own cost (posting engine) and the value goes into Work in
Progress: Dr Work in Progress, Cr each item group's Stock ledger. A customer's
goods (Customer Provided, job work) move as quantity only, with no ledger line.
The order's lines count what is issued (`ManufacturingOrderLine.issued`, net of
returns), the issued packages leave its picks, and the order becomes "In
Process".

Material Return: what was issued to the order and not used, back to the store.
A package comes back with what is left in it (the screen asks), keeps its
number and goes back to a bin (the one it came from to start with); loose goods
go into a new package, numbered on Submit. Back at the cost they went out at
(the average of what this order's issues of that item and batch cost): Dr
Stock, Cr Work in Progress. Only what is still out can come back.

Cancel: a draft is set aside; a submitted entry is reversed (stock and books).
Cancelling a submitted one is for the Owner (critical entries are admin only,
Sidharth 2026-12-01). Who may do the rest: the production rights
(production.view, create, submit)."""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import attachments, numbering, package_numbers, paging
from core.api import Signed
from core.companies import visible_companies
from core.models import PACKAGE_TYPES, Batch, Item, Package, SalesPerson
from manufacturing import picks
from manufacturing.boms import factor
from manufacturing.models import (
    ManufacturingOrder,
    ManufacturingOrderLine,
    MaterialIssue,
    MaterialIssueRow,
    MaterialReturn,
    MaterialReturnRow,
)
from posting import accounts, service
from posting import api as posting_api
from posting.models import StockLot
from posting.service import GLLine, StockLine, Voucher, money
from selling import picking
from selling.delivery import _use_package
from selling.stock import places
from tenancy.context import tenant_atomic

ISSUE, RETURN = "material_issue", "material_return"  # voucher types, series, attachments
ZERO = Decimal("0")
MO = ManufacturingOrder
PK = re.compile(r"^PK-?(\d{1,9})$", re.IGNORECASE)
TYPES = dict(PACKAGE_TYPES)


def may(user, action: str) -> bool:
    return user.can(f"production.{action}")


def _check(request, action: str) -> None:
    if not may(request.user, action):
        raise PermissionDenied("Your role may not do this with manufacturing entries.")


def _company(request, pk: int):
    company = visible_companies(request.user).filter(pk=pk).first()
    if company is None:
        raise NotFound("No such company.")
    if "production" not in company.modules:
        raise NotFound("This company does not use the Production module.")
    return company


def _plain(value) -> str:
    return picking.plain(Decimal(value or 0))


def _short(unit) -> str:
    return unit.short_name or unit.name


def owner_of(mo: MO, item: Item):
    """A customer's own goods belong to the job work order's customer."""
    return mo.customer if item.default_request_type == Item.CUSTOMER_PROVIDED else None


def _materials(mo: MO) -> dict[int, Item]:
    """The order's stock materials."""
    return {
        ln.item_id: ln.item
        for ln in mo.lines.select_related("item__stock_unit")
        if ln.item.maintain_stock
    }


def _open_order(mo: MO, what: str) -> None:
    if mo.status not in MO.OPEN:
        raise ValidationError(
            {"detail": f"{mo.number or 'The order'} is {mo.get_status_display()}: {what}"}
        )


def _find_order(company, pk) -> MO:
    mo = (
        MO.objects.filter(company=company, pk=pk or 0)
        .select_related("company", "branch", "customer", "materials_from", "item")
        .first()
    )
    if mo is None:
        raise ValidationError({"order": ["Pick a manufacturing order."]})
    return mo


def book(mo: MO, item: Item, qty: Decimal) -> None:
    """Count `qty` (stock unit; minus for a return or a cancel) on the order's
    lines of that item, in each line's own unit: a line fills up to what it
    requires, the rest goes on the last; a minus comes off the last first."""
    lines = list(
        ManufacturingOrderLine.objects.select_for_update()
        .filter(order=mo, item=item)
        .order_by("position", "id")
    )
    if not lines:
        return
    left = qty
    order = lines if qty > 0 else list(reversed(lines))
    for n, ln in enumerate(order):
        f = factor(item, ln.unit_id) or Decimal(1)
        last = n == len(order) - 1
        if qty > 0:
            room = max(ln.required - ln.issued, ZERO) * f
            take = left if last else min(left, room)
        else:
            take = left if last else -min(-left, ln.issued * f)
        if take:
            ln.issued += take / f
            ln.save(update_fields=["issued"])
        left -= take
        if not left:
            break


def _set_progress(mo: MO) -> None:
    """Not Started until something is issued or made; then In Process."""
    mo.refresh_from_db(fields=["status", "made_qty"])
    started = (
        mo.made_qty > 0
        or MaterialIssue.objects.filter(order=mo, status=MaterialIssue.SUBMITTED).exists()
    )
    if mo.status == MO.NOT_STARTED and started:
        mo.status = MO.IN_PROCESS
        mo.save(update_fields=["status"])
    elif mo.status == MO.IN_PROCESS and not started:
        mo.status = MO.NOT_STARTED
        mo.save(update_fields=["status"])


def out_now(mo: MO, leave_out: MaterialReturn | None = None) -> dict[tuple, dict]:
    """What is out with the order now, per (item, batch, package): issued by
    submitted issues less what submitted returns brought back, with the value
    it went out at. A package keeps its own key; loose stock is package None."""
    out: dict[tuple, dict] = {}
    issued = MaterialIssueRow.objects.filter(
        issue__order=mo, issue__status=MaterialIssue.SUBMITTED
    ).select_related("item__stock_unit", "batch", "package", "location")
    for r in issued:
        k = (r.item_id, r.batch_id, r.package_id)
        x = out.setdefault(
            k,
            {"item": r.item, "batch": r.batch, "package": r.package, "location": r.location,
             "qty": ZERO, "cost": ZERO, "issued": ZERO},
        )  # fmt: skip
        x["qty"] += r.qty
        x["issued"] += r.qty
        x["cost"] += r.cost
    back = MaterialReturnRow.objects.filter(ret__order=mo, ret__status=MaterialReturn.SUBMITTED)
    if leave_out is not None and leave_out.pk:
        back = back.exclude(ret=leave_out)
    for r in back:
        k = (r.item_id, r.batch_id, r.package_id)
        if k in out:
            out[k]["qty"] -= r.qty
    return out


def rate_of(mo: MO, item: Item, batch: Batch | None) -> Decimal:
    """What one stock unit of this item and batch cost when it went out to the
    order: the average of its issue rows."""
    qty = cost = ZERO
    for r in MaterialIssueRow.objects.filter(
        issue__order=mo, issue__status=MaterialIssue.SUBMITTED, item=item, batch=batch
    ):
        qty += r.qty
        cost += r.cost
    return (cost / qty) if qty else ZERO


# Scanning a package for an issue --------------------------------------------------------


def find_package(company, code: str) -> Package | None:
    m = PK.match(code.strip().replace(" ", ""))
    if not m:
        return None
    return (
        Package.objects.filter(company=company, number=package_numbers.label(int(m.group(1))))
        .exclude(status=Package.CANCELLED)
        .select_related("item__stock_unit", "batch", "location")
        .order_by("-id")
        .first()
    )


def scan_for_issue(mo: MO, code: str) -> dict:
    """The row a scanned package makes on a Material Issue, or why not."""
    _open_order(mo, "only an open order gets materials.")
    pk = find_package(mo.company, code)
    if pk is None:
        raise ValidationError({"detail": f"No package {code.strip()} in this company."})
    what = pk.item.name + (f", batch {pk.batch.number}" if pk.batch_id else "")
    if pk.item_id not in _materials(mo):
        raise ValidationError(
            {"detail": f"{pk.number} is {what}, which is not a material of this order. Not added."}
        )
    if pk.status == Package.USED_UP or pk.left_qty <= 0:
        raise ValidationError({"detail": f"{pk.number} is used up. Not added."})
    spot = next((s for s in picks.spots(mo, pk.item) if s.package and s.package.pk == pk.pk), None)
    if spot is None or spot.free <= 0:
        why = "is held for another order or pick list"
        if pk.location_id not in {x.pk for x in places(mo.branch, mo.materials_from)}:
            why = f"is not in {mo.materials_from or mo.branch} (it is in {pk.location.name})"
        elif pk.quality_held:
            why = "was rejected by a quality inspection"
        elif pk.batch_id and pk.batch.status in picking.HELD:
            why = f"is in batch {pk.batch.number}, which is {pk.batch.get_status_display()}"
        raise ValidationError({"detail": f"{pk.number} {why}. Not added."})
    on_list = mo.picks.filter(package=pk).exists()
    return {
        "item": pk.item_id,
        "item_name": pk.item.name,
        "item_number": pk.item.item_number,
        "unit_name": _short(pk.item.stock_unit),
        "location": pk.location_id,
        "location_name": pk.location.name,
        "batch": pk.batch_id,
        "batch_number": pk.batch.number if pk.batch_id else "",
        "package": pk.pk,
        "package_number": pk.number,
        "in_package": _plain(pk.left_qty),
        "qty": _plain(min(spot.free, pk.left_qty)),
        "extra": not on_list,
    }


# Reading --------------------------------------------------------------------------------


def _head(e, date_field: str, person_field: str) -> dict:
    person = getattr(e, person_field)
    mo = e.order
    return {
        "id": e.pk,
        "company": e.company_id,
        "number": e.number,
        "status": e.status,
        "status_label": e.get_status_display(),
        "branch": e.branch_id,
        "branch_name": e.branch.name,
        "order": mo.pk,
        "order_number": mo.number,
        "order_status": mo.status,
        "order_item_name": mo.item.name,
        "order_qty": picking.plain(mo.qty),
        "order_unit_name": _short(mo.unit),
        "customer_name": mo.customer.name if mo.customer_id else "",
        "materials_from_name": mo.materials_from.name if mo.materials_from_id else "",
        "date": getattr(e, date_field),
        "person": person.pk if person else None,
        "person_name": person.name if person else "",
        "notes": e.notes,
        "value": str(e.value),
        "cancel_reason": e.cancel_reason,
        "created_by_name": e.created_by.display_name if e.created_by else "",
        "created_at": e.created_at,
        "submitted_at": e.submitted_at,
        "submitted_by_name": e.submitted_by.display_name if e.submitted_by else "",
    }


def _row_out(r) -> dict:
    return {
        "id": r.pk,
        "position": r.position,
        "item": r.item_id,
        "item_name": r.item.name,
        "item_number": r.item.item_number,
        "unit_name": _short(r.item.stock_unit),
        "location": r.location_id,
        "location_name": r.location.name,
        "batch": r.batch_id,
        "batch_number": r.batch.number if r.batch_id else "",
        "package": r.package_id,
        "package_number": r.package.number if r.package_id else "",
        "qty": _plain(r.qty),
        "cost": str(r.cost),
        "customer_goods": r.item.default_request_type == Item.CUSTOMER_PROVIDED,
    }


def materials_view(mo: MO) -> list[dict]:
    """Per material of the order: needed, issued (net of returns), picked
    packages not yet issued, in the stock unit, for the check box at the right."""
    rows = []
    want: dict[int, list] = {}
    for ln in mo.lines.select_related("item__stock_unit").order_by("position", "id"):
        if not ln.item.maintain_stock:
            continue
        f = factor(ln.item, ln.unit_id) or Decimal(1)
        x = want.setdefault(ln.item_id, [ln.item, ZERO, ZERO])
        x[1] += ln.required * f
        x[2] += ln.issued * f
    held = picks.rows_out(mo) if mo.status in MO.OPEN else {}
    for item_id, (item, need, issued) in want.items():
        rows.append(
            {
                "item": item_id,
                "item_name": item.name,
                "item_number": item.item_number,
                "unit_name": _short(item.stock_unit),
                "required": _plain(need),
                "issued": _plain(issued),
                "over": _plain(max(issued - need, ZERO)),
                "to_go": _plain(max(need - issued, ZERO)),
                "customer_goods": item.default_request_type == Item.CUSTOMER_PROVIDED,
                "picks": held.get(item_id, []),
            }
        )
    return rows


def issue_out(e: MaterialIssue, rows: bool = True) -> dict:
    data = _head(e, "issue_date", "issued_to")
    if rows:
        data["rows"] = [
            {**_row_out(r), "extra": r.extra}
            for r in e.rows.select_related("item__stock_unit", "location", "batch", "package")
        ]
        data["materials"] = materials_view(e.order)
        data["others"] = [
            {"id": x.pk, "number": x.number, "date": x.issue_date, "count": x.n}
            for x in MaterialIssue.objects.filter(order=e.order, status=MaterialIssue.SUBMITTED)
            .exclude(pk=e.pk)
            .annotate(n=models_count("rows"))
            .order_by("issue_date", "id")
        ]
    else:
        data["items"] = ", ".join(sorted({r.item.name for r in e.rows.all()}))
        data["packages"] = sum(1 for _ in e.rows.all())
    return data


def models_count(field: str):
    from django.db.models import Count

    return Count(field)


def return_out(e: MaterialReturn, rows: bool = True) -> dict:
    data = _head(e, "return_date", "returned_by")
    if rows:
        data["rows"] = [
            {
                **_row_out(r),
                "package_type": r.package_type,
                "package_type_label": TYPES.get(r.package_type, ""),
                "made_package_number": r.made_package.number if r.made_package_id else "",
            }
            for r in e.rows.select_related(
                "item__stock_unit", "location", "batch", "package", "made_package"
            )
        ]
        data["out"] = out_rows(e.order, e if e.status == MaterialReturn.DRAFT else None)
        data["materials"] = materials_view(e.order)
    else:
        data["items"] = ", ".join(sorted({r.item.name for r in e.rows.all()}))
        data["packages"] = sum(1 for _ in e.rows.all())
    return data


def out_rows(mo: MO, leave_out: MaterialReturn | None = None) -> list[dict]:
    """What is out with the order and may come back, for the return screen."""
    rows = []
    for (_i, _b, _p), x in out_now(mo, leave_out).items():
        if x["qty"] <= 0:
            continue
        item, batch, pk = x["item"], x["batch"], x["package"]
        rows.append(
            {
                "item": item.pk,
                "item_name": item.name,
                "item_number": item.item_number,
                "unit_name": _short(item.stock_unit),
                "batch": batch.pk if batch else None,
                "batch_number": batch.number if batch else "",
                "package": pk.pk if pk else None,
                "package_number": pk.number if pk else "",
                "location": (pk.location_id if pk else x["location"].pk),
                "location_name": (pk.location.name if pk else x["location"].name),
                "out": _plain(x["qty"]),
                "customer_goods": item.default_request_type == Item.CUSTOMER_PROVIDED,
            }
        )
    rows.sort(key=lambda r: (r["item_name"].lower(), r["batch_number"], r["package_number"]))
    return rows


def _issues(company):
    return MaterialIssue.objects.filter(company=company).select_related(
        "company", "branch", "order__item", "order__unit", "order__customer",
        "order__materials_from", "issued_to", "created_by", "submitted_by",
    )  # fmt: skip


def _returns(company):
    return MaterialReturn.objects.filter(company=company).select_related(
        "company", "branch", "order__item", "order__unit", "order__customer",
        "order__materials_from", "returned_by", "created_by", "submitted_by",
    )  # fmt: skip


def _fresh_issue(e: MaterialIssue) -> dict:
    return issue_out(_issues(e.company).get(pk=e.pk))


def _fresh_return(e: MaterialReturn) -> dict:
    return return_out(_returns(e.company).get(pk=e.pk))


# Saving -----------------------------------------------------------------------------------


class RowSerializer(serializers.Serializer):
    item = serializers.IntegerField()
    location = serializers.IntegerField()
    batch = serializers.IntegerField(required=False, allow_null=True)
    package = serializers.IntegerField(required=False, allow_null=True)
    package_type = serializers.CharField(required=False, allow_blank=True, default="")
    qty = serializers.DecimalField(max_digits=18, decimal_places=6)  # in the stock unit


class EntrySerializer(serializers.Serializer):
    order = serializers.IntegerField(required=False)
    date = serializers.DateField()
    person = serializers.IntegerField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    rows = RowSerializer(many=True)
    submit = serializers.BooleanField(required=False, default=False)


def _person(value):
    if not value:
        return None
    found = SalesPerson.objects.filter(pk=value).first()
    if found is None:
        raise ValidationError({"person": ["Pick a person from the list."]})
    return found


def _batch_of(item: Item, value) -> Batch | None:
    return Batch.objects.filter(pk=value, item=item).first() if value else None


def check_issue_rows(mo: MO, rows: list[dict]) -> tuple[list[str], list[dict]]:
    """Each row as it may go out: a material of the order, from a place of
    Materials From, its package of that item, bin and batch with that much in
    it, and no more than is free for this order. Returns (errors, rows ready)."""
    mats = _materials(mo)
    where = {x.pk: x for x in places(mo.branch, mo.materials_from)}
    free: dict[int, dict] = {}
    asked: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    seen: set[int] = set()
    on_list = set(mo.picks.exclude(package=None).values_list("package", flat=True))
    loose_picks = set(mo.picks.filter(package=None).values_list("location", "batch"))
    errors, ready = [], []
    for n, row in enumerate(rows, start=1):
        item = mats.get(row["item"])
        if item is None:
            errors.append(f"Row {n}: pick a material of {mo.number}.")
            continue
        place = where.get(row["location"])
        if place is None:
            errors.append(f"Row {n}: {item.name} must come from {mo.materials_from or mo.branch}.")
            continue
        batch = _batch_of(item, row.get("batch"))
        if row.get("batch") and batch is None:
            errors.append(f"Row {n}: pick a batch of {item.name}.")
            continue
        pk = None
        if row.get("package"):
            pk = Package.objects.filter(
                pk=row["package"], item=item, location=place, batch=batch
            ).first()
            if pk is None or pk.status == Package.CANCELLED:
                errors.append(f"Row {n}: that package of {item.name} is not in {place.name}.")
                continue
            if pk.pk in seen:
                errors.append(f"Row {n}: {pk.number} is already on this issue.")
                continue
            seen.add(pk.pk)
            if row["qty"] > pk.left_qty:
                errors.append(
                    f"Row {n}: {pk.number} has {_plain(pk.left_qty)} in it, "
                    f"not {_plain(row['qty'])}."
                )
                continue
        if row["qty"] <= 0:
            errors.append(f"Row {n}: the quantity must be more than zero.")
            continue
        if item.pk not in free:
            free[item.pk] = {s.key: s.free for s in picks.spots(mo, item)}
        key = (place.pk, batch.pk if batch else None, pk.pk if pk else None)
        asked[key] += row["qty"]
        have = free[item.pk].get(key, ZERO)
        if asked[key] > have:
            label = pk.number if pk else place.name + (f", batch {batch.number}" if batch else "")
            errors.append(
                f"Row {n}: {label} has {_plain(have)} {_short(item.stock_unit)} of {item.name} "
                f"free for this order, not {_plain(asked[key])}."
            )
            continue
        extra = (pk.pk not in on_list) if pk else ((place.pk, batch.pk if batch else None)
                                                    not in loose_picks)  # fmt: skip
        ready.append(
            {"item": item, "location": place, "batch": batch, "package": pk,
             "qty": row["qty"], "extra": extra}
        )  # fmt: skip
    if not rows:
        errors.append("Scan at least one package.")
    return errors, ready


def check_return_rows(mo: MO, rows: list[dict], e: MaterialReturn) -> tuple[list[str], list]:
    """Each row as it may come back: something still out with the order (a
    package no more than went out of it and is not back yet), into a place of
    the branch; loose goods name the package they go into."""
    out = out_now(mo, e)
    by_item_batch: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    for (i, b, _p), x in out.items():
        by_item_batch[(i, b)] += x["qty"]
    where = {x.pk: x for x in places(mo.branch, None)}
    mats = _materials(mo)
    asked: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    errors, ready = [], []
    for n, row in enumerate(rows, start=1):
        item = mats.get(row["item"])
        if item is None:
            errors.append(f"Row {n}: pick a material of {mo.number}.")
            continue
        place = where.get(row["location"])
        if place is None:
            errors.append(f"Row {n}: pick a bin of {mo.branch} for {item.name} to go back to.")
            continue
        batch = _batch_of(item, row.get("batch"))
        if row.get("batch") and batch is None:
            errors.append(f"Row {n}: pick a batch of {item.name}.")
            continue
        if row["qty"] <= 0:
            errors.append(f"Row {n}: the quantity must be more than zero.")
            continue
        pk, kind = None, ""
        if row.get("package"):
            pk = Package.objects.filter(pk=row["package"], item=item).first()
            x = out.get((item.pk, batch.pk if batch else None, pk.pk if pk else None))
            if pk is None or x is None:
                errors.append(f"Row {n}: that package was never issued to {mo.number}.")
                continue
            asked[("p", pk.pk)] += row["qty"]
            if asked[("p", pk.pk)] > x["qty"]:
                errors.append(
                    f"Row {n}: {_plain(x['qty'])} {_short(item.stock_unit)} went out in "
                    f"{pk.number} and is not back yet, not {_plain(asked[('p', pk.pk)])}."
                )
                continue
        else:
            kind = row.get("package_type") or ""
            if kind not in TYPES:
                errors.append(
                    f"Row {n}: pick the Package Type: loose {item.name} goes back in a new package."
                )
                continue
        k = (item.pk, batch.pk if batch else None)
        asked[k] += row["qty"]
        if asked[k] > by_item_batch.get(k, ZERO):
            what = item.name + (f", batch {batch.number}" if batch else "")
            errors.append(
                f"Row {n}: only {_plain(by_item_batch.get(k, ZERO))} {_short(item.stock_unit)} "
                f"of {what} is out with {mo.number}, not {_plain(asked[k])}."
            )
            continue
        ready.append(
            {"item": item, "location": place, "batch": batch, "package": pk,
             "package_type": kind, "qty": row["qty"]}
        )  # fmt: skip
    if not rows:
        errors.append("Scan at least one package coming back.")
    return errors, ready


def _save_issue(e: MaterialIssue, data: dict) -> None:
    if not e.pk:
        mo = _find_order(e.company, data.get("order"))
        e.order, e.branch = mo, mo.branch
    mo = e.order
    _open_order(mo, "only an open order gets materials.")
    e.issue_date = data["date"]
    e.issued_to = _person(data.get("person"))
    e.notes = data.get("notes", "").strip()
    errors, ready = check_issue_rows(mo, data["rows"])
    if errors:
        raise ValidationError({"rows": errors})
    e.save()
    e.rows.all().delete()
    MaterialIssueRow.objects.bulk_create(
        [
            MaterialIssueRow(issue=e, position=n, **{k: r[k] for k in r})
            for n, r in enumerate(ready, start=1)
        ]
    )


def _save_return(e: MaterialReturn, data: dict) -> None:
    if not e.pk:
        mo = _find_order(e.company, data.get("order"))
        e.order, e.branch = mo, mo.branch
    mo = e.order
    _open_order(mo, "only an open order takes materials back.")
    e.return_date = data["date"]
    e.returned_by = _person(data.get("person"))
    e.notes = data.get("notes", "").strip()
    errors, ready = check_return_rows(mo, data["rows"], e)
    if errors:
        raise ValidationError({"rows": errors})
    e.save()
    e.rows.all().delete()
    MaterialReturnRow.objects.bulk_create(
        [
            MaterialReturnRow(ret=e, position=n, **{k: r[k] for k in r})
            for n, r in enumerate(ready, start=1)
        ]
    )


def _rows_again(e) -> list[dict]:
    return [
        {"item": r.item_id, "location": r.location_id, "batch": r.batch_id,
         "package": r.package_id, "package_type": getattr(r, "package_type", ""), "qty": r.qty}
        for r in e.rows.all()
    ]  # fmt: skip


def _valued_items(rows, mo: MO) -> list[tuple[int, Item]]:
    return [(r.position, r.item) for r in rows if owner_of(mo, r.item) is None]


# Submit -------------------------------------------------------------------------------------


def _refused(e, kind: str, user, check) -> Response | None:
    """Why Submit cannot go ahead, answered without raising so a draft just
    saved is kept ("id")."""
    if not may(user, "submit"):
        return None
    if found := attachments.refuse_submit(e, kind):
        return found
    errors, _ = check()
    if errors:
        return Response(
            {"detail": "This entry cannot be submitted yet.", "problems": errors, "id": e.pk},
            status=400,
        )
    rows = list(e.rows.select_related("item__item_group"))
    if found := accounts.accounts_refusal(
        e.company, user, _valued_items(rows, e.order), needs=(accounts.STOCK,)
    ):
        return Response({**found, "id": e.pk}, status=400)
    return None


def _take_off_picks(mo: MO, rows: list[MaterialIssueRow]) -> None:
    """The issued stock is no longer held as a pick: a package's pick goes, a
    loose pick of that bin and batch shrinks; then picks beyond what is still to
    issue are trimmed."""
    for r in rows:
        if r.package_id:
            mo.picks.filter(package_id=r.package_id).delete()
            continue
        left = r.qty
        for p in mo.picks.filter(
            item=r.item, location=r.location, batch=r.batch, package=None
        ).order_by("id"):
            if left <= 0:
                break
            if p.qty <= left:
                left -= p.qty
                p.delete()
            else:
                p.qty -= left
                p.save(update_fields=["qty"])
                left = ZERO
    picks.tidy(mo)


def _submit_issue(e: MaterialIssue, user) -> None:
    if not may(user, "submit"):
        raise PermissionDenied("Your role may save drafts but not submit them.")
    attachments.require_file(e, ISSUE)
    mo = MO.objects.select_for_update().get(pk=e.order_id)
    _open_order(mo, "only an open order gets materials.")
    errors, _ = check_issue_rows(mo, _rows_again(e))
    if errors:
        raise ValidationError({"detail": "This entry cannot be submitted yet.", "problems": errors})
    rows = list(e.rows.select_related("item__item_group", "item__stock_unit", "location", "batch"))
    accounts.require_accounts(e.company, user, _valued_items(rows, mo), needs=(accounts.STOCK,))
    e.number = numbering.next_document_number(e.company, ISSUE, e.issue_date, e.branch, doc=e)
    out = [
        StockLine(
            r.item, r.location, -r.qty, batch=r.batch,
            valued=owner_of(mo, r.item) is None, owner=owner_of(mo, r.item),
        )
        for r in rows
    ]  # fmt: skip

    def gl(values):
        wip = accounts.system_ledger(e.company, accounts.WIP)
        cr: dict[int, list] = {}
        total = ZERO
        for r, value in zip(rows, values, strict=True):
            if not value:
                continue
            stock = accounts.stock_ledger(e.company, r.item)
            cr.setdefault(stock.pk, [stock, ZERO])[1] += -value
            total += -value
        if not total:
            return []
        note = f"Material issue {e.number} for {mo.number}"
        return [GLLine(wip, debit=total, remarks=note)] + [
            GLLine(ledger, credit=v, remarks=note) for ledger, v in cr.values() if v
        ]

    posted = service.post(
        Voucher(e.company, e.branch, e.issue_date, ISSUE, e.pk, e.number, user), stock=out, gl=gl
    )
    total = ZERO
    for r, value in zip(rows, posted.stock_values, strict=True):
        r.cost = -value
        r.save(update_fields=["cost"])
        total += r.cost
        if r.package_id:
            _use_package(r.package_id, r.qty)
        book(mo, r.item, r.qty)
    e.value = total
    e.status = MaterialIssue.SUBMITTED
    e.submitted_at = timezone.now()
    e.submitted_by = user
    e.save()
    _take_off_picks(mo, rows)
    _set_progress(mo)


def _make_packages(e: MaterialReturn, rows: list[MaterialReturnRow]) -> None:
    """Loose goods coming back each get a new package, PK- from the group's one
    series, as on the Goods Receipt."""
    loose = [r for r in rows if not r.package_id]
    if not loose:
        return
    seq = package_numbers.last_used()
    for n, r in enumerate(loose, start=1):
        seq += 1
        r.made_package = Package.objects.create(
            company=e.company, seq=seq, number=package_numbers.label(seq), kind=r.package_type,
            item=r.item, batch=r.batch, location=r.location, qty=r.qty, left_qty=r.qty,
            voucher_type=RETURN, voucher_id=e.pk, voucher_number=e.number,
            position=n, of_count=len(loose),
        )  # fmt: skip
        r.save(update_fields=["made_package"])


def _submit_return(e: MaterialReturn, user) -> None:
    if not may(user, "submit"):
        raise PermissionDenied("Your role may save drafts but not submit them.")
    attachments.require_file(e, RETURN)
    mo = MO.objects.select_for_update().get(pk=e.order_id)
    _open_order(mo, "only an open order takes materials back.")
    errors, _ = check_return_rows(mo, _rows_again(e), e)
    if errors:
        raise ValidationError({"detail": "This entry cannot be submitted yet.", "problems": errors})
    rows = list(e.rows.select_related("item__item_group", "item__stock_unit", "location", "batch"))
    accounts.require_accounts(e.company, user, _valued_items(rows, mo), needs=(accounts.STOCK,))
    e.number = numbering.next_document_number(e.company, RETURN, e.return_date, e.branch, doc=e)
    lines = []
    for r in rows:
        owner = owner_of(mo, r.item)
        value = None if owner else money(r.qty * rate_of(mo, r.item, r.batch))
        lines.append(
            StockLine(
                r.item, r.location, r.qty, rate=ZERO if owner else None, batch=r.batch,
                value=value, valued=owner is None, owner=owner,
            )
        )  # fmt: skip

    def gl(values):
        wip = accounts.system_ledger(e.company, accounts.WIP)
        dr: dict[int, list] = {}
        total = ZERO
        for r, value in zip(rows, values, strict=True):
            if not value:
                continue
            stock = accounts.stock_ledger(e.company, r.item)
            dr.setdefault(stock.pk, [stock, ZERO])[1] += value
            total += value
        if not total:
            return []
        note = f"Material return {e.number} from {mo.number}"
        return [GLLine(ledger, debit=v, remarks=note) for ledger, v in dr.values() if v] + [
            GLLine(wip, credit=total, remarks=note)
        ]

    posted = service.post(
        Voucher(e.company, e.branch, e.return_date, RETURN, e.pk, e.number, user),
        stock=lines,
        gl=gl,
    )
    total = ZERO
    for r, value in zip(rows, posted.stock_values, strict=True):
        r.cost = value
        r.save(update_fields=["cost"])
        total += value
        if r.package_id:
            _use_package(r.package_id, -r.qty)
            Package.objects.filter(pk=r.package_id).update(location=r.location)
        book(mo, r.item, -r.qty)
    e.value = total
    e.status = MaterialReturn.SUBMITTED
    e.submitted_at = timezone.now()
    e.submitted_by = user
    e.save()
    _make_packages(e, rows)
    # Orders there waiting for inputs may pick what came back (Sidharth, 2026-12-21).
    from manufacturing.waiting import recheck

    recheck(e.company, e.branch)


# Cancel ------------------------------------------------------------------------------------


def _cancel_issue(e: MaterialIssue, user, reason: str) -> None:
    if e.status == MaterialIssue.SUBMITTED:
        if not user.is_owner:
            raise PermissionDenied("Only the Owner may cancel a submitted material issue.")
        mo = MO.objects.select_for_update().get(pk=e.order_id)
        if mo.status not in MO.OPEN:
            raise ValidationError(
                {"detail": f"{mo.number} is {mo.get_status_display()}: its issues stay."}
            )
        rows = list(e.rows.select_related("item"))
        out = out_now(mo)
        for r in rows:
            x = out.get((r.item_id, r.batch_id, r.package_id))
            if x is None or x["qty"] < r.qty:
                back = MaterialReturn.objects.filter(
                    order=mo, status=MaterialReturn.SUBMITTED, rows__item=r.item
                ).first()
                raise ValidationError(
                    {
                        "detail": f"Some {r.item.name} of this issue came back on "
                        f"{back.number if back else 'a material return'}: cancel that first."
                    }
                )
        service.cancel(ISSUE, e.pk, user)
        for r in rows:
            if r.package_id:
                _use_package(r.package_id, -r.qty)
            book(mo, r.item, -r.qty)
        e.status = MaterialIssue.CANCELLED
        e.cancel_reason = reason[:200]
        e.save()
        picks.fill(mo, {r.item_id for r in rows})
        _set_progress(mo)
        return
    e.status = MaterialIssue.CANCELLED
    e.cancel_reason = reason[:200]
    e.save()


def _cancel_return(e: MaterialReturn, user, reason: str) -> None:
    if e.status == MaterialReturn.SUBMITTED:
        if not user.is_owner:
            raise PermissionDenied("Only the Owner may cancel a submitted material return.")
        mo = MO.objects.select_for_update().get(pk=e.order_id)
        if mo.status not in MO.OPEN:
            raise ValidationError(
                {"detail": f"{mo.number} is {mo.get_status_display()}: its returns stay."}
            )
        rows = list(e.rows.select_related("item", "made_package"))
        for r in rows:
            made = r.made_package
            if made is not None and made.left_qty < made.qty:
                raise ValidationError(
                    {"detail": f"{made.number} has been used since: it cannot go back."}
                )
        service.cancel(RETURN, e.pk, user)
        for r in rows:
            if r.package_id:
                _use_package(r.package_id, r.qty)
            if r.made_package_id:
                Package.objects.filter(pk=r.made_package_id).update(
                    status=Package.CANCELLED, left_qty=ZERO
                )
            book(mo, r.item, r.qty)
    e.status = MaterialReturn.CANCELLED
    e.cancel_reason = reason[:200]
    e.save()


# The "Ledger Posting" section -------------------------------------------------------------


def _estimate(e: MaterialIssue, r: MaterialIssueRow) -> Decimal:
    """What a draft row will cost: its batch's own lots first, then FIFO, as
    they stand today (the exact cost is fixed on Submit)."""
    need, total = r.qty, ZERO
    lots = StockLot.objects.filter(
        company=e.company, branch=e.branch, item=r.item, qty_left__gt=0, date__lte=e.issue_date
    ).select_related("move")
    ordered = sorted(lots, key=lambda x: (x.move.batch_id != r.batch_id, x.date, x.pk))
    for lot in ordered:
        if need <= 0:
            break
        take = min(need, lot.qty_left)
        total += lot.value_left if take == lot.qty_left else money(take * lot.rate)
        need -= take
    return total


def _posting_rows(company, pairs, wip_side: str) -> list[dict]:
    """Ledger Posting rows: Work in Progress on one side, each item group's
    Stock ledger on the other."""
    wip = accounts.system_ledger(company, accounts.WIP)
    stock: dict = defaultdict(lambda: ZERO)
    names: dict = {}
    total = ZERO
    for item, value in pairs:
        if not value:
            continue
        total += value
        try:
            led = accounts.stock_ledger(company, item)
            key, names[led.pk] = led.pk, led
        except ValidationError:
            group = accounts.main_group(item)
            key = f"s{group.pk if group else item.pk}"
            names[key] = f"Stock Ledger of {group} not set"
        stock[key] += value
    if not total:
        return []

    def row(key, debit=ZERO, credit=ZERO):
        x = names[key]
        if isinstance(x, str):
            return posting_api.ledger_row(None, debit, credit, missing=x)
        return posting_api.ledger_row(x, debit, credit)

    if wip_side == "debit":
        return [posting_api.ledger_row(wip, total, ZERO)] + [
            row(k, credit=v) for k, v in stock.items()
        ]
    return [row(k, debit=v) for k, v in stock.items()] + [posting_api.ledger_row(wip, ZERO, total)]


def issue_posting(e: MaterialIssue) -> dict:
    if e.status != MaterialIssue.DRAFT:
        return posting_api.posted(ISSUE, e.pk)
    mo = e.order
    pairs = [
        (r.item, _estimate(e, r))
        for r in e.rows.select_related("item__item_group")
        if owner_of(mo, r.item) is None
    ]
    return posting_api.preview(
        _posting_rows(e.company, pairs, "debit"),
        "At each batch's cost today; the exact cost is fixed on Submit. ",
    )


def return_posting(e: MaterialReturn) -> dict:
    if e.status != MaterialReturn.DRAFT:
        return posting_api.posted(RETURN, e.pk)
    mo = e.order
    pairs = [
        (r.item, money(r.qty * rate_of(mo, r.item, r.batch)))
        for r in e.rows.select_related("item__item_group")
        if owner_of(mo, r.item) is None
    ]
    return posting_api.preview(
        _posting_rows(e.company, pairs, "credit"), "Back at the cost it went out at. "
    )


# Views ---------------------------------------------------------------------------------------


def _issue(request, pk: int, lock: bool = False) -> MaterialIssue:
    rows = MaterialIssue.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    e = rows.select_related("company", "branch", "order").first()
    if e is None or "production" not in e.company.modules:
        raise NotFound("No such material issue.")
    return e


def _return(request, pk: int, lock: bool = False) -> MaterialReturn:
    rows = MaterialReturn.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    e = rows.select_related("company", "branch", "order").first()
    if e is None or "production" not in e.company.modules:
        raise NotFound("No such material return.")
    return e


def _searches(date_field: str, person: str, model) -> dict:
    # Each column search of the lists (MaterialIssues.tsx COLUMNS).
    return {
        "number": ["number", paging.draft_number],
        "date": [paging.date_search(date_field)],
        "order": ["order__number", "order__item__name"],
        "items": ["rows__item__name"],
        "person": [f"{person}__name"],
        "value": [paging.amount_search("value")],
        "status": [paging.choice_search("status", model.STATUSES)],
    }


def _sorts(date_field: str, person: str) -> dict:
    return {
        "number": "number",
        "date": date_field,
        "order": "order__number",
        "person": f"{person}__name",
        "value": "value",
        "status": "status",
    }


class _ListView(APIView):
    """GET ?view=draft|submitted|cancelled|all&order=ID&page=N. POST {order, ...}:
    a new draft (with "submit": true, submitted at once)."""

    permission_classes = [Signed]
    model = MaterialIssue
    date_field, person = "issue_date", "issued_to"

    def rows(self, company):
        raise NotImplementedError

    def out(self, e, rows=True):
        raise NotImplementedError

    def get(self, request, pk: int):
        _check(request, "view")
        company = _company(request, pk)
        rows = self.rows(company).prefetch_related("rows__item")
        view = request.query_params.get("view", "all")
        if view in dict(self.model.STATUSES):
            rows = rows.filter(status=view)
        if order := request.query_params.get("order"):
            rows = rows.filter(order=order)
        for word in request.query_params.get("q", "").split():
            rows = rows.filter(
                Q(number__icontains=word)
                | Q(order__number__icontains=word)
                | Q(rows__item__name__icontains=word)
            ).distinct()
        params = request.query_params
        if "page" in params:
            return Response(
                paging.entry_page(
                    rows,
                    params,
                    lambda shown: [self.out(e, rows=False) for e in shown],
                    searches=_searches(self.date_field, self.person, self.model),
                    sorts=_sorts(self.date_field, self.person),
                    then=(f"-{self.date_field}", "-pk"),
                    totals={"value": "value"},
                    searched_many=bool(params.get("items")),
                )
            )
        return Response([self.out(e, rows=False) for e in rows[:1000]])


class IssueListView(_ListView):
    def rows(self, company):
        return _issues(company)

    def out(self, e, rows=True):
        return issue_out(e, rows)

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "create")
        company = _company(request, pk)
        serializer = EntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        e = MaterialIssue(company=company, created_by=request.user)
        _save_issue(e, data)
        if data.get("submit"):
            check = lambda: check_issue_rows(e.order, _rows_again(e))  # noqa: E731
            if answer := _refused(e, ISSUE, request.user, check):
                return answer
            _submit_issue(e, request.user)
        return Response(_fresh_issue(e), status=status.HTTP_201_CREATED)


class ReturnListView(_ListView):
    model = MaterialReturn
    date_field, person = "return_date", "returned_by"

    def rows(self, company):
        return _returns(company)

    def out(self, e, rows=True):
        return return_out(e, rows)

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "create")
        company = _company(request, pk)
        serializer = EntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        e = MaterialReturn(company=company, created_by=request.user)
        _save_return(e, data)
        if data.get("submit"):
            check = lambda: check_return_rows(e.order, _rows_again(e), e)  # noqa: E731
            if answer := _refused(e, RETURN, request.user, check):
                return answer
            _submit_return(e, request.user)
        return Response(_fresh_return(e), status=status.HTTP_201_CREATED)


class IssueDetailView(APIView):
    """GET one issue; PATCH a draft (with "submit": true, also submit it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        return Response(_fresh_issue(_issue(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, "create")
        e = _issue(request, pk, lock=True)
        if e.status != MaterialIssue.DRAFT:
            raise ValidationError(
                {"detail": "A submitted issue cannot be changed. Cancel it and make a new one."}
            )
        serializer = EntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        _save_issue(e, data)
        if data.get("submit"):
            check = lambda: check_issue_rows(e.order, _rows_again(e))  # noqa: E731
            if answer := _refused(e, ISSUE, request.user, check):
                return answer
            _submit_issue(e, request.user)
        return Response(_fresh_issue(e))


class ReturnDetailView(APIView):
    """GET one return; PATCH a draft (with "submit": true, also submit it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        return Response(_fresh_return(_return(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, "create")
        e = _return(request, pk, lock=True)
        if e.status != MaterialReturn.DRAFT:
            raise ValidationError(
                {"detail": "A submitted return cannot be changed. Cancel it and make a new one."}
            )
        serializer = EntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        _save_return(e, data)
        if data.get("submit"):
            check = lambda: check_return_rows(e.order, _rows_again(e), e)  # noqa: E731
            if answer := _refused(e, RETURN, request.user, check):
                return answer
            _submit_return(e, request.user)
        return Response(_fresh_return(e))


class IssueSubmitView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "submit")
        e = _issue(request, pk, lock=True)
        if e.status != MaterialIssue.DRAFT:
            raise ValidationError({"detail": "This issue is not a draft."})
        check = lambda: check_issue_rows(e.order, _rows_again(e))  # noqa: E731
        if answer := _refused(e, ISSUE, request.user, check):
            return answer
        _submit_issue(e, request.user)
        return Response(_fresh_issue(e))


class ReturnSubmitView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "submit")
        e = _return(request, pk, lock=True)
        if e.status != MaterialReturn.DRAFT:
            raise ValidationError({"detail": "This return is not a draft."})
        check = lambda: check_return_rows(e.order, _rows_again(e), e)  # noqa: E731
        if answer := _refused(e, RETURN, request.user, check):
            return answer
        _submit_return(e, request.user)
        return Response(_fresh_return(e))


def _reason(request) -> str:
    reason = str(request.data.get("reason", "")).strip()
    if not reason:
        raise ValidationError({"reason": ["Say why it is cancelled."]})
    return reason


class IssueCancelView(APIView):
    """POST {reason}: a draft is set aside; a submitted issue (Owner only) puts
    the goods back in their bins and reverses the books."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "create")
        e = _issue(request, pk, lock=True)
        if e.status == MaterialIssue.CANCELLED:
            raise ValidationError({"detail": "This issue is already cancelled."})
        _cancel_issue(e, request.user, _reason(request))
        return Response(_fresh_issue(e))


class ReturnCancelView(APIView):
    """POST {reason}: a draft is set aside; a submitted return (Owner only)
    takes the goods out of the store again and reverses the books."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "create")
        e = _return(request, pk, lock=True)
        if e.status == MaterialReturn.CANCELLED:
            raise ValidationError({"detail": "This return is already cancelled."})
        _cancel_return(e, request.user, _reason(request))
        return Response(_fresh_return(e))


class IssuePostingView(APIView):
    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        return Response(issue_posting(_issue(request, pk)))


class ReturnPostingView(APIView):
    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        return Response(return_posting(_return(request, pk)))


class ScanView(APIView):
    """GET ?code=PK-000123: the row a scanned package makes on this order's
    Material Issue, or 400 with why it cannot go."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from manufacturing.orders import _order

        _check(request, "view")
        mo = _order(request, pk)
        return Response(scan_for_issue(mo, request.query_params.get("code", "")))


class OrderMaterialsNowView(APIView):
    """GET: for a new issue or return of this order: its materials (needed,
    issued, picks not yet issued) and what is out with it now."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from manufacturing.orders import _order

        _check(request, "view")
        mo = _order(request, pk)
        return Response(
            {
                "order": mo.pk,
                "order_number": mo.number,
                "order_status": mo.status,
                "order_item_name": mo.item.name,
                "order_qty": picking.plain(mo.qty),
                "order_unit_name": _short(mo.unit),
                "customer_name": mo.customer.name if mo.customer_id else "",
                "materials_from_name": mo.materials_from.name if mo.materials_from_id else "",
                "supervisor": mo.supervisor_id,
                "supervisor_name": mo.supervisor.name if mo.supervisor_id else "",
                "materials": materials_view(mo),
                "out": out_rows(mo),
                "bins": [
                    {"id": x.pk, "name": x.name, "kind": x.kind}
                    for x in places(mo.branch, None).filter(is_active=True).order_by("name")
                ],
            }
        )


def _pdf(request, e, kind: str, data: dict, title: str, sign: tuple[str, str]):
    from core import printout
    from posting import print_postings

    done = e.status == "submitted"
    scope = " · ".join(
        x
        for x in [
            e.branch.name,
            data["date"].strftime("%d-%m-%Y"),
            f"For {data['order_number']}: {data['order_item_name']} "
            f"{data['order_qty']} {data['order_unit_name']}",
            data["customer_name"] and f"Job work for {data['customer_name']}",
        ]
        if x
    )
    from buying.certificates import tc_lines

    tcs = tc_lines({r["batch"] for r in data["rows"]})
    rows = [
        [
            str(r["position"]),
            r["package_number"] or r.get("made_package_number") or "Loose",
            r["item_name"],
            r["location_name"],
            "\n".join(x for x in (r["batch_number"], tcs.get(r["batch"], "")) if x),
            f"{r['qty']} {r['unit_name']}",
            "" if not done or r["customer_goods"] else r["cost"],
        ]
        for r in data["rows"]
    ]
    if done:
        rows.append(["", "", "Total", "", "", "", data["value"]])
    sheets = [
        {
            "title": "",
            "columns": ["#", "Package", "Item", "Bin", "Batch", "Qty", "Cost ₹"],
            "rows": rows,
        },
        {
            "title": "Signatures",
            "columns": list(sign),
            "rows": [[f"\n\n{data['person_name']}" if data["person_name"] else "\n\n", "\n\n"]],
        },
    ]
    sheets += print_postings.sheets(
        issue_posting(e) if kind == ISSUE else return_posting(e),
        e.company,
        [kind],
        e.pk,
        e.status == "draft",
    )
    response = printout.pdf_response(
        f"{title} {data['number'] or 'Draft'}", scope, sheets, data["number"] or kind
    )
    if request.query_params.get("download") != "1":
        response["Content-Disposition"] = response["Content-Disposition"].replace(
            "attachment", "inline"
        )
    return response


class IssuePdfView(APIView):
    """GET (&download=1): the Material Issue Slip, with package numbers and a
    sign line for the person the materials went to."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        e = _issue(request, pk)
        return _pdf(
            request, e, ISSUE, _fresh_issue(e), "Material Issue Slip", ("Issued To", "Issued By")
        )


class ReturnPdfView(APIView):
    """GET (&download=1): the Material Return Slip."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        e = _return(request, pk)
        return _pdf(
            request,
            e,
            RETURN,
            _fresh_return(e),
            "Material Return Slip",
            ("Returned By", "Received By"),
        )
