"""Goods receipts (Entry > Purchase > Goods Receipt).

Either the purchase or the stock rights (`purchase.*` or `stock.*`) will do. A
receipt is saved as a draft and finished later; Submit numbers it, makes any
new batches typed on its lines, posts the stock and the GL through
posting.service, and adds the accepted quantities to the orders. More than
the order may be accepted: the Purchase team and the Owner are told
(Sidharth, 2026-11-07). Cancel reverses all of it.
"""

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import F, Q
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import AuditEntry
from buying import challan_check, gst_input
from buying.api import _addresses_out, _company, _letterhead, branch_title, orders_insurance
from buying.inspections import (
    AnswerSerializer,
    qc_state,
    receipt_checks_save,
    receipt_checks_template,
    require_receipt_checks,
)
from buying.models import (
    AdvanceReceipt,
    GoodsReceipt,
    GoodsReceiptLine,
    GoodsReceiptPutaway,
    PurchaseInvoice,
    PurchaseInvoiceExpenseLine,
    PurchaseInvoiceLine,
    PurchaseOrder,
    PurchaseOrderLine,
)
from core import attachments, numbering, package_numbers, paging
from core.api import Signed
from core.batches import save_batch
from core.companies import visible_companies
from core.items import held_as
from core.models import (
    PACKAGE_TYPES,
    Batch,
    Branch,
    Item,
    ItemUnit,
    Ledger,
    Package,
    SalesPerson,
    WarehouseLocation,
)
from core.notifications import notify, people_with_roles
from posting import accounts, service
from posting import api as posting_api
from posting.service import GLLine, StockLine, Voucher, money
from shipping.models import CourierAccount
from stock.transfers import bond_place
from tenancy.context import tenant_atomic

ZERO = Decimal("0")
PACKAGE_LABELS = dict(PACKAGE_TYPES)
KIND = "goods_receipt"
VIEW, CREATE, SUBMIT, CANCEL = "view", "create", "submit", "cancel"


def can(user, action: str) -> bool:
    """Goods are received by the stores or by purchase: either role's right will do."""
    return user.can(f"purchase.{action}") or user.can(f"stock.{action}")


def _check(request, action: str) -> None:
    if not can(request.user, action):
        raise PermissionDenied("Your role does not allow this.")


