"""Purchase bills without goods receipt (Sidharth, 2026-11-16, preview 82):
services, and goods not kept in stock. A purchase invoice of kind "direct",
numbered and listed with the purchase invoices.

Each line is an item (a service, or goods with "Maintain stock" off), booked to
the item's own "Expense Account" for the company (Masters > Items) or else its
item group's COGS/Expense ledger; or an expense ledger, booked to itself; or a
fixed asset (the machine itself, or its freight, erection and other costs),
booked straight to the asset's Asset Group ledger, which adds to the asset's
cost (Sidharth, 2026-12-07, mockups/fixed-assets/2; no Capital
Work-in-Progress, even while it is being installed). GST on an asset is
taken as input credit as usual.

Submit posts: Dr each line's ledger, Dr Input GST, Round Off, Cr the supplier,
with due dates from the credit term counted from the bill date. No stock moves.

A supplier whose ledger is in a foreign currency bills in it (an imported
machine, Sidharth 2026-12-07): its lines are fixed assets only, typed in that
currency with the bill's exchange rate, without GST (import IGST and duty are
paid on the bill of entry made from this bill, buying/bills_of_entry.py), and
the total is not rounded.
A reverse charge bill (buying/reverse_charge.py) credits the supplier without
GST and the GST to Output CGST / SGST / IGST (Reverse Charge).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit import recorder
from buying import (
    epcg_licences,
    expense_against,
    gst_input,
    landed_cost,
    order_advances,
    order_assets,
    reverse_charge,
    tds,
)
from buying.api import CREATE, SUBMIT, VIEW, _check, _company, _plain
from buying.invoices import (
    _due_rows,
    _fc,
    _first_error,
    _fresh,
    _gst,
    _invoice,
    _side,
    bill_clash,
    is_import,
    system_ledger,
)
from buying.models import (
    EpcgLicenceImport,
    PurchaseInvoice,
    PurchaseInvoiceDue,
    PurchaseInvoiceExpenseLine,
    PurchaseOrder,
    PurchaseOrderLine,
)
from core import attachments, numbering
from core.api import Signed
from core.items import gst_rate_on
from core.models import Branch, CreditTerm, Item, Ledger, Unit
from fixed_assets.models import FixedAsset
from posting import accounts, recost, service
from posting.service import GLLine, Voucher, money
from tenancy.context import tenant_atomic

KIND = "purchase_invoice"
ZERO = Decimal("0")
RUPEE = Decimal("1")


def _items():
    """Items a bill without goods receipt may carry: bought, and not kept in stock."""
    return Item.objects.filter(allow_purchase=True, maintain_stock=False, is_active=True)


def _expense_ledgers(company):
    return Ledger.objects.filter(
        company=company, group__nature="expense", party__isnull=True, is_active=True
    )


def _assets(company):
    """The assets a line may name: the company's own, not disabled."""
    return FixedAsset.objects.filter(company=company, is_active=True).select_related("group")


def _booked_to(
    company, item: Item | None, ledger: Ledger | None, asset: FixedAsset | None = None
) -> Ledger | None:
    """The ledger a line is booked to, or None when the item has no account yet
    (Submit then says what to set)."""
    if asset is not None:
        return asset.group
    if ledger is not None:
        return ledger
    if item is not None and item.maintain_stock:
        # Goods kept in stock billed before they came (2026-12-11).
        return accounts.system_ledger(company, accounts.BILLS_NOT_RECEIVED_GOODS)
    try:
        return accounts.expense_ledger(company, item)
    except ValidationError:
        return None


