"""The Export Invoice and the buyer's Commercial Invoice (Sidharth, 2026-12-17,
previews mockups/export-docs/3 v2 and 7), printed from an overseas customer's
sales invoice ("Print ▾ › Export Invoice" / "Commercial Invoice"). No entry of
their own: the invoice and its "Shipment" box hold everything.

Both follow the customary aligned layout (box headings unnumbered, Sidharth
2026-12-18): the boxes on page 1 (exporter,
invoice, references, consignee, buyer, notify party, carriage, ports, terms),
then the goods in columns (marks, packages with carton numbers,
description, HS code, quantity, rate, amount). One line per product, its
batches listed under it. When the lines run over, the page ends "Carried
forward" and the next starts with a short heading and "Brought forward"; the
totals, the LUT sentence and the signature go on the last page.

The Export Invoice is the GST and customs invoice: GSTIN, IRN and QR, the
rupee value of each line, the LUT sentence, licences per line, AD code and the
exchange rate. The Commercial Invoice is the buyer's: their item codes, best
before dates, and where to pay; none of the Indian tax details.
"""

from __future__ import annotations

import io
import math
import re
from decimal import ROUND_HALF_UP, Decimal

from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from buying.api import _letterhead
from buying.po_pdf import CARD, DEEP, INK, LEAF, MUTED, _image
from core import print_sizes as S
from core import print_units, printout, words
from core.api import Signed
from core.models import Certificate, Currency, ItemUnit, Party, PartyItemName
from selling.models import DeliveryNoteBin, SalesInvoice

CENT = Decimal("0.01")
KG = Decimal("0.001")
ZERO = Decimal("0")
LUT_SENTENCE = (
    "SUPPLY MEANT FOR EXPORT UNDER LETTER OF UNDERTAKING WITHOUT PAYMENT OF INTEGRATED TAX"
)
LINE = "#2E6B45"

# The Shipment box ---------------------------------------------------------------

STUFFING = [("factory", "Factory stuffing"), ("cfs", "CFS / dock stuffing")]
SIZES = [("20", "20'"), ("40", "40'"), ("40hc", "40' HC"), ("lcl", "LCL"), ("air", "Air")]


class ShipmentSerializer(serializers.Serializer):
    pre_carriage = serializers.CharField(max_length=40, required=False, allow_blank=True)
    place_of_receipt = serializers.CharField(max_length=60, required=False, allow_blank=True)
    vessel = serializers.CharField(max_length=60, required=False, allow_blank=True)
    voyage = serializers.CharField(max_length=20, required=False, allow_blank=True)
    container_no = serializers.CharField(max_length=60, required=False, allow_blank=True)
    container_size = serializers.ChoiceField(choices=SIZES, required=False, allow_blank=True)
    seal_no = serializers.CharField(max_length=40, required=False, allow_blank=True)
    stuffing = serializers.ChoiceField(choices=STUFFING, required=False, allow_blank=True)
    bl_no = serializers.CharField(max_length=40, required=False, allow_blank=True)
    bl_date = serializers.DateField(required=False, allow_null=True)
    booking_no = serializers.CharField(max_length=40, required=False, allow_blank=True)
    customs_agent = serializers.IntegerField(required=False, allow_null=True)
    forwarder = serializers.IntegerField(required=False, allow_null=True)
    # For the Shipping Instructions and the bank letter (step 5, previews 5 and 6).
    cut_off = serializers.CharField(max_length=30, required=False, allow_blank=True)
    advance_received = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, allow_null=True, min_value=0
    )
    advance_date = serializers.DateField(required=False, allow_null=True)
    advance_ref = serializers.CharField(max_length=40, required=False, allow_blank=True)
    lc_no = serializers.CharField(max_length=40, required=False, allow_blank=True)


def clean_shipment(inv: SalesInvoice, given: dict) -> dict:
    """Check the Shipment box; blank values are left out."""
    # A box emptied on screen comes as "": the same as not given.
    ser = ShipmentSerializer(data={k: v for k, v in (given or {}).items() if v != ""})
    ser.is_valid(raise_exception=True)
    d = dict(ser.validated_data)
    errors = {}
    for key, flag, what in (
        ("customs_agent", "customs_agent", "customs agent"),
        ("forwarder", "freight_forwarder", "freight forwarder"),
    ):
        if d.get(key) and not Party.objects.filter(pk=d[key], **{flag: True}).exists():
            errors[key] = [f'Pick a supplier ticked "{what.title()}" in the masters.']
    if d.get("bl_date") and d["bl_date"] < inv.invoice_date:
        errors["bl_date"] = ["The bill of lading is dated before the invoice."]
    if d.get("container_no"):
        d["container_no"] = re.sub(r"\s", "", d["container_no"]).upper()
    if errors:
        raise ValidationError({"shipment": errors})
    out = {}
    for k, v in d.items():
        if v in ("", None):
            continue
        out[k] = v.isoformat() if hasattr(v, "isoformat") else " ".join(str(v).split())
        if isinstance(v, int):
            out[k] = v
    return out


def shipment_out(inv: SalesInvoice) -> dict:
    d = dict(inv.shipment or {})
    names = dict(
        Party.objects.filter(
            pk__in=[x for x in (d.get("customs_agent"), d.get("forwarder")) if x]
        ).values_list("pk", "name")
    )
    d["customs_agent_name"] = names.get(d.get("customs_agent"), "")
    d["forwarder_name"] = names.get(d.get("forwarder"), "")
    return d


# What the prints show -------------------------------------------------------------


def _dmy(day) -> str:
    if not day:
        return ""
    text = day if isinstance(day, str) else day.isoformat()
    y, m, d = text[:10].split("-")
    return f"{d}-{m}-{y}"