def _text(value):
    """Decimals as strings (never floats) all through a reply."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _text(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_text(v) for v in value]
    return value


def _rate(ol: PurchaseOrderLine) -> Decimal:
    """Rupees (or the order's currency) per unit after discount, before GST."""
    return (ol.taxable / ol.qty).quantize(Decimal("0.000001")) if ol.qty else ZERO


def _num(value: Decimal) -> str:
    return f"{value.normalize():f}" if value else "0"


# Reading ---------------------------------------------------------------------


def _receipts(company):
    return (
        GoodsReceipt.objects.filter(company=company)
        .select_related(
            "supplier", "branch__company", "transporter", "received_by", "qc_by", "submitted_by"
        )
        .prefetch_related(
            "orders__insurance_policy__insurer",
            "lines__item",
            "lines__unit",
            "lines__order_line__order",
            "lines__putaways__location__parent",
            "lines__putaways__batch",
        )
    )


def _earlier(line: GoodsReceiptLine) -> Decimal:
    """Accepted on other submitted receipts of the same order line."""
    rows = GoodsReceiptLine.objects.filter(
        order_line=line.order_line, receipt__status=GoodsReceipt.SUBMITTED
    ).exclude(receipt=line.receipt)
    return sum((r.accepted_qty for r in rows), ZERO)


def _bill_pending(ln: GoodsReceiptLine) -> Decimal:
    """What the next purchase invoice is offered of the line, as the invoice's
    "draft from receipt" does: the full unbilled quantity, goods sent back
    included (a debit note settles them), while anything of the line is still
    neither billed nor sent back. A line sent back whole and never billed waits
    for nothing."""
    if ln.accepted_qty <= ln.billed_qty + ln.returned_qty:
        return ZERO
    return ln.accepted_qty - ln.billed_qty


def _billing(r: GoodsReceipt) -> dict:
    """What suppliers have billed of a submitted receipt: per line, the pending
    value (the unbilled share of the line's stock value) and the state."""
    if r.status != GoodsReceipt.SUBMITTED:
        return {"bill_pending_value": ZERO, "billed_state": "", "bill_lines": []}
    lines, value = [], ZERO
    for ln in r.lines.all():
        pending = _bill_pending(ln)
        if ln.accepted_qty and pending:
            value += (ln.value * pending / ln.accepted_qty).quantize(Decimal("0.01"))
        lines.append(
            {
                "item_name": ln.item.name,
                "item_number": ln.item.item_number,
                "held_as": held_as(ln.item),
                "unit_name": ln.unit.short_name,
                "accepted_qty": ln.accepted_qty,
                "billed_qty": ln.billed_qty,
                "pending_qty": pending,
            }
        )
    accepted = sum((ln.accepted_qty for ln in r.lines.all()), ZERO)
    pending = sum((x["pending_qty"] for x in lines), ZERO)
    state = "none" if pending and pending == accepted else "part" if pending else "billed"
    return {"bill_pending_value": value, "billed_state": state, "bill_lines": lines}


def _draft_bills(receipt_ids: list[int]) -> dict[int, list[dict]]:
    """Supplier bills saved as drafts against these receipts, not yet
    submitted, so their goods still count as not billed (Sidharth, 2026-11-28:
    "Bills Pending" names the draft and opens it)."""
    found: dict[int, dict[int, dict]] = {}
    rows = (
        PurchaseInvoiceLine.objects.filter(
            receipt_line__receipt_id__in=receipt_ids, invoice__status=PurchaseInvoice.DRAFT
        )
        .values("receipt_line__receipt_id", "invoice_id", "invoice__bill_no")
        .order_by("invoice_id")
        .distinct()
    )
    for row in rows:
        found.setdefault(row["receipt_line__receipt_id"], {})[row["invoice_id"]] = {
            "id": row["invoice_id"],
            "bill_no": row["invoice__bill_no"],
        }
    return {rid: list(bills.values()) for rid, bills in found.items()}


def _putaway_out(p: GoodsReceiptPutaway) -> dict:
    return {
        "location": p.location_id,
        "location_name": str(p.location) if p.location_id else "",
        "batch": p.batch_id,
        "batch_number": p.batch.number if p.batch_id else p.batch_number,
        "new_batch": p.batch_id is None and bool(p.batch_number),
        "mfg_date": p.batch.mfg_date if p.batch_id else p.mfg_date,
        "expiry_date": p.batch.expiry_date if p.batch_id else p.expiry_date,
        "qty": p.qty,
        "packages": p.packages,
        "package_type": p.package_type,
        "package_type_label": PACKAGE_LABELS.get(p.package_type, ""),
        "package_qty": p.package_qty,
    }


def _line_out(ln: GoodsReceiptLine) -> dict:
    ol = ln.order_line
    return {
        "order_line": ol.pk,
        "order": ol.order_id,
        "order_number": ol.order.number,
        "order_position": ol.position,
        "item": ln.item_id,
        "item_name": ln.item.name,
        "item_number": ln.item.item_number,
        "held_as": held_as(ln.item),
        "batch_tracked": ln.item.batch_tracked,
        "qc_required": ln.item.qc_required,
        "unit": ln.unit_id,
        "unit_name": ln.unit.short_name,
        "rate": _rate(ol),
        "ordered": ol.qty,
        "earlier": _earlier(ln),
        "received_qty": ln.received_qty,
        "rejected_qty": ln.rejected_qty,
        "accepted_qty": ln.accepted_qty,
        "value": ln.value,
        "charges_value": ln.charges_value,
        "putaways": [_putaway_out(p) for p in ln.putaways.all()],
    }


def _receipt_out(r: GoodsReceipt, lines: bool = True) -> dict:
    out = {
        "bill_and_hold": r.bill_and_hold,
        "id": r.id,
        "company": r.company_id,
        "number": r.number,
        "status": r.status,
        "status_label": r.get_status_display(),
        "supplier": r.supplier_id,
        "supplier_name": r.supplier.name,
        "branch": r.branch_id,
        "branch_name": r.branch.name,
        "receipt_date": r.receipt_date,
        "orders": [o.pk for o in r.orders.all()],
        "order_numbers": [o.number for o in r.orders.all()],
        "insurance": orders_insurance(r.orders.all()),
        "challan_no": r.challan_no,
        "challan_date": r.challan_date,
        "transporter": r.transporter_id,
        "transporter_name": r.transporter.name if r.transporter_id else "By Supplier",
        "lr_no": r.lr_no,
        "vehicle_no": r.vehicle_no,
        "eway_bill_no": r.eway_bill_no,
        "received_by": r.received_by_id,
        "received_by_name": r.received_by.name if r.received_by_id else "",
        "currency": r.currency,
        "exchange_rate": r.exchange_rate,
        "qc_cartons": r.qc_cartons,
        "qc_batch_print": r.qc_batch_print,
        "qc_by": r.qc_by_id,
        "qc_by_name": r.qc_by.name if r.qc_by_id else "",
        "notes": r.notes,
        "stock_value": r.stock_value,
        "accepted_total": sum((ln.accepted_qty for ln in r.lines.all()), ZERO),
        "cancel_reason": r.cancel_reason,
        "submitted_at": r.submitted_at,
        "submitted_by_name": r.submitted_by.display_name if r.submitted_by_id else "",
        "qc": qc_state(r),
        **_billing(r),
    }
    if lines:
        from buying import inspections
        from selling.in_place import made_by

        out["made_by"] = made_by("goods_receipt", r)  # Goods Stay in Place
        out["receipt_checks"] = inspections.receipt_checks_out(r)
        out["inspections"] = inspections.receipt_inspections(r)
        out["lines"] = [_line_out(ln) for ln in r.lines.all()]
        out["packages"] = packages_of(r) if r.status != GoodsReceipt.DRAFT else []
        out["charges"] = receipt_charges(r)
    return out


def _fresh(r: GoodsReceipt) -> dict:
    return _text(_receipt_out(_receipts(r.company).get(pk=r.pk)))


def _known_batch(ol: PurchaseOrderLine) -> int | None:
    if not ol.batch_number:
        return None
    found = Batch.objects.filter(item=ol.item, number__iexact=ol.batch_number).first()
    return found.pk if found else None


def pending_lines(order: PurchaseOrder) -> list[dict]:
    """Stock lines of an order with what is still to come, for "Get items"."""
    out = []
    for ol in order.lines.select_related("item", "unit"):
        if not ol.item.maintain_stock or ol.closed_at:
            continue
        out.append(
            {
                "order_line": ol.pk,
                "order": order.pk,
                "order_number": order.number,
                "order_position": ol.position,
                "item": ol.item_id,
                "item_name": ol.item.name,
                "item_number": ol.item.item_number,
                "held_as": held_as(ol.item),
                "batch_tracked": ol.item.batch_tracked,
                # The batch asked for on the order: the receipt's bins start with
                # it, the item's batch of that number if there is one already.
                "batch_number": ol.batch_number,
                "batch": _known_batch(ol),
                "qc_required": ol.item.qc_required,
                "unit": ol.unit_id,
                "unit_name": ol.unit.short_name,
                "rate": _rate(ol),
                "ordered": ol.qty,
                "earlier": ol.received_qty,
                "pending": max(ol.qty - ol.received_qty, ZERO),
            }
        )
    return out


# Saving ----------------------------------------------------------------------


class PutawaySerializer(serializers.Serializer):
    location = serializers.IntegerField(required=False, allow_null=True)
    batch = serializers.IntegerField(required=False, allow_null=True)
    batch_number = serializers.CharField(required=False, allow_blank=True, max_length=60)
    mfg_date = serializers.DateField(required=False, allow_null=True)
    expiry_date = serializers.DateField(required=False, allow_null=True)
    qty = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0"))
    packages = serializers.IntegerField(required=False, allow_null=True, min_value=0)
    package_type = serializers.CharField(required=False, allow_blank=True, max_length=10)
    package_qty = serializers.DecimalField(
        max_digits=18, decimal_places=6, required=False, allow_null=True, min_value=Decimal("0")
    )


class LineSerializer(serializers.Serializer):
    order_line = serializers.IntegerField()
    received_qty = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=0)
    rejected_qty = serializers.DecimalField(
        max_digits=18, decimal_places=6, min_value=0, required=False, default=ZERO
    )
    putaways = PutawaySerializer(many=True, required=False, default=list)


class ReceiptSerializer(serializers.Serializer):
    supplier = serializers.IntegerField()
    branch = serializers.IntegerField()
    receipt_date = serializers.DateField()
    orders = serializers.ListField(child=serializers.IntegerField(), required=False, default=list)
    challan_no = serializers.CharField(required=False, allow_blank=True, max_length=40)
    challan_date = serializers.DateField(required=False, allow_null=True)
    transporter = serializers.IntegerField(required=False, allow_null=True)
    lr_no = serializers.CharField(required=False, allow_blank=True, max_length=40)
    vehicle_no = serializers.CharField(required=False, allow_blank=True, max_length=20)
    eway_bill_no = serializers.CharField(required=False, allow_blank=True, max_length=20)
    received_by = serializers.IntegerField(required=False, allow_null=True)
    exchange_rate = serializers.DecimalField(
        max_digits=18, decimal_places=9, required=False, allow_null=True, min_value=0
    )
    qc_cartons = serializers.ChoiceField(
        choices=["", *dict(GoodsReceipt.CARTONS)], required=False, allow_blank=True
    )
    qc_batch_print = serializers.ChoiceField(
        choices=["", *dict(GoodsReceipt.PRINTS)], required=False, allow_blank=True
    )
    qc_by = serializers.IntegerField(required=False, allow_null=True)
    # Receipt Checks answered while unloading (buying/inspections.py).
    receipt_checks = AnswerSerializer(many=True, required=False)
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = LineSerializer(many=True, required=False, default=list)
    submit = serializers.BooleanField(required=False, default=False)
    # Why Submit goes ahead though the supplier's challan differs (buying/challan_check.py).
    bill_check_reason = serializers.CharField(required=False, allow_blank=True, default="")


