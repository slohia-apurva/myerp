"""Sales invoices (Entry > Sales > Sales Invoice): the tax invoice for one or
more submitted delivery notes (Sidharth, 2026-11-20, previews 14a/14b in
mockups/sales).

Since 2026-12-17 (Sidharth, mockups/invoice-makes-delivery) people go Sales
Order → Pick List → Sales Invoice: "Create ▾ › Sales Invoice" on a picked pick
list makes a draft delivery note behind the invoice ("made_by_invoice"). The
invoice's "Goods Going Out" box changes that note's bins, bags and "Why Not
Sent"; the invoice's Submit submits the note first (same date, same transport)
and its Cancel cancels the note too. The delivery note screens stay, hidden from
the menus, for older notes, Bill and Hold and Goods Stay in Place.

A draft can also be made from a submitted note ("Create ▾ › Sales Invoice"); "Add
Pick Lists" (was "Add Delivery Notes") puts more of the customer's picked lists or
unbilled notes on it, so they go on one invoice and
one e-invoice. Notes go together only when they share the customer, Despatch
From, Bill From, the billing and shipping addresses and the credit term
(`match_key`). Quantities are what the notes sent; the rates, charges and
credit term are the orders' and cannot be changed on the invoice (Sidharth,
2026-11-20); an order's charges go on its first invoice. The transport details
come from the first note.

Submit (posting.service):
* Dr the customer for the total, with due dates from the credit term;
* Cr each item group's "Sales Ledger" for the items and charges, and Output
  CGST / SGST / IGST; the rounding to the rupee goes to Round Off;
* Dr Cost of Goods Sold, Cr "Goods Delivered but Bills not Made" for the
  note's FIFO cost (decided 2026-11-19), so cost and sale fall together.
Missing item group ledgers come back as for the goods receipt (posting.accounts)
for the screen's popup.

The e-invoice and e-way bill are made through the GST portal's API
(selling/einvoice_api.py, from 2026-12-01) once the billing GSTIN's portal
login is saved; otherwise, or when the portal is down, the invoice gives the
portal's JSON ("e-Invoice JSON") and the IRN, acknowledgement and e-way bill
numbers are typed in from the portal. The transport and shipment
details (transporter, LR / docket, dispatch date, freight) can be changed after
Submit ("Update Shipment"); they touch no ledger. The docket's tracking lives on
a shipping.Shipment kept in step by shipping/tracking.py (Sidharth, 2026-12-01).

Who may do what: sales rights (sales.view, create, submit, cancel).
"""

from __future__ import annotations

import datetime
import json
import re
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Exists, Min, OuterRef, Q, Subquery
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _branch_address, _letterhead, _money, _plain
from core import attachments, india, numbering, paging, payment, words
from core.api import Signed
from core.companies import visible_companies
from core.credit_terms import summary as term_summary
from core.items import held_as
from core.models import Item, Ledger, Party
from core.price_lists import TYPED
from posting import accounts, service
from posting import api as posting_api
from posting.service import GLLine, Voucher
from selling import discount, export_licences, order_advances
from selling.api import _charges, _company, _split, charges_gst, place_state
from selling.models import (
    DeliveryNote,
    PickList,
    SalesInvoice,
    SalesInvoiceCharge,
    SalesInvoiceDue,
    SalesInvoiceLine,
)
from shipping import tracking
from shipping.models import CLOSED, NEEDS_ACTION, CourierAccount, Shipment, Status
from tenancy.context import tenant_atomic

KIND = "sales_invoice"
ZERO = Decimal("0")
RUPEE = Decimal("1")
LIVE = (SalesInvoice.DRAFT, SalesInvoice.SUBMITTED)


def may(user, action: str) -> bool:
    return user.can(f"sales.{action}")


def _check(request, action: str) -> None:
    if not may(request.user, action):
        raise PermissionDenied("Your role may not do this with sales invoices.")


def _unit_name(unit) -> str:
    return unit.short_name or unit.name


def _dt(value) -> str:
    if not value:
        return ""
    return timezone.localtime(value).strftime("%d-%m-%Y %I:%M %p")


# Reading ---------------------------------------------------------------------


def _invoices(company):
    return SalesInvoice.objects.filter(company=company).select_related(
        "company",
        "customer__party",
        "branch",
        "bill_from",
        "credit_term",
        "transporter",
        "created_by",
        "submitted_by",
    )


def _line_out(ln: SalesInvoiceLine) -> dict:
    ol = ln.note_line.order_line
    return {
        "id": ln.pk,
        "position": ln.position,
        "item": ln.item_id,
        "item_name": ln.item.name,
        "item_number": ln.item.item_number,
        "held_as": held_as(ln.item),
        # Billed but never sent: kept out of stock, e.g. a printing cylinder (2026-12-10).
        "not_sent": not ln.item.maintain_stock,
        "description": ol.description,
        # The invoice and e-invoice carry the item's own code (a job-work service
        # its SAC); the challan carries the goods code.
        "hsn": ln.item.hsn,
        # The e-way bill carries the goods: a job-work service its Delivery HSN.
        "goods_hsn": ln.item.delivery_hsn or ln.item.hsn,
        "unit_name": _unit_name(ln.unit),
        "qty": _plain(ln.qty),
        "rate": _plain(ln.rate),
        "note_number": ln.note_line.note.number,
        "rate_source": "" if ol.rate_source == TYPED else ol.rate_source,
        "discount_pct": _plain(ln.discount_pct),
        "discount": str(ln.discount),
        "taxable": str(ln.taxable),
        "gst_rate": _plain(ln.gst_rate),
        "cgst": str(ln.cgst),
        "sgst": str(ln.sgst),
        "igst": str(ln.igst),
        "amount": str(ln.amount),
        "cost": str(ln.cost),
        **export_licences.line_out(ol),
    }


def _charge_out(c: SalesInvoiceCharge) -> dict:
    return {
        "id": c.pk,
        "item": c.item_id,
        "item_name": c.item.name,
        "sac": c.item.hsn,
        "basis": c.basis,
        "basis_label": c.get_basis_display(),
        "rate": _plain(c.rate),
        "amount": str(c.amount),
        "gst_rate": _plain(c.gst_rate),
        "cgst": str(c.cgst),
        "sgst": str(c.sgst),
        "igst": str(c.igst),
    }


def _due_rows(inv: SalesInvoice) -> list[dict]:
    """The credit term's parts as due dates, counted from the invoice date; the
    last part takes what is left."""
    total = inv.total or ZERO
    if not total:
        return []
    day = inv.invoice_date
    parts = list(inv.credit_term.parts.all()) if inv.credit_term else []
    if not parts:
        return [{"due_date": day, "amount": total}]
    rows, left = [], total
    for n, p in enumerate(parts):
        amount = left if n == len(parts) - 1 else _money(total * p.percent / 100)
        left -= amount
        rows.append({"due_date": day + datetime.timedelta(days=p.days), "amount": amount})
    return rows


def notes_of(inv: SalesInvoice) -> list[DeliveryNote]:
    return sorted(inv.delivery_notes.all(), key=lambda n: (n.note_date, n.number, n.pk))


def orders_of(notes: list[DeliveryNote]) -> list:
    found: dict = {}
    for n in notes:
        found.setdefault(n.order_id, n.order)
    return list(found.values())


def _joined(values) -> str:
    out: list[str] = []
    for v in values:
        if v and v not in out:
            out.append(v)
    return ", ".join(out)