def _fc(v: Decimal) -> str:
    return f"{v.quantize(CENT, rounding=ROUND_HALF_UP):,.2f}"


def _inr(v: Decimal) -> str:
    from buying.po_pdf import _indian_int

    return _indian_int(f"{v.quantize(CENT, rounding=ROUND_HALF_UP):f}")


def _rate(v: Decimal) -> str:
    q = v.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return f"{q:,f}"


def _plain(v: Decimal) -> str:
    return print_units._plain(v.quantize(KG).normalize())


def _place(name: str, p: dict | None, extra: list[str] = ()) -> tuple[str, list[str]]:
    """(name, lines) of an address block."""
    p = p or {}
    rows = [x.strip() for x in (p.get("address") or "").split("\n") if x.strip()]
    city = " ".join(x for x in [p.get("pincode"), p.get("city")] if x)
    country = p.get("country") or ""
    tail = ", ".join(x for x in [city, country] if x)
    if tail:
        rows.append(tail)
    return name, rows + [x for x in extra if x]


def _lut(inv: SalesInvoice):
    """The company's LUT certificate valid on the invoice date."""
    day = inv.invoice_date
    for c in Certificate.objects.filter(company=inv.company, kind=Certificate.LUT).order_by(
        "-valid_from", "-id"
    ):
        if (c.valid_from is None or c.valid_from <= day) and (
            c.valid_until is None or day <= c.valid_until
        ):
            return c
    return None


def _cartons(inv) -> dict[int, tuple[Decimal, str, ItemUnit | None]]:
    """Per invoice line: (packages, package unit name, the package unit row)."""
    out = {}
    for ln in inv.lines.select_related("item__stock_unit", "unit"):
        row = ItemUnit.objects.filter(item=ln.item, unit=ln.unit).first()
        factor = row.factor if row is not None and row.factor else Decimal("1")
        up = print_units.next_unit(ln.item)
        if up is not None and up.factor:
            count = Decimal(math.ceil(ln.qty * factor / up.factor))
            out[ln.pk] = (count, up.unit.short_name or up.unit.name, up)
        else:
            out[ln.pk] = (ln.qty, ln.unit.short_name or ln.unit.name, row)
    return out