def _stores_person(value, field: str, current_id: int | None):
    """Received By and QC By: a person from Masters > People ticked "Stores"
    (Sidharth, 2026-11-17, preview 88). A disabled person stays only where
    already picked."""
    if value in (None, ""):
        return None
    person = SalesPerson.objects.filter(pk=value, is_stores=True).first()
    if person is None or (not person.is_active and person.pk != current_id):
        raise ValidationError({field: ["Pick a person from the list."]})
    return person


def _save(r: GoodsReceipt, data: dict) -> None:
    company = r.company
    supplier = Ledger.objects.filter(
        pk=data["supplier"], company=company, party_side="supplier"
    ).first()
    if supplier is None:
        raise ValidationError({"supplier": ["Pick a supplier of this company."]})
    branch = Branch.objects.filter(pk=data["branch"], company=company, is_active=True).first()
    if branch is None or branch.no_stock:
        raise ValidationError({"branch": ["Pick a branch of this company that holds stock."]})
    orders = list(
        PurchaseOrder.objects.filter(pk__in=data["orders"], company=company).select_related(
            "branch"
        )
    )
    if len(orders) != len(set(data["orders"])):
        raise ValidationError({"orders": ["Pick orders of this company."]})
    for o in orders:
        if o.supplier_id != supplier.pk:
            raise ValidationError({"orders": [f"{o.number} is not an order of {supplier}."]})
        if o.status not in PurchaseOrder.OPEN:
            raise ValidationError({"orders": [f"{o.number} is {o.get_status_display().lower()}."]})
        if not any(ol.item.maintain_stock for ol in o.lines.select_related("item")):
            # Services and goods kept out of stock are billed from the order
            # (Sidharth, 2026-12-11, preview service-po/1).
            raise ValidationError(
                {
                    "orders": [
                        f"No items for receipt on {o.number}: its lines are Bill Only (a "
                        f"service, or goods not kept in stock) or fixed assets. Make the bill "
                        f"from the order."
                    ]
                }
            )
        # Goods ordered for one branch may come into another (Sidharth, 2026-11-27):
        # the stock is where it arrived. Only within the same state, since the
        # supplier's bill and its CGST + SGST or IGST follow the order's state, and
        # the purchase invoice is booked at the receiving branch.
        if o.branch.state_code != branch.state_code:
            raise ValidationError(
                {
                    "orders": [
                        f"{o.number} is for {o.branch}, in another state. Receive it at a "
                        f"branch in that state, then move the goods by a Stock Transfer."
                    ]
                }
            )
    currencies = {o.currency for o in orders}
    if len(currencies) > 1:
        raise ValidationError(
            {"orders": ["Orders in different currencies need separate receipts."]}
        )
    transporter = None
    if data.get("transporter"):
        transporter = CourierAccount.objects.filter(pk=data["transporter"], company=company).first()
        if transporter is None:
            raise ValidationError({"transporter": ["Pick one of this company's transporters."]})

    r.supplier, r.branch = supplier, branch
    r.receipt_date = data["receipt_date"]
    r.currency = currencies.pop() if currencies else "INR"
    r.exchange_rate = data.get("exchange_rate") if r.currency != "INR" else None
    for f in ("challan_no", "lr_no", "vehicle_no", "eway_bill_no", "notes"):
        setattr(r, f, (data.get(f) or "").strip())
    r.vehicle_no = r.vehicle_no.upper()
    r.challan_date = data.get("challan_date")
    r.transporter = transporter
    r.received_by = _stores_person(data.get("received_by"), "received_by", r.received_by_id)
    r.qc_by = _stores_person(data.get("qc_by"), "qc_by", r.qc_by_id)
    r.qc_cartons = data.get("qc_cartons") or ""
    r.qc_batch_print = data.get("qc_batch_print") or ""
    r.save()
    r.orders.set(orders)
    receipt_checks_save(r, data.get("receipt_checks"))

    order_lines = {
        ol.pk: ol
        for ol in PurchaseOrderLine.objects.filter(order__in=orders).select_related("item", "unit")
    }
    places = {
        p.pk: p
        for p in WarehouseLocation.objects.filter(branch=branch, is_active=True).exclude(
            kind=WarehouseLocation.RACK
        )
    }
    if r.currency != "INR":
        # Imports may go into a customs bonded warehouse (buying.bills_of_entry).
        bond = bond_place(branch)
        places[bond.pk] = bond
    r.lines.all().delete()
    errors: dict[str, list[str]] = {}
    seen = set()
    for n, line in enumerate(data["lines"], start=1):
        ol = order_lines.get(line["order_line"])
        if ol is None:
            errors.setdefault("lines", []).append(f"Line {n}: not a line of the orders picked.")
            continue
        if not ol.item.maintain_stock:
            errors.setdefault("lines", []).append(
                f"Line {n}: {ol.item} is Bill Only; bill it from {ol.order.number}."
            )
            continue
        if ol.pk in seen:
            errors.setdefault("lines", []).append(f"Line {n}: {ol.item} is on the receipt twice.")
            continue
        seen.add(ol.pk)
        if line["rejected_qty"] > line["received_qty"]:
            errors.setdefault("lines", []).append(
                f"Line {n}: {ol.item} rejects more than was received."
            )
            continue
        ln = GoodsReceiptLine.objects.create(
            receipt=r,
            position=n,
            order_line=ol,
            item=ol.item,
            unit=ol.unit,
            received_qty=line["received_qty"],
            rejected_qty=line["rejected_qty"],
            accepted_qty=line["received_qty"] - line["rejected_qty"],
        )
        for m, p in enumerate(line["putaways"], start=1):
            # A part with no bin yet is kept on the draft (a part receipt is saved
            # while the bins are still being filled); Submit asks for it.
            place = places.get(p["location"]) if p.get("location") else None
            if p.get("location") and place is None:
                errors.setdefault("lines", []).append(
                    f"Line {n}: pick a bin or area of {branch} for each part."
                )
                continue
            batch = None
            if p.get("batch"):
                batch = Batch.objects.filter(pk=p["batch"], item=ol.item).first()
                if batch is None:
                    errors.setdefault("lines", []).append(
                        f"Line {n}: that batch is not a batch of {ol.item}."
                    )
                    continue
            count, kind, each = p.get("packages"), p.get("package_type") or "", p.get("package_qty")
            if count or kind or each:
                if not (count and kind in PACKAGE_LABELS and each):
                    errors.setdefault("lines", []).append(
                        f"Line {n}: give the number of packages, the package and the "
                        "quantity in each, or leave all three blank."
                    )
                    continue
                p["qty"] = count * each
            else:
                count, kind, each = None, "", None
            number = " ".join((p.get("batch_number") or "").split())
            if batch is None and number:
                batch = Batch.objects.filter(item=ol.item, number__iexact=number).first()
            GoodsReceiptPutaway.objects.create(
                line=ln,
                position=m,
                location=place,
                batch=batch,
                batch_number="" if batch else number,
                mfg_date=None if batch else p.get("mfg_date"),
                expiry_date=None if batch else p.get("expiry_date"),
                qty=p["qty"],
                packages=count,
                package_type=kind,
                package_qty=each,
            )
    if errors:
        raise ValidationError(errors)


# Submit ----------------------------------------------------------------------


def _factor(item: Item, unit_id: int) -> Decimal:
    if unit_id == item.stock_unit_id:
        return Decimal("1")
    row = ItemUnit.objects.filter(item=item, unit_id=unit_id).first()
    if row is None:
        raise ValidationError({"lines": [f"{item.name} has no conversion for its order unit."]})
    return row.factor