def invoice_out(inv: SalesInvoice, lines: bool = True) -> dict:
    party = inv.customer.party
    dues = list(inv.dues.all()) if inv.status == SalesInvoice.SUBMITTED else []
    due_rows = [{"due_date": d.due_date, "amount": d.amount} for d in dues] or _due_rows(inv)
    notes = notes_of(inv)
    orders = orders_of(notes)
    data = {
        "id": inv.pk,
        "company": inv.company_id,
        "number": inv.number,
        "status": inv.status,
        "status_label": inv.get_status_display(),
        "customer": inv.customer_id,
        "customer_name": inv.customer.name,
        "customer_gstin": (inv.bill_address or {}).get("gstin") or (party.gstin if party else ""),
        "delivery_notes": [
            {
                "id": n.pk,
                "number": n.number,
                "note_date": n.note_date,
                "order": n.order_id,
                "order_number": n.order.number,
                "cost_total": str(n.cost_total),
                "status": n.status,
                "pick_list": n.pick_list_id,
                "pick_list_number": n.pick_list.number,
            }
            for n in notes
        ],
        "delivery_note_number": _joined(n.number for n in notes),
        # Made from picked lists (2026-12-17): the notes behind it are the invoice's own.
        "made_by_invoice": any(n.made_by_invoice for n in notes),
        "pick_lists": [{"id": n.pick_list_id, "number": n.pick_list.number} for n in notes],
        "pick_list_number": _joined(n.pick_list.number for n in notes),
        "orders": [{"id": o.pk, "number": o.number} for o in orders],
        "order_number": _joined(o.number for o in orders),
        "customer_po_no": _joined(o.customer_po_no for o in orders),
        "salesman_name": _joined(o.salesman.name for o in orders if o.salesman_id),
        "invoice_date": inv.invoice_date,
        "bill_from": inv.bill_from_id,
        "bill_from_name": inv.bill_from.name if inv.bill_from else "",
        "bill_from_gstin": (inv.bill_from.gstin if inv.bill_from else "") or inv.company.gstin,
        "bill_address": inv.bill_address,
        "ship_address": inv.ship_address,
        "place_of_supply": inv.place_of_supply,
        "place_of_supply_name": (
            f"{inv.place_of_supply} - {india.STATES.get(inv.place_of_supply, '')}"
            if inv.place_of_supply
            else "Outside India"
        ),
        "credit_term": inv.credit_term_id,
        "credit_term_name": inv.credit_term.name if inv.credit_term else "",
        "credit_term_summary": term_summary(inv.credit_term) if inv.credit_term else "",
        "dues": [{"due_date": d["due_date"], "amount": str(d["amount"])} for d in due_rows],
        "first_due": due_rows[0]["due_date"] if due_rows else None,
        "transporter": inv.transporter_id,
        "transporter_name": inv.transporter.name if inv.transporter else "By Customer",
        "transporter_gstin": inv.transporter.gstin if inv.transporter else "",
        "mode": inv.mode,
        "mode_label": inv.get_mode_display(),
        "vehicle_no": inv.vehicle_no,
        "distance_km": inv.distance_km,
        "lr_no": inv.lr_no,
        "lr_date": inv.lr_date,
        "dispatched_on": inv.dispatched_on,
        "freight_terms": inv.freight_terms,
        "freight_terms_label": inv.get_freight_terms_display(),
        "freight_amount": None if inv.freight_amount is None else str(inv.freight_amount),
        "shipment": tracking.out(
            tracking.shipment_of(inv),
            tracking.carriers() if lines else None,
            events=lines,
            inv=inv,
        ),
        "packages": sum((n.packages or 0) for n in notes),
        "gross_weight": _plain(sum((n.gross_weight or ZERO for n in notes), ZERO)),
        "notes": inv.notes,
        "interstate": inv.interstate,
        # The customer's Invoice Discount: before it and what it took off.
        "items_gross": str(sum((ln.taxable + ln.discount for ln in inv.lines.all()), ZERO)),
        "discount_total": str(sum((ln.discount for ln in inv.lines.all()), ZERO)),
        "discount_pcts": sorted({_plain(ln.discount_pct) for ln in inv.lines.all() if ln.discount}),
        "taxable_total": str(inv.taxable_total),
        "cgst_total": str(inv.cgst_total),
        "sgst_total": str(inv.sgst_total),
        "igst_total": str(inv.igst_total),
        "round_off": str(inv.round_off),
        "total": str(inv.total),
        "cost_total": str(inv.cost_total),
        "irn": inv.irn,
        "ack_no": inv.ack_no,
        "ack_date": inv.ack_date,
        "has_signed_qr": bool(inv.signed_qr),
        "eway_bill_no": inv.eway_bill_no,
        "eway_bill_date": inv.eway_bill_date,
        "eway_valid_until": inv.eway_valid_until,
        "eway_cancelled_at": inv.eway_cancelled_at,
        "irn_cancelled_at": inv.irn_cancelled_at,
        "needs_einvoice": einvoice_party(party),
        "eway_with_einvoice": eway_with_einvoice(inv),
        "cancel_reason": inv.cancel_reason,
        "created_by_name": inv.created_by.display_name if inv.created_by else "",
        "created_at": inv.created_at,
        "submitted_at": inv.submitted_at,
        "submitted_by_name": inv.submitted_by.display_name if inv.submitted_by else "",
    }
    held = any(n.bill_and_hold for n in notes)
    data["bill_and_hold"] = held
    if held and lines and inv.status == SalesInvoice.SUBMITTED:
        from selling.held_mail import mailed

        data["hold_mail"] = mailed(inv)
    data["in_place"] = any(n.in_place for n in notes)
    if data["in_place"] and lines:
        from selling.in_place import made

        data["in_place_made"] = made(inv)
    if party is not None and party.gst_type == Party.OVERSEAS:
        data["export"] = export_out(inv)
        if lines:
            from selling import export_licences

            data["export_rows"] = export_licences.invoice_rows(inv)
    if lines:
        from selling.invoice_pallets import load_out

        data["pallet_load"] = load_out(inv)
        # Job work: the goods' own challan and e-way bill (selling/job_work_eway.py).
        from selling import job_work_eway

        data["job_work"] = job_work_eway.out(inv)
    if lines:
        from selling.credit_notes import invoice_credited

        data["credit_notes"] = invoice_credited(inv)
        # Advances against its sales orders (order_advances.py).
        data["order_advances"] = order_advances.invoice_box(inv)
        rows = inv.lines.select_related("item", "unit", "note_line__order_line", "note_line__note")
        data["lines"] = [_line_out(ln) for ln in rows]
        data["charges"] = [_charge_out(c) for c in inv.charges.select_related("item")]
        # The "Goods Going Out" box: the draft notes this invoice made, with
        # their bins, batches and bags, as the delivery note form had them.
        from selling.delivery import _notes as note_rows
        from selling.delivery import note_out

        drafts = [n.pk for n in own_drafts(inv)] if inv.status == SalesInvoice.DRAFT else []
        data["goods"] = [
            note_out(n) for n in note_rows(inv.company).filter(pk__in=drafts).order_by("pk")
        ]
        # Whether the portal can be reached for this invoice (core/gst_portal.py):
        # the server's GSP keys and a saved login for the billing GSTIN.
        from core import gst_portal
        from core.models import GstPortalLogin

        gstin = _branch_address(inv.bill_from or inv.branch)["gstin"] if inv.branch_id else ""
        data["portal_ready"] = bool(
            gst_portal.einvoice_on()
            and gstin
            and GstPortalLogin.objects.filter(gstin=gstin).exists()
        )
    return data


def export_out(inv: SalesInvoice) -> dict:
    """The invoice's Export Details (overseas customers only)."""
    from selling.declarations import applying
    from selling.export_invoice import shipment_out
    from selling.export_letters import COLLECTION, _order_terms
    from selling.export_licences import invoice_fob

    fob_fc, fob_inr = invoice_fob(inv)
    value_fc = (inv.total / inv.export_rate).quantize(Decimal("0.01")) if inv.export_rate else None
    country = inv.customer.party.country if inv.customer.party_id else ""
    return {
        "currency": inv.export_currency,
        "rate": _plain(inv.export_rate) if inv.export_rate else "",
        "terms": inv.export_terms,
        "port_of_loading": inv.port_of_loading,
        "port_of_discharge": inv.port_of_discharge,
        "freight": str(inv.export_freight) if inv.export_freight is not None else "",
        "insurance": str(inv.export_insurance) if inv.export_insurance is not None else "",
        "shipping_bill_no": inv.shipping_bill_no,
        "shipping_bill_date": inv.shipping_bill_date,
        "value_fc": str(value_fc) if value_fc is not None else None,
        "fob_fc": str(fob_fc) if fob_fc is not None else None,
        "fob_inr": str(fob_inr) if fob_inr is not None else None,
        "country": str(country or ""),
        "shipment": shipment_out(inv),
        # D/P, D/A or LC: the bank's covering letter and bill of exchange print.
        "collection": _order_terms(inv)[0].get("payment") in COLLECTION,
        # Export Declarations that print with this invoice (selling/declarations.py).
        "declarations": [{"id": d.pk, "name": d.name} for d in applying(inv)],
    }


class ExportSerializer(serializers.Serializer):
    currency = serializers.CharField(max_length=3, required=False, allow_blank=True, default="")
    rate = serializers.DecimalField(
        max_digits=18, decimal_places=6, required=False, allow_null=True, min_value=0
    )
    terms = serializers.ChoiceField(
        choices=SalesInvoice.EXPORT_TERMS, required=False, allow_blank=True, default=""
    )
    port_of_loading = serializers.CharField(
        max_length=6, required=False, allow_blank=True, default=""
    )
    port_of_discharge = serializers.CharField(
        max_length=60, required=False, allow_blank=True, default=""
    )
    freight = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, allow_null=True, min_value=0
    )
    insurance = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, allow_null=True, min_value=0
    )
    shipping_bill_no = serializers.CharField(
        max_length=20, required=False, allow_blank=True, default=""
    )
    shipping_bill_date = serializers.DateField(required=False, allow_null=True)
    # The "Shipment" box (selling/export_invoice.py); left out: kept as it is.
    shipment = serializers.DictField(required=False)


def set_export(inv: SalesInvoice, data: dict) -> None:
    """Export Details, on a draft or a submitted invoice: they post nothing.
    The shipping bill is typed after Submit; with it the export counts on the
    licences (Sidharth, 2026-12-09)."""
    errors = {}
    currency = data.get("currency", "").strip().upper()
    if currency and not re.fullmatch(r"[A-Z]{3}", currency):
        errors["currency"] = ["Give the currency as its 3-letter code (USD, EUR, GBP)."]
    if currency == "INR":
        errors["currency"] = ["An export invoice carries the foreign currency it is sold in."]
    rate = data.get("rate")
    if rate is not None and rate <= 0:
        errors["rate"] = ["Give the customs exchange rate, rupees for one unit of the currency."]
    port = re.sub(r"\s", "", data.get("port_of_loading", "")).upper()
    if port and not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3,4}", port):
        errors["port_of_loading"] = ["Give the port code, as INCCU1 or INNSA1."]
    sb = re.sub(r"\s", "", data.get("shipping_bill_no", ""))
    if sb and not sb.isdigit():
        errors["shipping_bill_no"] = ["A shipping bill number is digits only."]
    if sb and inv.status != SalesInvoice.SUBMITTED:
        errors["shipping_bill_no"] = ["Type the shipping bill after Submit."]
    day = data.get("shipping_bill_date")
    if sb and not day:
        errors["shipping_bill_date"] = ["Give the shipping bill date."]
    elif day and day < inv.invoice_date:
        errors["shipping_bill_date"] = ["The shipping bill is dated before the invoice."]
    elif day and day > timezone.localdate():
        errors["shipping_bill_date"] = ["The shipping bill date is in the future."]
    ordered = order_currency_of(inv)
    if ordered and currency and currency != ordered:
        errors["currency"] = [f"The order is in {ordered}; the invoice is in it too."]
    if (
        ordered
        and inv.status != SalesInvoice.DRAFT
        and inv.export_rate is not None
        and rate != inv.export_rate
    ):
        errors["rate"] = ["The lines were priced at this rate on Submit; it cannot change now."]
    if errors:
        raise ValidationError(errors)
    inv.export_currency, inv.export_rate = currency, rate
    if "shipment" in data:
        from selling.export_invoice import clean_shipment

        inv.shipment = clean_shipment(inv, data["shipment"])
    inv.export_terms = data.get("terms", "")
    inv.port_of_loading = port
    inv.port_of_discharge = data.get("port_of_discharge", "").strip()
    inv.export_freight, inv.export_insurance = data.get("freight"), data.get("insurance")
    inv.shipping_bill_no = sb
    inv.shipping_bill_date = day if sb else None
    from selling.export_licences import invoice_fob

    if inv.status == SalesInvoice.DRAFT:
        from selling.order_currency import reprice

        reprice(inv)
    fob, _ = invoice_fob(inv)
    if fob is not None and fob <= 0 and inv.total > 0:
        raise ValidationError(
            {"freight": ["Freight and insurance come to the whole invoice value."]}
        )


def order_currency_of(inv: SalesInvoice) -> str:
    """The foreign currency the invoice's orders were priced in, or ""."""
    found = (
        inv.lines.exclude(note_line__order_line__fc_rate=None)
        .values_list("note_line__note__order__currency", flat=True)
        .first()
    )
    return found if found and found != "INR" else ""


def export_problems(inv: SalesInvoice) -> list[str]:
    """What an overseas customer's invoice needs before Submit."""
    party = inv.customer.party
    if party is None or party.gst_type != Party.OVERSEAS:
        return []
    missing = [
        label
        for value, label in (
            (inv.export_currency, "Currency"),
            (inv.export_rate, "Exchange Rate"),
            (inv.port_of_loading, "Port Of Loading"),
        )
        if not value
    ]
    if missing:
        return [f'Fill in {", ".join(missing)} under "Export Details" before Submit.']
    return []


def _fresh(inv: SalesInvoice) -> dict:
    return invoice_out(_invoices(inv.company).get(pk=inv.pk))


