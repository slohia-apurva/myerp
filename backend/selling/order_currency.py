"""Sales orders to overseas customers in their own currency (Sidharth,
2026-12-17, decision card "Price in customer's currency", preview
mockups/export-docs/2).

The rate on each line is typed in the order's currency (USD 2.5800 a packet)
and kept as `fc_rate`, with `fc_amount` and the order's `fc_total`. Rupee
figures (rate, taxable, amount, totals) are those amounts at the order's
`exchange_rate`, the rate expected at booking, so every report that adds up
orders keeps reading rupees. The invoice made from the order prices its lines
again at the customs rate typed under its Export Details (`reprice`).

An order in a foreign currency takes no charges: freight and insurance on a
CIF sale are in the price, and their estimates go in `export_details`, printed
"of which" on the Proforma Invoice.
"""

import re
from decimal import ROUND_HALF_UP, Decimal

from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from core.models import Ledger, Party
from tenancy.models import Port

ZERO = Decimal("0")
CENT = Decimal("0.01")
SIX = Decimal("0.000001")

MODES = [
    ("sea_fcl", "Sea (FCL)"),
    ("sea_lcl", "Sea (LCL)"),
    ("air", "Air"),
    ("road", "Road"),
    ("courier", "Courier"),
]


def order_currency(customer: Ledger) -> str:
    """The currency an order to this customer is in: an overseas customer's
    Export box currency, else its ledger's; INR for everyone else."""
    party = customer.party
    if party is None or party.gst_type != Party.OVERSEAS:
        return "INR"
    if party.export_currency_id:
        return party.export_currency.code
    return customer.currency.code if customer.currency_id else "INR"


class ExportDetailsSerializer(serializers.Serializer):
    incoterm = serializers.ChoiceField(choices=Party.INCOTERMS, required=False, allow_blank=True)
    incoterm_place = serializers.CharField(max_length=60, required=False, allow_blank=True)
    port_of_loading = serializers.CharField(max_length=6, required=False, allow_blank=True)
    port_of_discharge = serializers.CharField(max_length=6, required=False, allow_blank=True)
    final_destination = serializers.CharField(max_length=60, required=False, allow_blank=True)
    mode = serializers.ChoiceField(choices=MODES, required=False, allow_blank=True)
    containers = serializers.CharField(max_length=60, required=False, allow_blank=True)
    shipment_by = serializers.DateField(required=False, allow_null=True)
    valid_till = serializers.DateField(required=False, allow_null=True)
    advance_percent = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True, min_value=0
    )
    payment = serializers.ChoiceField(
        choices=Party.EXPORT_PAYMENTS, required=False, allow_blank=True
    )
    payment_days = serializers.IntegerField(required=False, allow_null=True, min_value=0)
    freight = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, allow_null=True, min_value=0
    )
    insurance = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, allow_null=True, min_value=0
    )


def prefill(customer: Ledger, company_id: int) -> dict:
    """A new order's Export Details: the customer's Export box, and the port of
    loading of the company's last order to them."""
    party = customer.party
    if party is None or party.gst_type != Party.OVERSEAS:
        return {}
    from selling.models import SalesOrder

    last = (
        SalesOrder.objects.filter(company_id=company_id, customer=customer)
        .exclude(currency="INR")
        .order_by("-order_date", "-id")
        .values_list("export_details", flat=True)
        .first()
    ) or {}
    out = {
        "incoterm": party.incoterm,
        "incoterm_place": party.incoterm_place,
        "port_of_loading": last.get("port_of_loading", ""),
        "port_of_discharge": party.port_of_discharge,
        "final_destination": party.final_destination,
        "mode": last.get("mode", ""),
        "advance_percent": (
            str(party.advance_percent) if party.advance_percent is not None else None
        ),
        "payment": party.export_payment,
        "payment_days": party.export_payment_days,
    }
    return {k: v for k, v in out.items() if v not in ("", None)}


