"""The purchase order as a PDF made on the server, to attach to a mail (Sidharth,
2026-11-15). It follows the approved print (frontend PoPrint.tsx, mockups
13/14/18-20): letterhead band, Supplier / Bill To / Ship To boxes, the order's
details, the items (and charges) with headings repeated on every page, the tax
summary, totals, amount in words, import documents, terms in groups and the
signature. Later pages carry a short heading; each page "Page n of m".

The browser print stays the one people print from; this copy is for mail."""

from __future__ import annotations

import base64
import datetime
import io
from collections import OrderedDict
from decimal import Decimal

from django.utils import timezone

from core import print_sizes as S
from core import printout

INK = "#1F2933"
DEEP = "#14532D"
LEAF = "#2E9E62"
MUTED = "#616E7C"
CARD = "#F3FAF6"
ALT = "#F6FAF8"
SUB = "#E3F2E9"
CARD_LINE = "#D6EBDD"


def _dmy(iso) -> str:
    return "-".join(reversed(str(iso)[:10].split("-"))) if iso else ""


def _plain(v) -> str:
    d = Decimal(str(v or 0))
    text = f"{d:,f}"
    text = text.rstrip("0").rstrip(".") if "." in text else text
    return _indian_int(text)


def _indian_int(text: str) -> str:
    """1,234,567.5 → 12,34,567.5 (Indian grouping)."""
    sign = "-" if text.startswith("-") else ""
    text = text.lstrip("-").replace(",", "")
    whole, _, frac = text.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return sign + whole + (f".{frac}" if frac else "")


def _bytes(data_url: str | None) -> bytes | None:
    if not data_url or "," not in data_url:
        return None
    try:
        return base64.b64decode(data_url.split(",", 1)[1])
    except ValueError:
        return None


def _image(data_url: str | None):
    from reportlab.lib.utils import ImageReader

    raw = _bytes(data_url)
    try:
        return ImageReader(io.BytesIO(raw)) if raw else None
    except Exception:  # noqa: BLE001  (a bad picture only leaves the space empty)
        return None