def brief(inv: SalesInvoice | None) -> dict | None:
    """What a delivery note shows of its invoice."""
    if inv is None:
        return None
    return {
        "id": inv.pk,
        "number": inv.number,
        "status": inv.status,
        "status_label": inv.get_status_display(),
    }


def live_invoice(n: DeliveryNote) -> SalesInvoice | None:
    return next((i for i in n.invoices.all() if i.status in LIVE), None)


def eway_with_einvoice(inv: SalesInvoice) -> bool:
    """Whether the portal can make the e-way bill with the e-invoice: only for
    goods. An invoice of services alone (job work billed under its SAC) gets
    its e-way bill on the e-way bill portal, under the goods' Delivery HSN."""
    return inv.lines.exclude(item__item_type=Item.SERVICE).exists()


def einvoice_party(party: Party | None) -> bool:
    """An e-invoice is made for a registered business customer, an SEZ or an
    export; not for a consumer or an unregistered buyer."""
    return party is not None and (
        party.gst_type in Party.NEEDS_GSTIN or party.gst_type == Party.OVERSEAS
    )


# Making one from a delivery note -------------------------------------------------


def _price(ln, interstate: bool) -> None:
    """The line's value at its rate less its Invoice Discount, and its GST."""
    gross = _money(ln.qty * ln.rate)
    ln.discount = discount.amount(gross, ln.discount_pct)
    ln.taxable = gross - ln.discount
    ln.cgst, ln.sgst, ln.igst = _split(_money(ln.taxable * ln.gst_rate / 100), interstate)
    ln.amount = ln.taxable + ln.cgst + ln.sgst + ln.igst


def _totals(inv: SalesInvoice, lines: list, charges: list) -> None:
    both = [*lines, *charges]
    inv.taxable_total = sum((x.taxable for x in lines), ZERO) + sum(
        (c.amount for c in charges), ZERO
    )
    inv.cgst_total = sum((x.cgst for x in both), ZERO)
    inv.sgst_total = sum((x.sgst for x in both), ZERO)
    inv.igst_total = sum((x.igst for x in both), ZERO)
    exact = inv.taxable_total + inv.cgst_total + inv.sgst_total + inv.igst_total
    inv.total = exact.quantize(RUPEE, rounding=ROUND_HALF_UP)
    inv.round_off = inv.total - exact


def term_of(n: DeliveryNote):
    """The credit term a note bills with: its order's, else the customer's."""
    party = n.customer.party
    return n.order.credit_term or (party.credit_term if party else None)


def _same(value) -> str:
    return json.dumps(value or {}, sort_keys=True, default=str)


def match_key(n: DeliveryNote) -> tuple:
    """What notes on one invoice must share: one customer, one despatch place and
    Bill From (one e-way bill, one series), one billing and shipping address and
    one credit term."""
    term = term_of(n)
    return (
        n.company_id,
        n.customer_id,
        n.branch_id,
        n.bill_from_id or n.order.bill_from_id,
        _same(n.order.bill_address),
        _same(n.ship_address),
        n.interstate,
        term.pk if term else None,
    )


def unbilled(company, customer_id) -> list[DeliveryNote]:
    """The customer's submitted notes that are on no live invoice."""
    return list(
        DeliveryNote.objects.filter(
            company=company, customer_id=customer_id, status=DeliveryNote.SUBMITTED
        )
        .exclude(invoices__status__in=LIVE)
        .select_related("order", "customer__party", "order__credit_term")
        .order_by("note_date", "number")
    )


def _billed_before(inv: SalesInvoice, order) -> bool:
    """Whether another live invoice bills a note of this order (and so carried
    its charges)."""
    others = SalesInvoice.objects.filter(delivery_notes__order=order, status__in=LIVE)
    return others.exclude(pk=inv.pk).exists()


def make(n: DeliveryNote, user) -> SalesInvoice:
    """A draft invoice for everything the note sent."""
    o = n.order
    party = n.customer.party
    bill = o.bill_address or {}
    with_gst = charges_gst(party)
    inv = SalesInvoice.objects.create(
        company=n.company,
        customer=n.customer,
        branch=n.branch,
        bill_from=n.bill_from or o.bill_from,
        invoice_date=max(timezone.localdate(), n.note_date),
        bill_address=bill,
        ship_address=n.ship_address,
        place_of_supply=place_state(party.state_code, bill) if with_gst else "",
        credit_term=term_of(n),
        transporter=n.transporter,
        mode=n.mode,
        vehicle_no=n.vehicle_no,
        distance_km=n.distance_km,
        lr_no=n.lr_no,
        lr_date=n.lr_date,
        interstate=n.interstate,
        created_by=user,
    )
    if o.currency != "INR":
        # Sold in the customer's currency: the invoice is in it, and its ports and
        # terms start from the order's (the customs rate is typed on the invoice).
        d = o.export_details or {}
        inv.export_currency = o.currency
        inv.export_terms = (
            d.get("incoterm", "")
            if d.get("incoterm") in {c for c, _ in SalesInvoice.EXPORT_TERMS}
            else ""
        )
        inv.port_of_loading = d.get("port_of_loading", "")
        inv.port_of_discharge = d.get("port_of_discharge", "")
        inv.save(
            update_fields=[
                "export_currency",
                "export_terms",
                "port_of_loading",
                "port_of_discharge",
            ]
        )
    _fill(inv, [n])
    return inv


def _fill(inv: SalesInvoice, notes: list[DeliveryNote]) -> None:
    """The invoice's lines and charges for these notes, at the orders' rates."""
    notes = sorted(notes, key=lambda n: (n.note_date, n.number, n.pk))
    inv.delivery_notes.set(notes)
    inv.lines.all().delete()
    inv.charges.all().delete()
    lines, by_order = [], defaultdict(list)
    for n in notes:
        for nl in (
            n.lines.select_related("item", "unit", "order_line")
            .filter(qty__gt=0)
            .order_by("position")
        ):
            ln = SalesInvoiceLine(
                invoice=inv,
                position=len(lines) + 1,
                note_line=nl,
                item=nl.item,
                unit=nl.unit,
                qty=nl.qty,
                rate=nl.rate,
                discount_pct=nl.order_line.discount_pct,
                gst_rate=nl.gst_rate,
                cost=nl.cost,
            )
            _price(ln, inv.interstate)
            lines.append(ln)
            by_order[n.order_id].append(ln)
    SalesInvoiceLine.objects.bulk_create(lines)
    charges = []
    for o in orders_of(notes):
        if _billed_before(inv, o):
            continue
        given = [
            {"item": c.item, "basis": c.basis, "rate": c.rate, "gst_rate": c.gst_rate}
            for c in o.charges.select_related("item")
        ]
        if given:
            charges += _order_charges(inv, o, given, by_order[o.pk], len(charges))
    SalesInvoiceCharge.objects.bulk_create(charges)
    inv.cost_total = sum((n.cost_total for n in notes), ZERO)
    latest = max(n.note_date for n in notes)
    if inv.invoice_date < latest:
        inv.invoice_date = latest
    _totals(inv, lines, charges)
    inv.save()
    from selling.order_currency import reprice

    reprice(inv)


def _order_charges(inv: SalesInvoice, o, given: list[dict], lines: list, before: int) -> list:
    """An order's charges worked out on its lines billed here (a share of the
    items' value or a rate per unit counts what is billed here)."""
    found = _charges(
        given,
        lines,
        o,
        charges_gst(inv.customer.party),
        inv.interstate,
        {"order_date": inv.invoice_date},
    )
    return [
        SalesInvoiceCharge(
            invoice=inv,
            position=before + k,
            item=c.item,
            basis=c.basis,
            rate=c.rate,
            amount=c.amount,
            gst_rate=c.gst_rate,
            cgst=c.cgst,
            sgst=c.sgst,
            igst=c.igst,
        )
        for k, c in enumerate(found, start=1)
    ]


# Saving a draft ----------------------------------------------------------------


class TransportSerializer(serializers.Serializer):
    transporter = serializers.IntegerField(required=False, allow_null=True)
    mode = serializers.ChoiceField(choices=DeliveryNote.MODES, default=DeliveryNote.ROAD)
    vehicle_no = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    distance_km = serializers.IntegerField(required=False, allow_null=True, min_value=0)
    lr_no = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    lr_date = serializers.DateField(required=False, allow_null=True)
    dispatched_on = serializers.DateField(required=False, allow_null=True)
    freight_terms = serializers.ChoiceField(
        choices=SalesInvoice.FREIGHT_TERMS, required=False, allow_blank=True, default=""
    )
    freight_amount = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=0, required=False, allow_null=True
    )


class GoodsSerializer(serializers.Serializer):
    """The "Goods Going Out" box: one draft note made by this invoice."""

    note = serializers.IntegerField()
    bins = serializers.ListField(child=serializers.DictField(), required=False)
    reasons = serializers.ListField(child=serializers.DictField(), required=False)
    packages = serializers.IntegerField(required=False, allow_null=True, min_value=0)
    gross_weight = serializers.DecimalField(
        max_digits=18, decimal_places=6, required=False, allow_null=True, min_value=Decimal("0")
    )


class InvoiceSerializer(TransportSerializer):
    invoice_date = serializers.DateField()
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    # The delivery notes to bill (the ones on it, plus any "Add Pick Lists" picks).
    delivery_notes = serializers.ListField(child=serializers.IntegerField(), required=False)
    # Picked pick lists to add: each gets a draft note made by this invoice.
    pick_lists = serializers.ListField(child=serializers.IntegerField(), required=False)
    goods = GoodsSerializer(many=True, required=False)
    submit = serializers.BooleanField(required=False, default=False)


def _set_transport(inv: SalesInvoice, data: dict) -> None:
    transporter = None
    if data.get("transporter"):
        transporter = CourierAccount.objects.filter(
            pk=data["transporter"], company=inv.company
        ).first()
        if transporter is None:
            raise ValidationError({"transporter": ["Pick a transporter from the list."]})
        if not transporter.is_active and transporter.pk != inv.transporter_id:
            raise ValidationError({"transporter": [f"{transporter.name} is disabled."]})
    inv.transporter = transporter
    inv.mode = data.get("mode") or DeliveryNote.ROAD
    inv.vehicle_no = re.sub(r"[^A-Z0-9]", "", data.get("vehicle_no", "").upper())
    inv.distance_km = data.get("distance_km")
    inv.lr_no = data.get("lr_no", "").strip()
    inv.lr_date = data.get("lr_date")
    errors = {}
    today = timezone.localdate()
    for field, label in (("dispatched_on", "dispatch"), ("lr_date", "LR")):
        if data.get(field) and data[field] > today:
            errors[field] = [f"The {label} date is in the future."]
    if inv.lr_no and not tracking.docket(inv.lr_no):
        errors["lr_no"] = ["Type the LR or docket number in letters and digits."]
    elif inv.lr_no and inv.transporter and inv.transporter.carrier_id:
        from tenancy.models import Carrier

        carrier = Carrier.objects.filter(pk=inv.transporter.carrier_id).first()
        number = tracking.docket(inv.lr_no)
        if carrier and carrier.awb_pattern and not re.fullmatch(carrier.awb_pattern, number):
            hint = f" ({carrier.awb_hint})" if carrier.awb_hint else ""
            errors["lr_no"] = [f"This does not look like a {carrier.name} number{hint}."]
    if errors:
        raise ValidationError(errors)
    inv.dispatched_on = data.get("dispatched_on")
    inv.freight_terms = data.get("freight_terms", "")
    inv.freight_amount = data.get("freight_amount")