def export_data(inv: SalesInvoice, commercial: bool = False) -> dict:
    """Everything both prints show, worked out once."""
    from selling.api import _addresses_out, ship_place
    from selling.invoices import notes_of, orders_of
    from selling.order_currency import fc_line_value
    from selling.proforma import payment_terms
    from tenancy.models import Port

    party = inv.customer.party
    if party is None or party.gst_type != Party.OVERSEAS:
        raise ValidationError({"detail": "Only an overseas customer's invoice is an export."})
    if not (inv.export_currency and inv.export_rate):
        raise ValidationError(
            {"detail": 'Fill in the currency and exchange rate under "Export Details" first.'}
        )
    code, rate = inv.export_currency, inv.export_rate
    notes = notes_of(inv)
    orders = orders_of(notes)
    first = orders[0] if orders else None
    od = (first.export_details if first else None) or {}
    ship = shipment_out(inv)
    lh = _letterhead(inv.company)
    rcmc = (
        Certificate.objects.filter(company=inv.company, kind=Certificate.RCMC)
        .order_by("-id")
        .first()
    )
    lut = _lut(inv)
    # Boxes ---------------------------------------------------------------
    addr = _addresses_out(first) if first else {"customer": {}}
    customer = {**(addr.get("customer") or {}), **(inv.bill_address or {})}
    customer.setdefault("country", party.country)
    who = {k: customer.get(k, "") for k in ("contact", "phone", "email")}
    consignee = (
        ship_place(inv.customer.name, party, inv.ship_address, who)
        if inv.ship_address
        else {**customer, "name": inv.customer.name}
    )
    consignee.setdefault("country", party.country)
    tax_id = party.gstin
    exporter_facts = (
        [("IEC", lh.get("iec")), ("CIN", lh.get("cin")), ("FSSAI", lh.get("fssai"))]
        if commercial
        else [
            ("GSTIN", lh.get("gstin")),
            ("PAN", lh.get("pan")),
            ("IEC", lh.get("iec")),
            ("CIN", lh.get("cin")),
            ("FSSAI", lh.get("fssai")),
            ("RCMC", rcmc and " ".join(x for x in [rcmc.issued_by, rcmc.number] if x)),
        ]
    )
    po = "; ".join(
        o.customer_po_no + (f" · {_dmy(o.customer_po_date)}" if o.customer_po_date else "")
        for o in orders
        if o.customer_po_no
    )
    bank = inv.company.payment_ledger
    if commercial:
        refs = [
            ship.get("bl_no")
            and f"Bill of Lading {ship['bl_no']}"
            + (f" dt {_dmy(ship.get('bl_date'))}" if ship.get("bl_date") else ""),
            tax_id and f"Your VAT No {tax_id}",
            f"Currency {code}",
        ]
    else:
        refs = [
            " · ".join(
                x
                for x in [
                    lut and f"LUT ARN {lut.number} dt {_dmy(lut.valid_from)}",
                    bank and bank.ad_code and f"AD Code {bank.ad_code}",
                ]
                if x
            ),
            inv.shipping_bill_no
            and f"Shipping Bill {inv.shipping_bill_no} dt {_dmy(inv.shipping_bill_date)}",
            f"Exchange rate 1 {code} = ₹{rate.normalize():f}",
        ]
    incoterm = " ".join(
        x for x in [inv.export_terms or od.get("incoterm"), od.get("incoterm_place")] if x
    )
    pay_words = payment_terms(od)
    bank_line = ""
    if bank is not None:
        bank_line = " · ".join(
            x
            for x in [
                ", ".join(x for x in [bank.bank_name, bank.bank_branch] if x),
                bank.account_number and f"A/c {bank.account_number}",
                bank.swift_code and f"SWIFT {bank.swift_code}",
            ]
            if x
        )
    terms_lines = [
        f"{incoterm} (Incoterms 2020)" if incoterm else "",
        pay_words,
        (
            f"Documents through {party.buyer_bank.splitlines()[0]}"
            if commercial and party.buyer_bank
            else ("" if commercial else bank_line and f"Bank: {bank_line}")
        ),
    ]

    def port(c: str) -> str:
        if not c:
            return ""
        name = Port.objects.filter(code=c).values_list("name", flat=True).first()
        return f"{c} · {name}" if name else c

    size = dict(SIZES).get(ship.get("container_size", ""), "")
    # The notify party picked on the (first) order.
    na = (first.notify_address if first else None) or {}
    boxes = {
        "exporter": (
            lh["name"],
            [
                *(x for x in (lh.get("address") or "").split("\n") if x.strip()),
                " ".join(x for x in [lh.get("city"), lh.get("pincode")] if x),
                " · ".join(
                    x for x in [lh.get("phone") and f"Ph {lh['phone']}", lh.get("email")] if x
                ),
            ],
            [(k, v) for k, v in exporter_facts if v],
        ),
        "invoice": (inv.number or "Draft", _dmy(inv.invoice_date)),
        "exporter_ref": [
            ", ".join(o.number for o in orders if o.number),
            lh.get("iec") and f"IEC {lh['iec']}",
        ],
        "buyer_order": po,
        "other_refs": [x for x in refs if x],
        "consignee": _place(
            consignee.get("name") or inv.customer.name,
            consignee,
            [
                " · ".join(
                    x
                    for x in [
                        tax_id and f"VAT {tax_id}",
                        consignee.get("phone") and f"Ph {consignee['phone']}",
                    ]
                    if x
                )
            ],
        ),
        "buyer": _place(inv.customer.name, customer),
        "notify": _place(na["label"], na) if na.get("label") else ("Same as consignee", []),
        "pre_carriage": ship.get("pre_carriage", ""),
        "place_of_receipt": ship.get("place_of_receipt", ""),
        "origin": "India",
        "destination_country": party.country,
        "vessel": " · ".join(x for x in [ship.get("vessel"), ship.get("voyage")] if x),
        "port_of_loading": port(inv.port_of_loading),
        "port_of_discharge": port(od.get("port_of_discharge") or inv.port_of_discharge)
        if (od.get("port_of_discharge") or re.fullmatch(r"[A-Z]{5}", inv.port_of_discharge or ""))
        else inv.port_of_discharge,
        "final_destination": od.get("final_destination") or party.final_destination,
        "terms": [x for x in terms_lines if x],
    }
    # Marks and container -------------------------------------------------
    cartons = _cartons(inv)
    total_pkgs = sum((c for c, _, _ in cartons.values()), ZERO)
    marks = (party.shipping_marks or "").replace("{order}", po.split(" · ")[0] if po else "")
    marks = marks.replace("{cartons}", f"1–{_plain(total_pkgs)}" if total_pkgs else "")
    container = [
        x
        for x in [
            ship.get("container_no") and "Container",
            ship.get("container_no"),
            size,
            ship.get("seal_no") and f"Seal {ship['seal_no']}",
        ]
        if x
    ]
    # Lines ---------------------------------------------------------------
    codes = dict(
        PartyItemName.objects.filter(party=party).exclude(code="").values_list("item_id", "code")
    )
    from selling.invoice_pallets import carton_ranges

    loaded = carton_ranges(inv)  # carton numbers from the Pallet Load, when filled
    lines, start = [], 1
    fc_sum = inr_sum = ZERO
    net = gross = cbm = ZERO
    rows = inv.lines.select_related(
        "item__stock_unit", "unit", "note_line__order_line__epcg_licence"
    ).order_by("position")
    for n, ln in enumerate(rows, start=1):
        item = ln.item
        ol = ln.note_line.order_line
        count, pack_name, pack = cartons[ln.pk]
        unit_row = ItemUnit.objects.filter(item=item, unit=ln.unit).first()
        factor = unit_row.factor if unit_row is not None and unit_row.factor else Decimal("1")
        stock_qty = ln.qty * factor
        fc = fc_line_value(ln)
        if fc is None:
            fc = (ln.taxable / rate).quantize(CENT, rounding=ROUND_HALF_UP)
        fc_rate = fc / stock_qty if stock_qty else ZERO
        fc_sum += fc
        inr_sum += ln.taxable
        if pack is not None:
            net += (pack.net_kg or ZERO) * count
            gross += (pack.gross_kg or ZERO) * count
            if pack.length_cm and pack.breadth_cm and pack.height_cm:
                cbm += pack.length_cm * pack.breadth_cm * pack.height_cm / 1000000 * count
        whole = count == count.to_integral()
        end = start + int(count) - 1 if whole and count else start
        batches = list(
            DeliveryNoteBin.objects.filter(line=ln.note_line, qty__gt=0, batch__isnull=False)
            .values_list("batch__number", "batch__expiry_date")
            .distinct()
        )
        nums = ", ".join(dict.fromkeys(b for b, _ in batches))
        notes_under = []
        if commercial:
            if codes.get(item.pk):
                notes_under.append(("code", f"Your code {codes[item.pk]}"))
            best = min((e for _, e in batches if e), default=None)
            notes_under.append(
                (
                    "muted",
                    " · ".join(
                        x
                        for x in [
                            f"Our code {item.item_number}",
                            nums and f"Batch {nums}",
                            best and f"Best before {_dmy(best)}",
                        ]
                        if x
                    ),
                )
            )
        else:
            notes_under.append(
                ("muted", " · ".join(x for x in [item.item_number, nums and f"Batch {nums}"] if x))
            )
            parts = [
                f"{p.export_line.licence.number} S.No {p.export_line.serial} "
                f"({_plain(p.qty)} {ln.unit.short_name or ln.unit.name})"
                for p in ol.licence_parts.select_related("export_line__licence")
            ]
            licence = []
            if parts:
                licence.append("Under Advance Authorisation " + ", ".join(parts))
            if ol.epcg_licence_id:
                licence.append(f"EPCG {ol.epcg_licence.number}")
            if licence:
                notes_under.append(("licence", " · ".join(licence)))
        lines.append(
            {
                "n": n,
                "pkgs": f"{_plain(count)} {pack_name}",
                "cno": f"C/No {loaded[ln.pk]}"
                if ln.pk in loaded
                else (
                    f"C/No {start}–{end}"
                    if whole and count and end > start
                    else (f"C/No {start}" if whole and count else "")
                ),
                "name": item.export_description or item.name,
                "notes": notes_under,
                "hsn": item.hsn,
                "qty": f"{_plain(stock_qty)} {item.stock_unit.short_name or item.stock_unit.name}",
                "rate": _rate(fc_rate),
                "amount": fc,
                "taxable": ln.taxable,
                "count": count,
            }
        )
        if whole and count:
            start = end + 1
    freight = inv.export_freight or ZERO
    insurance = inv.export_insurance or ZERO
    total_fc = (inv.total / rate).quantize(CENT, rounding=ROUND_HALF_UP)
    if abs(total_fc - fc_sum) <= Decimal("0.05"):
        total_fc = fc_sum  # the lines' own currency values, not the rupees divided back
    fob = total_fc - freight - insurance
    packing = " · ".join(
        x
        for x in [
            f"{_plain(total_pkgs)} {lines[0]['pkgs'].split(' ', 1)[1]}"
            if lines and len({ln["pkgs"].split(" ", 1)[1] for ln in lines}) == 1
            else "",
            net and f"Net {net.quantize(KG):,f} kg",
            gross and f"Gross {gross.quantize(KG):,f} kg",
            cbm and f"{cbm.quantize(CENT):,f} CBM",
        ]
        if x
    )
    name = Currency.objects.filter(code=code).values_list("name", flat=True).first() or ""
    data = {
        "commercial": commercial,
        "title": "COMMERCIAL INVOICE" if commercial else "EXPORT INVOICE",
        "copy": "Original" if commercial else "Original for Buyer",
        "number": inv.number or "Draft",
        "date": _dmy(inv.invoice_date),
        "status": inv.status,
        "letterhead": lh,
        "currency": code,
        "rate": rate,
        "boxes": boxes,
        "marks": [x for x in marks.split("\n") if x.strip()],
        "container": container,
        "lines": lines,
        "total_pkgs": _plain(total_pkgs),
        "pkg_unit": lines[0]["pkgs"].split(" ", 1)[1] if lines else "",
        "packing": packing,
        "incoterm": incoterm,
        "total_fc": total_fc,
        "total_inr": inv.total,
        "freight": freight,
        "insurance": insurance,
        "fob": fob,
        "fob_inr": (fob * rate).quantize(CENT, rounding=ROUND_HALF_UP),
        "words": words.amount(total_fc, code, name),
        "lut": lut
        and {
            "number": lut.number,
            "from": _dmy(lut.valid_from),
            "till": _dmy(lut.valid_until),
        },
        "rodtep": inv.company.claim_rodtep,
        "irn": inv.irn,
        "ack": " · ".join(
            x
            for x in [
                inv.ack_no and f"Ack {inv.ack_no}",
                _dmy(inv.ack_date.date()) if inv.ack_date else "",
            ]
            if x
        ),
        "signed_qr": inv.signed_qr if not commercial else "",
        "payment": _payment_words(inv, party, pay_words, code, total_fc) if commercial else [],
    }
    return data


