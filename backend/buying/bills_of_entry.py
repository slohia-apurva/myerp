"""Bills of entry (Entry > Purchase > Bill of Entry; Sidharth, 2026-12-03/04,
previews mockups/bill-of-entry/1-2): the customs bill of entry for imported
goods, made from a goods receipt in a foreign currency.

Draft   the bill of entry's number, date, port, customs exchange rate and who
        paid the duty (us by ICEGATE challan, or our CHA); one line per
        receipt line cleared, with the assessable value in rupees (starting at
        the value at the customs rate), BCD %, SWS (10% of BCD), other duty
        (anti-dumping, safeguard, cess) and IGST % on assessable + duties. The
        amounts can be corrected to the paise as assessed.
Submit  gives the number (series "bill_of_entry"); posts (voucher
        "bill_of_entry"): Dr the item's stock ledger for the duty on what of
        the receipt is still on hand (its lots are revalued), Dr "Purchase
        Price Difference" for the duty on what is used; Dr "Input IGST"; Cr
        "Customs Duty Payable" (we pay) or the CHA's ledger. No stock moves.
Cancel  reverses it (refused once the revalued stock has been used since).

A receipt line may be cleared over several bills of entry; together they
never clear more than was received.

Bonded warehouse (Sidharth, 2026-12-04, mockups/bonded-warehouse/1-3): goods
received into the store's "In Customs Bond" place (stock.transfers.bond_place)
go on an Into-Bond bill of entry (the bonded warehouse, the customs rate that
fixes the assessable value, when the warehousing period ends; no duty, posts
nothing). Each Ex-Bond bill of entry, made from it, clears part of the goods:
its share of the assessable value (the last takes what is left), duty at the
rates of its own date, and a bin to go to. Submit moves the goods out of bond
(voucher "bill_of_entry_out") into the bin at their value plus the duty
(voucher "bill_of_entry", with Dr stock for the duty, Dr Input IGST, Cr
Customs Duty Payable or the CHA). Home consumption clears only what was not
put into bond. A bell rings 30 days before the period ends with goods still
in bond. Who may do what: the purchase rights.

Imported fixed asset (Sidharth, 2026-12-07, mockups/fixed-assets/2): a machine
comes with no goods receipt. Its bill of entry (home consumption) is made from
the import bill in the supplier's currency (buying/direct_bills.py), one line
per fixed asset line of the bill. Submit posts the duty (BCD, SWS, other) to
the asset's Asset Group ledger, adding to its cost, with Dr "Input IGST" and
Cr "Customs Duty Payable" or the CHA, as for goods.

Under an EPCG licence (preview mockups/epcg-licence/5): a fixed asset line
picks "EPCG Licence · S.No"; no duty is paid on it, the duty worked out from
the typed rates (BCD, SWS, IGST) is shown as saved and goes on the licence
(buying/epcg_licences.py), with 6 times it as export obligation."""

from __future__ import annotations

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import advance_licences, epcg_licences, gst_input
from buying.api import CANCEL, CREATE, SUBMIT, VIEW, _check, _company, _plain
from buying.invoices import rate_split
from buying.models import (
    AdvanceLicenceImport,
    BillOfEntry,
    BillOfEntryLine,
    EpcgLicenceImport,
    GoodsReceipt,
    GoodsReceiptLine,
    GoodsReceiptPutaway,
    PurchaseInvoice,
    PurchaseInvoiceExpenseLine,
)
from core import attachments, numbering, paging
from core.api import Signed
from core.companies import visible_companies
from core.models import Ledger, WarehouseLocation
from posting import accounts, recost, service
from posting import api as posting_api
from posting.models import StockMove
from posting.service import GLLine, StockLine, Voucher, money
from stock.transfers import BOND, HELD, _factor, bond_place, valued
from tenancy.context import tenant_atomic

KIND = "bill_of_entry"  # the voucher type, the attachments' record type and the series
KIND_OUT = "bill_of_entry_out"  # an ex-bond bill's goods leaving the In Customs Bond place
ZERO = Decimal("0")
SWS_SHARE = Decimal("0.10")  # Social Welfare Surcharge: 10% of BCD
BOND_NOTICE_DAYS = 30  # the bell before the warehousing period ends
HOME, INTO, EX = BillOfEntry.HOME, BillOfEntry.INTO_BOND, BillOfEntry.EX_BOND