def _charge_shares(lines: list[GoodsReceiptLine]) -> list[tuple]:
    """Each order charge marked "Add to Stock Cost", with its share on each of
    this receipt's lines: each order line carries its share of the charge (by
    quantity or by value), per unit ordered, times what was accepted now."""
    out = []
    by_order = defaultdict(list)
    for ln in lines:
        by_order[ln.order_line.order_id].append(ln)
    for ln_list in by_order.values():
        order = ln_list[0].order_line.order
        stock_lines = [ol for ol in order.lines.select_related("item") if ol.item.maintain_stock]
        for charge in order.charges.select_related("item"):
            if charge.add_to_stock == Item.NO_STOCK_COST or not charge.amount:
                out.append((order, charge, {}))
                continue

            def weight(ol, basis=charge.add_to_stock):
                return ol.qty if basis == Item.BY_QTY else ol.taxable

            total = sum((weight(ol) for ol in stock_lines), ZERO)
            shares = {}
            if total:
                for ln in ln_list:
                    ol = ln.order_line
                    shares[ln.pk] = charge.amount * weight(ol) / total / ol.qty * ln.accepted_qty
            out.append((order, charge, shares))
    return out


def _charges_for(lines: list[GoodsReceiptLine]) -> dict[int, Decimal]:
    """Each receipt line's part of the order charges added to stock cost."""
    out: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for _, _, shares in _charge_shares(lines):
        for pk, share in shares.items():
            out[pk] += share
    return out


def receipt_charges(r: GoodsReceipt) -> list[dict]:
    """The receipt's "Charges" box (Sidharth, 2026-12-04): each charge on its
    orders, how it was spread and what it added to the stock value of each
    line, in rupees. A charge not added to stock cost is shown as such: the
    bill books it."""
    lines = list(r.lines.select_related("item", "order_line__order").order_by("position"))
    rate = r.exchange_rate if r.currency != "INR" and r.exchange_rate else Decimal("1")
    out = []
    for order, charge, shares in _charge_shares(lines):
        parts = [
            {
                "position": ln.position,
                "item_name": ln.item.name,
                "amount": money(shares[ln.pk] * rate),
            }
            for ln in lines
            if shares.get(ln.pk)
        ]
        out.append(
            {
                "item": charge.item_id,
                "item_name": charge.item.name,
                "sac": charge.item.hsn,
                "order_number": order.number,
                "order_amount": money(charge.amount * rate),
                "add_to_stock": charge.add_to_stock,
                "add_to_stock_label": charge.get_add_to_stock_display(),
                "amount": sum((p["amount"] for p in parts), ZERO),
                "lines": parts,
            }
        )
    return out


def _new_batch(item: Item, p: GoodsReceiptPutaway) -> Batch:
    found = Batch.objects.filter(item=item, number__iexact=p.batch_number).first()
    if found is not None:
        return found
    status_ = Batch.QUARANTINE if item.qc_required else Batch.RELEASED
    return save_batch(
        Batch(),
        {
            "item": item,
            "number": p.batch_number,
            "mfg_date": p.mfg_date,
            "expiry_date": p.expiry_date,
            "status": status_,
            "notes": "Made by a goods receipt",
        },
    )


_DIFFERENCES = {
    "over_receipt": "Over-receipt",
    "short_receipt": "Short receipt",
    "not_received": "Not received",
}


def _note_on_order(r: GoodsReceipt, user, o: PurchaseOrder, key: str, text: str) -> None:
    label = _DIFFERENCES[key]
    notify(
        people_with_roles(r.company, "purchase", "owner"),
        r.company,
        f"{label} on {o.number}",
        text,
        f"#/companies/{r.company_id}/purchase-orders?view={o.pk}&grn={r.pk}",
    )
    AuditEntry.objects.create(
        user=user,
        user_name=user.display_name[:150],
        company=r.company,
        record_type="purchase_order",
        record_id=o.pk,
        record_name=str(o)[:200],
        action=AuditEntry.UPDATE,
        changes=[{"field": key, "label": label, "old": None, "new": text}],
    )


def _differences(r: GoodsReceipt, user) -> None:
    """Tell the Purchase team and the Owner where a receipt differs from its
    orders (Sidharth, 2026-11-07 and 2026-11-15): a line accepted beyond its
    order, a line still short after this receipt, and the order's open lines
    that did not come at all. Each notice opens the order; each is noted in the
    order's activity."""
    who = r.received_by.name if r.received_by_id else user.display_name
    came = set(r.lines.values_list("order_line_id", flat=True))
    for o in r.orders.all():
        missing = []
        for ol in o.lines.select_related("item", "unit"):
            if not ol.item.maintain_stock:
                continue
            unit = ol.unit.short_name
            got, wanted = ol.received_qty, ol.qty
            if ol.pk not in came:
                if not ol.closed_at and got < wanted:
                    missing.append(f"{ol.item.name} ({_num(wanted - got)} {unit})")
                continue
            if got > wanted:
                key, gap = "over_receipt", f"{_num(got - wanted)} over"
            elif got < wanted and not ol.closed_at:
                key, gap = "short_receipt", f"{_num(wanted - got)} short"
            else:
                continue
            # One fact per line in the bell (Sidharth, 2026-11-22).
            text = (
                f"{ol.item.name}: {_num(got)} {unit} received against {_num(wanted)} ordered "
                f"({gap}).\nOrder: {o.number}\nReceipt: {r.number}, received by {who}"
            )
            _note_on_order(r, user, o, key, text)
        if missing:
            text = f"Still to come on {o.number}, none came with {r.number}:\n" + "\n".join(
                f"• {m}" for m in missing
            )
            _note_on_order(r, user, o, "not_received", text)


def order_status(o: PurchaseOrder) -> None:
    """Received when every line has all it ordered; Closed when every line is
    received or closed and some were closed short. Bill Only lines (services,
    goods kept out of stock) count once billed (2026-12-10, 2026-12-11)."""
    # Fixed asset lines (2026-12-24) count once billed: (done, qty, closed) each.
    lines = [(ol.received_qty, ol.qty, ol.closed_at) for ol in o.lines.all()] + [
        (al.billed_qty, al.qty, al.closed_at) for al in o.asset_lines.all()
    ]
    if lines and all(done >= qty for done, qty, _ in lines):
        o.status = PurchaseOrder.RECEIVED
    elif lines and all(done >= qty or closed for done, qty, closed in lines):
        o.status = PurchaseOrder.CLOSED
    elif any(done > 0 for done, _, _ in lines):
        o.status = PurchaseOrder.PART_RECEIVED
    else:
        o.status = PurchaseOrder.ORDERED
    o.save()


def _numbered(r: GoodsReceipt) -> list[tuple[int, Item]]:
    """(line number as on screen, item) of each line with goods accepted."""
    lines = r.lines.select_related("item__item_group")
    return [(n, ln.item) for n, ln in enumerate(lines, 1) if ln.accepted_qty > 0]


def _accounts_refused(r: GoodsReceipt, user) -> Response | None:
    """For a view that saves then submits: the missing-ledgers refusal answered
    WITHOUT raising, so the draft it just saved is kept ("id")."""
    if not can(user, SUBMIT):
        return None
    refusal = accounts.accounts_refusal(r.company, user, _numbered(r))
    return Response({**refusal, "id": r.pk}, status=400) if refusal else None