def _payment_words(inv, party: Party, terms: str, code: str, total: Decimal) -> list[str]:
    """The Commercial Invoice's "Payment" box: how and where the buyer pays."""
    rows = []
    if terms:
        rows.append(f"{code} {_fc(total)}: {terms}.")
    if party.buyer_bank:
        bank = party.buyer_bank.splitlines()[0]
        swift = f" (SWIFT {party.buyer_bank_swift})" if party.buyer_bank_swift else ""
        rows.append(f"Documents presented through {bank}{swift}.")
    ours = inv.company.payment_ledger
    if ours is not None:
        rows.append(
            "For direct remittance: "
            + " · ".join(
                x
                for x in [
                    inv.company.name,
                    ", ".join(x for x in [ours.bank_name, ours.bank_branch] if x),
                    ours.account_number and f"A/c {ours.account_number}",
                    ours.swift_code and f"SWIFT {ours.swift_code}",
                ]
                if x
            )
        )
        via = " · ".join(
            x
            for x in [
                ours.correspondent_bank,
                ours.correspondent_swift and f"SWIFT {ours.correspondent_swift}",
                ours.correspondent_account and f"A/c {ours.correspondent_account}",
            ]
            if x
        )
        if via:
            rows.append(f"{code} correspondent: {via}")
    if inv.number:
        rows.append(f"Quote invoice {inv.number}")
    return rows


# The PDF ------------------------------------------------------------------------