def line_out(ln: PurchaseInvoiceExpenseLine) -> dict:
    from buying.bill_only_notes import can_debit

    return {
        "id": ln.pk,
        # Goods not kept in stock take a debit note (2026-12-11); services do not.
        "debitable": can_debit(ln),
        "item": ln.item_id,
        "ledger": ln.ledger_id,
        "asset": ln.asset_id,
        "name": ln.label,
        "what": (
            (
                f"Stock cost · {ln.item.get_add_to_stock_display()}"
                if landed_cost.loads(ln.item)
                else "Service item"
                if ln.item.item_type == Item.SERVICE
                else "Goods to come"
                if ln.item.maintain_stock
                else "Item not kept in stock"
            )
            if ln.item_id
            else "Fixed asset"
            if ln.asset_id
            else "Ledger (expense)"
        ),
        "description": ln.description,
        "gst_not_eligible": gst_input.line_not_eligible(ln),
        "hsn": ln.hsn,
        "unit": ln.unit_id,
        "unit_name": (ln.unit.short_name or ln.unit.name) if ln.unit_id else "",
        "qty": _plain(ln.qty),
        "rate": _plain(ln.rate),
        "fc_rate": _plain(ln.fc_rate) if ln.fc_rate is not None else None,
        "fc_amount": ln.fc_amount,
        "taxable": ln.taxable,
        "gst_rate": _plain(ln.gst_rate),
        "cgst": ln.cgst,
        "sgst": ln.sgst,
        "igst": ln.igst,
        "amount": ln.amount,
        "booked_to": ln.booked_to_id,
        "booked_to_name": ln.booked_to.name if ln.booked_to_id else "",
        "order_line": ln.order_line_id,
        "order_asset_line": ln.order_asset_line_id,
        "order_number": (
            ln.order_line.order.number
            if ln.order_line_id
            else ln.order_asset_line.order.number
            if ln.order_asset_line_id
            else ""
        ),
        "epcg_line": ln.epcg_line_id,
        "epcg_label": epcg_licences.label(ln.epcg_line),
        "epcg_duty_saved": ln.epcg_duty_saved,
        "epcg_obligation": (
            money(ln.epcg_duty_saved * epcg_licences.TIMES * epcg_licences.INDIAN_SHARE)
            if ln.epcg_line_id and ln.epcg_duty_saved is not None
            else None
        ),
    }


def lines_of(inv: PurchaseInvoice) -> list[dict]:
    return [
        line_out(ln)
        for ln in inv.expense_lines.select_related(
            "item",
            "ledger",
            "asset",
            "unit",
            "booked_to",
            "epcg_line__licence",
            "order_line__order",
            "order_asset_line__order",
        )
    ]


class LineSerializer(serializers.Serializer):
    item = serializers.IntegerField(required=False, allow_null=True)
    ledger = serializers.IntegerField(required=False, allow_null=True)
    asset = serializers.IntegerField(required=False, allow_null=True)
    description = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default=""
    )
    hsn = serializers.CharField(max_length=8, required=False, allow_blank=True, default="")
    unit = serializers.IntegerField(required=False, allow_null=True)
    qty = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0"))
    rate = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0"))
    gst_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("100")
    )
    # An Indian machine bought under an EPCG licence (epcg preview 5): the
    # licence S.No and the notional customs duty saved.
    epcg_line = serializers.IntegerField(required=False, allow_null=True)
    epcg_duty_saved = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True
    )
    # The purchase order line of goods never received that this line bills.
    order_line = serializers.IntegerField(required=False, allow_null=True)
    # Or the purchase order's fixed asset line it bills (2026-12-24).
    order_asset_line = serializers.IntegerField(required=False, allow_null=True)


class BillSerializer(serializers.Serializer):
    supplier = serializers.IntegerField()
    branch = serializers.IntegerField()
    bill_no = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    bill_date = serializers.DateField(required=False, allow_null=True)
    posting_date = serializers.DateField(required=False, allow_null=True)
    credit_term = serializers.IntegerField(required=False, allow_null=True)
    bill_total = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, allow_null=True
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    # A bill in the supplier's foreign currency: rupees per unit of it.
    exchange_rate = serializers.DecimalField(
        max_digits=18, decimal_places=9, min_value=Decimal("0"), required=False, allow_null=True
    )
    lines = LineSerializer(many=True, required=False, default=list)
    # Empty: as the items and supplier say (buying/reverse_charge.py).
    reverse_charge = serializers.BooleanField(required=False, allow_null=True, default=None)
    reverse_charge_reason = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default=""
    )
    rcm_input_credit = serializers.BooleanField(required=False, allow_null=True, default=None)
    submit = serializers.BooleanField(required=False, default=False)
    # "Expense Against" (buying/expense_against.py); left out = unchanged.
    against = expense_against.AgainstSerializer(many=True, required=False)