def _submit(r: GoodsReceipt, user) -> None:
    if not can(user, SUBMIT):
        raise PermissionDenied("Your role may save drafts but not submit them.")
    attachments.require_file(r, "goods_receipt")
    lines = list(
        r.lines.select_related("item", "unit", "order_line__order").prefetch_related(
            "putaways__location", "putaways__batch"
        )
    )
    lines = [ln for ln in lines if ln.received_qty > 0]
    if not any(ln.accepted_qty > 0 for ln in lines):
        raise ValidationError({"lines": ["Receive at least one item before submitting."]})
    if r.currency != "INR" and not r.exchange_rate:
        raise ValidationError(
            {"exchange_rate": [f"Give the exchange rate: rupees per {r.currency}."]}
        )
    errors = []
    for n, ln in enumerate(lines, 1):
        puts = list(ln.putaways.all())
        total = sum((p.qty for p in puts), ZERO)
        unit = ln.unit.short_name
        if total != ln.accepted_qty:
            gap = ln.accepted_qty - total
            errors.append(
                f"Line {n}, {ln.item.name}: {_num(ln.accepted_qty)} {unit} accepted but the bins "
                f"hold {_num(total)} ({_num(abs(gap))} {unit} {'short' if gap > 0 else 'over'}); "
                "the bin quantities must add up to the accepted quantity."
            )
        for p in puts:
            if p.location_id is None:
                errors.append(f"Line {n}, {ln.item.name}: pick a bin or area for each part.")
            has_batch = p.batch_id or p.batch_number
            if ln.item.batch_tracked and not has_batch:
                errors.append(f"{ln.item.name}: give the batch for each bin.")
            if not ln.item.batch_tracked and has_batch:
                errors.append(f"{ln.item.name} does not keep batches.")
    if errors:
        raise ValidationError({"lines": sorted(set(errors), key=errors.index)})
    require_receipt_checks(r)
    accounts.require_accounts(r.company, user, _numbered(r))

    r.number = numbering.next_document_number(r.company, KIND, r.receipt_date, r.branch, doc=r)
    rate_to_inr = r.exchange_rate if r.currency != "INR" else Decimal("1")
    charges = _charges_for(lines)
    stock: list[StockLine] = []
    owners: list[GoodsReceiptLine] = []
    # Goods billed before they came (Sidharth, 2026-12-11, preview service-po/3):
    # that part comes in at the bill's rate and clears "Bills Received but
    # Goods not Received" instead of GRNI.
    ahead = {ln.pk: _ahead_parts(ln) for ln in lines if ln.accepted_qty > 0}
    for ln in lines:
        if ln.accepted_qty <= 0:
            continue
        ol = ln.order_line
        factor = _factor(ln.item, ln.unit_id)
        parts = ahead[ln.pk]
        billed_qty = sum((p.qty for p in parts), ZERO)
        # An item not eligible for GST input takes its bills' GST into its value.
        goods = sum((p.value + _blocked(p) for p in parts), ZERO) + (
            ol.taxable / ol.qty * (ln.accepted_qty - billed_qty) * rate_to_inr
        )
        # The order's charges ride only on the part not billed ahead: that part
        # waits for a bill, which takes them.
        extra = (
            charges.get(ln.pk, ZERO)
            * rate_to_inr
            * (ln.accepted_qty - billed_qty)
            / ln.accepted_qty
        )
        stock_rate = (goods + extra) / (ln.accepted_qty * factor)
        ln.charges_value = money(extra)
        for p in ln.putaways.all():
            if p.batch_id is None and p.batch_number:
                p.batch = _new_batch(ln.item, p)
                p.batch_number = ""
                p.save(update_fields=["batch", "batch_number"])
            stock.append(
                StockLine(
                    ln.item,
                    p.location,
                    p.qty * factor,
                    stock_rate.quantize(Decimal("0.000001")),
                    batch=p.batch,
                )
            )
            owners.append(ln)
    grni = accounts.system_ledger(r.company, accounts.GRNI)
    ahead_value = sum((p.value for ps in ahead.values() for p in ps), ZERO)
    ahead_blocked = sum((_blocked(p) for ps in ahead.values() for p in ps), ZERO)

    def gl(values):
        per_ledger: dict[int, Decimal] = defaultdict(lambda: ZERO)
        ledgers = {}
        for ln, value in zip(owners, values, strict=True):
            led = accounts.stock_ledger(r.company, ln.item)
            ledgers[led.pk] = led
            per_ledger[led.pk] += value
        total = sum(per_ledger.values(), ZERO)
        out = [GLLine(ledgers[k], debit=v) for k, v in per_ledger.items() if v]
        if not ahead_value:
            return out + [GLLine(grni, credit=total, remarks=f"Goods from {r.supplier}")]
        # Paise from rounding the stock values stay with GRNI, or with the
        # bills' ledger when every part was billed ahead.
        some_unbilled = any(
            ln.accepted_qty > sum((p.qty for p in ahead[ln.pk]), ZERO)
            for ln in lines
            if ln.accepted_qty > 0
        )
        to_bills = ahead_value if some_unbilled else total - ahead_blocked
        total -= ahead_blocked  # credited from the held GST below
        brgnr = accounts.system_ledger(r.company, accounts.BILLS_NOT_RECEIVED_GOODS)
        bills = sorted({p.bill_line.invoice.number for ps in ahead.values() for p in ps})
        out.append(GLLine(brgnr, credit=to_bills, remarks=f"Billed before on {', '.join(bills)}"))
        if total - to_bills:
            out.append(GLLine(grni, credit=total - to_bills, remarks=f"Goods from {r.supplier}"))
        held = accounts.system_ledger(r.company, accounts.GST_GOODS_NOT_RECEIVED)
        for code, field in (
            (accounts.INPUT_CGST, "cgst"),
            (accounts.INPUT_SGST, "sgst"),
            (accounts.INPUT_IGST, "igst"),
        ):
            value = sum((getattr(p, field) for ps in ahead.values() for p in ps), ZERO)
            not_eligible = sum(
                (getattr(p, field) for ps in ahead.values() for p in ps if _blocked(p)), ZERO
            )
            if value - not_eligible:
                out.append(
                    GLLine(
                        accounts.system_ledger(r.company, code),
                        debit=value - not_eligible,
                        remarks="GST of the bill, goods now received",
                    )
                )
            if value:
                out.append(GLLine(held, credit=value, remarks="Goods now received"))
        return out

    voucher = Voucher(r.company, r.branch, r.receipt_date, KIND, r.pk, r.number, user)
    done = service.post(voucher, stock=stock, gl=gl)
    line_values: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for ln, value in zip(owners, done.stock_values, strict=True):
        line_values[ln.pk] += value
    for ln in lines:
        ln.value = line_values.get(ln.pk, ZERO)
        ln.save(update_fields=["value", "charges_value"])
        ol = PurchaseOrderLine.objects.select_for_update().get(pk=ln.order_line_id)
        ol.received_qty += ln.accepted_qty
        parts = ahead.get(ln.pk) or []
        if parts:
            _take_ahead(ln, parts)
            ol.received_ahead += sum((p.qty for p in parts), ZERO)
        ol.save(update_fields=["received_qty", "received_ahead"])
    _make_packages(r, lines)
    r.stock_value = sum(line_values.values(), ZERO)
    r.status = GoodsReceipt.SUBMITTED
    r.submitted_at = timezone.now()
    r.submitted_by = user
    r.save()
    for o in r.orders.all():
        order_status(o)
    _differences(r, user)
    # Batches of items ticked "Quality check on receipt" wait for their inspection.
    from buying.inspections import make_for_receipt

    make_for_receipt(r, user)
    # Goods bought for a Bill and Hold sales order become the customer's at once.
    from selling.bill_and_hold import after_receipt

    after_receipt(r, user)
    # Sales orders there waiting for stock get their pick list (Sidharth, 2026-12-08).
    from selling.picking import recheck

    recheck(r.company, r.branch, user)