def _pick_notes(
    inv: SalesInvoice, ids: list[int], made: list[DeliveryNote] = ()
) -> list[DeliveryNote]:
    """The notes asked for, each on this invoice already or unbilled and
    matching it."""
    have = {n.pk: n for n in inv.delivery_notes.select_related("order", "customer__party")}
    free = {n.pk: n for n in unbilled(inv.company, inv.customer_id)}
    free.update({n.pk: n for n in made})  # just made for added pick lists
    if not ids:
        raise ValidationError({"delivery_notes": ["Keep at least one pick list."]})
    first = next(iter(have.values()), None)
    key = match_key(first) if first else None
    picked, errors = [], []
    for pk in dict.fromkeys(ids):
        n = have.get(pk) or free.get(pk)
        if n is None:
            errors.append("Pick delivery notes of this customer that are not billed yet.")
        elif key is not None and pk not in have and match_key(n) != key:
            errors.append(
                f"{n.number} goes from another place, to another address or on another "
                "credit term, so it needs an invoice of its own."
            )
        else:
            picked.append(n)
    if errors:
        raise ValidationError({"delivery_notes": list(dict.fromkeys(errors))})
    return picked


def pick_key(p: PickList) -> tuple:
    """`match_key` of the note a picked list would make."""
    o = p.order
    party = o.customer.party
    term = o.credit_term or (party.credit_term if party else None)
    return (
        p.company_id,
        o.customer_id,
        p.branch_id,
        o.bill_from_id,
        _same(o.bill_address),
        _same(o.ship_address),
        o.interstate,
        term.pk if term else None,
    )


def ready_lists(company, customer_id) -> list[PickList]:
    """The customer's picked lists with no live delivery note yet."""
    return list(
        PickList.objects.filter(
            company=company, order__customer_id=customer_id, status=PickList.PICKED
        )
        .exclude(delivery_notes__status__in=[DeliveryNote.DRAFT, DeliveryNote.SUBMITTED])
        .filter(lines__isnull=False)
        .distinct()
        .select_related("order__customer__party", "order__credit_term")
        .order_by("pk")
    )


def _note_for(p: PickList, user) -> DeliveryNote:
    """The draft note behind the invoice for a picked list."""
    from selling import delivery

    n = delivery.make(p, user)
    n.made_by_invoice = True
    n.save(update_fields=["made_by_invoice"])
    return n


def from_pick_list(p: PickList, user) -> SalesInvoice:
    """ "Create ▾ › Sales Invoice" on a picked list: its draft invoice (made if
    new), with a draft delivery note behind it."""
    from selling import delivery

    if (n := delivery.live_note(p)) is not None:
        if (inv := live_invoice(n)) is not None:
            if inv.status == SalesInvoice.SUBMITTED:
                raise ValidationError(
                    {"detail": f"Pick list {p.number} is billed on {inv.number} already."}
                )
            return inv
        if n.status == DeliveryNote.DRAFT:  # a draft made by hand: the invoice takes it over
            n.made_by_invoice = True
            n.save(update_fields=["made_by_invoice"])
        return make(n, user)
    if p.status != PickList.PICKED:
        raise ValidationError(
            {"detail": "Submit the pick list first: an invoice is made from a picked list."}
        )
    if not p.lines.exists():
        raise ValidationError({"detail": "Nothing was picked on this list."})
    return make(_note_for(p, user), user)


def _goods(n: DeliveryNote, inv: SalesInvoice, row: dict | None) -> None:
    """Keep a note made by the invoice in step: its date and transport are the
    invoice's; `row` changes its bins, bags and reasons."""
    from selling import delivery

    data = {
        "note_date": inv.invoice_date,
        "transporter": inv.transporter_id,
        "mode": inv.mode,
        "vehicle_no": inv.vehicle_no,
        "distance_km": inv.distance_km,
        "lr_no": inv.lr_no,
        "lr_date": inv.lr_date,
        "packages": n.packages,
        "gross_weight": n.gross_weight,
        "notes": n.notes,
    }
    if row is not None:
        if "packages" in row:
            data["packages"] = row["packages"]
        if "gross_weight" in row:
            data["gross_weight"] = row["gross_weight"]
        if "bins" in row:
            bins = delivery.BinSerializer(data=row["bins"], many=True)
            bins.is_valid(raise_exception=True)
            data["bins"] = bins.validated_data
        if "reasons" in row:
            reasons = delivery.ReasonSerializer(data=row["reasons"], many=True)
            reasons.is_valid(raise_exception=True)
            data["reasons"] = reasons.validated_data
    delivery._save(n, data)


def own_drafts(inv: SalesInvoice) -> list[DeliveryNote]:
    """The draft notes this invoice made and will submit."""
    return [n for n in notes_of(inv) if n.made_by_invoice and n.status == DeliveryNote.DRAFT]


def _save(inv: SalesInvoice, data: dict, user=None) -> None:
    ids = data.get("delivery_notes")
    if data.get("pick_lists"):
        have = notes_of(inv)
        key = match_key(have[0]) if have else None
        ready = {p.pk: p for p in ready_lists(inv.company, inv.customer_id)}
        ids = list(ids if ids is not None else [n.pk for n in have])
        made = []
        for pk in dict.fromkeys(data["pick_lists"]):
            p = ready.get(pk)
            if p is None:
                raise ValidationError(
                    {"pick_lists": ["Pick picked lists of this customer not billed yet."]}
                )
            if key is not None and pick_key(p) != key:
                raise ValidationError(
                    {
                        "pick_lists": [
                            f"{p.number} goes from another place, to another address or on "
                            "another credit term, so it needs an invoice of its own."
                        ]
                    }
                )
            made.append(_note_for(p, user or inv.created_by))
            ids.append(made[-1].pk)
    else:
        made = []
    if ids is not None:
        notes = _pick_notes(inv, ids, made)
        if {n.pk for n in notes} != set(inv.delivery_notes.values_list("pk", flat=True)):
            dropped = inv.delivery_notes.exclude(pk__in=[n.pk for n in notes])
            for n in dropped.filter(made_by_invoice=True, status=DeliveryNote.DRAFT):
                n.status = DeliveryNote.CANCELLED  # its pick list is free to bill again
                n.cancel_reason = "Taken off its draft invoice"
                n.save(update_fields=["status", "cancel_reason"])
            _fill(inv, notes)
    _set_transport(inv, data)
    inv.invoice_date = data["invoice_date"]
    drafts = own_drafts(inv)
    if drafts:
        rows = {g["note"]: g for g in data.get("goods") or []}
        for n in drafts:
            _goods(n, inv, rows.get(n.pk))
        _fill(inv, notes_of(inv))
        inv.invoice_date = data["invoice_date"]
    latest = max(n.note_date for n in inv.delivery_notes.all())
    if data["invoice_date"] < latest:
        raise ValidationError(
            {
                "invoice_date": [
                    f"The delivery note is dated {latest:%d-%m-%Y}; "
                    "date the invoice on or after it."
                ]
            }
        )
    inv.notes = data.get("notes", "").strip()
    inv.save()
    tracking.sync(inv)


# Posting -------------------------------------------------------------------------


def _side(ledger: Ledger, value: Decimal, remarks: str = "") -> GLLine:
    if value >= 0:
        return GLLine(ledger, debit=value, remarks=remarks)
    return GLLine(ledger, credit=-value, remarks=remarks)


def _needs(inv: SalesInvoice) -> list[tuple[str, object, tuple]]:
    """Each line and charge with the item group ledgers it posts to."""
    both, sales = (accounts.SALES, accounts.COGS), (accounts.SALES,)
    out = [
        (f"Line {ln.position}", ln.item, both if ln.cost else sales)
        for ln in inv.lines.select_related("item__item_group")
    ]
    out += [
        (f"Charge {c.item.name}", c.item, (accounts.SALES,))
        for c in inv.charges.select_related("item__item_group")
    ]
    return out


def ledgers_refusal(inv: SalesInvoice, user) -> dict | None:
    """Every main item group whose Sales (or COGS) ledger is not set, at once,
    for the screen's popup."""
    rows: dict[int, dict] = {}
    for label, item, needs in _needs(inv):
        for r in accounts.missing_accounts(inv.company, [(0, item)], needs):
            row = rows.setdefault(r["group"], {**r, "missing": [], "lines": []})
            row["missing"] += [m for m in r["missing"] if m not in row["missing"]]
            text = f"{label} {item.name}" if label.startswith("Line") else label
            if text not in row["lines"]:
                row["lines"].append(text)
    if not rows:
        return None
    names = ", ".join(r["group_name"] for r in rows.values())
    return {
        "detail": f"Set the ledgers of item group {names} for {inv.company} "
        "(Masters > Item groups) before Submit.",
        "missing_accounts": list(rows.values()),
        "may_set": user.can("masters.edit"),
        "company": inv.company.pk,
    }


def _gl(inv: SalesInvoice) -> list[GLLine]:
    company = inv.company
    sales: dict[int, list] = {}
    cogs: dict[int, list] = {}
    for ln in inv.lines.select_related("item__item_group"):
        led = accounts.sales_ledger(company, ln.item)
        sales.setdefault(led.pk, [led, ZERO])[1] += ln.taxable
        if ln.cost:
            led = accounts.cogs_ledger(company, ln.item)
            cogs.setdefault(led.pk, [led, ZERO])[1] += ln.cost
    for c in inv.charges.select_related("item__item_group"):
        led = accounts.sales_ledger(company, c.item)
        sales.setdefault(led.pk, [led, ZERO])[1] += c.amount
    gl = [GLLine(inv.customer, debit=inv.total, remarks=f"Invoice {inv.number}".strip())]
    gl += [GLLine(led, credit=v) for led, v in sales.values() if v]
    for code, value in (
        (accounts.OUTPUT_CGST, inv.cgst_total),
        (accounts.OUTPUT_SGST, inv.sgst_total),
        (accounts.OUTPUT_IGST, inv.igst_total),
    ):
        if value:
            gl.append(GLLine(accounts.system_ledger(company, code), credit=value))
    if inv.round_off:
        gl.append(_side(accounts.system_ledger(company, accounts.ROUND_OFF), -inv.round_off))
    cost = sum((v for _led, v in cogs.values()), ZERO)
    if cost:
        gl += [GLLine(led, debit=v, remarks="Cost of goods billed") for led, v in cogs.values()]
        gdnb = accounts.system_ledger(company, accounts.GOODS_DELIVERED_NOT_BILLED)
        note = ", ".join(n.number for n in notes_of(inv))
        gl.append(GLLine(gdnb, credit=cost, remarks=f"Goods of {note} billed"[:200]))
    # A foreign currency advance against the order, adjusted at its own rate.
    return gl + order_advances.gl_lines(inv)