def clean(given: dict, order_date) -> dict:
    """Check the Export Details typed on an order; blank values are left out."""
    ser = ExportDetailsSerializer(data=given or {})
    ser.is_valid(raise_exception=True)
    d = dict(ser.validated_data)
    errors = {}
    for key in ("port_of_loading", "port_of_discharge"):
        code = re.sub(r"\s", "", d.get(key) or "").upper()
        d[key] = code
        if code and not Port.objects.filter(code=code, is_active=True).exists():
            errors[key] = [f"{code} is not in the ports list (Masters › ImExp › Ports)."]
    if d.get("port_of_loading") and not d["port_of_loading"].startswith("IN"):
        errors["port_of_loading"] = ["Goods are loaded at an Indian port (code starting IN)."]
    advance = d.get("advance_percent")
    if advance is not None and advance > 100:
        errors["advance_percent"] = ["The advance is at most 100%."]
    if d.get("payment") == Party.ADVANCE:
        d["advance_percent"] = Decimal("100")
    if d.get("payment") not in (Party.DA, Party.LC, Party.OPEN):
        d["payment_days"] = None
    for key in ("shipment_by", "valid_till"):
        if d.get(key) and d[key] < order_date:
            errors[key] = ["This date is before the order date."]
    if errors:
        raise ValidationError({"export_details": errors})
    out = {}
    for k, v in d.items():
        if v in ("", None):
            continue
        if isinstance(v, Decimal):
            v = format(v.normalize(), "f")
        elif hasattr(v, "isoformat"):
            v = v.isoformat()
        elif isinstance(v, str):
            v = " ".join(v.split())
        out[k] = v
    return out


def check_rate(currency: str, rate) -> list[str]:
    """Problems with the booking rate of an order in `currency`."""
    if currency == "INR":
        return []
    if rate is None or rate <= 0:
        return [f"Give the exchange rate: rupees for one {currency}, as expected at booking."]
    return []


def to_rupees(fc_rate: Decimal, qty: Decimal, rate: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """(rupee rate, rupee taxable, value in the currency) of a line."""
    fc_amount = (qty * fc_rate).quantize(CENT, rounding=ROUND_HALF_UP)
    rupee_rate = (fc_rate * rate).quantize(SIX, rounding=ROUND_HALF_UP)
    taxable = (fc_amount * rate).quantize(CENT, rounding=ROUND_HALF_UP)
    return rupee_rate, taxable, fc_amount


def reprice(inv) -> bool:
    """Price an invoice's lines from their orders' rates in the currency at the
    invoice's customs rate. True when any line changed. Lines of rupee orders
    are left alone."""
    rate = inv.export_rate
    if not rate:
        return False
    from selling.invoices import _price, _totals

    lines = list(inv.lines.select_related("note_line__order_line"))
    changed = False
    for ln in lines:
        ol = ln.note_line.order_line if ln.note_line_id else None
        if ol is None or ol.fc_rate is None:
            continue
        new = (ol.fc_rate * rate).quantize(SIX, rounding=ROUND_HALF_UP)
        fc_amount = (ln.qty * ol.fc_rate).quantize(CENT, rounding=ROUND_HALF_UP)
        taxable = (fc_amount * rate).quantize(CENT, rounding=ROUND_HALF_UP)
        if (ln.rate, ln.taxable) == (new, taxable):
            continue
        ln.rate = new
        _price(ln, inv.interstate)
        if ln.taxable != taxable:  # keep the rupee value equal to the currency value × rate
            ln.amount += taxable - ln.taxable
            ln.taxable = taxable
        ln.save(update_fields=["rate", "taxable", "cgst", "sgst", "igst", "amount"])
        changed = True
    if changed:
        _totals(inv, lines, list(inv.charges.all()))
        inv.save(
            update_fields=[
                "taxable_total", "cgst_total", "sgst_total", "igst_total", "total", "round_off",
            ]
        )  # fmt: skip
    return changed


def fc_line_value(ln) -> Decimal | None:
    """An invoice line's value in its order's currency, or None for rupees."""
    ol = ln.note_line.order_line if ln.note_line_id else None
    if ol is None or ol.fc_rate is None:
        return None
    return (ln.qty * ol.fc_rate).quantize(CENT, rounding=ROUND_HALF_UP)
