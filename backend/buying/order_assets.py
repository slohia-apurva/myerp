"""Fixed assets bought on a purchase order (Sidharth, 2026-12-24, preview
mockups/fixed-assets/3-asset-on-purchase-order-preview).

A purchase order line can pick a fixed asset from the register instead of an
item: the machine, or the supplier's own costs for it (packing, freight,
erection), each line naming the asset. The person types the HSN or SAC and the
GST rate, an asset having no item master to bring them; an order in a foreign
currency (an import) has no GST on it, IGST being paid at customs. A line may
name the EPCG licence S.No the machine is bought against: an Indian machine's
bill takes it, an imported one's bill of entry does.

An asset never goes on a goods receipt. "Create ▾ › Purchase Invoice" on the
order bills its asset lines (buying/not_received.py) as fixed asset lines of a
bill without goods receipt, which post to the asset's group ledger
(buying/direct_bills.py); submitting the bill counts them as billed on the
order, and the order is received once everything on it is billed or closed.
Ordered amounts never count as the asset's cost: the asset's page shows them
in grey as "On Order" (fixed_assets/api.py).

The lines are kept apart from the item lines (PurchaseOrderAssetLine), so
that every report and stock flow built on order lines stays as it is.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import AuditEntry
from buying.models import (
    EpcgLicenceImport,
    PurchaseInvoice,
    PurchaseOrder,
    PurchaseOrderAssetLine,
)
from core.api import Signed
from core.models import Unit
from fixed_assets.models import FixedAsset
from tenancy.context import tenant_atomic
from tenancy.models import GstRate

ZERO = Decimal("0")
PAISE = Decimal("0.01")


def _money(value: Decimal) -> Decimal:
    return value.quantize(PAISE, rounding=ROUND_HALF_UP)


def _plain(value: Decimal) -> str:
    return format(value.normalize(), "f")


class AssetLineSerializer(serializers.Serializer):
    # The line's own id when it is already on the order (bills point at it).
    id = serializers.IntegerField(required=False, allow_null=True)
    asset = serializers.IntegerField()
    description = serializers.CharField(
        required=False, allow_blank=True, max_length=5000, trim_whitespace=False, default=""
    )
    hsn = serializers.CharField(required=False, allow_blank=True, max_length=8, default="")
    unit = serializers.IntegerField()
    qty = serializers.DecimalField(max_digits=18, decimal_places=6)
    rate = serializers.DecimalField(max_digits=18, decimal_places=6)
    # Needed on an order with GST: an asset has no rate of its own.
    gst_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )
    # The EPCG licence S.No the machine is bought against; null: none.
    epcg_line = serializers.IntegerField(required=False, allow_null=True)


def _live_bill_lines(al: PurchaseOrderAssetLine):
    return al.bill_lines.exclude(invoice__status=PurchaseInvoice.CANCELLED).select_related(
        "invoice"
    )


def _bill_name(inv: PurchaseInvoice) -> str:
    return inv.number or "a draft purchase invoice"


def check_rows(
    o: PurchaseOrder,
    given: list[dict] | None,
    start: int,
    *,
    with_gst: bool,
    interstate: bool,
    foreign: bool,
    order_date,
) -> tuple[list[PurchaseOrderAssetLine], list[PurchaseOrderAssetLine], list[str]]:
    """Check the order's asset lines as sent: (rows to keep, lines taken off,
    problems). `given` None (left out of the request) keeps the order's own.
    Lines are numbered from `start`, after the item lines."""
    old_lines = {al.pk: al for al in o.asset_lines.select_related("asset")} if o.pk else {}
    if given is None:
        rows = list(old_lines.values())
        for n, al in enumerate(rows, start=start):
            al.position = n
        return rows, [], []
    allowed_rates = set(GstRate.objects.filter(is_active=True).values_list("rate", flat=True))
    rows, errors, kept = [], [], set()
    for n, line in enumerate(given, start=start):
        problems = []
        old = old_lines.get(line.get("id") or 0)
        if old is not None and old.pk in kept:
            old = None  # the same line sent twice: the second is a new line
        if old is not None:
            kept.add(old.pk)
        asset = FixedAsset.objects.filter(pk=line["asset"], company=o.company).first()
        if asset is None:
            errors.append(f"Line {n}: pick a fixed asset of this company.")
            continue
        if not asset.is_active and not (old is not None and old.asset_id == asset.pk):
            problems.append(f"{asset.number} {asset.name} is disabled.")
        billed = list(_live_bill_lines(old)) if old is not None else []
        if billed and old.asset_id != asset.pk:
            problems.append(
                f"This line is on {_bill_name(billed[0].invoice)}; keep {old.asset.number} "
                "on it and add the other asset as a line of its own."
            )
        hsn = "".join((line.get("hsn") or "").split())
        if not hsn:
            problems.append("Type the HSN or SAC.")
        elif not hsn.isdigit() or not 4 <= len(hsn) <= 8:
            problems.append("The HSN or SAC is 4 to 8 digits.")
        unit = Unit.objects.filter(pk=line["unit"]).first()
        if unit is None:
            problems.append("Pick the unit.")
        if line["qty"] <= 0:
            problems.append("The quantity must be more than zero.")
        elif old is not None and line["qty"] < old.billed_qty:
            problems.append(f"{_plain(old.billed_qty)} of it is billed already.")
        if line["rate"] < 0:
            problems.append("The rate cannot be below zero.")
        gst = ZERO
        if with_gst and not foreign:
            if line.get("gst_rate") is None:
                problems.append("Pick the GST rate.")
            elif line["gst_rate"] not in allowed_rates:
                problems.append(f"{line['gst_rate'].normalize():f}% is not a GST rate in the list.")
            else:
                gst = line["gst_rate"]
        epcg = None
        if line.get("epcg_line"):
            from buying import epcg_licences

            epcg = (
                EpcgLicenceImport.objects.select_related("licence", "unit")
                .filter(pk=line["epcg_line"])
                .first()
            )
            if epcg is None:
                problems.append("Pick the EPCG licence S.No again.")
            elif line["qty"] > 0 and (
                why := epcg_licences.check_line(o.company, epcg, order_date, line["qty"])
            ):
                problems.append(why)
        if problems:
            errors.append(f"Line {n}: " + " ".join(problems))
            continue
        taxable = _money(line["qty"] * line["rate"])
        tax = _money(taxable * gst / 100)
        cgst = sgst = igst = ZERO
        if interstate:
            igst = tax
        else:
            cgst = _money(tax / 2)
            sgst = tax - cgst
        description = "\n".join(x.rstrip() for x in (line.get("description") or "").splitlines())
        rows.append(
            PurchaseOrderAssetLine(
                pk=old.pk if old is not None else None,
                billed_qty=old.billed_qty if old is not None else ZERO,
                closed_at=old.closed_at if old is not None else None,
                closed_by_id=old.closed_by_id if old is not None else None,
                close_reason=old.close_reason if old is not None else "",
                position=n,
                asset=asset,
                description=description.strip() or asset.name,
                hsn=hsn,
                unit=unit,
                qty=line["qty"],
                rate=line["rate"],
                taxable=taxable,
                gst_rate=gst,
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                amount=taxable + tax,
                epcg_line=epcg,
            )
        )
    gone = [al for pk, al in old_lines.items() if pk not in kept]
    for al in gone:
        if bl := _live_bill_lines(al).first():
            errors.append(
                f"{al.asset.number} {al.asset.name} is on {_bill_name(bl.invoice)} and cannot "
                "be taken off; cancel or delete that bill first."
            )
    return rows, gone, errors


def store(o: PurchaseOrder, rows: list[PurchaseOrderAssetLine], gone) -> None:
    """Save the checked asset lines; lines already on the order keep their ids."""
    o.asset_lines.filter(pk__in=[al.pk for al in gone]).delete()
    for r in rows:
        r.order = o
        if r.pk is None:
            r.save(force_insert=True)
        else:
            r.save(force_update=True)


def to_bill(al: PurchaseOrderAssetLine) -> Decimal:
    """What a bill made from the order takes on this asset line."""
    return ZERO if al.closed_at else max(al.qty - al.billed_qty, ZERO)


def line_out(al: PurchaseOrderAssetLine) -> dict:
    from buying import epcg_licences

    return {
        "id": al.pk,
        "position": al.position,
        "asset": al.asset_id,
        "asset_number": al.asset.number,
        "asset_name": al.asset.name,
        "group_name": al.asset.group.name,
        "description": al.description,
        "hsn": al.hsn,
        "unit": al.unit_id,
        "unit_name": al.unit.short_name or al.unit.name,
        "qty": str(al.qty),
        "rate": str(al.rate),
        "taxable": str(al.taxable),
        "gst_rate": str(al.gst_rate),
        "cgst": str(al.cgst),
        "sgst": str(al.sgst),
        "igst": str(al.igst),
        "amount": str(al.amount),
        "billed_qty": str(al.billed_qty),
        "pending_qty": str(to_bill(al)),
        "epcg_line": al.epcg_line_id,
        "epcg_label": epcg_licences.label(al.epcg_line),
        "closed": bool(al.closed_at),
        "closed_at": al.closed_at,
        "closed_by_name": al.closed_by.display_name if al.closed_by else "",
        "close_reason": al.close_reason,
    }


def billed(inv: PurchaseInvoice, sign: int) -> list[PurchaseOrder]:
    """Submit (+1) or Cancel (-1) of a bill: the order asset lines it bills
    count it as billed. Answers the orders touched."""
    orders = {}
    for ln in inv.expense_lines.filter(order_asset_line__isnull=False):
        al = (
            PurchaseOrderAssetLine.objects.select_for_update()
            .select_related("order")
            .get(pk=ln.order_asset_line_id)
        )
        left = al.qty - al.billed_qty
        if sign > 0 and not al.closed_at and ln.qty > left:
            raise ValidationError(
                {
                    "lines": [
                        f"Line {ln.position}: bills {_plain(ln.qty)}, but only "
                        f"{_plain(max(left, ZERO))} of it is still to be billed on "
                        f"{al.order.number}."
                    ]
                }
            )
        al.billed_qty += sign * ln.qty
        al.save(update_fields=["billed_qty"])
        orders[al.order_id] = al.order
    return list(orders.values())


def order_line(company, supplier, asset, pk) -> PurchaseOrderAssetLine | None:
    """An open purchase order asset line of this supplier for this asset."""
    if asset is None:
        return None
    return (
        PurchaseOrderAssetLine.objects.filter(
            pk=pk,
            asset=asset,
            order__company=company,
            order__supplier=supplier,
            order__status__in=[PurchaseOrder.ORDERED, PurchaseOrder.PART_RECEIVED],
        )
        .select_related("order", "epcg_line")
        .first()
    )


def on_order(asset: FixedAsset) -> list[dict]:
    """The asset's open purchase orders still to be billed: shown in grey on
    its page, never counted as cost."""
    rows = (
        PurchaseOrderAssetLine.objects.filter(
            asset=asset,
            closed_at__isnull=True,
            order__status__in=[PurchaseOrder.ORDERED, PurchaseOrder.PART_RECEIVED],
        )
        .select_related("order__supplier")
        .order_by("order__order_date", "order_id", "position")
    )
    out = []
    for al in rows:
        left = to_bill(al)
        if left <= 0:
            continue
        out.append(
            {
                "order": al.order_id,
                "number": al.order.number,
                "date": al.order.order_date,
                "supplier": al.order.supplier.name,
                "what": al.description.splitlines()[0] if al.description else al.hsn,
                "currency": al.order.currency,
                "ordered": f"{_money(al.taxable * left / al.qty):.2f}",
            }
        )
    return out


class AssetLineCloseView(APIView):
    """POST {reason} closes an asset line whose rest will not be billed;
    POST {"reopen": true} opens it again (as Close Line on item lines)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int, line: int):
        from buying.api import SUBMIT, _check, _fresh, _order
        from buying.receipts import order_status

        _check(request, SUBMIT)
        o = _order(request, pk, lock=True)
        al = o.asset_lines.select_related("asset", "unit").filter(pk=line).first()
        if al is None:
            raise NotFound("No such line on this order.")
        if o.status not in (*PurchaseOrder.OPEN, PurchaseOrder.RECEIVED, PurchaseOrder.CLOSED):
            raise ValidationError({"detail": "Only a submitted order's lines can be closed."})
        name = f"{al.asset.number} {al.asset.name}"
        if request.data.get("reopen"):
            if not al.closed_at:
                raise ValidationError({"detail": "This line is not closed."})
            change = f"Line {al.position} {name} reopened"
            al.closed_at, al.closed_by, al.close_reason = None, None, ""
        else:
            if al.closed_at:
                raise ValidationError({"detail": "This line is already closed."})
            if al.billed_qty >= al.qty:
                raise ValidationError({"detail": "Nothing is pending on this line."})
            reason = str(request.data.get("reason", "")).strip()
            if not reason:
                raise ValidationError({"reason": ["Say why the rest will not come."]})
            if al.bill_lines.filter(invoice__status=PurchaseInvoice.DRAFT).exists():
                raise ValidationError(
                    {
                        "detail": "A draft purchase invoice has this line. Submit it or take "
                        "the line off it first."
                    }
                )
            unit = al.unit.short_name or al.unit.name
            change = (
                f"Line {al.position} {name} closed, {_plain(al.qty - al.billed_qty)} {unit} "
                f"not coming: {reason[:200]}"
            )
            al.closed_at, al.closed_by, al.close_reason = timezone.now(), request.user, reason[:200]
        al.save(update_fields=["closed_at", "closed_by", "close_reason"])
        order_status(o)
        AuditEntry.objects.create(
            user=request.user,
            user_name=request.user.display_name[:150],
            company=o.company,
            record_type="purchase_order",
            record_id=o.pk,
            record_name=str(o)[:200],
            action=AuditEntry.UPDATE,
            changes=[{"field": "line_closed", "label": "Line", "old": None, "new": change}],
        )
        return Response(_fresh(o))


def print_rows(o: dict) -> list[dict]:
    """The order's asset lines as print lines, after its items (preview 3):
    the description's first line as the name, the rest under it, and the
    HSN; the FA number is ours and does not print."""
    out = []
    for al in o.get("asset_lines") or []:
        first, _, rest = (al["description"] or al["asset_name"]).partition("\n")
        out.append({**al, "item_name": first, "item_number": "", "description": rest.strip()})
    return out