def refused(inv: SalesInvoice, user) -> Response | None:
    """Why Submit cannot go ahead, answered without raising so a draft just
    saved is kept ("id")."""
    if not may(user, "submit"):
        return None
    if found := attachments.refuse_submit(inv, KIND):
        return found
    from selling import delivery

    for n in own_drafts(inv):  # the goods first, as Submit sends them first
        if (answer := delivery.refused(n, user, by_invoice=True)) is not None:
            answer.data["id"] = inv.pk
            answer.data["note"] = n.pk
            return answer
    if refusal := ledgers_refusal(inv, user):
        return Response({**refusal, "id": inv.pk}, status=400)
    return None


def _send_goods(inv: SalesInvoice, user) -> None:
    """Submit the draft notes this invoice made, dated with it, and take their
    FIFO cost onto the invoice's lines. A refusal raises, so nothing is kept."""
    from selling import delivery

    drafts = own_drafts(inv)
    if not drafts:
        return
    for n in DeliveryNote.objects.select_for_update().filter(pk__in=[n.pk for n in drafts]):
        if n.note_date != inv.invoice_date:
            n.note_date = inv.invoice_date
            n.save(update_fields=["note_date"])
        if not delivery._sending(n):
            raise ValidationError(
                {"detail": "Nothing is being sent: give a quantity on at least one line."}
            )
        if found := delivery.problems(n):
            raise ValidationError(
                {"detail": "This invoice cannot be submitted yet.", "problems": found}
            )
        delivery._submit(n, user, by_invoice=True)
    for ln in inv.lines.select_related("note_line"):
        if ln.note_line_id and ln.cost != ln.note_line.cost:
            ln.cost = ln.note_line.cost
            ln.save(update_fields=["cost"])
    inv.cost_total = sum((n.cost_total for n in notes_of(inv)), ZERO)
    inv.save(update_fields=["cost_total"])


def _submit(inv: SalesInvoice, user) -> None:
    if not may(user, "submit"):
        raise PermissionDenied("Your role may save drafts but not submit them.")
    attachments.require_file(inv, KIND)
    if not inv.lines.exists():
        raise ValidationError({"detail": "There is nothing to bill."})
    if problems := export_problems(inv):
        raise ValidationError({"detail": problems[0]})
    from selling.invoice_pallets import problems as load_problems

    if found := load_problems(inv):
        raise ValidationError({"detail": found[0]})
    from selling import job_work_eway

    if why := job_work_eway.missing(inv):
        raise ValidationError({"eway_sub_type": [why]})
    _send_goods(inv, user)
    ids = list(inv.delivery_notes.values_list("pk", flat=True))
    for n in DeliveryNote.objects.select_for_update().filter(pk__in=ids).order_by("pk"):
        if n.status != DeliveryNote.SUBMITTED:
            raise ValidationError(
                {"detail": f"Delivery note {n.number or 'draft'} is not submitted."}
            )
        billed = n.invoices.filter(status=SalesInvoice.SUBMITTED).exclude(pk=inv.pk)
        if billed.exists():
            raise ValidationError({"detail": f"Delivery note {n.number} is billed already."})
    from selling import in_place

    staying = in_place.is_in_place(inv)
    if staying:
        in_place.check_invoice(inv, user)
    if refusal := ledgers_refusal(inv, user):
        raise accounts.AccountsMissing(refusal)
    # Advances against the invoice's sales orders: what it adjusts is fixed now.
    order_advances.fix(inv)
    inv.number = numbering.next_document_number(
        inv.company, KIND, inv.invoice_date, inv.bill_from or inv.branch, doc=inv
    )
    voucher = Voucher(inv.company, inv.branch, inv.invoice_date, KIND, inv.pk, inv.number, user)
    service.post(voucher, gl=_gl(inv))
    inv.dues.all().delete()
    SalesInvoiceDue.objects.bulk_create(
        [
            SalesInvoiceDue(invoice=inv, position=k, due_date=d["due_date"], amount=d["amount"])
            for k, d in enumerate(_due_rows(inv), start=1)
        ]
    )
    inv.status = SalesInvoice.SUBMITTED
    inv.submitted_at = timezone.now()
    inv.submitted_by = user
    inv.save()
    tracking.sync(inv, user)  # the shipment takes the invoice number
    if staying:  # the buying company's order, receipt and bill, submitted
        in_place.after_invoice(inv, user)


def _cancel(inv: SalesInvoice, user, reason: str) -> None:
    from selling.models import CreditNote

    credited = inv.credit_notes.filter(status=CreditNote.SUBMITTED)
    if credited.exists():
        numbers = ", ".join(n.number for n in credited)
        raise ValidationError(
            {"detail": f"Cancel credit note {numbers} first: it is against this invoice."}
        )
    from selling.receipts import covering as received_by

    if received := received_by(inv):
        raise ValidationError(
            {"detail": f"Receipt {received} is against this invoice; cancel it first."}
        )
    from posting.journal import against_bill

    if journals := against_bill(sales_invoice=inv):
        raise ValidationError(
            {"detail": f"Journal entry {journals} is against this invoice; cancel it first."}
        )
    inv.credit_notes.filter(status=CreditNote.DRAFT).update(
        status=CreditNote.CANCELLED, cancel_reason=f"Invoice cancelled: {reason}"[:200]
    )
    if inv.status == SalesInvoice.SUBMITTED:
        from selling.in_place import undo

        undo(inv, user, reason)  # the buying company's entries go first
        service.cancel(KIND, inv.pk, user)
    inv.status = SalesInvoice.CANCELLED
    inv.cancel_reason = reason[:200]
    inv.save()
    from selling import delivery

    # The notes it made go with it: the goods back in their bins, the pick list
    # picked again, ready for a new invoice.
    for n in inv.delivery_notes.filter(made_by_invoice=True).exclude(status=DeliveryNote.CANCELLED):
        delivery._cancel(n, user, f"Sales invoice {inv.number or '(draft)'} cancelled: {reason}")
    tracking.sync(inv, user)


def _posting_preview(inv: SalesInvoice) -> dict:
    """What Submit will post; a ledger not yet set shows as missing."""
    company = inv.company
    rows: list[dict] = [posting_api.ledger_row(inv.customer, debit=inv.total)]
    sales: dict[object, Decimal] = defaultdict(lambda: ZERO)
    cogs: dict[object, Decimal] = defaultdict(lambda: ZERO)
    ledgers: dict[object, Ledger | None] = {}

    def find(fn, item, label):
        try:
            led = fn(company, item)
        except ValidationError:
            key = f"{label} of item group {accounts.main_group(item)} not set"
            ledgers[key] = None
            return key
        ledgers[led.pk] = led
        return led.pk

    from selling import delivery

    # Goods still on a draft note this invoice made: its Submit sends them, so the
    # cost goes straight from stock (through "Goods Delivered but Bills not Made",
    # the same day) and is worked out now by FIFO.
    stock: dict[object, Decimal] = defaultdict(lambda: ZERO)
    used: dict[int, Decimal] = {}
    short = []
    for ln in inv.lines.select_related("item__item_group", "note_line__note").prefetch_related(
        "note_line__bins"
    ):
        sales[find(accounts.sales_ledger, ln.item, "Sales Ledger")] += ln.taxable
        cost = ln.cost
        nl = ln.note_line
        if nl and nl.note.made_by_invoice and nl.note.status == DeliveryNote.DRAFT:
            if ln.item.maintain_stock:
                qty = sum((b.qty for b in nl.bins.all()), ZERO)
                cost = delivery._fifo_cost(nl.note, ln.item, qty, used)
                if cost is None:
                    short.append(ln.item.name)
                    continue
                if cost:
                    stock[find(accounts.stock_ledger, ln.item, "Stock Ledger")] += cost
        if cost:
            cogs[find(accounts.cogs_ledger, ln.item, "COGS/Expense Ledger")] += cost
    for c in inv.charges.select_related("item__item_group"):
        sales[find(accounts.sales_ledger, c.item, "Sales Ledger")] += c.amount

    def row(key, debit=ZERO, credit=ZERO):
        led = ledgers[key]
        return posting_api.ledger_row(led, debit, credit, "" if led else str(key))

    rows += [row(k, credit=v) for k, v in sales.items() if v]
    for code, value in (
        (accounts.OUTPUT_CGST, inv.cgst_total),
        (accounts.OUTPUT_SGST, inv.sgst_total),
        (accounts.OUTPUT_IGST, inv.igst_total),
    ):
        if value:
            rows.append(posting_api.ledger_row(accounts.system_ledger(company, code), credit=value))
    if inv.round_off:
        led = accounts.system_ledger(company, accounts.ROUND_OFF)
        rows.append(
            posting_api.ledger_row(led, credit=inv.round_off)
            if inv.round_off > 0
            else posting_api.ledger_row(led, debit=-inv.round_off)
        )
    cost = sum(cogs.values(), ZERO)
    from_stock = sum(stock.values(), ZERO)
    if cost:
        rows += [row(k, debit=v) for k, v in cogs.items()]
        rows += [row(k, credit=v) for k, v in stock.items() if v]
        if cost - from_stock:
            gdnb = accounts.system_ledger(company, accounts.GOODS_DELIVERED_NOT_BILLED)
            rows.append(posting_api.ledger_row(gdnb, credit=cost - from_stock))
    note = ""
    if from_stock:
        note += (
            f"The goods' cost (₹{_money(from_stock)}, FIFO now) leaves stock when this invoice is "
            'submitted; it passes through "Goods Delivered but Bills not Made" the same day. '
        )
    if cost - from_stock:
        note += (
            f"The cost (₹{_money(cost - from_stock)}, FIFO) was set aside by the delivery note; "
            "the invoice moves it to Cost of Goods Sold. "
        )
    rows += [
        posting_api.ledger_row(g.ledger, g.debit, g.credit) for g in order_advances.gl_lines(inv)
    ]
    if short:
        note = f"Not enough stock to cost {', '.join(short)} now. " + note
    return posting_api.preview(rows, note)


# The e-invoice JSON (NIC schema 1.1) -----------------------------------------------


MODE_CODES = {"road": "1", "rail": "2", "air": "3", "ship": "4"}