def _save(inv: PurchaseInvoice, data: dict) -> None:
    company = inv.company
    supplier = (
        Ledger.objects.filter(
            pk=data["supplier"], company=company, party_side="supplier", party__isnull=False
        )
        .select_related("party")
        .first()
    )
    if supplier is None:
        raise ValidationError({"supplier": ["Pick a supplier of this company."]})
    branch = Branch.objects.filter(pk=data["branch"], company=company).first()
    if branch is None:
        raise ValidationError({"branch": ["Pick a branch of this company."]})
    term = None
    if data.get("credit_term"):
        term = CreditTerm.objects.filter(pk=data["credit_term"]).first()
        if term is None:
            raise ValidationError({"credit_term": ["Pick a credit term from the list."]})
    party = supplier.party
    overseas = party is not None and party.gst_type == party.OVERSEAS
    currency = supplier.currency.code if supplier.currency_id else "INR"
    foreign = currency != "INR"
    # A service from abroad is an import: IGST.
    interstate = overseas or bool(
        party and party.state_code and party.state_code != branch.state_code
    )

    rows, errors, epcg_checks = [], [], []
    for n, line in enumerate(data.get("lines") or [], start=1):
        item = ledger = asset = unit = None
        if foreign and (line.get("item") or line.get("ledger")):
            errors.append(
                f"Line {n}: a bill in {currency} takes fixed assets only (an imported "
                "machine). Imported goods kept in stock are billed against their goods receipt."
            )
            continue
        if line.get("asset"):
            asset = _assets(company).filter(pk=line["asset"]).first()
            if asset is None:
                errors.append(f"Line {n}: pick a fixed asset of this company that is not disabled.")
                continue
        elif line.get("item"):
            item = _items().filter(pk=line["item"]).first()
            if item is None and line.get("order_line"):
                # Goods kept in stock, billed from their order before they come
                # (Sidharth, 2026-12-11, preview service-po/3).
                item = Item.objects.filter(
                    pk=line["item"], maintain_stock=True, item_type=Item.GOODS
                ).first()
            if item is None:
                errors.append(
                    f"Line {n}: pick a service or an item not kept in stock. Items kept in "
                    "stock are billed against their goods receipt."
                )
                continue
        elif line.get("ledger"):
            ledger = _expense_ledgers(company).filter(pk=line["ledger"]).first()
            if ledger is None:
                errors.append(f"Line {n}: pick an expense ledger of this company.")
                continue
        else:
            continue  # an empty row
        if line.get("unit"):
            unit = Unit.objects.filter(pk=line["unit"]).first()
        elif item is not None:
            unit = item.purchase_unit or item.stock_unit
        if line["qty"] <= 0:
            errors.append(f"Line {n}: give the quantity.")
            continue
        epcg = None
        if line.get("epcg_line"):
            epcg = (
                EpcgLicenceImport.objects.select_related("licence", "unit")
                .filter(pk=line["epcg_line"])
                .first()
            )
            if asset is None or foreign:
                errors.append(
                    f"Line {n}: only an Indian machine (a fixed asset line) is bought under "
                    "an EPCG licence here; an imported one goes on its bill of entry."
                )
                continue
            if epcg is None:
                errors.append(f"Line {n}: pick an EPCG licence S.No from the list.")
                continue
            # The duty saved may follow later on a draft made from a purchase
            # order (2026-12-24); Submit asks for it.
            # Checked against the licence once the bill date is known (below).
            epcg_checks.append((n, epcg, line["qty"]))
        order_line = None
        if line.get("order_line"):
            order_line = _order_line(company, supplier, item, line["order_line"])
            if order_line is None:
                errors.append(
                    f"Line {n}: the purchase order line is not one of this supplier's open "
                    "orders for this item."
                )
                continue
        order_asset_line = None
        if line.get("order_asset_line"):
            order_asset_line = order_assets.order_line(
                company, supplier, asset, line["order_asset_line"]
            )
            if order_asset_line is None:
                errors.append(
                    f"Line {n}: the purchase order line is not one of this supplier's open "
                    "orders for this fixed asset."
                )
                continue
        taxable = money(line["qty"] * line["rate"])
        cgst, sgst, igst = _gst(taxable, line["gst_rate"], interstate)
        if foreign:  # no GST: IGST is paid at customs
            cgst = sgst = igst = ZERO
        rows.append(
            PurchaseInvoiceExpenseLine(
                position=len(rows) + 1,
                item=item,
                ledger=ledger,
                asset=asset,
                description=line.get("description", "").strip(),
                hsn=item.hsn if item else line.get("hsn", "").strip(),
                unit=unit,
                qty=line["qty"],
                rate=line["rate"],
                taxable=taxable,
                gst_rate=ZERO if foreign else line["gst_rate"],
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                amount=taxable + cgst + sgst + igst,
                booked_to=_booked_to(company, item, ledger, asset),
                epcg_line=epcg,
                epcg_duty_saved=line.get("epcg_duty_saved") if epcg else None,
                order_line=order_line,
                order_asset_line=order_asset_line,
            )
        )
    for n, epcg, qty in epcg_checks:
        if why := epcg_licences.check_line(
            company, epcg, data.get("bill_date"), qty, but_bill=inv.pk
        ):
            errors.append(f"Line {n}: {why}")
    if errors:
        raise ValidationError({"lines": errors})
    ahead = [r for r in rows if r.item is not None and r.item.maintain_stock]
    if ahead and foreign:
        raise ValidationError({"lines": ["Imported goods are billed with their goods."]})
    items = [r.item for r in rows]
    suggested, _why = reverse_charge.suggested(items, party)
    choice = data.get("reverse_charge")
    rcm = suggested if choice is None else choice
    if foreign:  # goods imported: no reverse charge, IGST is paid at customs
        rcm = False
    inv.reverse_charge = rcm
    inv.reverse_charge_reason = (
        data.get("reverse_charge_reason", "").strip() if rcm != suggested and not foreign else ""
    )
    credit = data.get("rcm_input_credit")
    inv.rcm_input_credit = reverse_charge.input_credit(items) if credit is None else credit
    if rcm and ahead:
        raise ValidationError(
            {"reverse_charge": ["Goods billed before they come can't be on reverse charge."]}
        )
    if rcm:  # the supplier charges no GST: it is ours to pay
        for r in rows:
            r.amount = r.taxable

    inv.kind = PurchaseInvoice.DIRECT
    inv.supplier, inv.branch, inv.credit_term = supplier, branch, term
    inv.bill_no = data.get("bill_no", "").strip()
    inv.bill_date = data.get("bill_date")
    inv.posting_date = data.get("posting_date") or inv.bill_date
    inv.bill_total = data.get("bill_total")
    inv.currency = currency
    inv.exchange_rate = data.get("exchange_rate") if foreign else None
    inv.fc_bill_total, inv.fc_total = None, ZERO
    if foreign:
        _in_rupees(inv, rows)
    bill_clash(inv, drafts=True)
    inv.notes = data.get("notes", "").strip()
    inv.interstate = interstate
    inv.taxable_total = sum((r.taxable for r in rows), ZERO)
    inv.cgst_total = sum((r.cgst for r in rows), ZERO)
    inv.sgst_total = sum((r.sgst for r in rows), ZERO)
    inv.igst_total = sum((r.igst for r in rows), ZERO)
    exact = inv.taxable_total
    if not rcm:
        exact += inv.cgst_total + inv.sgst_total + inv.igst_total
    # The supplier's own rounding wins when it is within a rupee of ours.
    if inv.bill_total is not None and abs(inv.bill_total - exact) < RUPEE:
        inv.total = inv.bill_total
    else:
        inv.total = exact.quantize(RUPEE, rounding=ROUND_HALF_UP)
    inv.round_off = inv.total - exact
    if foreign:  # rupees at the bill's rate, as typed: no rounding to the rupee
        inv.total, inv.round_off = exact, ZERO
    inv.save()
    inv.expense_lines.all().delete()
    for r in rows:
        r.invoice = inv
    PurchaseInvoiceExpenseLine.objects.bulk_create(rows)
    tds.refresh(inv)