def _blocked(p: AdvanceReceipt) -> Decimal:
    """The GST of a part billed ahead whose item is not eligible for GST input
    (Sidharth, 2026-12-24): it goes into the goods' value."""
    return gst_input.blocked_gst([p.bill_line]) and (p.cgst + p.sgst + p.igst)


def _ahead_parts(ln: GoodsReceiptLine, lock: bool = True) -> list[AdvanceReceipt]:
    """The parts of a receipt line that bills made before the goods came
    cover, oldest bill first, at each bill's rate and GST (in rupees)."""
    out, left = [], ln.accepted_qty
    rows = (
        (
            PurchaseInvoiceExpenseLine.objects.select_for_update()
            if lock
            else PurchaseInvoiceExpenseLine.objects.all()
        )
        .filter(
            order_line_id=ln.order_line_id,
            invoice__status=PurchaseInvoice.SUBMITTED,
            item_id=ln.item_id,
        )
        .select_related("invoice")
        .order_by("invoice__posting_date", "invoice_id", "position")
    )
    for bl in rows:
        if left <= 0:
            break
        from buying.bill_only_notes import sent_back

        # Less what a debit note took back as never received (2026-12-12).
        free = bl.qty - bl.received_qty - sent_back(bl)
        if free <= 0:
            continue
        if bl.unit_id and bl.unit_id != ln.unit_id:
            free = free * _factor(ln.item, bl.unit_id) / _factor(ln.item, ln.unit_id)
        q = min(free, left)
        share = (
            q / bl.qty
            if bl.unit_id in (None, ln.unit_id)
            else (q * _factor(ln.item, ln.unit_id) / _factor(ln.item, bl.unit_id) / bl.qty)
        )
        out.append(
            AdvanceReceipt(
                receipt_line=ln,
                bill_line=bl,
                qty=q,
                value=money(bl.taxable * share),
                cgst=money(bl.cgst * share),
                sgst=money(bl.sgst * share),
                igst=money(bl.igst * share),
            )
        )
        left -= q
    return out


def _take_ahead(ln: GoodsReceiptLine, parts: list[AdvanceReceipt]) -> None:
    """After posting: the parts are kept, the bills' lines count them as
    received, and the receipt line counts them as billed."""
    AdvanceReceipt.objects.bulk_create(parts)
    for p in parts:
        bl = p.bill_line
        bill_qty = p.qty
        if bl.unit_id and bl.unit_id != ln.unit_id:
            bill_qty = p.qty * _factor(ln.item, ln.unit_id) / _factor(ln.item, bl.unit_id)
        PurchaseInvoiceExpenseLine.objects.filter(pk=bl.pk).update(
            received_qty=F("received_qty") + bill_qty
        )
    ln.billed_qty += sum((p.qty for p in parts), ZERO)
    ln.billed_value += sum((p.value for p in parts), ZERO)
    ln.save(update_fields=["billed_qty", "billed_value"])


def _undo_ahead(ln: GoodsReceiptLine) -> Decimal:
    """Cancel: the bills' lines take back what this receipt line took."""
    qty = ZERO
    for p in ln.advance_parts.select_related("bill_line"):
        bl = p.bill_line
        bill_qty = p.qty
        if bl.unit_id and bl.unit_id != ln.unit_id:
            bill_qty = p.qty * _factor(ln.item, ln.unit_id) / _factor(ln.item, bl.unit_id)
        PurchaseInvoiceExpenseLine.objects.filter(pk=bl.pk).update(
            received_qty=F("received_qty") - bill_qty
        )
        qty += p.qty
        ln.billed_qty -= p.qty
        ln.billed_value -= p.value
    if qty:
        ln.save(update_fields=["billed_qty", "billed_value"])
        ln.advance_parts.all().delete()
    return qty


def _make_packages(r: GoodsReceipt, lines: list[GoodsReceiptLine]) -> None:
    """Each bag or box put away gets its own number, PK-000241 and on, from the
    one series of the whole group (Sidharth, 2026-11-15; one series 2026-12-05)."""
    puts = [(ln, p) for ln in lines if ln.accepted_qty > 0 for p in ln.putaways.all() if p.packages]
    if not puts:
        return
    seq = package_numbers.last_used()  # one series for the group, one numberer at a time
    total = sum(p.packages for _, p in puts)
    made, n = [], 0
    for ln, p in puts:
        each = p.package_qty * _factor(ln.item, ln.unit_id)
        for _ in range(p.packages):
            seq += 1
            n += 1
            made.append(
                Package(
                    company=r.company,
                    seq=seq,
                    number=package_numbers.label(seq),
                    kind=p.package_type,
                    item=ln.item,
                    batch=p.batch,
                    location=p.location,
                    qty=each,
                    left_qty=each,
                    voucher_type=KIND,
                    voucher_id=r.pk,
                    voucher_number=r.number,
                    position=n,
                    of_count=total,
                )
            )
    Package.objects.bulk_create(made)


def packages_of(r: GoodsReceipt) -> list[dict]:
    rows = Package.objects.filter(voucher_type=KIND, voucher_id=r.pk).select_related(
        "item", "batch", "location__parent", "item__stock_unit", "item__customer_item__customer"
    )
    # A bag held for a customer (Bill and Hold) is their item now; the receipt still
    # shows and prints it as the item it came in as, with the customer's code.
    came_as = {
        ln.item.customer_item_id: ln.item
        for ln in r.lines.select_related("item__customer_item__customer")
        if ln.item.customer_item_id
    }
    out = []
    for k in rows:
        item, now = came_as.get(k.item_id, k.item), k.item
        twin = item.customer_item
        out.append(
            {
                "id": k.id,
                "seq": k.seq,
                "number": k.number,
                "kind": k.kind,
                "kind_label": k.get_kind_display(),
                "item_name": item.name,
                "item_number": item.item_number,
                # Bill and Hold: the bag also carries the customer's own item code.
                "customer_item_number": twin.item_number if twin else "",
                "customer_item_for": twin.customer.name if twin and twin.customer_id else "",
                "held": now.pk != item.pk,
                "batch": k.batch.number if k.batch_id else "",
                "expiry_date": k.batch.expiry_date if k.batch_id else None,
                "location": k.location_id,
                "location_name": str(k.location),
                "qty": k.qty,
                "left_qty": k.left_qty,
                "unit_name": now.stock_unit.short_name,
                "status": "quality_held" if k.quality_held else k.status,
                "status_label": "Rejected by quality" if k.quality_held else k.get_status_display(),
                "position": k.position,
                "of_count": k.of_count,
            }
        )
    return out