def _text(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _text(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_text(v) for v in value]
    return value


def licence_label(licence_line) -> str:
    if licence_line is None:
        return ""
    return f"{licence_line.licence.number} · S.No {licence_line.serial} {licence_line.description}"


def cleared(rl: GoodsReceiptLine, but: BillOfEntry | None = None, kind: str = HOME) -> Decimal:
    """What of a receipt line submitted bills of entry of this type (and
    drafts other than `but`, so two drafts never clear the same goods)
    already cleared."""
    rows = BillOfEntryLine.objects.filter(receipt_line=rl, entry__boe_type=kind).exclude(
        entry__status=BillOfEntry.CANCELLED
    )
    if but is not None and but.pk:
        rows = rows.exclude(entry=but)
    return rows.aggregate(n=Sum("qty"))["n"] or ZERO


def bill_cleared(bl: PurchaseInvoiceExpenseLine, but: BillOfEntry | None = None) -> Decimal:
    """What of an import bill's fixed asset line bills of entry (submitted,
    and drafts other than `but`) already cleared."""
    rows = BillOfEntryLine.objects.filter(bill_line=bl).exclude(entry__status=BillOfEntry.CANCELLED)
    if but is not None and but.pk:
        rows = rows.exclude(entry=but)
    return rows.aggregate(n=Sum("qty"))["n"] or ZERO


def bill_to_clear(bl: PurchaseInvoiceExpenseLine, but: BillOfEntry | None = None) -> Decimal:
    return max(bl.qty - bill_cleared(bl, but), ZERO)


def _bill_lines():
    """Fixed asset lines of submitted import bills (no goods receipt)."""
    return (
        PurchaseInvoiceExpenseLine.objects.select_related("invoice", "asset__group", "unit")
        .filter(
            invoice__kind=PurchaseInvoice.DIRECT,
            invoice__status=PurchaseInvoice.SUBMITTED,
            asset__isnull=False,
        )
        .exclude(invoice__currency="INR")
    )


def year_on(day):
    """The last day of the year from `day` (18-04-2026 gives 17-04-2027)."""
    try:
        then = day.replace(year=day.year + 1)
    except ValueError:  # 29 February
        then = day.replace(year=day.year + 1, month=3, day=1)
    return then - timedelta(days=1)


def bonded(rl: GoodsReceiptLine) -> Decimal:
    """What of a receipt line was put into the In Customs Bond place."""
    found = GoodsReceiptPutaway.objects.filter(line=rl, location__purpose=BOND)
    return found.aggregate(n=Sum("qty"))["n"] or ZERO


def to_clear(rl: GoodsReceiptLine, but: BillOfEntry | None = None, kind: str = HOME) -> Decimal:
    """Home consumption clears what was not put into bond; an into-bond bill
    what was."""
    if kind == INTO:
        return max(bonded(rl) - cleared(rl, but, INTO), ZERO)
    return max(rl.accepted_qty - bonded(rl) - cleared(rl, but, HOME), ZERO)


def taken_out(src: BillOfEntryLine, but: BillOfEntry | None = None) -> dict:
    """What ex-bond bills (submitted, and drafts other than `but`) took of an
    into-bond line: qty, assessable value and value in its currency."""
    rows = src.ex_lines.exclude(entry__status=BillOfEntry.CANCELLED)
    if but is not None and but.pk:
        rows = rows.exclude(entry=but)
    got = rows.aggregate(q=Sum("qty"), a=Sum("assessable"), f=Sum("fc_value"))
    return {k: got[k] or ZERO for k in "qaf"}


def in_bond(src: BillOfEntryLine, but: BillOfEntry | None = None) -> Decimal:
    return max(src.qty - taken_out(src, but)["q"], ZERO)


def share(src: BillOfEntryLine, qty: Decimal, but: BillOfEntry | None = None):
    """(assessable ₹, value in currency) of `qty` of an into-bond line: its
    share, or all that is left when it takes the rest, so the paise add up."""
    took = taken_out(src, but)
    if qty >= src.qty - took["q"]:
        return src.assessable - took["a"], src.fc_value - took["f"]
    return money(src.assessable * qty / src.qty), money(src.fc_value * qty / src.qty)


def _fc_rate(rl: GoodsReceiptLine) -> Decimal:
    ol = rl.order_line
    return ol.taxable / ol.qty if ol.qty else ZERO


# Reading ---------------------------------------------------------------------


def _entries(company):
    return BillOfEntry.objects.filter(company=company).select_related(
        "company", "branch", "supplier", "cha", "created_by", "submitted_by", "into_bond"
    )


def _left(e: BillOfEntry, ln: BillOfEntryLine) -> Decimal:
    """What the line may still take: to clear (home, into-bond) or in bond (ex-bond)."""
    if e.boe_type == EX:
        return in_bond(ln.source, e) if ln.source_id else ZERO
    if ln.bill_line_id:
        return bill_to_clear(ln.bill_line, e)
    return to_clear(ln.receipt_line, e, e.boe_type)


def _unit(unit) -> str:
    return (unit.short_name or unit.name) if unit else ""


def _asset_line_out(e: BillOfEntry, ln: BillOfEntryLine) -> dict:
    """A fixed asset line: from the import bill, not a receipt."""
    bl = ln.bill_line
    return {
        "receipt_line": None,
        "receipt": None,
        "receipt_number": bl.invoice.number,
        "bill_line": bl.pk,
        "bill": bl.invoice_id,
        "asset": bl.asset_id,
        "item": None,
        "item_name": bl.label,
        "item_number": "",
        "hsn": bl.hsn,
        "unit_name": _unit(bl.unit),
        "asset_cost": ln.asset_cost,
    }


def _line_out(e: BillOfEntry, ln: BillOfEntryLine) -> dict:
    rl = ln.receipt_line
    extra = {}
    if ln.bill_line_id:
        extra = _asset_line_out(e, ln)
    if e.boe_type == INTO:
        out = in_bond(ln)
        extra = {"in_bond": _plain(out), "cleared": _plain(ln.qty - out)}
    elif e.boe_type == EX:
        extra = {
            "source": ln.source_id,
            "in_bond": _plain(in_bond(ln.source, e)) if ln.source_id else "0",
            "source_qty": _plain(ln.source.qty) if ln.source_id else "0",
            "source_assessable": ln.source.assessable if ln.source_id else ZERO,
            "move_to": ln.move_to_id,
            "move_to_name": str(ln.move_to) if ln.move_to_id else "",
            "moved_value": ln.moved_value,
            "batches": ", ".join(sorted({p.batch.number for p in rl.putaways.all() if p.batch_id})),
        }
    if rl is not None:
        extra |= {
            "receipt_line": rl.pk,
            "receipt": rl.receipt_id,
            "receipt_number": rl.receipt.number,
            "bill_line": None,
            "item": ln.item_id,
            "item_name": ln.item.name,
            "item_number": ln.item.item_number,
            "hsn": ln.item.hsn,
            "unit_name": ln.unit.short_name or ln.unit.name,
        }
    return extra | {
        "id": ln.pk,
        "position": ln.position,
        "to_clear": _plain(_left(e, ln) if e.status == BillOfEntry.DRAFT else ln.qty),
        "qty": _plain(ln.qty),
        "fc_value": ln.fc_value,
        "assessable": ln.assessable,
        "fc_rate": _plain(ln.fc_rate),
        "bcd_rate": _plain(ln.bcd_rate),
        "bcd": ln.bcd,
        "sws": ln.sws,
        "other_duty": ln.other_duty,
        "igst_rate": _plain(ln.igst_rate),
        "igst": ln.igst,
        "stock_difference": ln.stock_difference,
        "price_difference": ln.price_difference,
        "licence_line": ln.licence_line_id,
        "licence_label": licence_label(ln.licence_line),
        "epcg_line": ln.epcg_line_id,
        "epcg_label": epcg_licences.label(ln.epcg_line),
    }


def entry_out(e: BillOfEntry, lines: bool = True) -> dict:
    receipts = list(e.receipts.all())
    bills = list(e.bills.all())
    data = {
        "id": e.pk,
        "company": e.company_id,
        "number": e.number,
        "status": e.status,
        "status_label": e.get_status_display(),
        "branch": e.branch_id,
        "branch_name": e.branch.name,
        "supplier": e.supplier_id,
        "supplier_name": e.supplier.name,
        "boe_no": e.boe_no,
        "boe_date": e.boe_date,
        "port_code": e.port_code,
        "boe_type": e.boe_type,
        "boe_type_label": e.get_boe_type_display(),
        "currency": e.currency,
        "customs_rate": _plain(e.customs_rate) if e.customs_rate is not None else None,
        "freight_pct": _plain(e.freight_pct),
        "insurance_pct": _plain(e.insurance_pct),
        "freight_amount": _plain(e.freight_amount),
        "insurance_amount": _plain(e.insurance_amount),
        "misc_amount": _plain(e.misc_amount),
        "paid_by": e.paid_by,
        "paid_by_label": e.get_paid_by_display(),
        "cha": e.cha_id,
        "cha_name": e.cha.name if e.cha_id else "",
        "challan_no": e.challan_no,
        "challan_date": e.challan_date,
        "bonded_warehouse": e.bonded_warehouse,
        "bond_ends": e.bond_ends,
        "into_bond": e.into_bond_id,
        "into_bond_number": e.into_bond.number if e.into_bond_id else "",
        "into_bond_boe": (
            f"{e.into_bond.boe_no} · {e.into_bond.boe_date:%d-%m-%Y}"
            if e.into_bond_id and e.into_bond.boe_date
            else ""
        ),
        "notes": e.notes,
        "assessable_total": e.assessable_total,
        "duty_total": e.duty_total,
        "igst_total": e.igst_total,
        "round_off": e.round_off,
        "total": e.total,
        "duty_saved": e.duty_saved,
        "receipts": [{"id": r.pk, "number": r.number} for r in receipts],
        "bills": [{"id": b.pk, "number": b.number} for b in bills],
        "cancel_reason": e.cancel_reason,
        "created_by_name": e.created_by.display_name if e.created_by else "",
        "created_at": e.created_at,
        "submitted_at": e.submitted_at,
        "submitted_by_name": e.submitted_by.display_name if e.submitted_by else "",
    }
    if e.boe_type == INTO and not lines:
        got = e.lines.aggregate(b=Sum("bcd"), s=Sum("sws"), o=Sum("other_duty"), i=Sum("igst"))
        data["reference_duty"] = sum((v or ZERO for v in got.values()), ZERO)
    if lines:
        rows = e.lines.select_related(
            "item",
            "unit",
            "receipt_line__receipt",
            "source",
            "move_to__parent",
            "bill_line__invoice",
            "bill_line__asset",
            "bill_line__unit",
            "licence_line__licence",
            "licence_line__unit",
            "epcg_line__licence",
        ).prefetch_related("receipt_line__putaways__batch")
        data["lines"] = [_line_out(e, ln) for ln in rows]
        data["licences"] = advance_licences.boe_summary(e)
        if e.boe_type == INTO:
            data["reference_duty"] = sum((ln.duty + ln.igst for ln in rows), ZERO)
            data["still_in_bond"] = _plain(sum((in_bond(ln) for ln in rows), ZERO))
            data["ex_bonds"] = [
                {
                    "id": x.pk,
                    "number": x.number or f"Draft {x.pk}",
                    "status": x.status,
                    "boe_no": x.boe_no,
                    "boe_date": x.boe_date,
                    "qty": _plain(x.lines.aggregate(n=Sum("qty"))["n"] or ZERO),
                    "duty_total": x.duty_total,
                    "igst_total": x.igst_total,
                    "moved_to": ", ".join(
                        sorted({str(ln.move_to) for ln in x.lines.all() if ln.move_to_id})
                    ),
                }
                for x in e.ex_bonds.exclude(status=BillOfEntry.CANCELLED).order_by("boe_date", "pk")
            ]
    return _text(data)


def _fresh(e: BillOfEntry) -> dict:
    return entry_out(_entries(e.company).get(pk=e.pk))


def _draft_from(company, receipt: GoodsReceipt, kind: str | None = None) -> dict:
    """A new bill of entry for what of the receipt is not yet cleared: the
    value at the receipt's rate (the customs rate is typed), the duty rates
    empty, IGST at the order line's rate or the item's. Goods put into bond
    make an into-bond bill (no duty) until all of them are on one."""
    if receipt.currency == "INR":
        raise ValidationError(
            {"detail": "A bill of entry is for an import: this receipt is in rupees."}
        )
    lines = list(
        receipt.lines.select_related("item", "unit", "order_line__licence_line__licence").order_by(
            "position"
        )
    )
    if kind is None:
        kind = INTO if any(to_clear(rl, kind=INTO) > 0 for rl in lines) else HOME
    rows = []
    for rl in lines:
        left = to_clear(rl, kind=kind)
        if left <= 0 or rl.accepted_qty <= 0:
            continue
        rows.append(
            {
                "receipt_line": rl.pk,
                "receipt": receipt.pk,
                "receipt_number": receipt.number,
                "item": rl.item_id,
                "item_name": rl.item.name,
                "item_number": rl.item.item_number,
                "hsn": rl.item.hsn,
                "unit_name": rl.unit.short_name or rl.unit.name,
                "to_clear": _plain(left),
                "qty": _plain(left),
                "fc_rate": _plain(_fc_rate(rl).quantize(Decimal("0.000001"))),
                "fc_value": str(money(_fc_rate(rl) * left)),
                # The order line's advance licence item (preview 9).
                "licence_line": rl.order_line.licence_line_id,
                "licence_label": licence_label(rl.order_line.licence_line),
                # Duty rates are typed from the bill of entry (Sidharth, 2026-12-07).
                "bcd_rate": "",
                "other_duty": "0",
                "igst_rate": "",
            }
        )
    if not rows:
        raise ValidationError(
            {
                "detail": "Everything on this receipt that went into bond is already on an "
                "into-bond bill of entry."
                if kind == INTO
                else "Everything on this receipt is already on a bill of entry."
            }
        )
    return {
        "boe_type": kind,
        "supplier": receipt.supplier_id,
        "supplier_name": receipt.supplier.name,
        "branch": receipt.branch_id,
        "branch_name": receipt.branch.name,
        "currency": receipt.currency,
        "receipt_rate": _plain(receipt.exchange_rate),
        "lines": rows,
    }


def _draft_from_bill(company, inv: PurchaseInvoice) -> dict:
    """A new bill of entry for an import bill's fixed assets not yet cleared:
    home consumption, the bill's prices, duty rates typed."""
    lines = list(_bill_lines().filter(invoice=inv).order_by("position"))
    if not lines:
        raise ValidationError(
            {
                "detail": "A bill of entry is made from a submitted import bill (in a foreign "
                "currency) of fixed assets."
            }
        )
    rows = []
    for bl in lines:
        left = bill_to_clear(bl)
        if left <= 0:
            continue
        # The EPCG licence S.No picked on the purchase order (2026-12-24).
        epcg = bl.order_asset_line.epcg_line if bl.order_asset_line_id else None
        rows.append(
            {
                "epcg_line": epcg.pk if epcg else None,
                "epcg_label": epcg_licences.label(epcg),
                "receipt_line": None,
                "bill_line": bl.pk,
                "bill": inv.pk,
                "receipt_number": inv.number,
                "asset": bl.asset_id,
                "item": None,
                "item_name": bl.label,
                "item_number": "",
                "hsn": bl.hsn,
                "unit_name": _unit(bl.unit),
                "to_clear": _plain(left),
                "qty": _plain(left),
                "fc_rate": _plain(bl.fc_rate or ZERO),
                "fc_value": str(money((bl.fc_rate or ZERO) * left)),
                "bcd_rate": "",
                "other_duty": "0",
                "igst_rate": "",
            }
        )
    if not rows:
        raise ValidationError({"detail": "Everything on this bill is already on a bill of entry."})
    return {
        "boe_type": HOME,
        "supplier": inv.supplier_id,
        "supplier_name": inv.supplier.name,
        "branch": inv.branch_id,
        "branch_name": inv.branch.name,
        "currency": inv.currency,
        "receipt_rate": _plain(inv.exchange_rate) if inv.exchange_rate else None,
        "lines": rows,
    }


def _draft_ex_bond(into: BillOfEntry) -> dict:
    """A new ex-bond bill for what is still in bond: all of it to start, at
    its share of the assessable value, duty rates empty, to the store's
    default place."""
    if into.boe_type != INTO or into.status != BillOfEntry.SUBMITTED:
        raise ValidationError(
            {"detail": "An ex-bond bill of entry is made from a submitted into-bond bill."}
        )
    default = (
        WarehouseLocation.objects.filter(branch=into.branch, is_active=True, is_default=True)
        .exclude(purpose__in=HELD)
        .first()
    )
    rows = []
    for src in into.lines.select_related(
        "item", "unit", "receipt_line__receipt__supplier", "licence_line__licence"
    ):
        left = in_bond(src)
        if left <= 0:
            continue
        assessable, fc_value = share(src, left)
        rl = src.receipt_line
        rows.append(
            {
                "source": src.pk,
                "receipt_line": rl.pk,
                "receipt": rl.receipt_id,
                "receipt_number": rl.receipt.number,
                "item": src.item_id,
                "item_name": src.item.name,
                "item_number": src.item.item_number,
                "hsn": src.item.hsn,
                "unit_name": src.unit.short_name or src.unit.name,
                "to_clear": _plain(left),
                "in_bond": _plain(left),
                "source_qty": _plain(src.qty),
                "source_assessable": str(src.assessable),
                "qty": _plain(left),
                "fc_value": str(fc_value),
                "assessable": str(assessable),
                "move_to": default.pk if default else None,
                "batches": ", ".join(
                    sorted({p.batch.number for p in rl.putaways.all() if p.batch_id})
                ),
                "fc_rate": _plain(src.fc_rate),
                "licence_line": src.licence_line_id,
                "licence_label": licence_label(src.licence_line),
                "bcd_rate": "",
                "other_duty": "0",
                "igst_rate": "",
            }
        )
    if not rows:
        raise ValidationError({"detail": "Nothing of this into-bond bill is still in bond."})
    return {
        "boe_type": EX,
        "into_bond": into.pk,
        "into_bond_number": into.number,
        "into_bond_boe": f"{into.boe_no} · {into.boe_date:%d-%m-%Y}",
        "supplier": into.supplier_id,
        "supplier_name": into.supplier.name,
        "branch": into.branch_id,
        "branch_name": into.branch.name,
        "currency": into.currency,
        "customs_rate": _plain(into.customs_rate),
        "port_code": into.port_code,
        "bonded_warehouse": into.bonded_warehouse,
        "lines": rows,
    }


def _igst_rate(rl: GoodsReceiptLine) -> Decimal:
    """The GST rate of the item on the receipt date (an import order carries none)."""
    if rl.order_line.gst_rate:
        return rl.order_line.gst_rate
    found = rl.item.gst_rates.filter(valid_from__lte=rl.receipt.receipt_date).order_by(
        "-valid_from"
    )
    first = found.first()
    return first.rate if first else ZERO


# Saving a draft ----------------------------------------------------------------


class LineSerializer(serializers.Serializer):
    receipt_line = serializers.IntegerField(required=False, allow_null=True)  # home, into-bond
    bill_line = serializers.IntegerField(required=False, allow_null=True)  # a fixed asset, home
    source = serializers.IntegerField(required=False, allow_null=True)  # ex-bond: into-bond line
    move_to = serializers.IntegerField(required=False, allow_null=True)  # ex-bond: the bin
    # The advance licence import line it is debited to; none pays duty (preview 9).
    licence_line = serializers.IntegerField(required=False, allow_null=True)
    # A fixed asset line's EPCG licence S.No: no duty is paid (epcg preview 5).
    epcg_line = serializers.IntegerField(required=False, allow_null=True)
    qty = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0"))
    # The unit price as on the bill of entry; the order's when not given.
    fc_rate = serializers.DecimalField(
        max_digits=18, decimal_places=6, min_value=Decimal("0"), required=False, allow_null=True
    )
    assessable = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True
    )
    # Typed from the bill of entry: they vary by item (Sidharth, 2026-12-07).
    bcd_rate = serializers.DecimalField(
        max_digits=6, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True,
        default=None,
    )  # fmt: skip
    other_duty = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, default=ZERO
    )
    igst_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("100"),
        required=False, allow_null=True, default=None,
    )  # fmt: skip
    # Amounts as assessed, when they differ from the worked-out ones by paise.
    bcd = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True
    )
    sws = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True
    )
    igst = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, allow_null=True
    )