def _order_line(company, supplier, item, pk) -> PurchaseOrderLine | None:
    """An open purchase order line of this supplier for this item: billed only
    (a service, or goods kept out of stock), or goods kept in stock billed
    before they come."""
    if item is None:
        return None
    return (
        PurchaseOrderLine.objects.filter(
            pk=pk,
            item=item,
            order__company=company,
            order__supplier=supplier,
            order__status__in=[PurchaseOrder.ORDERED, PurchaseOrder.PART_RECEIVED],
        )
        .select_related("order")
        .first()
    )


def billed_from_orders(inv: PurchaseInvoice, sign: int) -> None:
    """Submit (+1) or Cancel (-1): the purchase order lines billed from count
    it. "Bill Only" lines count as received; goods kept in stock count as
    billed ahead, to be received on a goods receipt (2026-12-11)."""
    from buying.not_received import ahead_left, bill_only
    from buying.receipts import order_status

    orders = {}
    rows = inv.expense_lines.filter(order_line__isnull=False).select_related(
        "order_line__order", "item"
    )
    for ln in rows:
        ol = (
            PurchaseOrderLine.objects.select_for_update()
            .select_related("order", "item")
            .get(pk=ln.order_line_id)
        )
        if bill_only(ol.item):
            left = ol.qty - ol.received_qty
        else:
            left = ahead_left(ol)
            if sign < 0 and ln.received_qty:
                raise ValidationError(
                    {
                        "detail": f"{ln.item.name} of this bill is received already; cancel "
                        "that goods receipt first."
                    }
                )
        if sign > 0 and not ol.closed_at and ln.qty > left:
            raise ValidationError(
                {
                    "lines": [
                        f"Line {ln.position}: bills {_plain(ln.qty)}, but only "
                        f"{_plain(max(left, ZERO))} of it is still to be "
                        f"billed on {ol.order.number}."
                    ]
                }
            )
        if bill_only(ol.item):
            ol.received_qty += sign * ln.qty
            ol.save(update_fields=["received_qty"])
        else:
            ol.billed_ahead += sign * ln.qty
            ol.save(update_fields=["billed_ahead"])
        orders[ol.order_id] = ol.order
    # Fixed assets bought on the order (buying/order_assets.py, 2026-12-24).
    for o in order_assets.billed(inv, sign):
        orders[o.pk] = o
    for o in orders.values():
        order_status(o)