def _address_lines(text: str) -> tuple[str, str]:
    parts = [x.strip().rstrip(",") for x in (text or "").split("\n") if x.strip()]
    first = parts[0] if parts else ""
    rest = ", ".join(parts[1:])
    return first[:100] or "-", rest[:100]


def _pin(value) -> int | None:
    digits = re.sub(r"\D", "", str(value or ""))
    return int(digits) if len(digits) == 6 else None


def _place(name: str, a: dict, gstin: str | None = None) -> dict:
    one, two = _address_lines(a.get("address", ""))
    out = {"LglNm": name[:100], "Addr1": one}
    if gstin is not None:
        out = {"Gstin": gstin, **out}
    if two:
        out["Addr2"] = two
    out["Loc"] = (a.get("city") or "-")[:50]
    out["Pin"] = _pin(a.get("pincode"))
    out["Stcd"] = a.get("state_code") or "96"
    return out


def _num(value) -> float:
    return float(Decimal(str(value)))


def _country_code(party: Party) -> str:
    """The party's country as its 2-letter code, from the central countries list."""
    from tenancy.models import Country

    found = Country.objects.filter(name__iexact=(party.country or "").strip()).first()
    return found.code if found else ""


def einvoice_json(inv: SalesInvoice) -> list[dict]:
    """The invoice as the e-invoice portal's bulk upload takes it (a list of one).
    The e-way bill details go in with it, so the portal makes both."""
    party = inv.customer.party
    seller_place = _branch_address(inv.bill_from or inv.branch)
    bill = inv.bill_address or {}
    overseas = party.gst_type == Party.OVERSEAS
    if overseas:
        kind = "EXPWP" if inv.igst_total else "EXPWOP"
    elif party.gst_type == Party.SEZ:
        kind = "SEZWP" if inv.igst_total else "SEZWOP"
    else:
        kind = "B2B"
    seller = _place(inv.company.name, seller_place, seller_place["gstin"])
    gstin = "URP" if overseas else (bill.get("gstin") or party.gstin)
    buyer = _place(inv.customer.name, bill, gstin)
    buyer["Pos"] = "96" if overseas else inv.place_of_supply
    if overseas:
        buyer["Stcd"], buyer["Pin"] = "96", 999999
    doc = {
        "Version": "1.1",
        "TranDtls": {"TaxSch": "GST", "SupTyp": kind, "RegRev": "N", "IgstOnIntra": "N"},
        "DocDtls": {"Typ": "INV", "No": inv.number, "Dt": inv.invoice_date.strftime("%d/%m/%Y")},
        "SellerDtls": seller,
        "BuyerDtls": buyer,
    }
    if inv.branch_id != (inv.bill_from_id or inv.branch_id):
        despatch = _place(inv.company.name, _branch_address(inv.branch))
        doc["DispDtls"] = {"Nm": despatch.pop("LglNm"), **despatch}
    ship = inv.ship_address or {}
    if ship and ship.get("label") != bill.get("label"):
        doc["ShipDtls"] = _place(inv.customer.name, ship, ship.get("gstin") or None)
        if doc["ShipDtls"].get("Gstin") is None:
            doc["ShipDtls"].pop("Gstin", None)
    items = []
    k = 0
    for ln in inv.lines.select_related("item", "unit"):
        k += 1
        service_item = ln.item.item_type == Item.SERVICE
        row = {
            "SlNo": str(k),
            "PrdDesc": ln.item.name[:300],
            "IsServc": "Y" if service_item else "N",
            "HsnCd": ln.item.hsn,
            "Qty": _num(round(ln.qty, 3)),
            "Unit": ln.unit.gst_code or "OTH",
            "UnitPrice": _num(round(ln.rate, 3)),
            "TotAmt": _num(ln.taxable + ln.discount),
            "Discount": _num(ln.discount),
            "AssAmt": _num(ln.taxable),
            "GstRt": _num(ln.gst_rate),
            "IgstAmt": _num(ln.igst),
            "CgstAmt": _num(ln.cgst),
            "SgstAmt": _num(ln.sgst),
            "TotItemVal": _num(ln.amount),
        }
        items.append(row)
    for c in inv.charges.select_related("item"):
        k += 1
        value = c.amount + c.cgst + c.sgst + c.igst
        items.append(
            {
                "SlNo": str(k),
                "PrdDesc": c.item.name[:300],
                "IsServc": "Y",
                "HsnCd": c.item.hsn,
                "UnitPrice": _num(c.amount),
                "TotAmt": _num(c.amount),
                "Discount": 0,
                "AssAmt": _num(c.amount),
                "GstRt": _num(c.gst_rate),
                "IgstAmt": _num(c.igst),
                "CgstAmt": _num(c.cgst),
                "SgstAmt": _num(c.sgst),
                "TotItemVal": _num(value),
            }
        )
    doc["ItemList"] = items
    doc["ValDtls"] = {
        "AssVal": _num(inv.taxable_total),
        "CgstVal": _num(inv.cgst_total),
        "SgstVal": _num(inv.sgst_total),
        "IgstVal": _num(inv.igst_total),
        "RndOffAmt": _num(inv.round_off),
        "TotInvVal": _num(inv.total),
    }
    if overseas:
        exp = {"CntCode": _country_code(party)}
        if inv.export_currency:
            exp["ForCur"] = inv.export_currency
        if inv.port_of_loading:
            exp["Port"] = inv.port_of_loading
        if inv.shipping_bill_no:
            exp["ShipBNo"] = inv.shipping_bill_no
        if inv.shipping_bill_date:
            exp["ShipBDt"] = inv.shipping_bill_date.strftime("%d/%m/%Y")
        doc["ExpDtls"] = {k: v for k, v in exp.items() if v}
    if (inv.vehicle_no or inv.transporter_id) and eway_with_einvoice(inv):
        ewb = {"Distance": inv.distance_km or 0}
        if inv.transporter and inv.transporter.gstin:
            ewb["TransId"] = inv.transporter.gstin
        if inv.transporter:
            ewb["TransName"] = inv.transporter.name[:100]
        if inv.lr_no:
            ewb["TransDocNo"] = inv.lr_no[:15]
        if inv.lr_date:
            ewb["TransDocDt"] = inv.lr_date.strftime("%d/%m/%Y")
        if inv.vehicle_no:
            ewb["TransMode"] = MODE_CODES.get(inv.mode, "1")
            ewb["VehNo"] = inv.vehicle_no
            ewb["VehType"] = "R"
        doc["EwbDtls"] = ewb
    return [doc]


# Views -----------------------------------------------------------------------


def _invoice(request, pk: int, lock: bool = False) -> SalesInvoice:
    rows = SalesInvoice.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    inv = rows.select_related("company", "customer__party").first()
    if inv is None or "sales" not in inv.company.modules:
        raise NotFound("No such sales invoice.")
    return inv


VIEWS = (SalesInvoice.DRAFT, SalesInvoice.SUBMITTED, SalesInvoice.CANCELLED)


def _live_shipments():
    return Shipment.objects.filter(invoices=OuterRef("pk"), cancelled=False).order_by("-pk")


def _with_tracking(rows):
    """The Tracking and Last Update columns, to search and sort on: the invoice's
    live shipment's status and its last event."""
    live = _live_shipments()
    return rows.annotate(
        track_status=Subquery(live.values("status")[:1]),
        track_at=Subquery(live.values("last_event_at")[:1]),
        track_place=Subquery(live.values("last_place")[:1]),
    )


def _shipping_view(rows, view: str):
    """The despatch views of the list (Sidharth, 2026-12-01): submitted invoices
    not shipped yet, shipped and on the way, with a problem, or delivered."""
    live = _live_shipments()
    rows = rows.filter(status=SalesInvoice.SUBMITTED)
    if view == "not_shipped":
        return rows.filter(dispatched_on__isnull=True).exclude(Exists(live))
    if view == "in_transit":
        return rows.filter(Exists(live.exclude(status__in=CLOSED)))
    if view == "attention":
        return rows.filter(Exists(live.filter(status__in=NEEDS_ACTION)))
    return rows.filter(Exists(live.filter(status=Status.DELIVERED)))


SHIPPING_VIEWS = ("not_shipped", "in_transit", "attention", "delivered")


def _einvoice_column(word: str) -> Q:
    """ "e-Invoice": "Made" once it has an IRN; "Pending" for a submitted invoice to a
    customer who needs one (einvoice_party) without it yet."""
    w = word.lower()
    found = paging.NOTHING
    if w in "made":
        found |= ~Q(irn="")
    if w in "pending":
        found |= Q(
            status=SalesInvoice.SUBMITTED,
            irn="",
            customer__party__gst_type__in=[*Party.NEEDS_GSTIN, Party.OVERSEAS],
        )
    return found


# Each column search of the Sales Invoice list (SalesInvoices.tsx COLUMNS).
INVOICE_SEARCHES = {
    "number": ["number", paging.draft_number],
    "date": [paging.date_search("invoice_date")],
    "customer": ["customer__name"],
    "note": ["delivery_notes__number"],
    "due": [paging.date_search("first_due")],
    "einvoice": [_einvoice_column],
    "total": [paging.amount_search("total")],
    "status": [paging.choice_search("status", SalesInvoice.STATUSES)],
    "taxable": [paging.amount_search("taxable_total")],
    "order": ["delivery_notes__order__number"],
    "po": ["delivery_notes__order__customer_po_no"],
    "salesman": ["delivery_notes__order__salesman__name"],
    "term": ["credit_term__name"],
    "transporter": ["transporter__name", paging.empty_as("By Customer", "transporter")],
    "vehicle": ["vehicle_no"],
    "gstin": ["customer__party__gstin"],
    "docket": ["lr_no"],
    "dispatched": [paging.date_search("dispatched_on")],
    "tracking": [paging.choice_search("track_status", Status.choices), "track_place"],
    "updated": [paging.date_search("track_at")],
    "freight": [paging.amount_search("freight_amount")],
}
INVOICE_SORTS = {
    "number": "number",
    "date": "invoice_date",
    "customer": "customer__name",
    "due": "first_due",
    "einvoice": "irn",
    "total": "total",
    "status": "status",
    "taxable": "taxable_total",
    "term": "credit_term__name",
    "transporter": "transporter__name",
    "vehicle": "vehicle_no",
    "gstin": "customer__party__gstin",
    "docket": "lr_no",
    "dispatched": "dispatched_on",
    "tracking": "track_status",
    "updated": "track_at",
    "freight": "freight_amount",
}
# Columns that look through the invoice's delivery notes (more than one row each).
THROUGH_NOTES = ("note", "order", "po", "salesman")


