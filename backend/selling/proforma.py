"""The Proforma Invoice (Sidharth, 2026-12-17, preview mockups/export-docs/2):
an overseas customer's sales order printed for their advance payment and
import permits, from "Print ▾ › Proforma Invoice" on the order. No entry of
its own and nothing posted.

It prints in the aligned layout of the Export Invoice (Sidharth, 2026-12-18),
in the order's currency (USD 2.5800 a packet): the export description of each
item with our code under it, packages with carton numbers, the shipment terms
from the order's Export Details, the advance due now, and our bank for the
remittance (SWIFT, AD code, correspondent bank).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from django.http import HttpResponse
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from buying.api import _letterhead
from core import payment, print_units, words
from core.api import Signed
from core.models import Certificate, Currency, Item, ItemUnit, Party
from selling.api import VIEW, _check, _order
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


def proforma_data(o: SalesOrder) -> dict:
    """The order in the aligned layout of the Export Invoice (Sidharth,
    2026-12-18: "same layout as the invoice"), for selling.export_invoice.export_pdf."""
    import math

    from selling.api import _addresses_out
    from selling.export_invoice import _fc, _place, _rate
    from selling.export_invoice import _plain as qty_text

    if o.currency == "INR":
        raise ValidationError(
            {"detail": "A proforma invoice is printed for an order in the customer's currency."}
        )
    party = o.customer.party
    d = o.export_details or {}
    code = o.currency
    total = o.fc_total
    lh = _letterhead(o.company)
    rcmc = (
        Certificate.objects.filter(company=o.company, kind=Certificate.RCMC).order_by("-id").first()
    )
    ab = _addresses_out(o)
    buyer = {**(ab.get("customer") or {}), "country": party.country}
    consignee = ab.get("ship_to") or {**buyer, "name": o.customer.name}
    consignee.setdefault("country", party.country)
    notify = [x.strip() for x in (party.notify_party or "").split("\n") if x.strip()]
    po = o.customer_po_no + (f" · {_dmy(o.customer_po_date)}" if o.customer_po_date else "")
    incoterm = " ".join(x for x in [d.get("incoterm"), d.get("incoterm_place")] if x)
    terms = payment_terms(d)
    shipment = " · ".join(
        x
        for x in [
            dict(_modes()).get(d.get("mode", ""), ""),
            d.get("containers", ""),
            f"by {_dmy(d.get('shipment_by') or o.delivery_date)}",
        ]
        if x
    )
    facts = [
        ("GSTIN", lh.get("gstin")),
        ("PAN", lh.get("pan")),
        ("IEC", lh.get("iec")),
        ("CIN", lh.get("cin")),
        ("FSSAI", lh.get("fssai")),
        ("RCMC", rcmc and " ".join(x for x in [rcmc.issued_by, rcmc.number] if x)),
    ]
    lines, start = [], 1
    rows = o.lines.select_related("item__stock_unit", "unit").order_by("position")
    for n, ln in enumerate(rows, start=1):
        item = ln.item
        row = ItemUnit.objects.filter(item=item, unit=ln.unit).first()
        factor = row.factor if row is not None and row.factor else Decimal("1")
        stock_qty = ln.qty * factor
        up = print_units.next_unit(item)
        if up is not None and up.factor:
            count = Decimal(math.ceil(stock_qty / up.factor))
            pack = up.unit.short_name or up.unit.name
        else:
            count, pack = ln.qty, ln.unit.short_name or ln.unit.name
        whole = count == count.to_integral()
        end = start + int(count) - 1 if whole and count else start
        fc = ln.fc_amount or Decimal("0")
        stock_name = item.stock_unit.short_name or item.stock_unit.name
        lines.append(
            {
                "n": n,
                "pkgs": f"{qty_text(count)} {pack}",
                "cno": (f"C/No {start}–{end}" if end > start else f"C/No {start}")
                if whole and count
                else "",
                "name": item.export_description or item.name,
                "notes": [("muted", f"Our code {item.item_number} · {item.name}")],
                "hsn": item.hsn,
                "qty": f"{qty_text(stock_qty)} {stock_name}",
                "rate": _rate(fc / stock_qty if stock_qty else Decimal("0")),
                "amount": fc,
                "taxable": ln.taxable,
                "count": count,
            }
        )
        if whole and count:
            start = end + 1
    total_pkgs = sum((x["count"] for x in lines), Decimal("0"))
    after = []
    advance_pct = Decimal(str(d.get("advance_percent") or 0))
    if advance_pct > 0:
        advance = (total * advance_pct / 100).quantize(CENT, rounding=ROUND_HALF_UP)
        after.append(
            (f"Advance due now ({advance_pct.normalize():f}%)", f"{code} {_fc(advance)}", True)
        )
        if advance < total:
            after.append(("Balance against documents", f"{code} {_fc(total - advance)}", False))
    pay = payment.details(o.company, None, o.number or "", abroad=True)
    remit = [f"{k}: {v}" for k, v in (pay or {}).get("rows", []) if v]
    if remit:
        remit.insert(0, f"Beneficiary: {o.company.name}")
    name = Currency.objects.filter(code=code).values_list("name", flat=True).first()
    items = {x.item_id: x.item for x in rows}
    marks = (party.shipping_marks or "").replace("{order}", o.customer_po_no or "")
    marks = marks.replace("{cartons}", f"1–{qty_text(total_pkgs)}" if total_pkgs else "")
    return {
        "commercial": True,
        "title": "PROFORMA INVOICE",
        "copy": "",
        "number_label": "Proforma No & Date",
        "number": o.number or "Draft",
        "date": _dmy(o.order_date),
        "status": o.status,
        "letterhead": lh,
        "currency": code,
        "rate": o.exchange_rate,
        "boxes": {
            "exporter": (
                lh["name"],
                [
                    *(x for x in (lh.get("address") or "").split("\n") if x.strip()),
                    " ".join(x for x in [lh.get("city"), lh.get("pincode")] if x),
                    " · ".join(
                        x for x in [lh.get("phone") and f"Ph {lh['phone']}", lh.get("email")] if x
                    ),
                ],
                [(k, v) for k, v in facts if v],
            ),
            "invoice": (o.number or "Draft", _dmy(o.order_date)),
            "exporter_ref": [lh.get("iec") and f"IEC {lh['iec']}"],
            "buyer_order": po,
            "other_refs": [
                d.get("valid_till") and f"Valid till {_dmy(d['valid_till'])}",
                f"Currency {code}",
            ],
            "consignee": _place(consignee.get("name") or o.customer.name, consignee),
            "buyer": _place(o.customer.name, buyer, [party.gstin and f"VAT {party.gstin}"]),
            "notify": (notify[0], notify[1:]) if notify else ("Same as consignee", []),
            "pre_carriage": "",
            "place_of_receipt": "",
            "origin": "India",
            "destination_country": party.country,
            "vessel_label": "Shipment",
            "vessel": shipment,
            "port_of_loading": _port(d.get("port_of_loading", "")),
            "port_of_discharge": _port(d.get("port_of_discharge", "")),
            "final_destination": d.get("final_destination", ""),
            "terms": [x for x in [f"{incoterm} (Incoterms 2020)" if incoterm else "", terms] if x],
        },
        "marks": [x for x in marks.split("\n") if x.strip()],
        "container": [],
        "lines": lines,
        "total_pkgs": qty_text(total_pkgs),
        "pkg_unit": lines[0]["pkgs"].split(" ", 1)[1] if lines else "",
        "packing": _weights(
            [{"item": ln.item_id, "unit": ln.unit_id, "qty": ln.qty} for ln in rows], items
        ),
        "incoterm": incoterm,
        "total_fc": total,
        "total_inr": o.total,
        "freight": Decimal(str(d.get("freight") or 0)),
        "insurance": Decimal(str(d.get("insurance") or 0)),
        "estimates": True,
        "fob": total,
        "fob_inr": o.total,
        "words": words.amount(total, code, name or ""),
        "lut": None,
        "rodtep": False,
        "irn": "",
        "ack": "",
        "signed_qr": "",
        "after_total": after,
        "payment_title": f"Bank For Remittance ({code})",
        "payment": remit,
        "declaration": (
            "This is a proforma invoice for the buyer's advance payment and import permits "
            "only. It is not a tax invoice; the export invoice follows at shipment."
            + (f" {o.terms.strip()}" if o.terms.strip() else "")
        ),
    }


def _modes():
    from selling.order_currency import MODES

    return MODES


def proforma_file(o: SalesOrder) -> tuple[str, bytes]:
    from selling.export_invoice import export_pdf

    return (
        f"Proforma-{(o.number or 'draft').replace('/', '-')}.pdf",
        export_pdf(proforma_data(o)),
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