class EntrySerializer(serializers.Serializer):
    supplier = serializers.IntegerField()
    branch = serializers.IntegerField()
    boe_no = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    boe_date = serializers.DateField(required=False, allow_null=True)
    port_code = serializers.CharField(max_length=10, required=False, allow_blank=True, default="")
    boe_type = serializers.ChoiceField(choices=BillOfEntry.TYPES, default=BillOfEntry.HOME)
    customs_rate = serializers.DecimalField(
        max_digits=18, decimal_places=9, min_value=Decimal("0"), required=False, allow_null=True
    )
    freight_pct = serializers.DecimalField(
        max_digits=6, decimal_places=3, min_value=Decimal("0"), required=False, default=ZERO
    )
    insurance_pct = serializers.DecimalField(
        max_digits=6, decimal_places=3, min_value=Decimal("0"), required=False, default=ZERO
    )
    freight_amount = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, default=ZERO
    )
    insurance_amount = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, default=ZERO
    )
    misc_amount = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=Decimal("0"), required=False, default=ZERO
    )
    paid_by = serializers.ChoiceField(choices=BillOfEntry.PAID_BY, default=BillOfEntry.US)
    cha = serializers.IntegerField(required=False, allow_null=True)
    challan_no = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    challan_date = serializers.DateField(required=False, allow_null=True)
    bonded_warehouse = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default=""
    )
    bond_ends = serializers.DateField(required=False, allow_null=True)
    into_bond = serializers.IntegerField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    lines = LineSerializer(many=True, required=False, default=list)
    submit = serializers.BooleanField(required=False, default=False)