def _in_rupees(inv: PurchaseInvoice, rows: list[PurchaseInvoiceExpenseLine]) -> None:
    """A bill in a foreign currency: what was typed in it becomes the fc_
    fields, and the rupee fields are those at the exchange rate; the paise lost
    turning each line into rupees go to the last line."""
    rate = inv.exchange_rate
    fc_total = ZERO
    for r in rows:
        r.fc_rate, r.fc_amount = r.rate, r.taxable
        fc_total += r.fc_amount
    inv.fc_total = fc_total
    inv.fc_bill_total, inv.bill_total = inv.bill_total, None
    if not rate:
        for r in rows:
            r.taxable = r.amount = r.rate = ZERO
        return
    if inv.fc_bill_total is not None:
        inv.bill_total = _fc(inv.fc_bill_total, rate)
    for r in rows:
        r.rate = (r.fc_rate * rate).quantize(Decimal("0.000001"))
        r.taxable = r.amount = _fc(r.fc_amount, rate)
    if rows:
        gap = _fc(fc_total, rate) - sum((r.taxable for r in rows), ZERO)
        rows[-1].taxable += gap
        rows[-1].amount += gap


def _line_ledger(company, ln: PurchaseInvoiceExpenseLine) -> Ledger:
    if ln.asset_id:
        return ln.asset.group
    if ln.item_id and ln.item.maintain_stock:
        # Billed before the goods came: cleared by their goods receipt (2026-12-11).
        return accounts.system_ledger(company, accounts.BILLS_NOT_RECEIVED_GOODS)
    return ln.ledger or accounts.expense_ledger(company, ln.item)


