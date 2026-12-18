"""The Proforma Invoice (Sidharth, 2026-12-17, preview mockups/export-docs/2):
an overseas customer's sales order printed for their advance payment and
import permits, from "Print ▾ › Proforma Invoice" on the order. No entry of
its own and nothing posted.

It prints in the order's currency (USD 2.5800 a packet), the export
description of each item with our code under it, the shipment terms from the
order's Export Details, Buyer / Consignee / Notify Party boxes, the advance due
now, and our bank for the remittance (SWIFT, AD code, correspondent bank).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from django.http import HttpResponse
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from buying.api import _letterhead
from buying.po_pdf import order_pdf
from core import payment, print_units, words
from core.api import Signed
from core.models import Certificate, Currency, Item, ItemUnit, Party
from selling.api import VIEW, _check, _fresh, _order
from selling.models import SalesOrder
from tenancy.models import Port

CENT = Decimal("0.01")
KG = Decimal("0.001")


def _dmy(iso) -> str:
    if not iso:
        return ""
    text = iso if isinstance(iso, str) else iso.isoformat()
    y, m, d = text[:10].split("-")
    return f"{d}-{m}-{y}"


def _money(v: Decimal) -> str:
    return f"{v.quantize(CENT, rounding=ROUND_HALF_UP):,.2f}"


def _port(code: str) -> str:
    if not code:
        return ""
    name = Port.objects.filter(code=code).values_list("name", flat=True).first()
    return f"{code} · {name}" if name else code


def payment_terms(d: dict) -> str:
    """ "30% advance, balance D/P at sight" from an order's Export Details."""
    how = d.get("payment") or ""
    days = d.get("payment_days")
    advance = Decimal(str(d.get("advance_percent") or 0))
    if how == Party.ADVANCE or advance >= 100:
        return "100% advance"
    rest = {
        Party.DP: "D/P at sight",
        Party.DA: f"D/A {days} days" if days else "D/A",
        Party.LC: f"LC {days} days" if days else "LC at sight",
        Party.OPEN: f"open account, {days} days" if days else "open account",
    }.get(how, "")
    if advance > 0:
        return f"{advance.normalize():f}% advance" + (f", balance {rest}" if rest else "")
    return rest[:1].upper() + rest[1:] if rest else ""


def _weights(lines: list[dict], items: dict[int, Item]) -> str:
    """ "300 Ctn · Net 2,875.000 kg · Gross 3,190.000 kg · 26.35 CBM": the packing
    of the order from the items' unit weights and sizes, as far as they are set."""
    net = gross = cbm = ZERO = Decimal("0")
    packs: dict[str, Decimal] = {}
    for ln in lines:
        item = items[ln["item"]]
        row = ItemUnit.objects.filter(item=item, unit_id=ln["unit"]).first()
        qty = Decimal(str(ln["qty"]))
        up = print_units.next_unit(item)
        if up is not None and up.factor and row is not None and row.factor:
            count = qty * row.factor / up.factor
            pack = up
        else:
            count, pack = qty, row
        if pack is None:
            continue
        name = pack.unit.short_name or pack.unit.name
        packs[name] = packs.get(name, ZERO) + count
        net += (pack.net_kg or ZERO) * count
        gross += (pack.gross_kg or ZERO) * count
        if pack.length_cm and pack.breadth_cm and pack.height_cm:
            cbm += pack.length_cm * pack.breadth_cm * pack.height_cm / 1000000 * count
    parts = [f"{print_units._plain(n.quantize(KG).normalize())} {u}" for u, n in packs.items()]
    if net:
        parts.append(f"Net {net.quantize(KG):,f} kg")
    if gross:
        parts.append(f"Gross {gross.quantize(KG):,f} kg")
    if cbm:
        parts.append(f"{cbm.quantize(CENT):,f} CBM")
    return " · ".join(parts)


def _notify(party: Party) -> tuple[str, dict | None]:
    text = [x.strip() for x in (party.notify_party or "").split("\n") if x.strip()]
    if not text:
        return "Same as buyer", None
    return text[0], {"address": "\n".join(text[1:]), "country": str(party.country or "")}