def _invoice_page(rows, params) -> dict:
    """?page=N: one page of 25 for the Sales Invoice list (core/paging.py entry_page)."""
    if params.get("due") or params.get("sort", "").removeprefix("-") == "due":
        rows = rows.annotate(first_due=Min("dues__due_date"))
    return paging.entry_page(
        rows,
        params,
        lambda shown: [invoice_out(i, lines=False) for i in shown],
        searches=INVOICE_SEARCHES,
        sorts=INVOICE_SORTS,
        then=("-invoice_date", "-pk"),
        totals={"total": "total", "taxable": "taxable_total"},
        searched_many=any(params.get(k) for k in THROUGH_NOTES),
    )


class InvoiceListView(APIView):
    """GET ?view=draft|submitted|cancelled|all&q=text: the company's invoices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        company = _company(request, pk)
        rows = _invoices(company).prefetch_related(
            "dues", "delivery_notes__order__salesman", "shipments"
        )
        rows = _with_tracking(rows)
        view = request.query_params.get("view", "all")
        if view in VIEWS:
            rows = rows.filter(status=view)
        elif view in SHIPPING_VIEWS:
            rows = _shipping_view(rows, view)
        for word in request.query_params.get("q", "").split():
            rows = rows.filter(
                Q(number__icontains=word)
                | Q(customer__name__icontains=word)
                | Q(delivery_notes__number__icontains=word)
                | Q(delivery_notes__order__number__icontains=word)
            ).distinct()
        if "page" in request.query_params:
            return Response(_invoice_page(rows, request.query_params))
        return Response([invoice_out(i, lines=False) for i in rows[:1000]])


def _tracking_out(company) -> dict:
    run = tracking.last_run(company)
    known = tracking.carriers()
    accounts = CourierAccount.objects.filter(company=company, is_active=True)
    return {
        "last_run": None
        if run is None
        else {
            "at": run.at.isoformat(),
            "scheduled": run.scheduled,
            "checked": run.checked,
            "added": run.added,
            "failed": run.failed,
        },
        "connected": [a.name for a in accounts if tracking.connector_of(a, known)],
    }


class InvoiceTrackingView(APIView):
    """GET: when tracking was last refreshed and which transporters are connected
    (the Sales Invoice list's header). POST: "Refresh Tracking Now"."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        return Response(_tracking_out(_company(request, pk)))

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "create")
        company = _company(request, pk)
        tracking.refresh(company, user=request.user, scheduled=False)
        return Response(_tracking_out(company))


class InvoiceFromNoteView(APIView):
    """POST: a draft invoice for a submitted delivery note ("Create ▾ › Sales
    Invoice"); the note's draft if it has one already."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        from selling.delivery import _note

        _check(request, "create")
        n = _note(request, pk, lock=True)
        if (inv := live_invoice(n)) is not None:
            if inv.status == SalesInvoice.SUBMITTED:
                raise ValidationError(
                    {"detail": f"Delivery note {n.number} is billed on {inv.number} already."}
                )
            return Response(_fresh(inv))
        if n.status != DeliveryNote.SUBMITTED:
            raise ValidationError(
                {"detail": "Submit the delivery note first: an invoice is made from a sent note."}
            )
        return Response(_fresh(make(n, request.user)), status=status.HTTP_201_CREATED)


class InvoiceFromPickView(APIView):
    """POST: "Create ▾ › Sales Invoice" on a picked pick list: its draft invoice
    (made if new) with the draft delivery note behind it (2026-12-17)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        from selling.pick_lists import _pick

        _check(request, "create")
        p = _pick(request, pk, lock=True)
        fresh = not p.delivery_notes.filter(invoices__status__in=LIVE).exists()
        inv = from_pick_list(p, request.user)
        return Response(
            _fresh(inv), status=status.HTTP_201_CREATED if fresh else status.HTTP_200_OK
        )