def plan(inv: PurchaseInvoice, preview: bool = False, effect=None) -> list[GLLine]:
    """The bill's GL lines. Freight/CHA lines that go into stock cost
    (buying/landed_cost.py) are followed to the goods into `effect` (a
    posting.recost.Effect; a fresh one when not given) and booked as it says."""
    company = inv.company
    gl: list[GLLine] = []
    if effect is None:
        effect = recost.Effect()
    landed_cost.follow(inv, effect, save=not preview)
    # Reverse charge GST that cannot be claimed back is a cost of each line.
    cost_gst = inv.reverse_charge and not inv.rcm_input_credit
    # GST on goods billed before they came is held until they are received
    # (CGST sec 16(2)(b); Sidharth, 2026-12-11, preview service-po/3); for an
    # item not eligible for GST input it then goes into the goods' cost.
    held = ZERO
    # GST of lines whose item is not eligible for GST input: onto the line
    # (Sidharth, 2026-12-24, preview gst-not-eligible/2).
    blocked = {"cgst": ZERO, "sgst": ZERO, "igst": ZERO}
    for ln in inv.expense_lines.select_related("item", "ledger", "asset__group"):
        if ln.item_id and ln.item.maintain_stock:
            held += ln.cgst + ln.sgst + ln.igst
        led = (
            system_ledger(company, accounts.BILLS_NOT_RECEIVED_GOODS, preview)
            if ln.item_id and ln.item.maintain_stock
            else _line_ledger(company, ln)
        )
        name = ln.label if (ln.item_id or ln.asset_id) else ""
        why = " · ".join(x for x in (name, ln.description) if x)
        line_gst = ln.cgst + ln.sgst + ln.igst
        not_eligible = (
            gst_input.line_not_eligible(ln)
            and not cost_gst
            and not (ln.item_id and ln.item.maintain_stock)
        )
        if not_eligible:
            for f in blocked:
                blocked[f] += getattr(ln, f)
            if line_gst:
                why = " · ".join(x for x in (why, f"GST not eligible {line_gst}") if x)
        debit = ln.taxable + (line_gst if cost_gst or not_eligible else ZERO)
        if landed_cost.loads(ln.item):
            # Its value before GST went into the goods' cost (`effect`, below).
            debit -= ln.taxable
            if not debit:
                continue
            led = ln.ledger or accounts.expense_ledger(company, ln.item)
        gl.append(GLLine(led, debit=debit, remarks=why))
    gl += effect.lines()
    if not cost_gst:
        why = "Reverse charge: input credit" if inv.reverse_charge else ""
        ahead = [
            ln
            for ln in inv.expense_lines.select_related("item")
            if ln.item_id and ln.item.maintain_stock
        ]
        for code, value, field in (
            (accounts.INPUT_CGST, inv.cgst_total, "cgst"),
            (accounts.INPUT_SGST, inv.sgst_total, "sgst"),
            (accounts.INPUT_IGST, inv.igst_total, "igst"),
        ):
            value -= sum((getattr(ln, field) for ln in ahead), ZERO) + blocked[field]
            if value:
                gl.append(GLLine(system_ledger(company, code, preview), debit=value, remarks=why))
        if held:
            gl.append(
                GLLine(
                    system_ledger(company, accounts.GST_GOODS_NOT_RECEIVED, preview),
                    debit=held,
                    remarks="Claimed when the goods are received",
                )
            )
    if inv.reverse_charge:
        for code, value in (
            (accounts.RCM_CGST, inv.cgst_total),
            (accounts.RCM_SGST, inv.sgst_total),
            (accounts.RCM_IGST, inv.igst_total),
        ):
            if value:
                gl.append(
                    GLLine(
                        system_ledger(company, code, preview),
                        credit=value,
                        remarks=f"Reverse charge on bill {inv.bill_no}".strip(),
                    )
                )
    if inv.round_off:
        gl.append(_side(system_ledger(company, accounts.ROUND_OFF, preview), inv.round_off, ""))
    gl += tds.bill_lines(inv, preview)
    gl.append(tds.supplier_line(inv, f"Bill {inv.bill_no}".strip()))
    gl += order_advances.gl_lines(inv, preview)  # a foreign advance's exchange difference
    return gl


def entries(inv: PurchaseInvoice) -> list[dict]:
    if not inv.expense_lines.exists():
        return []
    try:
        gl = plan(inv, preview=True)
    except ValidationError as exc:
        return [{"ledger": "", "why": _first_error(exc), "debit": "", "credit": ""}]
    return [
        {"ledger": g.ledger.name, "why": g.remarks, "debit": g.debit, "credit": g.credit}
        for g in gl
    ]