def order_pdf(o: dict, copy_label: str = "", prefix: list | None = None, story_only=False):
    """`o` is the order as the order screen gets it (buying.api._order_out), or a
    sales order (selling.api._order_out, which has "customer_name"): the same
    layout, titled SALES ORDER, with Customer / Bill From / Ship To boxes. A
    sales invoice (selling.invoices) gives its own "doc_title", "print_meta"
    and "signed_qr".

    Copies (an invoice's Original, Duplicate, Triplicate): `copy_label` prints
    under the title; `story_only` returns the pages' contents for `prefix` of
    the next copy, which builds the one file.

    A purchase invoice (buying.invoice_pdf) also gives "box_titles" for the
    three address boxes, "after_total" rows under the grand total (TDS, Net
    Payable), and "dues" and "posting" tables after the totals. An import bill
    gives "fc" ({"currency", "rate"}): rates and amounts then print in that
    currency first, each with its rupee value under it (Sidharth, 2026-12-09).
    """
    sale = "customer_name" in o
    doc_title = o.get("doc_title") or ("SALES ORDER" if sale else "PURCHASE ORDER")
    party_name = o["customer_name"] if sale else o["supplier_name"]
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
        LongTable,
        NextPageTemplate,
        PageTemplate,
        Paragraph,
        Spacer,
        Table,
        TableStyle,
    )
    from reportlab.platypus import Image as Picture

    regular, bold = printout._font_names()
    rupee = regular != "Helvetica"
    # So <b> inside a paragraph uses the bold face of our font.
    addMapping(regular, 0, 0, regular)
    addMapping(regular, 1, 0, bold)
    addMapping(regular, 0, 1, regular)
    addMapping(regular, 1, 1, bold)
    c = colors.HexColor

    def t(value) -> str:
        value = "" if value is None else str(value)
        value = value if rupee else value.replace("₹", "Rs ")
        return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def style(name, size=8, lead=None, font=None, colour=INK, align=None, **more):
        s = ParagraphStyle(
            name,
            fontName=font or regular,
            fontSize=size,
            leading=min(lead or 99, S.lead(size)),
            textColor=c(colour),
            **more,
        )
        if align == "right":
            s.alignment = TA_RIGHT
        elif align == "center":
            s.alignment = TA_CENTER
        return s

    body = style("body", S.BODY)
    body_r = style("bodyr", S.BODY, align="right")
    bold_s = style("bold", S.BODY, font=bold)
    bold_r = style("boldr", S.BODY, font=bold, align="right")
    muted = style("muted", S.NOTE, colour=MUTED)
    lab = style("lab", S.BOX_LABEL, font=bold, colour=LEAF)
    head = style("head", S.HEAD, font=bold, colour="#FFFFFF")
    head_r = style("headr", S.HEAD, font=bold, colour="#FFFFFF", align="right")
    sub_s = style("sub", S.BOX_LABEL, font=bold, colour=DEEP)

    lh = o["letterhead"]
    imp = o.get("import_details") or {}
    inr = o["currency"] == "INR"
    is_import = not inr or bool(imp)
    sym = o.get("currency_symbol") or ""
    # Fixed assets bought on a purchase order print after its items (2026-12-24).
    from buying.order_assets import print_rows

    lines = (o.get("lines") or []) + print_rows(o)
    charges = o.get("charges") or []
    gst = not is_import and (
        any(Decimal(x["gst_rate"] or 0) for x in lines)
        or any(Decimal(x["gst_rate"] or 0) for x in charges)
    )
    igst = Decimal(o["igst_total"] or 0) > 0

    def money(v) -> str:
        d = Decimal(str(v or 0)).quantize(Decimal("0.01"))
        return _indian_int(f"{d:f}") if inr else f"{d:,.2f}"

    fc = o.get("fc") or {}
    fcode = fc.get("currency") or ""

    def fc_money(v) -> str:
        return f"{fcode} {Decimal(str(v or 0)).quantize(Decimal('0.01')):,.2f}"

    def fc_rate(v) -> str:
        d = Decimal(str(v or 0))
        q = d.quantize(Decimal("0.01")) if d == d.quantize(Decimal("0.01")) else d.normalize()
        return f"{fcode} {q:,f}"

    fc_rate_shown = ""
    if fc:
        shown = Decimal(str(fc["rate"])).normalize()
        q = shown.quantize(Decimal("0.01"))
        fc_rate_shown = f"{q if shown == q else shown:f}"

    def under(fc_text: str, rupees: str) -> str:
        """The bill's own currency, with the rupee value under it, smaller."""
        return f"{t(fc_text)}<br/><font size={S.NOTE} color='#3E4C59'>{t('₹' + rupees)}</font>"

    def rate(v) -> str:
        d = Decimal(str(v or 0))
        places = Decimal("0.01") if inr and d == d.quantize(Decimal("0.01")) else Decimal("0.0001")
        q = d.quantize(places)
        return _indian_int(f"{q:f}") if inr else f"{q:,f}"

    page_w, page_h = A4
    left = right = 11 * mm
    width = page_w - left - right

    # --- first page heading -------------------------------------------------
    brand = Table(
        [
            [
                Paragraph(
                    t(lh["name"][:1]),
                    style("logo", S.LOGO, 16, bold, "#FFFFFF", "center"),
                ),
                Paragraph(t(lh["name"]), style("co", S.COMPANY, 15, bold)),
            ]
        ],
        colWidths=[24, None],
    )
    brand.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), c(LEAF)),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (0, 0), 0),
                ("RIGHTPADDING", (0, 0), (0, 0), 0),
                ("TOPPADDING", (0, 0), (0, 0), S.HEAD_PAD),
                ("BOTTOMPADDING", (0, 0), (0, 0), S.HEAD_PAD),
                ("LEFTPADDING", (1, 0), (1, 0), 8),
            ]
        )
    )
    addr_lines = [x.strip().rstrip(",") for x in (lh.get("address") or "").split("\n") if x.strip()]
    lh_rows = []
    if addr_lines:
        first, rest = addr_lines[0], addr_lines[1:]
        second = ", ".join([*rest, lh.get("city") or ""]).strip(", ")
        if lh.get("pincode"):
            second += f" - {lh['pincode']}"
        lh_rows.append(f"Regd Office: {first}{',' if second else ''}")
        if second:
            lh_rows.append(second)
    contact = " · ".join(x for x in [lh.get("phone") and f"Ph {lh['phone']}", lh.get("email")] if x)
    if contact:
        lh_rows.append(contact)

    def facts(pairs):
        shown = [(k, v) for k, v in pairs if v]
        return " · ".join(f"<b>{k}</b> {t(v)}" for k, v in shown)

    lh_html = [t(x) for x in lh_rows]
    for pairs in (
        [("GSTIN", lh.get("gstin")), ("PAN", lh.get("pan"))],
        [("CIN", lh.get("cin")), ("FSSAI", lh.get("fssai")), ("IEC", is_import and lh.get("iec"))],
        [("RCMC", is_import and lh.get("rcmc"))],
    ):
        if f := facts(pairs):
            lh_html.append(f)
    lh_par = Paragraph("<br/>".join(lh_html), style("lh", S.ADDRESS, 8.5, colour=MUTED))
    title_cell = [
        Paragraph(doc_title, style("h1", S.TITLE, 17, bold, DEEP, "right")),
        Paragraph(
            t(o["number"] or "Draft · number on Submit"),
            style("no", S.NUMBER, 13, bold, INK, "right"),
        ),
        Paragraph(f"Date {_dmy(o['order_date'])}", style("dt", S.DATE, 13, align="right")),
        *(
            Paragraph(t(x), style("tl", S.DATE, 13, align="right"))
            for x in o.get("title_lines") or []
        ),
    ]
    if o.get("revision") and o.get("revised_at"):
        # Changed after Submit (Sidharth, 2026-12-07): "Revised 1 · 07-12-2026".
        when = o["revised_at"]
        if isinstance(when, datetime.datetime):
            when = timezone.localtime(when).date()
        title_cell.append(
            Paragraph(
                f"Revised {o['revision']} · {_dmy(when)}",
                style("rev", 9, 12, bold, "#8A5A00", "right"),
            )
        )
    if copy_label:
        title_cell.append(Paragraph(t(copy_label), style("cp", 8, 11, bold, LEAF, "right")))
    if sale and o.get("status") == "on_hold":
        # Below the customer's Minimum Order Value (Sidharth, 2026-11-25).
        title_cell.insert(1, Paragraph("ON HOLD", style("hold", 12, 15, bold, "#B42318", "right")))
    qr_cell = None
    if o.get("signed_qr"):
        from reportlab.graphics.barcode.qr import QrCodeWidget
        from reportlab.graphics.shapes import Drawing

        qr = QrCodeWidget(o["signed_qr"])
        x0, y0, x1, y1 = qr.getBounds()
        side = 78
        art = Drawing(side, side, transform=[side / (x1 - x0), 0, 0, side / (y1 - y0), 0, 0])
        art.add(qr)
        art.hAlign = "RIGHT"
        qr_cell = art
    elif o.get("qr_pending"):
        # An e-invoice prints the portal's signed QR code; until the IRN is in,
        # its place says so.
        held = Table(
            [
                [
                    Paragraph(
                        "e-Invoice QR code<br/>prints here once<br/>the IRN is entered",
                        style("qrp", 6.5, 9, bold, MUTED, "center"),
                    )
                ]
            ],
            colWidths=[78],
            rowHeights=[78],
        )
        held.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 0.8, c(MUTED), None, (2, 2)),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ]
            )
        )
        held.hAlign = "RIGHT"
        qr_cell = held
    if qr_cell is None:
        band = Table(
            [[[brand, Spacer(1, S.SMALL_GAP), lh_par], title_cell]],
            colWidths=[width * 0.6, width * 0.4],
        )
    else:
        # The e-invoice QR at the far right of the title, not above it, so the
        # heading stays as short as the order's (Sidharth, 2026-12-01).
        band = Table(
            [[[brand, Spacer(1, S.SMALL_GAP), lh_par], title_cell, qr_cell]],
            colWidths=[width * 0.5, width * 0.5 - 86, 86],
        )
    band.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                ("LINEBELOW", (0, 0), (-1, 0), 2.2, c(LEAF)),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (1, 0), (1, 0), 8 if qr_cell is not None else 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), S.BOX_PAD),
            ]
        )
    )

    ab = o.get("addresses") or {}
    labels = {
        "gstin": "GSTIN",
        "taxid": "Tax ID",
        "fssai": "FSSAI",
        "iec": "IEC",
        "contact": "Contact",
        "phone": "Phone",
        "email": "Email",
    }

    def card(title: str, name: str, place: dict | None, keys: list[str], label=False, iec=""):
        parts = [Paragraph(title.upper(), lab)]
        if not place:
            parts.append(Paragraph(f"<font size={S.PARTY}><b>{t(name)}</b></font>", body))
            return parts
        nm = (place.get("title") or name) if label else name
        rows = [f"<font size={S.PARTY}><b>{t(nm)}</b></font>"]
        rows += [t(x) for x in (place.get("address") or "").split("\n") if x.strip()]
        if place.get("city") or place.get("pincode"):
            rows.append(t(" - ".join(x for x in [place.get("city"), place.get("pincode")] if x)))
        india = not place.get("country") or place.get("country") == "India"
        if india:
            state = place.get("state") and f"{place['state']} ({place.get('state_code', '')})"
            rows.append(t(" - ".join(x for x in [state, "India"] if x)))
        else:
            rows.append(t(place.get("country")))
        parts.append(Paragraph("<br/>".join(rows), style("addr", S.ADDRESS, 8.5)))
        fact_rows = []
        for k in keys:
            v = (
                place.get("gstin")
                if k == "taxid"
                else iec
                if k == "iec"
                else (place.get("email") or "").replace(", ", ",\n")
                if k == "email"
                else place.get(k)
            )
            if v:
                fact_rows.append(
                    [
                        Paragraph(labels[k], style("dtl", S.DETAIL, 8, bold, DEEP)),
                        Paragraph(t(v).replace("\n", "<br/>"), style("dd", S.DETAIL, 8)),
                    ]
                )
        if fact_rows:
            ft = Table(fact_rows, colWidths=[42, None])
            ft.setStyle(
                TableStyle(
                    [
                        ("LINEABOVE", (0, 0), (-1, 0), 0.6, c(CARD_LINE)),
                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                        ("TOPPADDING", (0, 0), (-1, -1), 1),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                        ("TOPPADDING", (0, 0), (-1, 0), S.HEAD_PAD),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            parts.append(Spacer(1, 3))
            parts.append(ft)
        return parts

    if is_import:
        k_sup, k_bill, k_ship = (
            ["taxid", "contact", "phone", "email"],
            ["gstin", "iec", "contact", "phone"],
            ["gstin", "contact", "phone"],
        )
    else:
        k_sup = k_bill = k_ship = ["gstin", "fssai", "contact", "phone", "email"]
    gap = 10
    cw = (width - 2 * gap) / 3
    if o.get("cards"):
        # Three boxes of the print's own choosing: (title, name, place, keys),
        # e.g. a proforma's Buyer, Consignee and Notify Party.
        boxes = [card(*o["cards"][0]), "", card(*o["cards"][1]), "", card(*o["cards"][2])]
    elif sale:
        s1, s2, s3 = o.get("box_titles") or ("Customer", "Bill From", "Ship To")
        boxes = [
            card(s1, party_name, ab.get("customer"), k_sup),
            "",
            # Our branch and the place the goods go both carry the person to
            # call, as the customer box does (Sidharth, 2026-12-17).
            card(
                s2,
                lh["name"],
                ab.get("bill_from"),
                ["gstin", "fssai", "contact", "phone", "email"],
                label=True,
            ),
            "",
            card(
                s3 or "",
                (ab.get("ship_to") or {}).get("name") or party_name,
                ab.get("ship_to"),
                ["gstin", "contact", "phone", "email"],
                label=bool(o.get("ship_ours")),
            ),
        ]
    else:
        b1, b2, b3 = o.get("box_titles") or ("Supplier", "Bill To", "Ship To")
        boxes = [
            card(b1, o["supplier_name"], ab.get("supplier"), k_sup),
            "",
            card(b2, lh["name"], ab.get("bill_to"), k_bill, iec=lh.get("iec") or ""),
            "",
            card(
                b3 or "",
                (ab.get("ship_to") or {}).get("name") or lh["name"],
                ab.get("ship_to"),
                k_ship,
                label=True,
            ),
        ]
    # A return challan has two boxes only: its third title is None.
    two = (o.get("box_titles") or ("", "", ""))[2] is None
    if two:
        boxes[4] = ""
    cards = Table(
        [boxes],
        colWidths=[cw, gap, cw, gap, cw],
    )
    cards.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), c(CARD)),
                ("BACKGROUND", (2, 0), (2, 0), c(CARD)),
                *([] if two else [("BACKGROUND", (4, 0), (4, 0), c(CARD))]),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), S.BOX_PAD),
                ("BOTTOMPADDING", (0, 0), (-1, -1), S.BOX_PAD),
                ("LEFTPADDING", (1, 0), (1, 0), 0),
                ("RIGHTPADDING", (1, 0), (1, 0), 0),
                ("LEFTPADDING", (3, 0), (3, 0), 0),
                ("RIGHTPADDING", (3, 0), (3, 0), 0),
            ]
        )
    )

    our = t(o.get("created_by_name") or "")
    if o.get("created_by_phone"):
        our += f"<br/>{t(o['created_by_phone'])}"

    def il(k):
        return imp.get(f"{k}_label") or ""

    if o.get("print_meta") is not None:
        meta = [(k, t(v)) for k, v in o["print_meta"]]
        per_row = 4
    elif is_import:
        meta = [
            ("Currency", t(f"{o['currency']} ({sym})")),
            (
                "Incoterms",
                t(" ".join(x for x in [imp.get("incoterm"), imp.get("named_place")] if x)),
            ),
            ("Mode of Shipment", t(il("mode"))),
            ("Country of Origin", t(imp.get("origin") or "")),
            ("Port of Loading", t(imp.get("port_loading") or "")),
            ("Port of Discharge", t(imp.get("port_discharge") or "")),
            ("Latest Shipment", t(_dmy(imp.get("latest_shipment")))),
            ("Payment", t(" · ".join(x for x in [il("payment"), o.get("credit_term_name")] if x))),
            ("Partial Shipment", t(il("partial"))),
            ("Transhipment", t(il("transhipment"))),
            ("Insurance By", t(il("insurance_by"))),
            ("Our Contact", our),
        ]
        per_row = 4
    elif sale:
        po = o.get("customer_po_no") or ""
        if po and o.get("customer_po_date"):
            po += f" of {_dmy(o['customer_po_date'])}"
        meta = [
            ("Delivery Date", t(_dmy(o.get("delivery_date")))),
            ("Credit Term", t(o.get("credit_term_name") or "")),
            ("Transporter", t(o.get("transporter_name") or "")),
            ("Your PO", t(po)),
            ("Salesman", t(o.get("salesman_name") or "")),
            ("Our Contact", our),
        ]
        per_row = 6
    else:
        meta = [
            ("Expected", t(_dmy(o.get("expected_date")))),
            ("Credit Term", t(o.get("credit_term_name") or "")),
            ("Transporter", t(o.get("transporter_name") or "")),
            ("Your Quote", t(o.get("supplier_ref") or "")),
            ("Our Contact", our),
        ]
        per_row = 5
    meta = [(k, v) for k, v in meta if v]
    meta_rows = []
    if o.get("meta_inline"):
        # "Place of Supply  Maharashtra (27)" side by side, three to a row, and
        # long values (the IRN) on a row of their own (Sidharth, 2026-12-01).
        wide = set(o.get("meta_wide") or ())
        short = [(k, v) for k, v in meta if k not in wide]
        k_s = style("mk", S.DETAIL, 8, bold, DEEP)
        v_s = style("mv", S.DETAIL, 8)
        lw = 74
        vw = width / 3 - lw
        rows, spans = [], []
        for i in range(0, len(short), 3):
            cells = []
            for k, v in short[i : i + 3]:
                cells += [Paragraph(t(k), k_s), Paragraph(v, v_s)]
            rows.append(cells + [""] * (6 - len(cells)))
        for k, v in meta:
            if k in wide:
                spans.append(("SPAN", (1, len(rows)), (5, len(rows))))
                rows.append([Paragraph(t(k), k_s), Paragraph(v, v_s), "", "", "", ""])
        meta = []
        inline_table = Table(rows, colWidths=[lw, vw] * 3) if rows else None
        if inline_table is not None:
            inline_table.setStyle(
                TableStyle(
                    [
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                        ("TOPPADDING", (0, 0), (-1, -1), 0),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                        *spans,
                    ]
                )
            )
    # The details spread across the full width (Sidharth, 2026-12-11): as many
    # columns as there are details shown, up to six a row, rows kept even.
    if meta:
        rows_needed = -(-len(meta) // max(per_row, 6))
        per_row = -(-len(meta) // rows_needed)
    for i in range(0, len(meta), per_row):
        chunk = meta[i : i + per_row]
        cells = [[Paragraph(k.upper(), lab), Paragraph(v, body)] for k, v in chunk]
        meta_rows.append(cells + [""] * (per_row - len(chunk)))
    meta_table = inline_table if o.get("meta_inline") else None
    if meta_rows:
        meta_table = Table(meta_rows, colWidths=[width / per_row] * per_row)
        meta_table.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), S.HEAD_PAD),
                ]
            )
        )

    # --- items ------------------------------------------------------------------
    units = {x["unit_name"] for x in lines}
    unit = next(iter(units)) if len(units) == 1 else ""
    qty_total = sum((Decimal(x["qty"]) for x in lines), Decimal(0))
    items_value = sum((Decimal(x["taxable"]) for x in lines), Decimal(0))
    charges_value = sum((Decimal(x["amount"]) for x in charges), Decimal(0))
    fc_items = sum((Decimal(x.get("fc_amount") or 0) for x in lines), Decimal(0))
    fc_charges = sum((Decimal(x.get("fc_amount") or 0) for x in charges), Decimal(0))

    def both(fc_value, rupees) -> str:
        return under(fc_money(fc_value), money(rupees)) if fc else money(rupees)

    hsn_head = "HSN / SAC" if charges else "HSN"
    heads = ["#", "Item and Description", hsn_head, "Qty", "Unit", f"Rate {sym}".strip()]
    if gst:
        heads.append("GST %")
    heads.append(f"{'Taxable Amount' if gst else 'Amount'} {sym}".strip())
    if fc:
        heads[5], heads[-1] = "Rate", "Amount"
    ncol = len(heads)
    right_cols = {3, 5, ncol - 1} | ({6} if gst else set())
    data = [[Paragraph(t(h), head_r if i in right_cols else head) for i, h in enumerate(heads)]]
    styles = []

    def small(v) -> str:
        """A second, smaller line in a cell: the quantity in the unit just above
        the stock unit (Sidharth, 2026-11-25: "240 Nos" over "10 Case")."""
        if v in (None, ""):
            return ""
        shown = _plain(v) if isinstance(v, Decimal) else t(v)
        return f"<br/><font size={S.NOTE} color='#3E4C59'>{shown}</font>"

    for i, x in enumerate(lines):
        number = f" · {t(x['item_number'])}" if x.get("item_number") else ""
        text = f"<b>{t(x['item_name'])}{number}</b>"
        if code := x.get("supplier_code"):
            text += f"<br/><font size={S.NOTE} color='#3E4C59'>Your code {t(code)}</font>"
        if x.get("held_as"):
            text += f"<br/><font size={S.NOTE} color='#3E4C59'>{t(x['held_as'])}</font>"
        if x.get("batch_number"):
            text += (
                f"<br/><font size={S.NOTE} color='#3E4C59'>Batch No {t(x['batch_number'])}</font>"
            )
        if x.get("description"):
            d = t(x["description"]).replace("\n", "<br/>")
            text += f"<br/><font size={S.NOTE} color='#3E4C59'>{d}</font>"
        # Sales prints (Sidharth, 2026-12-30): the customer's own item code, from
        # the item master's Customer Names, on the line after the description.
        if code := x.get("customer_code"):
            text += f"<br/><font size={S.NOTE} color='#3E4C59'>Your Item Code {t(code)}</font>"
        r = rate(x["rate"])
        if fc and x.get("fc_rate") is not None:
            # The exchange rate shows how the rupee rate came (Sidharth, 2026-12-09).
            r = (
                f"{t(fc_rate(x['fc_rate']))}<br/><font size={S.NOTE} color='#3E4C59'>"
                f"× {t(fc_rate_shown)}<br/>{t('₹' + r)}</font>"
            )
        if Decimal(x.get("discount_pct") or 0) > 0:
            r += (
                f"<br/><font size={S.NOTE} color='#3E4C59'>less {_plain(x['discount_pct'])}%</font>"
            )
        row = [
            Paragraph(str(i + 1), body),
            Paragraph(text, body),
            Paragraph(t(x["hsn"]), body),
            Paragraph(_plain(x["qty"]) + small(x.get("qty_alt")), body_r),
            Paragraph(t(x["unit_name"]) + small(x.get("unit_alt")), body),
            Paragraph(r, body_r),
        ]
        if gst:
            row.append(Paragraph(_plain(x["gst_rate"]), body_r))
        amount = money(x["taxable"])
        if fc and x.get("fc_amount") is not None:
            amount = under(fc_money(x["fc_amount"]), amount)
        row.append(Paragraph(amount, body_r))
        if i % 2:
            styles.append(("BACKGROUND", (0, len(data)), (-1, len(data)), c(ALT)))
        data.append(row)
    total_row = len(data)
    data.append(
        [
            "",
            Paragraph("Items Total" if charges else "Total", bold_s),
            "",
            Paragraph(_plain(qty_total) if charges and unit else "", bold_r),
            Paragraph(unit if charges else "", bold_s),
        ]
        + [""] * (ncol - 6)
        + [Paragraph(both(fc_items, items_value), bold_r)]
    )
    styles.append(("LINEABOVE", (1, total_row), (-1, total_row), 0.8, c(DEEP)))
    if charges:
        sub_row = len(data)
        data.append([Paragraph("CHARGES", sub_s)] + [""] * (ncol - 1))
        styles += [
            ("SPAN", (0, sub_row), (-1, sub_row)),
            ("BACKGROUND", (0, sub_row), (-1, sub_row), c(SUB)),
        ]

        def basis(x) -> str:
            if x.get("basis_label"):
                return x["basis_label"]
            if x["basis"] == "fixed":
                return "Fixed"
            if x["basis"] == "percent":
                return f"{_plain(x['rate'])}% of items"
            return f"{sym}{money(x['rate'])} per {unit or 'unit'} × {_plain(qty_total)} {unit}"

        for i, x in enumerate(charges):
            n = len(data)
            row = [
                Paragraph(str(len(lines) + i + 1), body),
                Paragraph(f"<b>{t(x['item_name'])}</b>", body),
                Paragraph(t(x.get("sac") or ""), body),
                Paragraph(t(basis(x)), style("basis", S.NOTE, colour=MUTED, align="right")),
                "",
                "",
            ]
            if gst:
                row.append(Paragraph(_plain(x["gst_rate"]), body_r))
            row.append(Paragraph(both(x.get("fc_amount"), x["amount"]), body_r))
            styles.append(("SPAN", (3, n), (5, n)))
            if i % 2:
                styles.append(("BACKGROUND", (0, n), (-1, n), c(ALT)))
            data.append(row)
        n = len(data)
        data.append(
            ["", Paragraph("Charges Total", bold_s)]
            + [""] * (ncol - 3)
            + [Paragraph(both(fc_charges, charges_value), bold_r)]
        )
        styles += [("SPAN", (1, n), (ncol - 2, n)), ("LINEABOVE", (1, n), (-1, n), 0.8, c(DEEP))]
    # HSN wide enough for 8 digits on one line.
    fixed = {0: 16, 2: 50, 3: 44, 4: 34, 5: 64 if fc else 56, ncol - 1: 76 if fc else 70}
    if gst:
        fixed[6] = 34
    item_w = width - sum(fixed.values())
    widths = [fixed.get(i, item_w) for i in range(ncol)]
    items = LongTable(data, colWidths=widths, repeatRows=1)
    items.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), c(DEEP)),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), S.HEAD_PAD),
                ("BOTTOMPADDING", (0, 0), (-1, -1), S.HEAD_PAD),
                *styles,
            ]
        )
    )

    # --- tax summary and totals -------------------------------------------------
    left_parts = []
    if gst:
        tax: OrderedDict[tuple, dict] = OrderedDict()
        for x in [
            *({"code": y["hsn"], **y} for y in lines),
            *({"code": y.get("sac") or "", "taxable": y["amount"], **y} for y in charges),
        ]:
            key = (x["code"], Decimal(x["gst_rate"] or 0))
            row = tax.setdefault(
                key,
                {"taxable": Decimal(0), "cgst": Decimal(0), "sgst": Decimal(0), "igst": Decimal(0)},
            )
            for k in ("cgst", "sgst", "igst"):
                row[k] += Decimal(x[k] or 0)
            row["taxable"] += Decimal(x["taxable"] if "taxable" in x else x["amount"])
        rates = {k[1] for k in tax}
        one = next(iter(rates)) if len(rates) == 1 else None
        half = f" {_plain(one / 2)}%" if one is not None else ""
        whole = f" {_plain(one)}%" if one is not None else ""

        def cs(name):
            return f"{name}{whole if name == 'IGST' else half}" if one is not None else f"{name} ₹"

        th = [hsn_head, "Taxable ₹"] + (["GST %"] if one is None else [])
        th += [cs("IGST")] if igst else [cs("CGST"), cs("SGST")]
        th.append("Tax ₹")
        mh = style("taxh", S.HEAD, colour=MUTED)
        mhr = style("taxhr", S.HEAD, colour=MUTED, align="right")
        tdata = [[Paragraph(t(h), mh if i == 0 else mhr) for i, h in enumerate(th)]]
        for (code, r), v in tax.items():
            row = [Paragraph(t(code), body), Paragraph(money(v["taxable"]), body_r)]
            if one is None:
                row.append(Paragraph(_plain(r), body_r))
            row += (
                [Paragraph(money(v["igst"]), body_r)]
                if igst
                else [Paragraph(money(v["cgst"]), body_r), Paragraph(money(v["sgst"]), body_r)]
            )
            row.append(Paragraph(money(v["cgst"] + v["sgst"] + v["igst"]), body_r))
            tdata.append(row)
        tstyle = [
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]
        if one is None:
            n = len(tdata)
            tot = [Paragraph("Total", bold_s), Paragraph(money(o["taxable_total"]), bold_r), ""]
            tot += (
                [Paragraph(money(o["igst_total"]), bold_r)]
                if igst
                else [
                    Paragraph(money(o["cgst_total"]), bold_r),
                    Paragraph(money(o["sgst_total"]), bold_r),
                ]
            )
            all_tax = sum(Decimal(o[k] or 0) for k in ("cgst_total", "sgst_total", "igst_total"))
            tot.append(Paragraph(money(all_tax), bold_r))
            tdata.append(tot)
            tstyle.append(("LINEABOVE", (0, n), (-1, n), 0.8, c(DEEP)))
        tax_table = Table(tdata, hAlign="LEFT")
        tax_table.setStyle(TableStyle(tstyle))
        left_parts += [Paragraph("TAX SUMMARY", lab), tax_table, Spacer(1, S.GAP)]
    left_parts += [
        Paragraph("AMOUNT IN WORDS", lab),
        Paragraph(t(o.get("amount_words") or ""), body),
    ]
    beside = o.get("payment") and o.get("payment_beside")
    if beside:
        # Under the amount in words, beside the totals, to keep an invoice on
        # one page (Sidharth, 2026-12-01).
        left_w = width - 196 - 16
        left_parts += [
            Spacer(1, S.GAP),
            _payment_box(o["payment"], left_w + 100, t, style, lab, c, bold, compact=True),
        ]
    if o.get("after_words"):
        # More paragraphs under the amount in words (a proforma's advance due).
        for label, text in o["after_words"]:
            left_parts += [Spacer(1, S.GAP), Paragraph(t(label).upper(), lab)]
            left_parts.append(Paragraph(t(text), body))
    if is_import and not sale:
        left_parts.append(
            Paragraph(
                "No GST on this order: import IGST and customs duty are paid on the bill of entry.",
                muted,
            )
        )
    tot_rows = []
    # A customer's Invoice Discount (selling/discount.py): the lines show their
    # value after it; the totals show what it took off.
    taken = Decimal(o.get("discount_total") or 0)
    if taken and not fc:
        pcts = o.get("discount_pcts") or []
        at = f" @ {pcts[0]}%" if len(pcts) == 1 else ""
        tot_rows += [
            ("Items before Discount", money(items_value + taken), False),
            (f"Less: Invoice Discount{at}", money(taken), False),
        ]
    if charges:
        tot_rows += [
            ("Items", fc_money(fc_items) if fc else money(items_value), False),
            ("Charges", fc_money(fc_charges) if fc else money(charges_value), False),
        ]
    if gst:
        tot_rows.append(("Taxable", money(o["taxable_total"]), bool(charges)))
        if igst:
            tot_rows.append(
                (f"IGST{whole}" if one is not None else "IGST", money(o["igst_total"]), False)
            )
        else:
            tot_rows.append(
                (f"CGST{half}" if one is not None else "CGST", money(o["cgst_total"]), False)
            )
            tot_rows.append(
                (f"SGST{half}" if one is not None else "SGST", money(o["sgst_total"]), False)
            )
    if inr and not o.get("hide_round_off") and not fc:
        tot_rows.append(("Round Off", money(o["round_off"]), False))
    grand = o.get("total_label") or f"Total{'' if inr else ' (' + o['currency'] + ')'}"
    shown_total = f"{sym}{money(o['total'])}"
    if fc:
        grand, shown_total = f"Total ({fcode})", fc_money(fc["total"])
    tdata = [
        [Paragraph(t(k), bold_s if b else body), Paragraph(t(v), bold_r if b else body_r)]
        for k, v, b in tot_rows
    ]
    gi = len(tdata)
    tdata.append(
        [
            Paragraph(t(grand), style("g", S.GRAND, 11, bold)),
            Paragraph(t(shown_total), style("gr", S.GRAND, 11, bold, DEEP, "right")),
        ]
    )
    if fc:
        tdata.append(
            [
                Paragraph("Total (INR)", bold_s),
                Paragraph(
                    t(f"₹{money(o['total'])}"), style("gri", S.TOTAL, 10, bold, DEEP, "right")
                ),
            ]
        )
    after = len(tdata)
    for k, v, b in o.get("after_total") or []:
        tdata.append(
            [
                Paragraph(t(k), style("ak", S.GRAND, 11, bold) if b else body),
                Paragraph(t(v), style("av", S.GRAND, 11, bold, DEEP, "right") if b else body_r),
            ]
        )
    # The amount column takes ₹99,99,99,999.99 at the grand-total size on one line.
    totals = Table(tdata, colWidths=[80, 116])
    totals.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), c(CARD)),
                ("LINEABOVE", (0, gi), (-1, gi), 1.5, c(LEAF)),
                *(
                    [("LINEABOVE", (0, after), (-1, after), 0.6, c(CARD_LINE))]
                    if len(tdata) > after
                    else []
                ),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), S.CELL_PAD),
                ("BOTTOMPADDING", (0, 0), (-1, -1), S.CELL_PAD),
                ("TOPPADDING", (0, 0), (-1, 0), S.BOX_PAD),
                ("BOTTOMPADDING", (0, -1), (-1, -1), S.BOX_PAD),
            ]
        )
    )
    # With the payment box beside the totals, the signature goes under the
    # totals too (filled in below), so a full invoice keeps to one page.
    right_cell = [totals]
    sums = Table([[left_parts, right_cell]], colWidths=[width - 196, 196])
    sums.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (0, 0), 16),
                ("RIGHTPADDING", (1, 0), (1, 0), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 8 if beside else 14),
            ]
        )
    )

    # --- import documents, terms and signature ---------------------------------
    story_tail = [KeepTogether(sums)]
    if (pay := o.get("payment")) and not beside:
        story_tail += [
            Spacer(1, S.GAP),
            KeepTogether(_payment_box(pay, width, t, style, lab, c, bold)),
        ]
    dues_parts: list = []
    if o.get("dues"):
        dh = style("dh", S.HEAD, colour=MUTED)
        dhr = style("dhr", S.HEAD, colour=MUTED, align="right")
        ddata = [[Paragraph("Due Date", dh), Paragraph(f"Amount {'' if fc else sym}".strip(), dhr)]]
        ddata += [
            [
                Paragraph(t(_dmy(d["due_date"])), body),
                Paragraph(
                    both(d["fc_amount"], d["amount"])
                    if fc and d.get("fc_amount") is not None
                    else money(d["amount"]),
                    body_r,
                ),
            ]
            for d in o["dues"]
        ]
        dt = Table(ddata, colWidths=[70, 90 if fc else 80], hAlign="LEFT")
        dt.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]
            )
        )
        dues_parts = [Paragraph("DUE DATES", lab), dt, Spacer(1, S.GAP)]

    def posting_box(rows: list[dict], second: str = "For"):
        """The LEDGER POSTING table: ledger, `second` (what for, or its group),
        debit, credit and the total."""
        ph = style("ph", S.HEAD, colour=MUTED)
        phr = style("phr", S.HEAD, colour=MUTED, align="right")
        pdata = [
            [
                Paragraph("Ledger", ph),
                Paragraph(second, ph),
                Paragraph(f"Debit {sym}", phr),
                Paragraph(f"Credit {sym}", phr),
            ]
        ]
        dr = cr = Decimal(0)
        for e in rows:
            d, k = Decimal(e["debit"] or 0), Decimal(e["credit"] or 0)
            dr, cr = dr + d, cr + k
            pdata.append(
                [
                    Paragraph(t(e["ledger"]), body),
                    Paragraph(t(e["why"]), style("why", S.NOTE, 8, colour=MUTED)),
                    Paragraph(money(d) if d else "", body_r),
                    Paragraph(money(k) if k else "", body_r),
                ]
            )
        n = len(pdata)
        pdata.append(
            [
                "",
                Paragraph("Total", bold_s),
                Paragraph(money(dr), bold_r),
                Paragraph(money(cr), bold_r),
            ]
        )
        pt = Table(pdata, colWidths=[width * 0.3, None, 76, 76], hAlign="LEFT")
        pt.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.6, c(CARD_LINE)),
                    ("LINEABOVE", (1, n), (-1, n), 0.8, c(DEEP)),
                ]
            )
        )
        return KeepTogether([Paragraph("LEDGER POSTING", lab), pt])

    def extra_box(extra: dict):
        """A tracking table: {title, heads, rows, right, widths, total, note}."""
        eh = style("eh", S.HEAD, colour=MUTED)
        ehr = style("ehr", S.HEAD, colour=MUTED, align="right")
        nums = extra["right"]
        edata = [
            [Paragraph(t(h), ehr if r else eh) for h, r in zip(extra["heads"], nums, strict=True)]
        ]
        edata += [
            [Paragraph(t(v), body_r if r else body) for v, r in zip(row, nums, strict=True)]
            for row in extra["rows"]
        ]
        n = len(edata)
        if extra.get("total"):
            edata.append(
                [
                    Paragraph(t(v), bold_r if r else bold_s)
                    for v, r in zip(extra["total"], nums, strict=True)
                ]
            )
        widths = [width * f for f in extra["widths"]]  # shares of the page width
        et = Table(edata, colWidths=widths, hAlign="LEFT")
        et.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 3),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 3),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                    ("LINEBELOW", (0, 0), (-1, 0), 0.6, c(CARD_LINE)),
                ]
                + ([("LINEABOVE", (0, n), (-1, n), 0.8, c(DEEP))] if extra.get("total") else [])
            )
        )
        part = [Paragraph(t(extra["title"]).upper(), lab), et]
        if extra.get("note"):
            part.append(Paragraph(t(extra["note"]), style("en", S.NOTE, 8, colour=MUTED)))
        return KeepTogether(part)

    if o.get("posting"):
        story_tail += [Spacer(1, 14), posting_box(o["posting"])]
    # Tracking tables after the posting, such as the bills an expense bill was
    # spent for (buying/expense_against.py).
    for extra in o.get("linked_tables") or []:
        story_tail += [Spacer(1, 14), extra_box(extra)]
    # Our Office Copy (Sidharth, 2026-12-09): the document as the party gets it
    # plus its postings (posting/print_postings.office_page), right after the
    # totals on the same page, not on a page of their own (Sidharth, 2026-12-26:
    # "please put together").
    if office := o.get("office"):
        story_tail += [Spacer(1, 14), Paragraph("OFFICE COPY · POSTINGS", lab)]
        if office.get("intro"):
            story_tail += [
                Paragraph(t(office["intro"]), style("oi", S.PARAGRAPH, 10, colour=MUTED))
            ]
        story_tail += [Spacer(1, S.GAP)]
        if office["posting"]:
            story_tail += [posting_box(office["posting"], office["second"])]
        else:
            none = Paragraph(t(office["no_posting"]), body)
            story_tail += [Paragraph("LEDGER POSTING", lab), none]
        for extra in office["tables"]:
            story_tail += [Spacer(1, 14), extra_box(extra)]
    docs = imp.get("documents_labels") or []
    if is_import and (docs or imp.get("packing")):
        dl = []
        if docs:
            dl = [Paragraph("DOCUMENTS REQUIRED", lab)] + [
                Paragraph(f"{i}. {t(d)}", body) for i, d in enumerate(docs, 1)
            ]
        pk = []
        if imp.get("packing"):
            pk = [
                Paragraph("PACKING AND MARKING", lab),
                Paragraph(t(imp["packing"]).replace("\n", "<br/>"), body),
            ]
        block = Table([[dl, pk]], colWidths=[width / 2, width / 2])
        block.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 14),
                ]
            )
        )
        story_tail.append(KeepTogether(block))

    groups = [["Terms and Conditions", []]]
    for raw in (o.get("terms") or "").split("\n"):
        s = raw.strip()
        if not s:
            continue
        if s.endswith(":"):
            if len(groups) == 1 and not groups[0][1]:
                groups[0][0] = s[:-1]
            else:
                groups.append([s[:-1], []])
        else:
            groups[-1][1].append(s)
    shown = [g for g in groups if g[1]]
    terms_parts = []
    for title, items_ in shown:
        terms_parts.append(Paragraph(t(title).upper(), lab))
        terms_parts += [Paragraph(f"{i}. {t(x)}", body) for i, x in enumerate(items_, 1)]
        terms_parts.append(Spacer(1, S.SMALL_GAP))
    if beside and len(shown) > 1:
        # Terms in two columns, the groups shared out, to save height.
        cols = [[], []]
        half = (sum(len(x) + 1 for _, x in shown) + 1) // 2
        used = 0
        for title, items_ in shown:
            col = cols[0] if used < half else cols[1]
            col.append(Paragraph(t(title).upper(), lab))
            col += [Paragraph(f"{i}. {t(x)}", body) for i, x in enumerate(items_, 1)]
            col.append(Spacer(1, S.SMALL_GAP))
            used += len(items_) + 1
        two = Table([cols], colWidths=[(width - 8) / 2] * 2)
        two.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        terms_parts = [two]

    if o["status"] == "draft" or not o.get("submitted_at"):
        approved = "Not yet approved"
    else:
        when = o["submitted_at"]
        if isinstance(when, str):
            when = datetime.datetime.fromisoformat(when)
        when = timezone.localtime(when)
        who = f" By {o['submitted_by_name']}" if o.get("submitted_by_name") else ""
        approved = f"Document Generated{who} on {when:%d-%m-%Y %H:%M}"
    sign_img = _image(o.get("submitted_by_signature"))
    sign = [Paragraph(f"For {t(lh['name'])}", style("for", S.SIGN, align="center"))]
    if sign_img is not None:
        iw, ih = sign_img.getSize()
        h = 30
        w = min(150, h * iw / ih)
        sign.append(
            Picture(io.BytesIO(_bytes(o["submitted_by_signature"])), width=w, height=w * ih / iw)
        )
    else:
        sign.append(Spacer(1, 30))
    line = Table(
        [
            [Paragraph("Authorised Signatory", style("as", S.SIGN, align="center"))],
            [Paragraph(t(approved), style("ap", S.GENERATED, colour=MUTED, align="center"))],
        ],
        colWidths=[190 if beside else 200],
    )
    line.setStyle(
        TableStyle(
            [
                ("LINEABOVE", (0, 0), (-1, 0), 0.7, c("#333333")),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ]
        )
    )
    sign.append(line)
    if beside:
        right_cell += [Spacer(1, 16), *sign]
        sign = ""
    end = Table(
        [[[*dues_parts, *terms_parts] or "", sign]],
        colWidths=[width - 8, 8] if beside else [width - 216, 216],
    )
    end.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (0, 0), "TOP"),
                ("VALIGN", (1, 0), (1, 0), "BOTTOM"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("LEFTPADDING", (1, 0), (1, 0), 16),
                ("TOPPADDING", (0, 0), (-1, -1), 8 if beside else 14),
            ]
        )
    )
    story_tail.append(end)
    # --- pages --------------------------------------------------------------------
    mark = _image(lh.get("mark"))
    watermark = {"draft": "DRAFT", "cancelled": "CANCELLED"}.get(o["status"], "")
    foot = (
        f"Draft {doc_title.lower()} · not valid until submitted"
        if o["status"] == "draft"
        else f"{o['number']} · Computer-generated {doc_title.lower()}"
    )
    short_h = 26 * mm

    def background(canvas, doc) -> None:
        canvas.saveState()
        if watermark:
            canvas.setFont(bold, 110 if watermark == "DRAFT" else 72)
            canvas.setFillColor(c("#DC2626"), alpha=0.1)
            canvas.translate(page_w / 2, page_h / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, -30, watermark)
        canvas.restoreState()

    def first_page(canvas, doc) -> None:
        background(canvas, doc)
        if mark is not None:
            iw, ih = mark.getSize()
            h = 13 * mm
            w = h * iw / ih
            canvas.drawImage(mark, (page_w - w) / 2, page_h - 9 * mm - h, w, h, mask="auto")

    def later_page(canvas, doc) -> None:
        background(canvas, doc)
        canvas.saveState()
        top = page_h - 12 * mm
        canvas.setFillColor(c(LEAF))
        canvas.roundRect(left, top - 24, 24, 24, 5, stroke=0, fill=1)
        canvas.setFillColor(c("#FFFFFF"))
        canvas.setFont(bold, S.LOGO)
        canvas.drawCentredString(left + 12, top - 17, lh["name"][:1])
        canvas.setFillColor(c(INK))
        canvas.setFont(bold, S.COMPANY)
        canvas.drawString(left + 32, top - 16, lh["name"])
        x = page_w - right
        canvas.setFillColor(c(DEEP))
        canvas.setFont(bold, S.NUMBER)
        canvas.drawRightString(x, top - 8, doc_title)
        canvas.setFillColor(c(INK))
        canvas.setFont(bold, S.BODY)
        canvas.drawRightString(x, top - 19, f"{o['number'] or 'Draft'} · {_dmy(o['order_date'])}")
        canvas.setFillColor(c(MUTED))
        canvas.setFont(regular, S.BODY)
        canvas.drawRightString(x, top - 29, f"{party_name} · continued")
        canvas.setStrokeColor(c(LEAF))
        canvas.setLineWidth(2.2)
        canvas.line(left, top - 35, page_w - right, top - 35)
        canvas.restoreState()

    def footer(canvas, number: int, total: int) -> None:
        canvas.saveState()
        canvas.setFont(regular, S.FOOTER)
        canvas.setFillColor(c("#7B8794"))
        canvas.drawString(left, 7 * mm, foot)
        canvas.setFont(bold, S.PAGE)
        canvas.setFillColor(c(DEEP))
        canvas.drawRightString(page_w - right, 7 * mm, f"Page {number} of {total}")
        canvas.restoreState()

    bottom = 16 * mm
    frame1 = Frame(left, bottom, width, page_h - 12 * mm - bottom, 0, 0, 0, 0, id="f1")
    frame2 = Frame(left, bottom, width, page_h - 12 * mm - short_h - bottom, 0, 0, 0, 0, id="f2")
    out = io.BytesIO()
    doc = BaseDocTemplate(
        out,
        pagesize=A4,
        title=f"{o['number'] or 'Draft ' + doc_title.lower()} - {party_name}",
        author=lh["name"],
    )
    doc.addPageTemplates(
        [
            PageTemplate(id="first", frames=[frame1], onPage=first_page),
            PageTemplate(id="later", frames=[frame2], onPage=later_page),
        ]
    )
    story = [NextPageTemplate("later"), band, Spacer(1, S.GAP), cards, Spacer(1, S.GAP)]
    if meta_table is not None:
        story.append(meta_table)
    story += [items, *story_tail]
    if story_only:
        return story
    if prefix:
        story = [*prefix, *story]
    doc.build(story, canvasmaker=printout._numbered_canvas(footer))
    return out.getvalue()