def proforma_data(o: SalesOrder) -> dict:
    if o.currency == "INR":
        raise ValidationError(
            {"detail": "A proforma invoice is printed for an order in the customer's currency."}
        )
    data = _fresh(o)
    party = o.customer.party
    d = o.export_details or {}
    code = o.currency
    items = {i.pk: i for i in Item.objects.filter(pk__in=[ln["item"] for ln in data["lines"]])}
    lines = []
    for ln in data["lines"]:
        item = items[ln["item"]]
        row = {
            **ln,
            "rate": ln["fc_rate"],
            "taxable": ln["fc_amount"],
            "gst_rate": "0",
            "item_name": item.export_description or ln["item_name"],
            "item_number": "",
            "held_as": "",
            "description": f"Our code {item.item_number} · {ln['item_name']}",
        }
        lines.append(print_units.in_stock_unit(row, item))
    total = o.fc_total
    lh = _letterhead(o.company)
    rcmc = (
        Certificate.objects.filter(company=o.company, kind=Certificate.RCMC, branch__isnull=True)
        .order_by("-id")
        .first()
    )
    if rcmc is not None:
        lh["rcmc"] = " ".join(x for x in [rcmc.issued_by, rcmc.number] if x)
    ab = data.get("addresses") or {}
    buyer = ab.get("customer") or {}
    consignee = ab.get("ship_to") or buyer
    notify_name, notify_place = _notify(party)
    po = o.customer_po_no + (f" · {_dmy(o.customer_po_date)}" if o.customer_po_date else "")
    incoterm = " ".join(x for x in [d.get("incoterm"), d.get("incoterm_place")] if x)
    shipment = " · ".join(
        x
        for x in [
            _dmy(d.get("shipment_by") or o.delivery_date),
            dict(_modes()).get(d.get("mode", ""), ""),
            d.get("containers", ""),
        ]
        if x
    )
    advance_pct = Decimal(str(d.get("advance_percent") or 0))
    after = []
    if advance_pct > 0:
        advance = (total * advance_pct / 100).quantize(CENT, rounding=ROUND_HALF_UP)
        text = f"{code} {_money(advance)} ({advance_pct.normalize():f}%)"
        if advance < total:
            text += f"; balance {code} {_money(total - advance)} against documents through our bank"
        after.append(("Advance Due Now", text + "."))
    estimates = [
        (label, Decimal(d[key]))
        for key, label in (("freight", "ocean freight"), ("insurance", "insurance"))
        if d.get(key)
    ]
    if estimates:
        after.append(
            (
                f"Goods ({incoterm or 'price'})",
                "Of which "
                + ", ".join(f"{label} (est.) {code} {_money(v)}" for label, v in estimates)
                + ".",
            )
        )
    packing = _weights(data["lines"], items)
    if packing:
        after.append(("Packing", packing))
    pay = payment.details(o.company, None, o.number or "", abroad=True)
    if pay is not None:
        pay["title"] = f"BANK FOR REMITTANCE ({code})"
    name = Currency.objects.filter(code=code).values_list("name", flat=True).first()
    return {
        **data,
        "doc_title": "PROFORMA INVOICE",
        "letterhead": lh,
        "currency": code,
        "currency_symbol": f"{code} ",
        "lines": lines,
        "charges": [],
        "taxable_total": str(total),
        "cgst_total": "0",
        "sgst_total": "0",
        "igst_total": "0",
        "round_off": "0",
        "total": str(total),
        "total_label": f"Total ({code})",
        "hide_round_off": True,
        "amount_words": words.amount(total, code, name or ""),
        "after_words": after,
        "payment": pay,
        "title_lines": [f"Valid Till {_dmy(d['valid_till'])}"] if d.get("valid_till") else [],
        "cards": [
            ("Buyer", o.customer.name, buyer, ["taxid", "contact", "phone", "email"]),
            (
                "Consignee",
                consignee.get("name") or o.customer.name,
                consignee,
                ["contact", "phone", "email"],
            ),
            ("Notify Party", notify_name, notify_place, []),
        ],
        "print_meta": [
            ("Buyer's Order", po),
            ("Terms Of Delivery", f"{incoterm} (Incoterms 2020)" if incoterm else ""),
            ("Payment Terms", payment_terms(d)),
            ("Currency", code),
            ("Port Of Loading", _port(d.get("port_of_loading", ""))),
            ("Port Of Discharge", _port(d.get("port_of_discharge", ""))),
            ("Final Destination", d.get("final_destination", "")),
            ("Shipment By", shipment),
        ],
        "terms": "\n".join(
            x
            for x in [
                o.terms,
                "This is a proforma invoice for the buyer's advance payment and import "
                "permits only. It is not a tax invoice; the export invoice follows at shipment.",
            ]
            if x
        ),
    }


def _modes():
    from selling.order_currency import MODES

    return MODES


def proforma_file(o: SalesOrder) -> tuple[str, bytes]:
    return (
        f"Proforma-{(o.number or 'draft').replace('/', '-')}.pdf",
        order_pdf(proforma_data(o)),
    )


class ProformaPdfView(APIView):
    """GET: the order's Proforma Invoice as a PDF (?download=1 saves it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        o = _order(request, pk)
        name, data = proforma_file(o)
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if request.query_params.get("download") else "inline"
        response["Content-Disposition"] = f'{how}; filename="{name}"'
        return response