def submit(inv: PurchaseInvoice, user) -> None:
    attachments.require_file(inv, KIND)
    errors = {}
    if not inv.bill_no:
        errors["bill_no"] = ["Give the supplier's invoice number."]
    if inv.bill_date is None:
        errors["bill_date"] = ["Give the supplier's invoice date."]
    if is_import(inv) and not inv.exchange_rate:
        errors["exchange_rate"] = [f"Give the exchange rate: rupees per {inv.currency}."]
    if (inv.fc_bill_total if is_import(inv) else inv.bill_total) is None:
        errors["bill_total"] = ["Type the grand total printed on the supplier's bill."]
    lines = list(inv.expense_lines.select_related("item", "ledger", "asset__group"))
    if not lines:
        errors["lines"] = ["Add what is billed."]
    suggested, _why = reverse_charge.suggested([ln.item for ln in lines], inv.supplier.party)
    if inv.reverse_charge != suggested and not inv.reverse_charge_reason and not is_import(inv):
        errors["reverse_charge_reason"] = [
            "Say why this bill is "
            + ("" if inv.reverse_charge else "not ")
            + "under reverse charge, against what its items and supplier say."
        ]
    if errors:
        raise ValidationError(errors)
    if is_import(inv) and inv.fc_bill_total != inv.fc_total:
        raise ValidationError(
            {
                "bill_total": [
                    f"Our total {inv.currency} {inv.fc_total} does not match the supplier's "
                    f"bill total {inv.currency} {inv.fc_bill_total}. Check the rates and "
                    "quantities."
                ]
            }
        )
    if not is_import(inv) and inv.bill_total != inv.total:
        raise ValidationError(
            {
                "bill_total": [
                    f"Our total {inv.total} does not match the supplier's bill total "
                    f"{inv.bill_total}. Check the rates, quantities and GST."
                ]
            }
        )
    bill_clash(inv)
    # Indian machines under EPCG: together they fit what the licence has left.
    epcg = [ln for ln in inv.expense_lines.select_related("epcg_line__licence", "epcg_line__unit")
            if ln.epcg_line_id]  # fmt: skip
    epcg_licences.lock({ln.epcg_line_id for ln in epcg})
    taking: dict = {}
    for ln in epcg:
        if not ln.epcg_duty_saved:
            raise ValidationError(
                {
                    "lines": [
                        f"Line {ln.position}: type the duty saved under the EPCG licence, as "
                        "on the invalidation letter."
                    ]
                }
            )
        taking[ln.epcg_line_id] = taking.get(ln.epcg_line_id, ZERO) + ln.qty
        if why := epcg_licences.check_line(
            inv.company, ln.epcg_line, inv.bill_date, taking[ln.epcg_line_id], but_bill=inv.pk
        ):
            raise ValidationError({"lines": [f"Line {ln.position}: {why}"]})
    # Fix where each line is booked, as posted.
    for ln in lines:
        if ln.asset_id and not ln.asset.is_active:
            raise ValidationError(
                {"lines": [f"Line {ln.position}: {ln.asset.number} is disabled."]}
            )
        ln.booked_to = (
            landed_cost.booked_to(inv) if landed_cost.loads(ln.item) else None
        ) or _line_ledger(inv.company, ln)
        ln.save(update_fields=["booked_to"])
    inv.number = numbering.next_document_number(
        inv.company, KIND, inv.posting_date, inv.branch, doc=inv
    )
    if inv.reverse_charge and reverse_charge.needs_self_invoice(inv.supplier.party):
        inv.self_invoice_no = numbering.next_document_number(
            inv.company, "self_invoice", inv.posting_date, inv.branch, doc=inv
        )
    else:
        inv.self_invoice_no = ""
    inv.save(update_fields=["number", "posting_date", "self_invoice_no"])
    tds.refresh(inv)
    order_advances.fix(inv)  # advances against the bill's purchase orders
    voucher = Voucher(inv.company, inv.branch, inv.posting_date, KIND, inv.pk, inv.number, user)
    effect = recost.Effect()
    service.post(voucher, gl=plan(inv, effect=effect), revalue=effect.revalue)
    recost.finish(KIND, inv.pk, effect)
    billed_from_orders(inv, +1)
    inv.dues.all().delete()
    PurchaseInvoiceDue.objects.bulk_create(
        [
            PurchaseInvoiceDue(invoice=inv, position=n, due_date=d["due_date"], amount=d["amount"])
            for n, d in enumerate(_due_rows(inv), start=1)
        ]
    )
    inv.status = PurchaseInvoice.SUBMITTED
    inv.submitted_at = timezone.now()
    inv.submitted_by = user
    inv.save()