def export_pdf(d: dict) -> bytes:
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.fonts import addMapping
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        BaseDocTemplate,
        Frame,
        KeepTogether,
        NextPageTemplate,
        PageBreak,
        PageTemplate,
        Paragraph,
        Spacer,
        Table,
        TableStyle,
    )

    regular, bold = printout._font_names()
    for b, i in ((0, 0), (1, 0), (0, 1), (1, 1)):
        addMapping(regular, b, i, bold if b else regular)
    c = colors.HexColor
    commercial = d["commercial"]
    code = d["currency"]

    def t(v) -> str:
        v = "" if v is None else str(v)
        return v.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def style(name, size=S.BODY, font=None, colour=INK, align=None):
        s = ParagraphStyle(name, fontName=font or regular, fontSize=size, leading=S.lead(size))
        s.textColor = c(colour)
        if align == "right":
            s.alignment = TA_RIGHT
        elif align == "center":
            s.alignment = TA_CENTER
        return s

    body = style("b")
    body_r = style("br", align="right")
    bold_s = style("bs", font=bold)
    bold_r = style("bsr", font=bold, align="right")
    lab = style("lab", S.BOX_LABEL, bold, LEAF)
    head = style("h", S.HEAD, bold, "#FFFFFF")
    head_r = style("hr", S.HEAD, bold, "#FFFFFF", "right")
    note = style("n", S.NOTE, colour=MUTED)
    lh = d["letterhead"]
    page_w, page_h = A4
    left = right = 11 * mm
    width = page_w - left - right

    def label(no: int | None, text: str) -> str:
        return t(text).upper()

    def box(no, title, rows: list[str], name: str = "") -> list:
        parts = [Paragraph(label(no, title), lab)]
        if name:
            parts.append(Paragraph(f"<b>{t(name)}</b>", style("bn", S.PARTY + 1.5, bold)))
        parts += [Paragraph(r, body) for r in rows if r]
        return parts

    b = d["boxes"]
    ex_name, ex_rows, ex_facts = b["exporter"]
    facts_html = " · ".join(f"<b>{t(k)}</b> {t(v)}" for k, v in ex_facts)
    exporter = box(1, "Exporter", [t(x) for x in ex_rows if x] + [facts_html], ex_name)
    inv_no = [
        Paragraph(label(2, d.get("number_label") or "Invoice No & Date"), lab),
        Paragraph(f"<b>{t(d['number'])}</b>", style("in", S.BODY, bold)),
        Paragraph(t(d["date"]), body),
    ]
    qr = ""
    if d.get("signed_qr"):
        w = QrCodeWidget(d["signed_qr"])
        x0, y0, x1, y1 = w.getBounds()
        side = 44
        qr = Drawing(side, side, transform=[side / (x1 - x0), 0, 0, side / (y1 - y0), 0, 0])
        qr.add(w)
    ref = box(3, "Exporter's Ref", [t(x) for x in b["exporter_ref"] if x])
    order = box(4, "Buyer's Order No & Date", [t(b["buyer_order"])])
    other = box(5, "Other References", [t(x) for x in b["other_refs"]])
    cons_name, cons_rows = b["consignee"]
    consignee = box(6, "Consignee", [t(x) for x in cons_rows], cons_name)
    buyer_name, buyer_rows = b["buyer"]
    buyer = box(
        7, "Buyer (if other than consignee)", [", ".join(t(x) for x in buyer_rows)], buyer_name
    )
    n_name, n_rows = b["notify"]
    notify = box(8, "Notify Party", [", ".join(t(x) for x in n_rows)], n_name)
    half = width / 2
    q = half / 2
    cell = [
        ("BOX", (0, 0), (-1, -1), 0.6, c(LINE)),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]

    def grid(rows, widths, extra=()):
        tb = Table(rows, colWidths=widths)
        tb.setStyle(TableStyle([*cell, ("INNERGRID", (0, 0), (-1, -1), 0.6, c(LINE)), *extra]))
        return tb

    inv_cell = Table([[inv_no, qr]], colWidths=[q - 8 - (46 if qr else 0), 46 if qr else 0])
    inv_cell.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    right_top = grid(
        [[inv_cell, ref], [order, ""], [other, ""]],
        [q, q],
        [
            ("SPAN", (0, 1), (1, 1)),
            ("SPAN", (0, 2), (1, 2)),
            ("BOX", (0, 0), (-1, -1), 0, c("#FFFFFF")),
        ],
    )
    right_mid = grid([[buyer], [notify]], [half])
    # 9-17 in one grid: 17 spans two rows beside 13-16, as on the aligned form.
    bottom_grid = grid(
        [
            [
                box(9, "Pre-Carriage By", [t(b["pre_carriage"])]),
                box(10, "Place Of Receipt By Pre-Carrier", [t(b["place_of_receipt"])]),
                box(11, "Country Of Origin Of Goods", [t(b["origin"])]),
                box(12, "Country Of Final Destination", [t(b["destination_country"])]),
            ],
            [
                box(13, b.get("vessel_label") or "Vessel / Flight No", [t(b["vessel"])]),
                box(14, "Port Of Loading", [t(b["port_of_loading"])]),
                box(17, "Terms Of Delivery And Payment", [t(x) for x in b["terms"]]),
                "",
            ],
            [
                box(15, "Port Of Discharge", [t(b["port_of_discharge"])]),
                box(16, "Final Destination", [t(b["final_destination"])]),
                "",
                "",
            ],
        ],
        [q, q, q, q],
        [("SPAN", (2, 1), (3, 2))],
    )
    flat = [
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]
    boxes = Table(
        [[exporter, right_top], [consignee, right_mid]],
        colWidths=[half, half],
    )
    boxes.setStyle(
        TableStyle(
            [
                *flat,
                ("BOX", (0, 0), (-1, -1), 0.6, c(LINE)),
                ("INNERGRID", (0, 0), (-1, -1), 0.6, c(LINE)),
                ("LEFTPADDING", (0, 0), (0, 1), 4),
                ("TOPPADDING", (0, 0), (0, 1), 3),
                ("BOTTOMPADDING", (0, 0), (0, 1), 4),
            ]
        )
    )

    # Heading -----------------------------------------------------------
    title_band = Table(
        [
            [
                Paragraph("Page 1 of {pages}", note),
                Paragraph(t(d["title"]), style("t", S.TITLE + 4, bold, DEEP, "center")),
                Paragraph(t(d["copy"]), style("cp", S.BODY, bold, LEAF, "right")),
            ]
        ],
        colWidths=[width / 4, width / 2, width / 4],
    )
    title_band.setStyle(
        TableStyle(
            [*flat, ("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
        )
    )

    # Goods table -------------------------------------------------------
    inr = not commercial
    heads = [
        "Marks & Nos / Container No",
        "No & Kind Of Pkgs",
        "Description Of Goods",
        "HS Code",
        "Quantity",
        f"{'Unit Price' if commercial else 'Rate'} {code}",
        f"Amount {code}",
    ]
    if inr:
        heads.append("Taxable ₹")
    widths = [62, 50, None, 42, 52, 52, 62] + ([62] if inr else [])
    fixed = sum(w for w in widths if w)
    widths = [w or width - fixed for w in widths]
    head_row = [Paragraph(t(h), head_r if i >= 4 else head) for i, h in enumerate(heads)]
    colour = {"muted": MUTED, "code": DEEP, "licence": "#1D4ED8"}

    def line_row(ln, marks_cell) -> list:
        text = f"<b>{ln['n']}. {t(ln['name'])}</b>"
        for kind, words_ in ln["notes"]:
            if words_:
                weight = "<b>%s</b>" if kind == "code" else "%s"
                text += (
                    f"<br/><font size={S.NOTE} color='{colour[kind]}'>{weight % t(words_)}</font>"
                )
        pk = t(ln["pkgs"]) + (
            f"<br/><font size={S.NOTE} color='{MUTED}'>{t(ln['cno'])}</font>" if ln["cno"] else ""
        )
        row = [
            marks_cell,
            Paragraph(pk, body),
            Paragraph(text, body),
            Paragraph(t(ln["hsn"]), body),
            Paragraph(t(ln["qty"]), body_r),
            Paragraph(t(ln["rate"]), body_r),
            Paragraph(_fc(ln["amount"]), body_r),
        ]
        if inr:
            row.append(Paragraph(_inr(ln["taxable"]), body_r))
        return row

    def sum_row(word: str, upto: list) -> list:
        pk = sum((ln["count"] for ln in upto), ZERO)
        fc = sum((ln["amount"] for ln in upto), ZERO)
        rs = sum((ln["taxable"] for ln in upto), ZERO)
        row = [
            "",
            Paragraph(f"<b>{_plain(pk)} {t(d['pkg_unit'])}</b>", body),
            Paragraph(f"<b>{t(word)}</b>", body),
            "",
            "",
            "",
            Paragraph(_fc(fc), bold_r),
        ]
        if inr:
            row.append(Paragraph(_inr(rs), bold_r))
        return row

    marks_html = "<br/>".join(f"<b>{t(x)}</b>" for x in d["marks"])
    if d["container"]:
        marks_html += ("<br/><br/>" if marks_html else "") + "<br/>".join(
            t(x) for x in d["container"]
        )
    marks_par = Paragraph(marks_html, body)

    def measure(flow) -> float:
        return flow.wrap(width, page_h)[1]

    def table(rows, first_rows: int, bf: bool, cf: bool):
        tb = Table(rows, colWidths=widths, repeatRows=1)
        st = [
            ("BACKGROUND", (0, 0), (-1, 0), c(DEEP)),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), S.CELL_PAD + 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), S.CELL_PAD + 1),
            ("LINEBELOW", (1, 1), (-1, -1), 0.4, c("#D9E2DC")),
            ("SPAN", (0, 1), (0, len(rows) - (2 if cf else 1))),
        ]
        if bf:
            st.append(("BACKGROUND", (1, 1), (-1, 1), c(CARD)))
        if cf:
            st += [
                ("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), c(CARD)),
                ("SPAN", (2, len(rows) - 1), (5, len(rows) - 1)),
            ]
        if bf:
            st.append(("SPAN", (2, 1), (5, 1)))
        tb.setStyle(TableStyle(st))
        return tb

    lines = d["lines"]
    # Lay the lines out page by page: page 1 under the boxes, the next ones under a short heading.
    frame_h = page_h - 12 * mm - 16 * mm
    first_room = frame_h - measure(title_band) - 6 - measure(boxes) - measure(bottom_grid) - 4
    later_room = frame_h - 26 * mm
    row_h = [measure(Table([line_row(ln, "")], colWidths=widths)) for ln in lines]
    head_h = measure(Table([head_row], colWidths=widths))
    sum_h = (
        measure(Table([sum_row("Carried forward", lines[:1] or [])], colWidths=widths))
        if lines
        else 0
    )
    pages, cur, room, used = [], [], first_room - head_h - sum_h, 0.0
    for i, ln in enumerate(lines):
        if cur and used + row_h[i] > room:
            pages.append(cur)
            cur, used, room = [], 0.0, later_room - head_h - 2 * sum_h
        cur.append(ln)
        used += row_h[i]
    pages.append(cur)

    # Totals, words, LUT, declaration, signature --------------------------------
    if not commercial:
        tot = [
            (
                "CIF Value" if d["incoterm"].startswith("CIF") else "Goods",
                f"{code} {_fc(d['total_fc'])}",
                False,
            )
        ]
        if d["freight"]:
            tot.append(("Less Freight", _fc(d["freight"]), False))
        if d["insurance"]:
            tot.append(("Less Insurance", _fc(d["insurance"]), False))
    else:
        # The buyer's papers say what the price includes, not what customs take off.
        tot = [("Goods", f"{code} {_fc(d['total_fc'])}", False)]
        if d["freight"]:
            tot.append(
                (
                    f"includes {'ocean freight (est.)' if d.get('estimates') else 'ocean freight'}",
                    _fc(d["freight"]),
                    False,
                )
            )
        if d["insurance"]:
            tot.append(
                (
                    f"includes insurance{' (est.)' if d.get('estimates') else ''}",
                    _fc(d["insurance"]),
                    False,
                )
            )
    if not commercial:
        tot.append(("FOB Value", f"{code} {_fc(d['fob'])}", True))
        tot.append((f"FOB in rupees @ {d['rate'].normalize():f}", f"₹{_inr(d['fob_inr'])}", False))
        tot.append(("IGST (LUT)", "0.00", False))
    trows = [
        [Paragraph(t(k), bold_s if bb else body), Paragraph(t(v), bold_r if bb else body_r)]
        for k, v, bb in tot
    ]
    gi = len(trows)
    trows.append(
        [
            Paragraph("Invoice Total", style("g", S.GRAND + 1, bold)),
            Paragraph(
                t(f"{code} {_fc(d['total_fc'])}"), style("gv", S.GRAND + 1, bold, DEEP, "right")
            ),
        ]
    )
    for k, v, bb in d.get("after_total") or []:
        trows.append(
            [Paragraph(t(k), bold_s if bb else body), Paragraph(t(v), bold_r if bb else body_r)]
        )
    if not commercial:
        trows.append(
            [
                Paragraph("Total in rupees", note),
                Paragraph(
                    t(f"₹{_inr(d['total_inr'])}"), style("tr", S.NOTE, colour=MUTED, align="right")
                ),
            ]
        )
    totals = Table(trows, colWidths=[110, 96])
    totals.setStyle(
        TableStyle(
            [
                ("LINEABOVE", (0, gi), (-1, gi), 1.5, c(LEAF)),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    left_parts = [
        Paragraph("AMOUNT CHARGEABLE (IN WORDS)", lab),
        Paragraph(t(d["words"]), body),
        Spacer(1, S.GAP),
    ]
    if not commercial:
        lut = d.get("lut")
        lut_rows = [Paragraph(f"<b>{LUT_SENTENCE}</b>", body)]
        if lut:
            lut_rows.append(
                Paragraph(
                    t(
                        f"LUT ARN {lut['number']} dated {lut['from']}"
                        + (f", valid till {lut['till']}" if lut["till"] else "")
                        + "."
                    ),
                    body,
                )
            )
        else:
            lut_rows.append(
                Paragraph(
                    "Add the LUT under Company › Certificates to print its ARN here.",
                    style("lw", S.BODY, colour="#B42318"),
                )
            )
        lb = Table([[lut_rows]], colWidths=[width - 230])
        lb.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 0.8, c(DEEP)),
                    ("BACKGROUND", (0, 0), (-1, -1), c(CARD)),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        left_parts += [lb, Spacer(1, S.GAP)]
        declare = (
            "We declare that this invoice shows the actual price of the goods described "
            "and that all particulars are true and correct."
        )
        if d["rodtep"]:
            declare += " We intend to claim rewards under RoDTEP."
    else:
        if d["payment"]:
            pb = Table(
                [
                    [
                        [
                            Paragraph(t(d.get("payment_title") or "PAYMENT").upper(), lab),
                            *(Paragraph(t(x), body) for x in d["payment"]),
                        ]
                    ]
                ],
                colWidths=[width - 230],
            )
            pb.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), c(CARD)),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ]
                )
            )
            left_parts += [pb, Spacer(1, S.GAP)]
        declare = (
            d.get("declaration")
            or "We certify that this invoice is true and correct, and that the goods are of "
            "Indian origin."
        )
    left_parts += [Paragraph("DECLARATION", lab), Paragraph(t(declare), body)]
    if not commercial and d["irn"]:
        left_parts += [
            Spacer(1, 3),
            Paragraph(t(f"IRN {d['irn']}"), note),
            Paragraph(t(d["ack"]), note),
        ]
    sign = [
        Spacer(1, 10),
        Paragraph(t(f"For {lh['name']}"), style("sg", S.SIGN, align="right")),
        Spacer(1, 30),
        Paragraph("Authorised Signatory", style("as", S.SIGN, align="right")),
    ]
    tail = Table([[left_parts, [totals, *sign]]], colWidths=[width - 216, 216])
    tail.setStyle(TableStyle([*flat, ("RIGHTPADDING", (0, 0), (0, 0), 10)]))
    packing_row = [
        "",
        Paragraph(t(d["packing"]), bold_s),
        "",
        "",
        "",
        Paragraph(t(f"{d['incoterm'].split(' ')[0] if d['incoterm'] else ''} Total"), bold_r),
        Paragraph(_fc(sum((ln["amount"] for ln in lines), ZERO)), bold_r),
    ]
    if inr:
        packing_row.append(Paragraph(_inr(sum((ln["taxable"] for ln in lines), ZERO)), bold_r))

    story = [NextPageTemplate("later"), title_band, Spacer(1, 6), boxes, bottom_grid, Spacer(1, 4)]
    done: list = []
    for p, chunk in enumerate(pages):
        rows = [head_row]
        bf = p > 0
        if bf:
            rows.append(
                [
                    Paragraph("As on page 1", body),
                    *sum_row(f"Brought forward from page {p} (lines 1–{len(done)})", done)[1:],
                ]
            )
        rows += [
            line_row(ln, marks_par if (p == 0 and k == 0) else "") for k, ln in enumerate(chunk)
        ]
        done += chunk
        last = p == len(pages) - 1
        if not last:
            rows.append(sum_row(f"Carried forward to page {p + 2} (lines 1–{len(done)})", done))
        else:
            rows.append(packing_row)
        tb = table(rows, len(chunk), bf, not last)
        if last:
            tb.setStyle(
                TableStyle(
                    [
                        ("SPAN", (1, len(rows) - 1), (4, len(rows) - 1)),
                        ("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), c(CARD)),
                        ("LINEABOVE", (0, len(rows) - 1), (-1, len(rows) - 1), 0.8, c(DEEP)),
                    ]
                )
            )
        story.append(tb)
        if not last:
            story.append(PageBreak())
    story += [Spacer(1, S.GAP), KeepTogether(tail)]

    # Pages ---------------------------------------------------------------
    mark = _image(lh.get("mark"))
    watermark = {"draft": "DRAFT", "cancelled": "CANCELLED"}.get(d["status"], "")
    kind = d["title"].capitalize()

    def background(canvas, doc):
        if watermark:
            canvas.saveState()
            canvas.setFont(bold, 110 if watermark == "DRAFT" else 72)
            canvas.setFillColor(c("#DC2626"), alpha=0.1)
            canvas.translate(page_w / 2, page_h / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, -30, watermark)
            canvas.restoreState()

    def first_page(canvas, doc):
        background(canvas, doc)
        if mark is not None:
            iw, ih = mark.getSize()
            h = 11 * mm
            w = h * iw / ih
            canvas.drawImage(mark, (page_w - w) / 2, page_h - 5 * mm - h, w, h, mask="auto")

    def later_page(canvas, doc):
        background(canvas, doc)
        canvas.saveState()
        top = page_h - 12 * mm
        canvas.setFillColor(c(DEEP))
        canvas.setFont(bold, S.COMPANY)
        canvas.drawString(left, top - 12, f"{d['title'].title()} · continued")
        canvas.setFillColor(c(MUTED))
        canvas.setFont(regular, S.NOTE)
        canvas.drawString(
            left,
            top - 22,
            " · ".join(
                x
                for x in [
                    lh["name"],
                    f"GSTIN {lh.get('gstin')}" if lh.get("gstin") else "",
                    f"IEC {lh.get('iec')}" if lh.get("iec") else "",
                ]
                if x
            ),
        )
        canvas.setFillColor(c(INK))
        canvas.setFont(bold, S.NUMBER)
        canvas.drawRightString(page_w - right, top - 12, f"{d['number']} · {d['date']}")
        canvas.setFillColor(c(MUTED))
        canvas.setFont(regular, S.NOTE)
        canvas.drawRightString(
            page_w - right, top - 22, f"Consignee: {b['consignee'][0]} · {d['copy']}"
        )
        canvas.setStrokeColor(c(LEAF))
        canvas.setLineWidth(2)
        canvas.line(left, top - 28, page_w - right, top - 28)
        canvas.restoreState()

    def footer(canvas, number: int, total: int):
        canvas.saveState()
        canvas.setFont(regular, S.FOOTER)
        canvas.setFillColor(c("#7B8794"))
        more = f" · continued on page {number + 1}" if number < total else ""
        canvas.drawString(left, 7 * mm, f"{d['number']} · {kind}{more}")
        canvas.setFont(bold, S.PAGE)
        canvas.setFillColor(c(DEEP))
        canvas.drawRightString(page_w - right, 7 * mm, f"Page {number} of {total}")
        if number == 1:
            canvas.setFont(regular, S.NOTE)
            canvas.setFillColor(c(MUTED))
            canvas.drawString(left, page_h - 12 * mm - 9, f"Page 1 of {total}")
        canvas.restoreState()

    # The "Page 1 of n" in the heading is drawn by the footer, which knows n.
    title_band._cellvalues[0][0] = Paragraph("", note)
    bottom = 16 * mm
    frame1 = Frame(left, bottom, width, page_h - 12 * mm - bottom, 0, 0, 0, 0, id="f1")
    frame2 = Frame(left, bottom, width, page_h - 12 * mm - 26 * mm - bottom, 0, 0, 0, 0, id="f2")
    out = io.BytesIO()
    doc = BaseDocTemplate(
        out, pagesize=A4, title=f"{d['title'].title()} {d['number']}", author=lh["name"]
    )
    doc.addPageTemplates(
        [
            PageTemplate(id="first", frames=[frame1], onPage=first_page),
            PageTemplate(id="later", frames=[frame2], onPage=later_page),
        ]
    )
    doc.build(story, canvasmaker=printout._numbered_canvas(footer))
    return out.getvalue()


class ExportPrintView(APIView):
    """GET: the invoice's Export Invoice, or with ?kind=commercial the buyer's
    Commercial Invoice, as a PDF (?download=1 saves it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from selling.invoices import _check, _invoice

        _check(request, "view")
        inv = _invoice(request, pk)
        commercial = request.query_params.get("kind") == "commercial"
        data = export_pdf(export_data(inv, commercial))
        what = "Commercial" if commercial else "Export"
        name = f"{what}-Invoice-{(inv.number or 'draft').replace('/', '-')}.pdf"
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if request.query_params.get("download") else "inline"
        response["Content-Disposition"] = f'{how}; filename="{name}"'
        return response