def _cancel(r: GoodsReceipt, user, reason: str) -> None:
    from buying.invoices import receipt_billed
    from selling.in_place import guard

    guard("goods_receipt", r)

    if billed := receipt_billed(r):
        raise ValidationError(
            {"detail": f"This receipt is billed by {billed}; cancel the invoice first."}
        )
    from buying.bills_of_entry import receipt_cleared

    if boes := receipt_cleared(r):
        raise ValidationError(
            {"detail": f"Bill of entry {boes} is against this receipt; cancel it first."}
        )
    from buying.returns import receipt_returned

    if returned := receipt_returned(r):
        raise ValidationError(
            {"detail": f"Goods of this receipt went back on {returned}; cancel the return first."}
        )
    from buying.inspections import before_receipt_cancel

    before_receipt_cancel(r)
    if r.status == GoodsReceipt.SUBMITTED:
        service.cancel(KIND, r.pk, user)
        Package.objects.filter(voucher_type=KIND, voucher_id=r.pk).update(
            status=Package.CANCELLED, left_qty=ZERO
        )
        for ln in r.lines.select_related("item"):
            ol = PurchaseOrderLine.objects.select_for_update().get(pk=ln.order_line_id)
            ol.received_qty -= ln.accepted_qty
            ol.received_ahead -= _undo_ahead(ln)
            ol.save(update_fields=["received_qty", "received_ahead"])
        for o in r.orders.all():
            order_status(o)
    r.status = GoodsReceipt.CANCELLED
    r.cancel_reason = reason[:200]
    r.save()


# Views -----------------------------------------------------------------------


def _receipt(request, pk: int, lock: bool = False) -> GoodsReceipt:
    rows = GoodsReceipt.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    r = rows.select_related("company").first()
    if r is None or "purchase" not in r.company.modules:
        raise NotFound("No such goods receipt.")
    return r


def _receipts_out(rows) -> list[dict]:
    out = [_receipt_out(r, lines=False) for r in rows]
    drafts = _draft_bills([r["id"] for r in out if r["billed_state"] in ("none", "part")])
    for r in out:
        r["draft_bills"] = drafts.get(r["id"], [])
    return out


def _days_waiting(word: str) -> Q:
    if not word.isdigit():
        return paging.NOTHING
    return Q(receipt_date=timezone.localdate() - datetime.timedelta(days=int(word)))


# Each column search of the Goods Receipt list (GoodsReceipts.tsx COLUMNS) and what it looks in.
RECEIPT_SEARCHES = {
    "number": ["number", paging.draft_number],
    "date": [paging.date_search("receipt_date")],
    "supplier": ["supplier__name"],
    "branch": ["branch__name"],
    "orders": ["orders__number"],
    "challan": ["challan_no"],
    "value": [paging.amount_search("stock_value")],
    "status": [paging.choice_search("status", GoodsReceipt.STATUSES)],
    "days": [_days_waiting],
}
RECEIPT_SORTS = {
    "number": "number",
    "date": "receipt_date",
    "supplier": "supplier__name",
    "branch": "branch__name",
    "challan": "challan_no",
    "value": "stock_value",
    "status": "status",
    "days": "-receipt_date",
}


def _receipt_page(rows, params, unbilled: bool) -> dict:
    """?page=N: one page of 25 for the Goods Receipt list (core/paging.py entry_page);
    "Bills Pending" adds up what is still to be billed over every receipt found."""

    def pending(found) -> dict:
        found = found.prefetch_related("lines__item", "lines__unit")
        return {"pending": sum((_billing(r)["bill_pending_value"] for r in found), ZERO)}

    return paging.entry_page(
        rows,
        params,
        _receipts_out,
        searches=RECEIPT_SEARCHES,
        sorts=RECEIPT_SORTS,
        then=("-receipt_date", "-pk"),
        totals={"value": "stock_value"},
        more_totals=pending if unbilled else None,
        searched_many=bool(params.get("orders")),
    )