# Views -----------------------------------------------------------------------


def _apply(request, inv: PurchaseInvoice):
    serializer = BillSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = dict(serializer.validated_data)
    _save(inv, data)
    order_advances.take_choices(inv, request.data)
    if "against" in data:
        expense_against.set_rows(inv, [dict(r) for r in data["against"]])
        recorder.touch(inv)
    else:
        expense_against.check(inv)
    if data.get("submit"):
        _check(request, SUBMIT)
        if refused := attachments.refuse_submit(inv, KIND):
            return refused
        submit(inv, request.user)
    return None


class BillListView(APIView):
    """POST makes a draft bill without goods receipt (or, with "submit": true,
    submits it). They are listed with the purchase invoices."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        inv = PurchaseInvoice(company=company, created_by=request.user)
        if refused := _apply(request, inv):
            return refused
        return Response(_fresh(inv), status=status.HTTP_201_CREATED)


class BillDetailView(APIView):
    """PATCH a draft; GET it through purchase-invoices/<pk>/."""

    permission_classes = [Signed]

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        inv = _invoice(request, pk, lock=True)
        if inv.kind != PurchaseInvoice.DIRECT:
            raise ValidationError({"detail": "This is not a bill without goods receipt."})
        if inv.status != PurchaseInvoice.DRAFT:
            raise ValidationError(
                {"detail": "A submitted bill cannot be changed. Cancel it and make a new one."}
            )
        if refused := _apply(request, inv):
            return refused
        return Response(_fresh(inv))


class BillSetupView(APIView):
    """GET: the items and expense ledgers a line may pick, with GST rates today
    and where each item is booked in this company."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        today = timezone.localdate()
        items = []
        for i in _items().select_related("purchase_unit", "stock_unit").order_by("name"):
            unit = i.purchase_unit or i.stock_unit
            booked = _booked_to(company, i, None)
            rate = gst_rate_on(i, today)
            items.append(
                {
                    "id": i.pk,
                    "name": i.name,
                    "service": i.item_type == Item.SERVICE,
                    "gst_not_eligible": i.gst_not_eligible,
                    "hsn": i.hsn,
                    "unit": unit.pk,
                    "unit_name": unit.short_name or unit.name,
                    "gst_rate": _plain(rate) if rate is not None else None,
                    "booked_to_name": booked.name if booked else "",
                    "reverse_charge": i.get_reverse_charge_display() if i.reverse_charge else "",
                    # Freight/CHA into the goods' cost (2026-12-12): "By Value" etc., or "".
                    "stock_cost": i.get_add_to_stock_display() if landed_cost.loads(i) else "",
                }
            )
        ledgers = [
            {"id": led.pk, "name": led.name} for led in _expense_ledgers(company).order_by("name")
        ]
        units = [
            {"id": u.pk, "name": u.short_name or u.name}
            for u in Unit.objects.filter(is_active=True).order_by("name")
        ]
        assets = [
            {"id": a.pk, "name": f"{a.number} {a.name}", "booked_to_name": a.group.name}
            for a in _assets(company).order_by("number")
        ]
        return Response({"items": items, "ledgers": ledgers, "units": units, "assets": assets})


class ReverseChargeView(APIView):
    """GET ?supplier=<ledger>&items=1,2: whether a bill of these items from this
    supplier is under reverse charge, why, and whether its input credit can be
    claimed; the bill form asks as lines are picked."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        supplier = (
            Ledger.objects.filter(pk=request.GET.get("supplier") or 0, company=company)
            .select_related("party")
            .first()
        )
        party = supplier.party if supplier else None
        ids = [int(x) for x in request.GET.get("items", "").split(",") if x.strip().isdigit()]
        found = {i.pk: i for i in Item.objects.filter(pk__in=ids)}
        items: list[Item | None] = [found[i] for i in ids if i in found]
        if request.GET.get("ledgers"):
            items.append(None)
        yes, why = reverse_charge.suggested(items, party)
        return Response(
            {
                "reverse_charge": yes,
                "why": why,
                "input_credit": reverse_charge.input_credit(items),
                "overseas": party is not None and party.gst_type == party.OVERSEAS,
            }
        )