def _payment_box(pay: dict, width: float, t, style, lab, c, bold: str, compact=False):
    """Our bank account and a UPI QR for the customer to pay into (Sidharth,
    2026-11-25). `pay` is core.payment.details(): "rows" of (label, value),
    and "upi_url" / "upi_note" when the company has a UPI ID."""
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    pairs = [(k, v) for k, v in pay["rows"] if v]
    if compact:
        # Three short lines: bank, account and IFSC, UPI ID.
        got = dict(pairs)
        account = " · ".join(
            x for x in [got.get("Account No"), got.get("IFSC") and f"IFSC {got['IFSC']}"] if x
        )
        pairs = [
            (k, v)
            for k, v in [
                ("Bank", got.get("Bank")),
                ("Account No", account),
                ("UPI ID", got.get("UPI ID")),
            ]
            if v
        ]
    rows = [
        [
            Paragraph(t(k), style("pk", S.DETAIL, 8, bold, DEEP)),
            Paragraph(t(v), style("pv", S.DETAIL, 8)),
        ]
        for k, v in pairs
    ]
    facts = Table(rows, colWidths=[62 if compact else 78, None])
    facts.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 1),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
            ]
        )
    )
    words = [Paragraph(t(pay.get("title") or "PAYMENT DETAILS"), lab), Spacer(1, 3), facts]
    qr_cell = ""
    if pay.get("upi_url"):
        qr = QrCodeWidget(pay["upi_url"])
        x0, y0, x1, y1 = qr.getBounds()
        side = 54 if compact else 70
        art = Drawing(side, side, transform=[side / (x1 - x0), 0, 0, side / (y1 - y0), 0, 0])
        art.add(qr)
        qr_cell = [
            art,
            Paragraph(t(pay.get("upi_note") or ""), style("un", 6.5, 8.5, bold, DEEP, "center")),
        ]
    qr_w = 70 if compact else 96
    box = Table(
        [[words, qr_cell]], colWidths=[width - 100 - qr_w, qr_w] if qr_cell else [width - 104, 4]
    )
    box.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), c(CARD)),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), S.HEAD_PAD),
                ("BOTTOMPADDING", (0, 0), (-1, -1), S.HEAD_PAD),
            ]
        )
    )
    box.hAlign = "LEFT"
    return box