class ReceiptListView(APIView):
    """GET ?view=draft|submitted|cancelled|all&q=text. POST makes a draft (or,
    with "submit": true, submits it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = _receipts(company)
        view = request.query_params.get("view", "all")
        if view in (GoodsReceipt.DRAFT, GoodsReceipt.SUBMITTED, GoodsReceipt.CANCELLED):
            rows = rows.filter(status=view)
        elif view == "unbilled":
            # Submitted receipts with goods the supplier has not billed yet.
            rows = rows.filter(
                status=GoodsReceipt.SUBMITTED,
                lines__accepted_qty__gt=F("lines__billed_qty") + F("lines__returned_qty"),
            ).distinct()
        for word in request.query_params.get("q", "").split():
            rows = rows.filter(
                Q(number__icontains=word)
                | Q(supplier__name__icontains=word)
                | Q(challan_no__icontains=word)
                | Q(orders__number__icontains=word)
                | Q(lines__item__name__icontains=word)
            ).distinct()
        if "page" in request.query_params:
            return Response(_text(_receipt_page(rows, request.query_params, view == "unbilled")))
        return Response(_text(_receipts_out(rows[:1000])))

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        serializer = ReceiptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        r = GoodsReceipt(company=company, created_by=request.user)
        _save(r, data)
        if data.get("submit"):
            refused = attachments.refuse_submit(r, "goods_receipt")
            refused = refused or challan_check.refuse_submit(
                r, request.user, data.get("bill_check_reason", "")
            )
            if refused := refused or _accounts_refused(r, request.user):
                return refused
            _submit(r, request.user)
        return Response(_fresh(r), status=status.HTTP_201_CREATED)


def _print_extras(r: GoodsReceipt) -> dict:
    """What the "Goods Receipt Note" print adds: the letterhead and the supplier's
    address as on its (first) order."""
    first = r.orders.order_by("pk").first()
    supplier = _addresses_out(first)["supplier"] if first else {"name": r.supplier.name}
    return _text(
        {
            "letterhead": _letterhead(r.company),
            "supplier_place": supplier,
            # Sample labels name the company and branch, "Company (Branch)" (Sidharth, 2026-11-25).
            "branch_title": branch_title(r.company.name, r.branch.name if r.branch_id else ""),
        }
    )


class ReceiptDetailView(APIView):
    permission_classes = ReceiptListView.permission_classes

    def get(self, request, pk: int):
        _check(request, VIEW)
        r = _receipt(request, pk)
        data = _fresh(r)
        if request.query_params.get("print") == "1":
            data.update(_print_extras(r))
        return Response(data)

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        r = _receipt(request, pk, lock=True)
        if r.status != GoodsReceipt.DRAFT:
            raise ValidationError(
                {"detail": "A submitted receipt cannot be changed. Cancel it and make a new one."}
            )
        serializer = ReceiptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        _save(r, data)
        if data.get("submit"):
            refused = attachments.refuse_submit(r, "goods_receipt")
            refused = refused or challan_check.refuse_submit(
                r, request.user, data.get("bill_check_reason", "")
            )
            if refused := refused or _accounts_refused(r, request.user):
                return refused
            _submit(r, request.user)
        return Response(_fresh(r))


def _posting_preview(r: GoodsReceipt) -> dict:
    """What Submit will post, at order rates with the charges marked "Add to
    Stock Cost": each item group's Stock Ledger debited, Goods Received but Bills
    not Received credited."""
    lines = [
        ln
        for ln in r.lines.select_related("item__item_group", "order_line__order")
        if ln.accepted_qty > 0
    ]
    no_rate = r.currency != "INR" and not r.exchange_rate
    rate_to_inr = Decimal("1") if r.currency == "INR" else (r.exchange_rate or ZERO)
    charges = _charges_for(lines)
    per_ledger: dict[int, Decimal] = defaultdict(lambda: ZERO)
    ledgers: dict[int, Ledger] = {}
    unset: dict[str, Decimal] = defaultdict(lambda: ZERO)
    ahead_value = ZERO
    for ln in lines:
        ol = ln.order_line
        parts = _ahead_parts(ln, lock=False) if r.currency == "INR" else []
        billed = sum((p.qty for p in parts), ZERO)
        ahead_value += sum((p.value for p in parts), ZERO)
        value = (
            sum((p.value for p in parts), ZERO)
            + (
                ol.taxable / ol.qty * (ln.accepted_qty - billed)
                + charges.get(ln.pk, ZERO) * (ln.accepted_qty - billed) / ln.accepted_qty
            )
            * rate_to_inr
        )
        try:
            led = accounts.stock_ledger(r.company, ln.item)
        except ValidationError:
            group = accounts.main_group(ln.item)
            unset[f"Stock Ledger of item group {group} not set"] += value
            continue
        ledgers[led.pk] = led
        per_ledger[led.pk] += value
    rows = [posting_api.ledger_row(ledgers[k], debit=v) for k, v in per_ledger.items()]
    rows += [posting_api.ledger_row(None, debit=v, missing=text) for text, v in unset.items()]
    total = sum(per_ledger.values(), ZERO) + sum(unset.values(), ZERO)
    if rows:
        if ahead_value:
            # Billed before the goods came (2026-12-11): that part clears the bill.
            brgnr = accounts.system_ledger(r.company, accounts.BILLS_NOT_RECEIVED_GOODS)
            rows.append(posting_api.ledger_row(brgnr, credit=min(ahead_value, total)))
        grni = accounts.system_ledger(r.company, accounts.GRNI)
        if total - ahead_value > 0:
            rows.append(posting_api.ledger_row(grni, credit=total - ahead_value))
    note = (
        f"Give the exchange rate (rupees per {r.currency}) to see the rupee values. "
        if no_rate
        else ""
    )
    return posting_api.preview(rows, note)


class ReceiptLedgerPostingView(APIView):
    """GET: the "Ledger Posting" section. A draft shows what Submit will post;
    a submitted or cancelled receipt what it posted."""

    permission_classes = ReceiptListView.permission_classes

    def get(self, request, pk: int):
        _check(request, VIEW)
        r = _receipt(request, pk)
        if r.status == GoodsReceipt.DRAFT:
            return Response(_posting_preview(r))
        return Response(posting_api.posted(KIND, r.pk))


class ReceiptSubmitView(APIView):
    permission_classes = ReceiptListView.permission_classes

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, SUBMIT)
        r = _receipt(request, pk, lock=True)
        if r.status != GoodsReceipt.DRAFT:
            raise ValidationError({"detail": "This receipt is already submitted."})
        reason = str(request.data.get("bill_check_reason", ""))
        if refused := challan_check.refuse_submit(r, request.user, reason):
            return refused
        _submit(r, request.user)
        return Response(_fresh(r))


class ReceiptCancelView(APIView):
    """POST {reason}. Reverses the stock and GL; refused if the goods have since
    been issued or moved."""

    permission_classes = ReceiptListView.permission_classes

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CANCEL)
        r = _receipt(request, pk, lock=True)
        if r.status == GoodsReceipt.CANCELLED:
            raise ValidationError({"detail": "This receipt is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(r, request.user, reason)
        return Response(_fresh(r))


class PendingOrdersView(APIView):
    """GET ?supplier=ID&branch=ID: the supplier's open orders for that branch,
    each with its lines still to come ("Get items")."""

    permission_classes = ReceiptListView.permission_classes

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = PurchaseOrder.objects.filter(
            company=company, status__in=PurchaseOrder.OPEN
        ).select_related("branch", "supplier")
        if s := request.query_params.get("supplier"):
            rows = rows.filter(supplier_id=s) if s.isdigit() else rows.none()
        if b := request.query_params.get("branch"):
            rows = rows.filter(branch_id=b) if b.isdigit() else rows.none()
        return Response(
            _text(
                [
                    {
                        "id": o.pk,
                        "number": o.number,
                        "order_date": o.order_date,
                        "supplier": o.supplier_id,
                        "supplier_name": o.supplier.name,
                        "branch": o.branch_id,
                        "branch_name": o.branch.name,
                        "state_code": o.branch.state_code,
                        "currency": o.currency,
                        "transporter": o.transporter_id,
                        "lines": pending_lines(o),
                    }
                    for o in rows.order_by("order_date", "id")
                    # Orders of Bill Only lines alone have nothing to receive.
                    if pending_lines(o)
                ]
            )
        )


class ReceiptSetupView(APIView):
    """What the form's pickers need: the stock-holding branches with their bins
    and areas, the transporters and the people."""

    permission_classes = ReceiptListView.permission_classes

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        branches = Branch.objects.filter(company=company, is_active=True, no_stock=False)
        places = WarehouseLocation.objects.filter(
            branch__in=branches, is_active=True
        ).select_related("parent")
        return Response(
            {
                "branches": [
                    {"id": b.pk, "name": b.name, "state_code": b.state_code} for b in branches
                ],
                "locations": [
                    {
                        "id": p.pk,
                        "branch": p.branch_id,
                        "kind": p.kind,
                        "name": str(p),
                        "is_default": p.is_default,
                        "purpose": p.purpose,
                    }
                    for p in places
                    if p.kind != WarehouseLocation.RACK
                ],
                # Each branch's In Customs Bond place: offered on import receipts only.
                "bond_places": {
                    b.pk: {"id": p.pk, "name": p.name} for b in branches for p in [bond_place(b)]
                },
                "transporters": []
                if paging.lean_setup(request.query_params)
                else [
                    {"id": t.pk, "name": t.name}
                    for t in CourierAccount.objects.filter(company=company, is_active=True)
                ],
                # Masters > People ticked "Stores": for Received By and QC By.
                "stores_people": []
                if paging.lean_setup(request.query_params)
                else [
                    {"id": p.pk, "name": p.name, "is_active": p.is_active}
                    for p in SalesPerson.objects.filter(is_stores=True).order_by("name")
                ],
                "suppliers": [
                    {"id": s.pk, "name": s.name}
                    for s in Ledger.objects.filter(
                        company=company,
                        party_side="supplier",
                        purchase_orders__status__in=PurchaseOrder.OPEN,
                    )
                    .distinct()
                    .order_by("name")
                ],
                "package_types": PACKAGE_TYPES,
                # The company's Receipt Checks (Admin > Quality Settings), for a new form.
                "receipt_checks": receipt_checks_template(company),
                "can_submit": can(request.user, SUBMIT),
                "can_cancel": can(request.user, CANCEL),
                "can_create": can(request.user, CREATE),
                "today": datetime.date.today(),
            }
        )