def customs(amount: Decimal) -> Decimal:
    """A duty as customs work it out: to 10 paise (Sidharth, 2026-12-04, BE 8774919:
    BCD 20% of 2,88,044.82 is 57,609.0; IGST 5% of 3,51,414.72 is 17,570.7)."""
    return money(amount.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def landed(fc_total: Decimal, data: dict) -> Decimal:
    """The value customs assess in the invoice currency: the invoice plus misc
    charges, freight and insurance, each a % of (invoice + misc) or an amount
    (BE 4354027: 486 + 419.30 + 97.20 + 1.125% of 905.30 = 1,012.684625 USD)."""
    base = fc_total + data["misc_amount"]
    freight = data["freight_amount"] or base * data["freight_pct"] / 100
    insurance = data["insurance_amount"] or base * data["insurance_pct"] / 100
    return base + freight + insurance


def to_rupee(amount: Decimal) -> Decimal:
    """What is paid: the total duty to the nearest rupee (Customs Act s. 154A)."""
    return amount.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def duties(assessable: Decimal, bcd_rate: Decimal, other: Decimal, igst_rate: Decimal, given: dict):
    """(BCD, SWS, IGST): worked out as customs do, unless the amount as assessed is given."""
    bcd = given.get("bcd")
    if bcd is None:
        bcd = customs(assessable * bcd_rate / 100)
    sws = given.get("sws")
    if sws is None:
        sws = customs(bcd * SWS_SHARE)
    igst = given.get("igst")
    if igst is None:
        igst = customs((assessable + bcd + sws + other) * igst_rate / 100)
    return bcd, sws, igst


def duty_of(e: BillOfEntry, lines: list[BillOfEntryLine]) -> dict[int, Decimal]:
    """Each line's customs duty; the total's rounding to the rupee goes with the
    line of the most duty (it is duty paid, so it is part of the goods' cost)."""
    out = {ln.pk: ZERO if ln.exempt else ln.duty for ln in lines}
    paying = [ln for ln in lines if not ln.exempt]
    if paying and e.round_off:
        top = max(paying, key=lambda ln: (ln.duty, -ln.position))
        out[top.pk] += e.round_off
    return out


def _save(e: BillOfEntry, data: dict) -> None:
    company = e.company
    supplier = Ledger.objects.filter(
        pk=data["supplier"], company=company, party_side="supplier", party__isnull=False
    ).first()
    if supplier is None:
        raise ValidationError({"supplier": ["Pick a supplier of this company."]})
    branch = company.branches.filter(pk=data["branch"]).first()
    if branch is None:
        raise ValidationError({"branch": ["Pick a branch of this company."]})
    cha = None
    if data["paid_by"] == BillOfEntry.CHA:
        if data.get("cha"):
            cha = Ledger.objects.filter(pk=data["cha"], company=company, is_active=True).first()
            if cha is None:
                raise ValidationError({"cha": ["Pick the CHA's ledger from the list."]})
    kind = data["boe_type"]
    into = None
    # The lines' licence checks need the bill's date and port.
    e.boe_date = data.get("boe_date")
    e.port_code = data.get("port_code", "").strip().upper()
    if kind == EX:
        into = (
            BillOfEntry.objects.filter(
                pk=data.get("into_bond") or 0,
                company=company,
                boe_type=INTO,
                status=BillOfEntry.SUBMITTED,
            )
            .select_related("supplier", "branch")
            .first()
        )
        if into is None:
            raise ValidationError({"into_bond": ["Pick the submitted into-bond bill of entry."]})
        if into.supplier_id != supplier.pk or into.branch_id != branch.pk:
            raise ValidationError({"into_bond": ["That into-bond bill is of another supplier."]})
        rows, errors = _ex_lines(e, into, data)
        rate, currency = into.customs_rate, into.currency
    else:
        rate = data.get("customs_rate")
        for what in ("freight", "insurance"):
            if data[f"{what}_pct"] and data[f"{what}_amount"]:
                raise ValidationError(
                    {f"{what}_amount": [f"Give the {what} as a % or as an amount, not both."]}
                )
        rows, errors, currency = _receipt_lines(e, kind, supplier, branch, rate, data)
    if errors:
        raise ValidationError({"lines": errors})

    e.supplier, e.branch, e.cha = supplier, branch, cha
    e.boe_no = data.get("boe_no", "").strip()
    e.boe_date = data.get("boe_date")
    e.port_code = data.get("port_code", "").strip().upper()
    e.boe_type = kind
    e.currency = currency or e.currency
    e.customs_rate = rate
    e.paid_by = data["paid_by"]
    if kind != EX:
        e.freight_pct, e.insurance_pct = data["freight_pct"], data["insurance_pct"]
        e.freight_amount = data["freight_amount"]
        e.insurance_amount = data["insurance_amount"]
        e.misc_amount = data["misc_amount"]
    e.challan_no = data.get("challan_no", "").strip()
    e.challan_date = data.get("challan_date")
    e.into_bond = into
    e.bonded_warehouse = into.bonded_warehouse if into else data.get("bonded_warehouse", "").strip()
    e.bond_ends = data.get("bond_ends") if kind == INTO else None
    if kind == INTO and e.bond_ends is None and e.boe_date is not None:
        # One year from the bill of entry; customs may extend it.
        e.bond_ends = year_on(e.boe_date)
    e.notes = data.get("notes", "").strip()
    _same_boe(e, drafts=True)
    e.assessable_total = sum((r.assessable for r in rows), ZERO)
    # Into bond nothing is paid: its lines' duties are for reference only. Lines
    # under an advance or EPCG licence pay nothing either: their duty is saved.
    paying = [r for r in rows if not r.exempt] if kind != INTO else []
    e.duty_saved = sum((r.duty + r.igst for r in rows if r.exempt), ZERO) if kind != INTO else ZERO
    e.duty_total = sum((r.duty for r in paying), ZERO)
    e.igst_total = sum((r.igst for r in paying), ZERO)
    paid = e.duty_total + e.igst_total
    e.round_off = to_rupee(paid) - paid if kind != INTO else ZERO
    e.total = paid + e.round_off
    e.save()
    e.lines.all().delete()
    for r in rows:
        r.entry = e
    BillOfEntryLine.objects.bulk_create(rows)
    e.receipts.set({r.receipt_line.receipt_id for r in rows if r.receipt_line_id})
    e.bills.set({r.bill_line.invoice_id for r in rows if r.bill_line_id})


def _licence_line(e: BillOfEntry, currency: str, item, line: dict, n: int, errors: list):
    """The line's advance licence item, checked; None when it pays duty."""
    if not line.get("licence_line"):
        return None
    found = (
        AdvanceLicenceImport.objects.select_related("licence", "unit")
        .prefetch_related("items")
        .filter(pk=line["licence_line"], licence__company=e.company)
        .first()
    )
    if found is None:
        errors.append(f"Line {n}: pick an advance licence item of this company.")
        return False
    why = advance_licences.check_boe_line(e.company, currency, item, found)
    if why:
        errors.append(f"Line {n}: {why}")
        return False
    return found


def _ex_lines(e: BillOfEntry, into: BillOfEntry, data: dict):
    """An ex-bond bill's lines: part of what each into-bond line still has in bond."""
    rows, errors, seen = [], [], set()
    sources = {x.pk: x for x in into.lines.select_related("item", "unit", "receipt_line__receipt")}
    places = {
        p.pk: p
        for p in WarehouseLocation.objects.filter(branch=into.branch, is_active=True)
        .exclude(kind=WarehouseLocation.RACK)
        .exclude(purpose__in=HELD)
    }
    for n, line in enumerate(data.get("lines") or [], start=1):
        src = sources.get(line.get("source") or 0)
        if src is None:
            errors.append(f"Line {n}: pick a line of the into-bond bill.")
            continue
        if src.pk in seen:
            errors.append(f"Line {n}: {src.item.name} is there twice.")
            continue
        seen.add(src.pk)
        if line["qty"] <= 0:
            errors.append(f"Line {n}: give the quantity cleared.")
            continue
        left = in_bond(src, e)
        if line["qty"] > left:
            errors.append(
                f"Line {n}: only {_plain(left)} {src.unit.short_name} of {src.item.name} "
                "is still in bond."
            )
            continue
        place = None
        if line.get("move_to"):
            place = places.get(line["move_to"])
            if place is None:
                errors.append(f"Line {n}: pick a bin or area of {into.branch} to move it to.")
                continue
        if line["bcd_rate"] is None or line["igst_rate"] is None:
            errors.append(f"Line {n}: type the BCD % and IGST % of {src.item.name} (0 if none).")
            continue
        licence = _licence_line(e, into.currency, src.item, line, n, errors)
        if licence is False:
            continue
        assessable, fc_value = share(src, line["qty"], e)
        if line.get("assessable") is not None:
            assessable = line["assessable"]
        bcd, sws, igst = duties(
            assessable, line["bcd_rate"], line["other_duty"], line["igst_rate"], line
        )
        rows.append(
            BillOfEntryLine(
                position=n,
                receipt_line=src.receipt_line,
                source=src,
                move_to=place,
                licence_line=licence,
                item=src.item,
                unit=src.unit,
                qty=line["qty"],
                fc_rate=src.fc_rate,
                fc_value=fc_value,
                assessable=assessable,
                bcd_rate=line["bcd_rate"],
                bcd=bcd,
                sws=sws,
                other_duty=line["other_duty"],
                igst_rate=line["igst_rate"],
                igst=igst,
            )
        )
    return rows, errors


def _receipt_lines(e: BillOfEntry, kind: str, supplier, branch, rate, data: dict):
    """Home consumption and into-bond lines: part of a receipt line. Into-bond
    carries no duty."""
    rows, errors, seen, currency, found = [], [], set(), None, []
    for n, line in enumerate(data.get("lines") or [], start=1):
        if line.get("bill_line"):
            got = _asset_line(e, n, line, kind, supplier, branch, seen, errors)
            if got is not None:
                currency = currency or got[2].invoice.currency
                found.append(got)
            continue
        rl = (
            GoodsReceiptLine.objects.select_related("receipt", "item", "unit", "order_line")
            .filter(
                pk=line.get("receipt_line") or 0,
                receipt__company=e.company,
                receipt__status=GoodsReceipt.SUBMITTED,
            )
            .exclude(receipt__currency="INR")
            .first()
        )
        if rl is None:
            errors.append(f"Line {n}: pick a line of a submitted import goods receipt.")
            continue
        if rl.receipt.supplier_id != supplier.pk or rl.receipt.branch_id != branch.pk:
            errors.append(f"Line {n}: {rl.receipt.number} is of another supplier or branch.")
            continue
        if rl.pk in seen:
            errors.append(f"Line {n}: {rl.item.name} of {rl.receipt.number} is there twice.")
            continue
        seen.add(rl.pk)
        currency = currency or rl.receipt.currency
        if line["qty"] <= 0:
            errors.append(f"Line {n}: give the quantity cleared.")
            continue
        left = to_clear(rl, e, kind)
        if line["qty"] > left:
            where = "put into bond and not yet" if kind == INTO else "still to be"
            errors.append(
                f"Line {n}: only {_plain(left)} {rl.unit.short_name} of {rl.item.name} on "
                f"{rl.receipt.number} is {where} cleared."
            )
            continue
        if line["bcd_rate"] is None or line["igst_rate"] is None:
            if kind != INTO:
                errors.append(f"Line {n}: type the BCD % and IGST % of {rl.item.name} (0 if none).")
                continue
            # Into bond the duties are for reference only: blank is none.
            line = {**line, "bcd_rate": line["bcd_rate"] or ZERO}
            line["igst_rate"] = line["igst_rate"] or ZERO
        licence = _licence_line(e, rl.receipt.currency, rl.item, line, n, errors)
        if licence is False:
            continue
        line = {**line, "licence": licence}
        price = line.get("fc_rate")
        if price is None:
            price = _fc_rate(rl).quantize(Decimal("0.000001"))
        # Customs multiply the unit price out unrounded (BE 6841648: 6.276918 x
        # 2,346 x 85.35 = 12,56,834.20; 14,725.65 x 85.35 would give .23).
        found.append((n, line, rl, price, price * line["qty"]))
    # On FOB terms customs add freight, insurance and other charges to the value.
    # Each line takes its share by invoice value.
    fc_total = sum((f[4] for f in found), ZERO)
    cif = landed(fc_total, data)
    for n, line, src, price, exact in found:
        fc_value = money(exact)
        assessable = line.get("assessable")
        if assessable is None:
            assessable = money(exact * rate * cif / fc_total) if rate and fc_total else ZERO
        bcd, sws, igst = duties(
            assessable, line["bcd_rate"], line["other_duty"], line["igst_rate"], line
        )
        asset = isinstance(src, PurchaseInvoiceExpenseLine)
        rows.append(
            BillOfEntryLine(
                position=n,
                receipt_line=None if asset else src,
                bill_line=src if asset else None,
                licence_line=None if asset else line.get("licence"),
                epcg_line=line.get("epcg") if asset else None,
                item=None if asset else src.item,
                unit=src.unit,
                qty=line["qty"],
                fc_rate=price,
                fc_value=fc_value,
                assessable=assessable,
                bcd_rate=line["bcd_rate"],
                bcd=bcd,
                sws=sws,
                other_duty=line["other_duty"],
                igst_rate=line["igst_rate"],
                igst=igst,
            )
        )
    return rows, errors, currency


def _asset_line(e: BillOfEntry, n: int, line: dict, kind, supplier, branch, seen, errors):
    """A fixed asset line of an import bill, cleared for home consumption."""
    bl = _bill_lines().filter(pk=line["bill_line"], invoice__company=e.company).first()
    if bl is None:
        errors.append(f"Line {n}: pick a fixed asset line of a submitted import bill.")
        return None
    if kind != HOME:
        errors.append(f"Line {n}: a fixed asset is cleared for home consumption.")
        return None
    if bl.invoice.supplier_id != supplier.pk or bl.invoice.branch_id != branch.pk:
        errors.append(f"Line {n}: {bl.invoice.number} is of another supplier or branch.")
        return None
    if ("bill", bl.pk) in seen:
        errors.append(f"Line {n}: {bl.label} of {bl.invoice.number} is there twice.")
        return None
    seen.add(("bill", bl.pk))
    if line["qty"] <= 0:
        errors.append(f"Line {n}: give the quantity cleared.")
        return None
    left = bill_to_clear(bl, e)
    if line["qty"] > left:
        errors.append(
            f"Line {n}: only {_plain(left)} of {bl.label} on {bl.invoice.number} is still "
            "to be cleared."
        )
        return None
    if line["bcd_rate"] is None or line["igst_rate"] is None:
        errors.append(f"Line {n}: type the BCD % and IGST % of {bl.label} (0 if none).")
        return None
    epcg = None
    if line.get("epcg_line"):
        epcg = (
            EpcgLicenceImport.objects.select_related("licence", "unit")
            .filter(pk=line["epcg_line"])
            .first()
        )
        why = (
            "pick an EPCG licence S.No from the list."
            if epcg is None
            else epcg_licences.check_line(
                e.company, epcg, e.boe_date, line["qty"], e.port_code or None, but_boe=e.pk
            )
        )
        if why:
            errors.append(f"Line {n}: {why}")
            return None
    if line.get("licence_line"):
        errors.append(
            f"Line {n}: a fixed asset goes under an EPCG licence, not an advance licence."
        )
        return None
    line = {**line, "epcg": epcg}
    price = line.get("fc_rate")
    if price is None:
        price = bl.fc_rate or ZERO
    return (n, line, bl, price, price * line["qty"])


def _same_boe(e: BillOfEntry, drafts: bool = False) -> None:
    """A bill of entry number is entered once per port and date (customs
    number them per port)."""
    if not e.boe_no:
        return
    statuses = [BillOfEntry.SUBMITTED] + ([BillOfEntry.DRAFT] if drafts else [])
    clash = (
        BillOfEntry.objects.filter(
            company_id=e.company_id,
            boe_no__iexact=e.boe_no,
            port_code__iexact=e.port_code,
            status__in=statuses,
        )
        .exclude(pk=e.pk)
        .first()
    )
    if clash is not None:
        where = f"as {clash.number}" if clash.number else "in a saved draft"
        raise ValidationError(
            {
                "boe_no": [
                    f"Bill of entry {e.boe_no} of port {e.port_code or '?'} "
                    f"is already entered {where}."
                ]
            }
        )


# Posting ---------------------------------------------------------------------


def _plan(e: BillOfEntry, preview: bool = False):
    """The GL lines and lot revaluations Submit posts, and each line's split."""
    company = e.company
    lines = list(e.lines.select_related("item", "receipt_line__receipt", "bill_line__asset__group"))
    gl: list[GLLine] = []
    to_assets: dict[int, list] = {}
    per_line = {}
    stock_by_ledger: dict[int, list] = {}
    used = ZERO
    effect = recost.Effect()
    duty = dict(duty_of(e, lines))
    # An item not eligible for GST input carries its import IGST into its cost
    # with the duty (Sidharth, 2026-12-24, preview gst-not-eligible/1).
    not_eligible = ZERO
    for ln in lines:
        item = ln.item if ln.item_id else None
        if ln.bill_line_id:  # an imported fixed asset: the asset's own tick
            item = ln.bill_line.asset
        if gst_input.not_eligible(item) and ln.igst:
            duty[ln.pk] = duty.get(ln.pk, ZERO) + ln.igst
            not_eligible += ln.igst
    for ln in lines:
        if ln.bill_line_id:
            # A fixed asset: its duty goes to the asset's group, adding to its cost.
            d = duty[ln.pk]
            per_line[ln.pk] = (d, ZERO)
            if d:
                led = ln.bill_line.asset.group
                to_assets.setdefault(led.pk, [led, ZERO, []])
                to_assets[led.pk][1] += d
                to_assets[led.pk][2].append(ln.bill_line.asset.number)
            continue
        if e.boe_type == EX:
            # The cleared goods carry the duty into their bin (_move_out_of_bond).
            on_hand, rest = duty[ln.pk], ZERO
        else:
            # Duty follows the goods to where they are now (posting/recost.py).
            d = duty[ln.pk]
            on_hand, rest = rate_split(ln, ln.qty, d, effect) if d else (ZERO, ZERO)
            used += rest
            per_line[ln.pk] = (on_hand, rest)
            continue
        used += rest
        per_line[ln.pk] = (on_hand, rest)
        if on_hand:
            led = accounts.stock_ledger(company, ln.item)
            stock_by_ledger.setdefault(led.pk, [led, ZERO])[1] += on_hand

    def ledger(code):
        if preview:
            found = Ledger.objects.filter(company=company, system_code=code).first()
            return found or Ledger(company=company, name=accounts.SYSTEM_LEDGERS[code][0])
        return accounts.system_ledger(company, code)

    what = f"Bill of entry {e.boe_no}".strip()
    on_hand_text = (
        "customs duty on goods cleared from bond"
        if e.boe_type == EX
        else ("customs duty on stock on hand")
    )
    for led, value in stock_by_ledger.values():
        gl.append(GLLine(led, debit=value, remarks=f"{what}: {on_hand_text}"))
    for led, value, numbers in to_assets.values():
        gl.append(GLLine(led, debit=value, remarks=f"{what}: customs duty on {', '.join(numbers)}"))
    gl += effect.lines()
    if e.igst_total - not_eligible:
        gl.append(
            GLLine(
                ledger(accounts.INPUT_IGST),
                debit=e.igst_total - not_eligible,
                remarks=f"{what}: IGST on import",
            )
        )
    if e.paid_by == BillOfEntry.CHA and e.cha_id:
        payee = e.cha
    else:
        payee = ledger(accounts.CUSTOMS_DUTY_PAYABLE)
    gl.append(
        GLLine(
            payee,
            credit=e.total,
            remarks=f"{what} of {e.boe_date:%d-%m-%Y}" if e.boe_date else what,
        )
    )
    # Lines under a licence pay nothing; a bill all under licences posts no duty.
    gl = [g for g in gl if g.debit or g.credit]
    e.cost_follow = effect
    return gl, effect.revalue, per_line


def refused(e: BillOfEntry, user) -> Response | None:
    if found := attachments.refuse_submit(e, KIND):
        return found
    return None


def _submit(e: BillOfEntry, user) -> None:
    attachments.require_file(e, KIND)
    errors = {}
    kind = e.boe_type
    if not e.boe_no:
        errors["boe_no"] = ["Give the bill of entry number."]
    if e.boe_date is None:
        errors["boe_date"] = ["Give the bill of entry date."]
    if not e.port_code:
        errors["port_code"] = ["Give the port code (e.g. INCCU1)."]
    if not e.customs_rate:
        errors["customs_rate"] = [f"Give the customs exchange rate: rupees per {e.currency}."]
    if e.paid_by == BillOfEntry.CHA and not e.cha_id and kind != INTO:
        errors["cha"] = ["Pick the CHA who paid the duty."]
    if kind == INTO and not e.bonded_warehouse:
        errors["bonded_warehouse"] = ["Give the bonded warehouse: its code and name."]
    lines = list(
        e.lines.select_related(
            "receipt_line",
            "item",
            "unit",
            "source",
            "move_to",
            "bill_line__asset",
            "licence_line__unit",
            "epcg_line__licence",
            "epcg_line__unit",
        )
    )
    if not lines:
        errors["lines"] = ["Add the goods cleared."]
    elif kind != INTO and not e.total and not any(ln.exempt for ln in lines):
        errors["lines"] = ["Give the duties: nothing is paid on this bill of entry."]
    elif kind == EX and (missing := [ln.label for ln in lines if not ln.move_to_id]):
        errors["lines"] = [f"Pick the bin each line goes to: {', '.join(missing)}."]
    if errors:
        raise ValidationError(errors)
    _same_boe(e)
    for ln in lines:
        if kind == EX:
            src = BillOfEntryLine.objects.select_for_update().get(pk=ln.source_id)
            left = in_bond(src, e)
        elif ln.bill_line_id:
            bl = PurchaseInvoiceExpenseLine.objects.select_for_update().get(pk=ln.bill_line_id)
            left = bill_to_clear(bl, e)
        else:
            rl = GoodsReceiptLine.objects.select_for_update().get(pk=ln.receipt_line_id)
            left = to_clear(rl, e, kind)
        if ln.qty > left:
            where = "still in bond" if kind == EX else "still to be cleared"
            raise ValidationError({"lines": [f"{ln.label}: only {_plain(left)} is {where}."]})
    if found := advance_licences.check_boe(e, lines):
        raise ValidationError({"lines": found})
    epcg = [ln for ln in lines if ln.epcg_line_id]
    epcg_licences.lock({ln.epcg_line_id for ln in epcg})
    taking: dict[int, Decimal] = {}
    for ln in epcg:
        # Several lines may take from one S.No: together they fit what is left.
        taking[ln.epcg_line_id] = taking.get(ln.epcg_line_id, ZERO) + ln.qty
        why = epcg_licences.check_line(
            e.company, ln.epcg_line, e.boe_date, taking[ln.epcg_line_id], e.port_code, but_boe=e.pk
        )
        if why:
            raise ValidationError({"lines": [f"{ln.label}: {why}"]})
    if kind == INTO:
        # Into bond: no duty yet and nothing posted.
        e.number = numbering.next_document_number(e.company, KIND, e.boe_date, e.branch, doc=e)
        _submitted(e, user)
        return
    stock_needs = [(ln.position, ln.item) for ln in lines if ln.item_id]
    accounts.require_accounts(e.company, user, stock_needs, needs=(accounts.STOCK,))
    e.number = numbering.next_document_number(e.company, KIND, e.boe_date, e.branch, doc=e)
    e.save(update_fields=["number"])
    gl, revalue, per_line = _plan(e)
    into_bins = _move_out_of_bond(e, lines, user) if kind == EX else []
    if gl or into_bins or revalue:
        service.post(
            Voucher(e.company, e.branch, e.boe_date, KIND, e.pk, e.number, user),
            stock=into_bins,
            gl=gl,
            revalue=revalue,
        )
        recost.finish(KIND, e.pk, getattr(e, "cost_follow", None))
    for ln in lines:
        if ln.bill_line_id:
            ln.asset_cost = per_line[ln.pk][0]
        else:
            ln.stock_difference, ln.price_difference = per_line[ln.pk]
        ln.save(update_fields=["stock_difference", "price_difference", "moved_value", "asset_cost"])
    _submitted(e, user)


def _submitted(e: BillOfEntry, user) -> None:
    e.status = BillOfEntry.SUBMITTED
    e.submitted_at = timezone.now()
    e.submitted_by = user
    e.save()


def _move_out_of_bond(e: BillOfEntry, lines: list[BillOfEntryLine], user) -> list[StockLine]:
    """Take each ex-bond line's goods out of the In Customs Bond place (voucher
    "bill_of_entry_out"), batch by batch as they were put in, and return the
    stock lines that put them into the chosen bin at the value they left with
    plus the line's duty."""
    bond = bond_place(e.branch)
    outs: list[tuple[BillOfEntryLine, StockLine]] = []
    for ln in lines:
        factor = _factor(ln.item_id, ln.unit_id)
        need = ln.qty * factor
        puts = GoodsReceiptPutaway.objects.filter(
            line=ln.receipt_line_id, location=bond
        ).select_related("batch")
        for batch in list(dict.fromkeys(p.batch for p in puts.order_by("position"))):
            if need <= 0:
                break
            there = (
                StockMove.objects.filter(item=ln.item, location=bond, batch=batch).aggregate(
                    n=Sum("qty")
                )["n"]
                or ZERO
            )
            take = min(there, need)
            if take <= 0:
                continue
            outs.append((ln, StockLine(ln.item, bond, -take, batch=batch, valued=valued(ln.item))))
            need -= take
        if need > 0:
            raise ValidationError(
                {
                    "lines": [
                        f"{ln.item.name}: only {_plain(ln.qty * factor - need)} "
                        f"{ln.item.stock_unit.short_name} of {ln.receipt_line.receipt.number} "
                        "is in the In Customs Bond place."
                    ]
                }
            )
    sent = service.post(
        Voucher(e.company, e.branch, e.boe_date, KIND_OUT, e.pk, e.number, user),
        stock=[x for _, x in outs],
    )
    moved: dict[int, Decimal] = {}
    for (ln, _), value in zip(outs, sent.stock_values, strict=True):
        moved[ln.pk] = moved.get(ln.pk, ZERO) - value
    duty_line = duty_of(e, lines)
    ins, duty_left = [], dict(duty_line)
    count = {ln.pk: sum(1 for x, _ in outs if x.pk == ln.pk) for ln in lines}
    for (ln, out), value in zip(outs, sent.stock_values, strict=True):
        count[ln.pk] -= 1
        if count[ln.pk] == 0:
            duty = duty_left[ln.pk]
        else:
            duty = money(duty_line[ln.pk] * -value / moved[ln.pk]) if moved[ln.pk] else ZERO
        duty_left[ln.pk] -= duty
        ins.append(
            StockLine(
                ln.item, ln.move_to, -out.qty, batch=out.batch, valued=out.valued,
                value=-value + duty,
            )
        )  # fmt: skip
    for ln in lines:
        ln.moved_value = moved.get(ln.pk, ZERO)
    return ins


def _cancel(e: BillOfEntry, user, reason: str) -> None:
    if e.boe_type == INTO:
        if found := list(
            e.ex_bonds.exclude(status=BillOfEntry.CANCELLED).values_list("number", "pk")
        ):
            names = ", ".join(n or f"draft {pk}" for n, pk in found)
            raise ValidationError({"detail": f"Cancel its ex-bond bills of entry first: {names}."})
    elif e.status == BillOfEntry.SUBMITTED:
        if service.is_posted(KIND, e.pk):  # a bill all under licences posts nothing
            service.cancel(KIND, e.pk, user)
        if e.boe_type == EX:
            service.cancel(KIND_OUT, e.pk, user)
    e.status = BillOfEntry.CANCELLED
    e.cancel_reason = reason[:200]
    e.save()


def ledger_posting(e: BillOfEntry) -> dict:
    if e.boe_type == INTO:
        return posting_api.preview(
            [], "An into-bond bill of entry posts nothing: duty is paid on each ex-bond bill. "
        )
    if e.status != BillOfEntry.DRAFT:
        if not service.is_posted(KIND, e.pk):
            note = "Every line is under a licence: no duty was paid, nothing was posted. "
            return {**posting_api.posted(KIND, e.pk), "note": note}
        return posting_api.posted(KIND, e.pk)
    if not e.lines.exists():
        return posting_api.preview([])
    try:
        gl, _, _ = _plan(e, preview=True)
        if not gl and e.boe_type != EX:
            return posting_api.preview(
                [], "Every line is under a licence: no duty is paid, nothing is posted. "
            )
    except ValidationError:
        return posting_api.preview([], "Set the item's stock ledger to see the entries. ")
    by: dict = {}
    for g in gl:
        key = g.ledger.pk or g.ledger.name
        row = by.setdefault(key, [g.ledger, ZERO, ZERO])
        row[1] += g.debit
        row[2] += g.credit
    rows = [
        posting_api.ledger_row(led, d, c)
        if led.pk
        else posting_api.ledger_row(None, d, c, missing=f"{led.name} (made on Submit)")
        for led, d, c in by.values()
    ]
    if e.boe_type == EX:
        note = "The goods move from In Customs Bond to their bins, carrying the duty. "
    else:
        note = "The duty on stock on hand is worked out again on Submit. "
    return posting_api.preview(rows, note)


# Views -----------------------------------------------------------------------


def _entry(request, pk: int, lock: bool = False) -> BillOfEntry:
    rows = BillOfEntry.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    e = rows.select_related("company", "branch", "supplier", "cha").first()
    if e is None or "purchase" not in e.company.modules:
        raise NotFound("No such bill of entry.")
    return e


SEARCHES = {
    "number": ["number", paging.draft_number],
    "boe_no": ["boe_no"],
    "date": [paging.date_search("boe_date")],
    "port": ["port_code"],
    "type": [paging.choice_search("boe_type", BillOfEntry.TYPES)],
    "supplier": ["supplier__name"],
    "receipts": ["receipts__number", "bills__number"],
    "duty": [paging.amount_search("duty_total")],
    "igst": [paging.amount_search("igst_total")],
    "total": [paging.amount_search("total")],
    "status": [paging.choice_search("status", BillOfEntry.STATUSES)],
}
SORTS = {
    "number": "number",
    "boe_no": "boe_no",
    "date": "boe_date",
    "port": "port_code",
    "type": "boe_type",
    "supplier": "supplier__name",
    "duty": "duty_total",
    "igst": "igst_total",
    "total": "total",
    "status": "status",
}


class ListView(APIView):
    """GET ?view=draft|submitted|cancelled|all&page=N. POST: a new draft
    (with "submit": true, submitted at once)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = _entries(company).prefetch_related("receipts")
        view = request.query_params.get("view", "all")
        if view in dict(BillOfEntry.STATUSES):
            rows = rows.filter(status=view)
        elif view == "in_bond":  # into-bond bills with goods not yet cleared
            bonds = BillOfEntry.objects.filter(
                company=company, boe_type=INTO, status=BillOfEntry.SUBMITTED
            ).prefetch_related("lines")
            rows = rows.filter(
                pk__in=[b.pk for b in bonds if any(in_bond(ln) > 0 for ln in b.lines.all())]
            )
        if receipt := request.query_params.get("receipt"):
            rows = rows.filter(receipts=receipt) if receipt.isdigit() else rows.none()
        if bill := request.query_params.get("bill"):
            rows = rows.filter(bills=bill) if bill.isdigit() else rows.none()
        return Response(
            paging.entry_page(
                rows,
                request.query_params,
                lambda shown: [entry_out(e, lines=False) for e in shown],
                searches=SEARCHES,
                sorts=SORTS,
                then=("-boe_date", "-pk"),
                totals={"duty": "duty_total", "igst": "igst_total", "total": "total"},
                searched_many=bool(request.query_params.get("receipts")),
            )
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        serializer = EntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        e = BillOfEntry(company=company, created_by=request.user)
        _save(e, data)
        if data.get("submit"):
            _check(request, SUBMIT)
            if answer := refused(e, request.user):
                return answer
            _submit(e, request.user)
        return Response(_fresh(e), status=status.HTTP_201_CREATED)


class DetailView(APIView):
    """GET one bill of entry; PATCH a draft (with "submit": true, also submit it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(_fresh(_entry(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        e = _entry(request, pk, lock=True)
        if e.status != BillOfEntry.DRAFT:
            raise ValidationError(
                {
                    "detail": "A submitted bill of entry cannot be changed. "
                    "Cancel it and make a new one."
                }
            )
        serializer = EntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        _save(e, data)
        if data.get("submit"):
            _check(request, SUBMIT)
            if answer := refused(e, request.user):
                return answer
            _submit(e, request.user)
        return Response(_fresh(e))


class CancelView(APIView):
    """POST {reason}: a draft is set aside; a submitted one is reversed."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CANCEL)
        e = _entry(request, pk, lock=True)
        if e.status == BillOfEntry.CANCELLED:
            raise ValidationError({"detail": "This bill of entry is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(e, request.user, reason)
        return Response(_fresh(e))


class PostingView(APIView):
    """GET: the "Ledger Posting" section."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(ledger_posting(_entry(request, pk)))


class DraftFromView(APIView):
    """GET ?receipt=ID(&type=home|into_bond): a new bill of entry's form filled
    from an import receipt; ?into_bond=ID: an ex-bond bill's, from an into-bond one."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        bid = request.query_params.get("into_bond", "")
        if bid:
            into = (
                BillOfEntry.objects.filter(pk=int(bid), company=company)
                .select_related("supplier", "branch")
                .first()
                if bid.isdigit()
                else None
            )
            if into is None:
                raise NotFound("No such bill of entry.")
            return Response(_text(_draft_ex_bond(into)))
        if (bill := request.query_params.get("bill", "")) and bill.isdigit():
            inv = (
                PurchaseInvoice.objects.filter(pk=int(bill), company=company)
                .select_related("supplier", "branch")
                .first()
            )
            if inv is None:
                raise NotFound("No such bill.")
            return Response(_text(_draft_from_bill(company, inv)))
        kind = request.query_params.get("type") or None
        if kind not in (None, HOME, INTO):
            raise ValidationError({"type": ["Home consumption or into-bond."]})
        rid = request.query_params.get("receipt", "")
        r = (
            GoodsReceipt.objects.filter(pk=int(rid), company=company, status=GoodsReceipt.SUBMITTED)
            .select_related("supplier", "branch")
            .first()
            if rid.isdigit()
            else None
        )
        if r is None:
            raise ValidationError(
                {"detail": "Open a bill of entry from a submitted goods receipt."}
            )
        return Response(_text(_draft_from(company, r, kind)))


class SetupView(APIView):
    """GET: the ledgers a CHA may be (suppliers of the company); with
    ?branch=ID, the bins and areas cleared goods may go to."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        chas = Ledger.objects.filter(
            company=company, is_active=True, party_side="supplier", party__isnull=False
        ).order_by("name")
        q = request.query_params.get("q", "").strip()
        ids = [int(x) for x in request.query_params.get("ids", "").split(",") if x.isdigit()]
        found = chas.filter(Q(name__icontains=q)) if q else chas
        rows = list(found[:50]) + list(chas.filter(pk__in=ids))
        places = []
        if (branch := request.query_params.get("branch", "")).isdigit():
            places = [
                {"id": p.pk, "name": str(p), "kind": p.kind}
                for p in WarehouseLocation.objects.filter(
                    branch__company=company, branch=int(branch), is_active=True
                )
                .exclude(kind=WarehouseLocation.RACK)
                .exclude(purpose__in=HELD)
                .select_related("parent")
            ]
        return Response(
            {
                "chas": [{"id": x.pk, "name": x.name} for x in {r.pk: r for r in rows}.values()],
                "places": places,
            }
        )


class PdfView(APIView):
    """GET (&download=1): the bill of entry as entered, with its duties."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from core import printout
        from posting import print_postings

        _check(request, VIEW)
        e = _entry(request, pk)
        data = _fresh(e)
        scope = " · ".join(
            x
            for x in [
                data["supplier_name"],
                f"BE {data['boe_no']}" if data["boe_no"] else "",
                data["boe_date"].strftime("%d-%m-%Y") if data["boe_date"] else "",
                data["port_code"],
                f"Customs rate {data['customs_rate']}" if data["customs_rate"] else "",
                data["paid_by_label"] + (f" ({data['cha_name']})" if data["cha_name"] else ""),
            ]
            if x
        )
        rows = [
            [
                str(ln["position"]),
                f"{ln['item_name']} · CTH {ln['hsn']}"
                + (f" · licence {ln['licence_label']} (not paid)" if ln["licence_label"] else "")
                + (f" · EPCG {ln['epcg_label']} (not paid)" if ln["epcg_label"] else ""),
                f"{ln['qty']} {ln['unit_name']}",
                ln["fc_value"],
                ln["assessable"],
                ln["bcd"],
                ln["sws"],
                ln["other_duty"],
                ln["igst"],
            ]
            for ln in data["lines"]
        ]
        rows.append(
            [
                "",
                "Total",
                "",
                "",
                data["assessable_total"],
                "",
                "",
                data["duty_total"],
                data["igst_total"],
            ]
        )
        rows.append(
            ["", f"Total Duty with IGST, rounded {data['round_off']}", "", "", "", "", "", "",
             data["total"]]
        )  # fmt: skip
        if Decimal(data["duty_saved"]):
            rows.append(
                ["", "Duty saved under licences (not paid)", "", "", "", "", "", "",
                 data["duty_saved"]]
            )  # fmt: skip
        sheet = {
            "title": "",
            "columns": [
                "#", "Item", "Qty", f"Value {data['currency']}", "Assessable ₹", "BCD ₹", "SWS ₹",
                "Other ₹", "IGST ₹",
            ],
            "rows": rows,
        }  # fmt: skip
        title = f"Bill of Entry {data['number'] or 'Draft'}"
        extra = print_postings.sheets(
            ledger_posting(e), e.company, [KIND_OUT, KIND], e.pk, e.status == "draft"
        )
        response = printout.pdf_response(title, scope, [sheet, *extra], data["number"] or KIND)
        if request.query_params.get("download") != "1":
            response["Content-Disposition"] = response["Content-Disposition"].replace(
                "attachment", "inline"
            )
        return response


def bill_cleared_by(inv: PurchaseInvoice) -> str:
    """Why an import bill cannot be cancelled: the bills of entry made from it."""
    return ", ".join(
        n or "a draft"
        for n in BillOfEntry.objects.filter(bills=inv)
        .exclude(status=BillOfEntry.CANCELLED)
        .values_list("number", flat=True)
        .distinct()
    )


def receipt_cleared(r: GoodsReceipt) -> str:
    """Why a receipt cannot be cancelled: the bills of entry against it."""
    return ", ".join(
        BillOfEntry.objects.filter(receipts=r, status=BillOfEntry.SUBMITTED)
        .values_list("number", flat=True)
        .distinct()
    )


def remind_bond_ending(now) -> int:
    """Ring the bell once, 30 days before an into-bond bill's warehousing period
    ends, while goods are still in bond: for the company's purchasers and
    Owners. Run every hour (run_scheduled)."""
    from core.notifications import notify, people_with_roles

    today = timezone.localdate(now)
    sent = 0
    due = BillOfEntry.objects.filter(
        boe_type=INTO,
        status=BillOfEntry.SUBMITTED,
        bond_notice_sent__isnull=True,
        bond_ends__isnull=False,
        bond_ends__lte=today + timedelta(days=BOND_NOTICE_DAYS),
    ).select_related("company", "supplier")
    for e in due:
        left = [(ln, in_bond(ln)) for ln in e.lines.select_related("item", "unit")]
        left = [(ln, q) for ln, q in left if q > 0]
        if not left:
            continue
        what = "; ".join(
            f"{ln.item.name}: {_plain(q)} {ln.unit.short_name or ln.unit.name}" for ln, q in left
        )
        notify(
            people_with_roles(e.company, "purchase", "owner"),
            e.company,
            f"Bond period of bill of entry {e.boe_no} ends on {e.bond_ends:%d-%m-%Y}",
            f"{e.number} ({e.supplier.name}, {e.bonded_warehouse}) still has goods in bond: "
            f"{what}. Clear them with an ex-bond bill of entry, or ask customs to extend "
            "the period.",
            f"#/companies/{e.company_id}/bills-of-entry?view={e.pk}",
        )
        e.bond_notice_sent = today
        e.save(update_fields=["bond_notice_sent"])
        sent += 1
    return sent