class InvoiceMoreNotesView(APIView):
    """GET: the customer's other picked lists and unbilled delivery notes that can
    go on this draft ("Add Pick Lists")."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        inv = _invoice(request, pk)
        have = notes_of(inv)
        if inv.status != SalesInvoice.DRAFT or not have:
            return Response([])
        key = match_key(have[0])
        lists = [
            {
                "kind": "pick_list",
                "id": p.pk,
                "number": p.number,
                "note_date": None,
                "order_number": p.order.number,
                "customer_po_no": p.order.customer_po_no,
            }
            for p in ready_lists(inv.company, inv.customer_id)
            if pick_key(p) == key
        ]
        notes = [
            {
                "kind": "delivery_note",
                "id": n.pk,
                "number": n.number,
                "note_date": n.note_date,
                "order_number": n.order.number,
                "customer_po_no": n.order.customer_po_no,
            }
            for n in unbilled(inv.company, inv.customer_id)
            if match_key(n) == key
        ]
        return Response(lists + notes)


class InvoiceDetailView(APIView):
    """GET one invoice; PATCH a draft (with "submit": true, also submit it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        return Response(_fresh(_invoice(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, "create")
        inv = _invoice(request, pk, lock=True)
        if inv.status != SalesInvoice.DRAFT:
            raise ValidationError(
                {"detail": "A submitted invoice cannot be changed. Cancel it and make a new one."}
            )
        serializer = InvoiceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        _save(inv, data, request.user)
        order_advances.take_choices(inv, request.data)
        if data.get("submit"):
            if answer := refused(inv, request.user):
                return answer
            _submit(inv, request.user)
        return Response(_fresh(inv))


class InvoiceSubmitView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "submit")
        inv = _invoice(request, pk, lock=True)
        if inv.status != SalesInvoice.DRAFT:
            raise ValidationError({"detail": "This invoice is not a draft."})
        if answer := refused(inv, request.user):
            return answer
        _submit(inv, request.user)
        return Response(_fresh(inv))


class InvoiceCancelView(APIView):
    """POST {reason}: the entries are reversed and the delivery note can be
    billed again."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "cancel")
        inv = _invoice(request, pk, lock=True)
        if inv.status == SalesInvoice.CANCELLED:
            raise ValidationError({"detail": "This invoice is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(inv, request.user, reason)
        return Response(_fresh(inv))


class InvoiceAdvanceCancelView(APIView):
    """POST {advance, order}: the Owner's "Cancel adjustment" of an advance on
    a submitted invoice (order_advances.cancel_adjustment)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "view")
        if not request.user.is_owner:
            raise PermissionDenied("Only the Owner may cancel an adjustment.")
        inv = _invoice(request, pk, lock=True)
        try:
            advance, order = int(request.data.get("advance")), int(request.data.get("order"))
        except (TypeError, ValueError):
            raise ValidationError({"detail": "Say which advance and order."}) from None
        order_advances.cancel_adjustment(inv, advance, order)
        return Response(_fresh(inv))


class InvoiceTransportView(APIView):
    """POST: "Update Shipment": transporter, mode, vehicle, distance, LR / docket,
    dispatch date and freight, on a draft or a submitted invoice (they post
    nothing); the docket's shipment follows (shipping/tracking.py)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "create")
        inv = _invoice(request, pk, lock=True)
        if inv.status == SalesInvoice.CANCELLED:
            raise ValidationError({"detail": "This invoice is cancelled."})
        serializer = TransportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _set_transport(inv, dict(serializer.validated_data))
        inv.save()
        tracking.sync(inv, request.user)
        return Response(_fresh(inv))


class InvoiceExportView(APIView):
    """POST: the Export Details of an overseas customer's invoice, draft or
    submitted (they post nothing); the shipping bill only after Submit."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "create")
        inv = _invoice(request, pk, lock=True)
        if inv.status == SalesInvoice.CANCELLED:
            raise ValidationError({"detail": "This invoice is cancelled."})
        party = inv.customer.party
        if party is None or party.gst_type != Party.OVERSEAS:
            raise ValidationError({"detail": "Only an overseas customer's invoice is an export."})
        serializer = ExportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        set_export(inv, dict(serializer.validated_data))
        inv.save()
        return Response(_fresh(inv))


class EInvoiceSerializer(serializers.Serializer):
    irn = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    ack_no = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    ack_date = serializers.DateTimeField(required=False, allow_null=True)
    signed_qr = serializers.CharField(required=False, allow_blank=True, default="")
    eway_bill_no = serializers.CharField(
        max_length=14, required=False, allow_blank=True, default=""
    )
    eway_bill_date = serializers.DateTimeField(required=False, allow_null=True)
    eway_valid_until = serializers.DateTimeField(required=False, allow_null=True)


class InvoiceEInvoiceView(APIView):
    """POST: the IRN, acknowledgement and e-way bill numbers as the portal gave
    them, typed in after Submit (until a provider's API does it)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "submit")
        inv = _invoice(request, pk, lock=True)
        if inv.status != SalesInvoice.SUBMITTED:
            raise ValidationError({"detail": "Submit the invoice first."})
        serializer = EInvoiceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        errors = {}
        irn = data["irn"].strip().lower()
        if irn and not re.fullmatch(r"[0-9a-f]{64}", irn):
            errors["irn"] = ["An IRN is 64 letters and digits (0-9, a-f), as on the portal."]
        ewb = re.sub(r"\s", "", data["eway_bill_no"])
        if ewb and not re.fullmatch(r"\d{12}", ewb):
            errors["eway_bill_no"] = ["An e-way bill number is 12 digits."]
        ack = data["ack_no"].strip()
        if ack and not ack.isdigit():
            errors["ack_no"] = ["The acknowledgement number is digits only."]
        if errors:
            raise ValidationError(errors)
        inv.irn, inv.ack_no, inv.ack_date = irn, ack, data.get("ack_date")
        if data["signed_qr"].strip():  # left blank, a QR given earlier stays
            inv.signed_qr = data["signed_qr"].strip()
        inv.eway_bill_no = ewb
        inv.eway_bill_date = data.get("eway_bill_date")
        inv.eway_valid_until = data.get("eway_valid_until")
        inv.save()
        return Response(_fresh(inv))


class InvoiceLedgerPostingView(APIView):
    """GET: the "Ledger Posting" section. A draft shows what Submit will post."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        inv = _invoice(request, pk)
        return Response(ledger_posting(inv))


class InvoiceJsonView(APIView):
    """GET: the e-invoice JSON to upload on the portal (with the e-way bill)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        inv = _invoice(request, pk)
        if inv.status != SalesInvoice.SUBMITTED:
            raise ValidationError(
                {"detail": "Submit the invoice first: the JSON needs its number."}
            )
        if not einvoice_party(inv.customer.party):
            raise ValidationError(
                {
                    "detail": f"{inv.customer.name} is not a registered business, so this "
                    "invoice needs no e-invoice."
                }
            )
        body = json.dumps(einvoice_json(inv), indent=2, ensure_ascii=False)
        response = HttpResponse(body, content_type="application/json")
        name = f"e-invoice-{inv.number.replace('/', '-')}.json"
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response


COPIES = [
    "Original for Recipient",
    "Duplicate for Transporter",
    "Triplicate for Supplier",
]


def _packages(numbers: list) -> str:
    """ "PK-000101 to PK-000110" for a run of packages, else the numbers listed."""
    found = sorted({(p.seq, p.number) for p in numbers})
    if len(found) > 2 and found[-1][0] - found[0][0] == len(found) - 1:
        return f"{found[0][1]} to {found[-1][1]}"
    return ", ".join(n for _, n in found)


def _print_lines(lines: list[dict], inv: SalesInvoice) -> list[dict]:
    """The invoice's lines as printed: in the stock unit with the next unit up
    (core.print_units), and under the item its batches with their expiry and
    the packages that went."""
    from buying.invoice_pdf import in_stock_units

    rows = list(
        inv.lines.select_related("item__stock_unit", "unit").prefetch_related(
            "note_line__bins__batch", "note_line__bins__package"
        )
    )
    out = in_stock_units(lines, rows)
    known = {r.pk: r for r in rows}
    for x in out:
        r = known.get(x.get("id"))
        if r is None:
            continue
        batches: dict = {}
        for b in r.note_line.bins.all():
            if b.batch_id or b.package_id:
                batches.setdefault(b.batch, []).extend([b.package] if b.package else [])
        said = []
        for batch, packages in batches.items():
            bits = [f"Batch {batch.number}"] if batch else []
            if batch and batch.expiry_date:
                bits.append(f"Exp {batch.expiry_date:%d-%m-%Y}")
            if packages:
                bits.append(_packages(packages))
            said.append(" · ".join(bits))
        x["description"] = "\n".join(t for t in [(x.get("description") or "").strip(), *said] if t)
    return out


def print_data(inv: SalesInvoice) -> dict:
    """The invoice in the shape of the sales order print (buying.po_pdf)."""
    from core.models import TermsSet
    from core.terms import terms_for
    from selling.api import _addresses_out, customer_codes, ship_place
    from selling.export_licences import is_export

    data = _fresh(inv)
    party = inv.customer.party
    notes = notes_of(inv)
    orders = orders_of(notes)
    ship = inv.ship_address or {}
    data["order_date"] = inv.invoice_date
    data["doc_title"] = "TAX INVOICE"
    data["currency"], data["currency_symbol"] = "INR", "₹"
    data["letterhead"] = _letterhead(inv.company)
    # The order's print gives the customer's address with its GSTIN, FSSAI and
    # the people the order went to; the bill and ship addresses are the invoice's.
    data["addresses"] = _addresses_out(orders[0])
    data["addresses"]["bill_from"] = _branch_address(inv.bill_from or inv.branch)
    data["addresses"]["customer"].update(inv.bill_address or {})
    # Shipped to the billing address when the note names no other.
    # The customer's contact goes with the goods to a separate shipping address too.
    customer = data["addresses"]["customer"]
    who = {k: customer.get(k, "") for k in ("contact", "phone", "email")}
    data["addresses"]["ship_to"] = (
        ship_place(inv.customer.name, party, ship, who)
        if ship
        else {"name": inv.customer.name, **customer}
    )
    po = _joined(
        o.customer_po_no + (f" of {o.customer_po_date:%d-%m-%Y}" if o.customer_po_date else "")
        for o in orders
        if o.customer_po_no
    )
    due = data["first_due"]
    lr = data["lr_no"] and f"LR {data['lr_no']}"
    irn = inv.irn and " · ".join(
        x for x in [inv.irn, inv.ack_no and f"Ack {inv.ack_no}", _dt(inv.ack_date)] if x
    )
    # One page (Sidharth, 2026-12-01): the details sit "Label value" in three
    # columns; the sales order, delivery note and packages are left off.
    data["print_meta"] = [
        ("Place of Supply", data["place_of_supply_name"]),
        ("Reverse Charge", "No"),
        ("Due Date", due.strftime("%d-%m-%Y") if due else ""),
        ("Credit Term", data["credit_term_name"]),
        ("Your PO", po),
        ("Salesman", data["salesman_name"]),
        ("Transport", " · ".join(x for x in [data["transporter_name"], data["mode_label"]] if x)),
        ("Vehicle / LR", " · ".join(x for x in [data["vehicle_no"], lr] if x)),
        ("e-Way Bill", " · ".join(x for x in [inv.eway_bill_no, _dt(inv.eway_bill_date)] if x)),
        ("IRN", irn),
    ]
    data["meta_inline"], data["meta_wide"], data["payment_beside"] = True, ("IRN",), True
    data["lines"] = _print_lines(data["lines"], inv)
    # Name and code, then the Sales Description, then the customer's own item
    # code: no Bill and Hold "Customer Item …" line on the customer's invoice
    # (Sidharth, 2026-12-30).
    codes = customer_codes(inv.customer.party_id)
    for ln in data["lines"]:
        ln.pop("held_as", None)
        ln["customer_code"] = codes.get(ln["item"], "")
    # Advances against the invoice's sales orders, adjusted on Submit
    # (order_advances.py): the customer pays only what is left.
    to_pay = inv.total
    if adjusted := order_advances.invoice_text(inv):
        after = []
        for label, amount in adjusted:
            after.append((label, f"-{_money(amount)}", False))
            to_pay -= amount
        after.append(("Balance to Pay", f"₹{_money(to_pay)}", True))
        data["after_total"] = after
    data["payment"] = payment.details(
        inv.company, to_pay, inv.number or "", abroad=is_export(party)
    )
    data["signed_qr"] = inv.signed_qr
    # Until the IRN is in, the QR's place says so (an e-invoice must carry it).
    data["qr_pending"] = (
        not inv.signed_qr and inv.status != SalesInvoice.CANCELLED and einvoice_party(party)
    )
    data["amount_words"] = words.amount(inv.total, "INR", "Indian Rupee")
    data["submitted_by_signature"] = (
        inv.submitted_by.signature_url() if inv.submitted_by and inv.status != "draft" else ""
    )
    default = terms_for(inv.company, party, TermsSet.SALES)
    data["terms"] = next((o.terms for o in orders if o.terms.strip()), "") or (
        default.text if default else ""
    )
    return data


def ledger_posting(inv: SalesInvoice) -> dict:
    """The "Ledger Posting" section: a draft shows what Submit will post."""
    if inv.status == SalesInvoice.DRAFT:
        return _posting_preview(inv)
    return posting_api.posted(KIND, inv.pk)


def invoice_pdf(inv: SalesInvoice, copies: list[str], office: bool = False) -> bytes:
    """The Tax Invoice in `copies`; `office`: our Office Copy, the invoice then a
    page of its postings (Sidharth, 2026-12-09)."""
    from reportlab.platypus import NextPageTemplate, PageBreak

    from buying.po_pdf import order_pdf

    data = print_data(inv)
    if office:
        from posting import print_postings

        data["office"] = print_postings.office_page(
            print_postings.entries_of(ledger_posting(inv)), inv.company, KIND, inv.pk, inv.status
        )
    prefix: list = []
    for label in copies[:-1]:
        prefix += order_pdf(data, label, story_only=True)
        prefix += [NextPageTemplate("first"), PageBreak()]
    return order_pdf(data, copies[-1], prefix=prefix)


def _eway_pdf(inv: SalesInvoice):
    from core import printout

    data = _fresh(inv)
    rows = [
        [
            str(ln["position"]),
            ln["item_name"],
            ln["goods_hsn"],
            f"{ln['qty']} {ln['unit_name']}",
            ln["taxable"],
            f"{ln['gst_rate']}%",
            ln["amount"],
        ]
        for ln in data["lines"]
    ]
    total = ["", "Total (with charges and tax)", "", "", data["taxable_total"], "", data["total"]]
    rows.append(total)
    scope = " · ".join(
        x
        for x in [
            f"e-Way Bill {inv.eway_bill_no}" if inv.eway_bill_no else "e-Way Bill not yet made",
            inv.eway_bill_date and f"Made {_dt(inv.eway_bill_date)}",
            inv.eway_valid_until and f"Valid until {_dt(inv.eway_valid_until)}",
            f"From GSTIN {data['bill_from_gstin']}",
            f"To {data['customer_name']}"
            + (f" GSTIN {data['customer_gstin']}" if data["customer_gstin"] else ""),
            f"Invoice {inv.number} of {inv.invoice_date:%d-%m-%Y}",
            f"Transport: {data['transporter_name']}, {data['mode_label']}"
            + (f", vehicle {inv.vehicle_no}" if inv.vehicle_no else "")
            + (f", LR {inv.lr_no}" if inv.lr_no else "")
            + (f", {inv.distance_km} km" if inv.distance_km else ""),
        ]
        if x
    )
    sheet = {
        "title": "",
        "columns": ["#", "Item", "HSN", "Qty", "Taxable ₹", "GST", "Value ₹"],
        "rows": rows,
    }
    return printout.pdf_response("e-Way Bill", scope, [sheet], f"eway-{inv.number or 'draft'}")


def job_work_challans(inv: SalesInvoice) -> list[bytes]:
    """The delivery challans of a job work invoice, as PDFs; none for others."""
    from selling import job_work_eway
    from selling.delivery import note_pdf

    if not job_work_eway.lines(inv):
        return []
    return [note_pdf(n).content for n in notes_of(inv) if n.status != DeliveryNote.CANCELLED]


def join_pdfs(parts: list[bytes]) -> bytes:
    import io

    import pypdfium2 as pdfium

    whole = pdfium.PdfDocument.new()
    for part in parts:
        whole.import_pages(pdfium.PdfDocument(part))
    out = io.BytesIO()
    whole.save(out)
    return out.getvalue()


class InvoicePdfView(APIView):
    """GET ?layout=invoice|copies|office|eway (&download=1): the Tax Invoice
    (Original for Recipient), the three copies, our Office Copy with its
    postings, or the e-way bill details."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        inv = _invoice(request, pk)
        layout = request.query_params.get("layout", "invoice")
        if layout == "eway":
            response = _eway_pdf(inv)
        else:
            office = layout == "office"
            copies = COPIES if layout == "copies" else ["Office Copy"] if office else COPIES[:1]
            challans = [] if office else job_work_challans(inv)
            if challans:
                # Job work: each copy followed by the goods' delivery challan (Sidharth,
                # 2026-12-19, preview mockups/job-work-eway/2 v2).
                parts = []
                for copy in copies:
                    parts.append(invoice_pdf(inv, [copy]))
                    parts += challans
                content = join_pdfs(parts)
            else:
                content = invoice_pdf(inv, copies, office=office)
            response = HttpResponse(content, content_type="application/pdf")
            name = (inv.number or "draft-invoice").replace("/", "-")
            response["Content-Disposition"] = f'attachment; filename="{name}.pdf"'
        if request.query_params.get("download") != "1":
            response["Content-Disposition"] = response["Content-Disposition"].replace(
                "attachment", "inline"
            )
        return response
