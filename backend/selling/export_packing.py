"""The prints that come from an invoice's Pallet Load (Sidharth, 2026-12-17,
previews mockups/export-docs/10, 11 v2 and 12): the Packing List by pallet (or
loading line), the Unloading Sheet for the buyer's warehouse, and one A5 label
per pallet. The load itself is in selling/invoice_pallets.py."""

from __future__ import annotations

import io
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from buying.api import _letterhead
from buying.po_pdf import CARD, DEEP, INK, LEAF, MUTED, _image
from core import print_sizes as S
from core import printout

LINE = "#2E6B45"


def _dmy(day) -> str:
    return f"{day:%d-%m-%Y}" if day else ""


def _num(v, places: int = 0) -> str:
    """Indian grouping: 12,000 / 2,881.600."""
    if v in (None, ""):
        return ""
    d = Decimal(str(v))
    whole = int(abs(d))
    frac = f"{abs(d) - whole:.{places}f}"[1:] if places else ""
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return ("-" if d < 0 else "") + s + frac


def _qty(v) -> str:
    d = Decimal(str(v or 0))
    if d == d.to_integral():
        return _num(d)
    return _num(d, 3).rstrip("0").rstrip(".")


def head(inv) -> dict:
    """What the three prints show above the goods."""
    from selling.export_invoice import SIZES, export_data, shipment_out
    from selling.invoices import notes_of, orders_of

    party = inv.customer.party
    lh = _letterhead(inv.company)
    ship = shipment_out(inv)
    orders = orders_of(notes_of(inv))
    po = "; ".join(
        o.customer_po_no + (f" · {_dmy(o.customer_po_date)}" if o.customer_po_date else "")
        for o in orders
        if o.customer_po_no
    )
    try:
        b = export_data(inv)["boxes"]
    except ValidationError:
        b = None
    if b is not None:
        consignee = b["consignee"]
        ports = " · ".join(x for x in [b["port_of_loading"], b["port_of_discharge"]] if x)
        discharge = b["port_of_discharge"]
        vessel = b["vessel"]
    else:
        place = inv.ship_address or inv.bill_address or {}
        consignee = (
            inv.customer.name,
            [x for x in (place.get("label") or "").split("\n") if x.strip()],
        )
        ports = discharge = vessel = ""
    address = ", ".join(
        x
        for x in [
            ", ".join(y.strip() for y in (lh.get("address") or "").split("\n") if y.strip()),
            " ".join(x for x in [lh.get("city"), lh.get("pincode")] if x),
        ]
        if x
    )
    marks = (party.shipping_marks if party is not None else "") or ""
    first_po = orders[0].customer_po_no if orders and orders[0].customer_po_no else ""
    return {
        "letterhead": lh,
        "number": inv.number or "Draft",
        "date": _dmy(inv.invoice_date),
        "status": inv.status,
        "exporter": (lh["name"], address, lh.get("iec") or ""),
        "buyer_order": po,
        "your_order": first_po,
        "consignee": consignee,
        "customer": inv.customer.name,
        "ports": ports,
        "discharge": discharge,
        "vessel": vessel,
        "container": ship.get("container_no", ""),
        "size": dict(SIZES).get(ship.get("container_size", ""), ""),
        "seal": ship.get("seal_no", ""),
        "marks": marks.replace("{order}", first_po),
        "origin": "India",
        "export": b is not None,
    }


def marks_for(h: dict, cartons: str) -> list[str]:
    return [x for x in h["marks"].replace("{cartons}", cartons).split("\n") if x.strip()]


class _Kit:
    """Fonts, colours and styles the three prints share."""

    def __init__(self):
        from reportlab.lib import colors
        from reportlab.lib.fonts import addMapping

        self.regular, self.bold = printout._font_names()
        for b, i in ((0, 0), (1, 0), (0, 1), (1, 1)):
            addMapping(self.regular, b, i, self.bold if b else self.regular)
        self.c = colors.HexColor

    @staticmethod
    def t(v) -> str:
        v = "" if v is None else str(v)
        return v.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def style(self, name, size=S.BODY, bold=False, colour=INK, align=None):
        from reportlab.lib.enums import TA_CENTER, TA_RIGHT
        from reportlab.lib.styles import ParagraphStyle

        s = ParagraphStyle(
            name,
            fontName=self.bold if bold else self.regular,
            fontSize=size,
            leading=S.lead(size),
        )
        s.textColor = self.c(colour)
        if align == "right":
            s.alignment = TA_RIGHT
        elif align == "center":
            s.alignment = TA_CENTER
        return s


def _document(h: dict, title: str, copy: str, story_fn, kind: str, band_fn=None) -> bytes:
    """An A4 print: Ganesha mark, title band, the given story, footer with
    "Page n of m"."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

    k = _Kit()
    page_w, page_h = A4
    left = right = 11 * mm
    width = page_w - left - right
    lh = h["letterhead"]
    band = Table(
        [
            [
                Paragraph("", k.style("n", S.NOTE, colour=MUTED)),
                Paragraph(k.t(title), k.style("t", S.TITLE + 4, True, DEEP, "center")),
                Paragraph(k.t(copy), k.style("cp", S.BODY, True, LEAF, "right")),
            ]
        ],
        colWidths=[width / 4, width / 2, width / 4],
    )
    band.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
            ]
        )
    )
    if band_fn is not None:
        band = band_fn(k, width)
    story = [band, *story_fn(k, width)]
    mark = _image(lh.get("mark"))
    watermark = {"draft": "DRAFT", "cancelled": "CANCELLED"}.get(h["status"], "")

    def background(canvas, doc):
        if watermark:
            canvas.saveState()
            canvas.setFont(k.bold, 110 if watermark == "DRAFT" else 72)
            canvas.setFillColor(k.c("#DC2626"), alpha=0.1)
            canvas.translate(page_w / 2, page_h / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, -30, watermark)
            canvas.restoreState()

    def first_page(canvas, doc):
        background(canvas, doc)
        if mark is not None:
            iw, ih = mark.getSize()
            hh = 11 * mm
            w = hh * iw / ih
            canvas.drawImage(mark, (page_w - w) / 2, page_h - 5 * mm - hh, w, hh, mask="auto")

    def footer(canvas, number: int, total: int):
        canvas.saveState()
        canvas.setFont(k.regular, S.FOOTER)
        canvas.setFillColor(k.c("#7B8794"))
        canvas.drawString(left, 7 * mm, f"{h['number']} · {kind}")
        canvas.setFont(k.bold, S.PAGE)
        canvas.setFillColor(k.c(DEEP))
        canvas.drawRightString(page_w - right, 7 * mm, f"Page {number} of {total}")
        canvas.restoreState()

    out = io.BytesIO()
    doc = SimpleDocTemplate(
        out,
        pagesize=A4,
        leftMargin=left,
        rightMargin=right,
        topMargin=17 * mm,
        bottomMargin=16 * mm,
        title=f"{title.title()} {h['number']}",
        author=lh["name"],
    )
    doc.build(
        story,
        onFirstPage=first_page,
        onLaterPages=background,
        canvasmaker=printout._numbered_canvas(footer),
    )
    return out.getvalue()


def _boxes(k: _Kit, width: float, cells: list[list[tuple[str, str, str]]]):
    """Rows of titled boxes: (TITLE, bold part, rest)."""
    from reportlab.platypus import Paragraph, Table, TableStyle

    lab = k.style("lab", S.BOX_LABEL, True, LEAF)
    body = k.style("b", S.BODY)
    out = []
    for row in cells:
        n = len(row)
        tb = Table(
            [
                [
                    [
                        Paragraph(k.t(title).upper(), lab),
                        Paragraph(
                            ", ".join(
                                x for x in [strong and f"<b>{k.t(strong)}</b>", k.t(rest)] if x
                            ),
                            body,
                        ),
                    ]
                    for title, strong, rest in row
                ]
            ],
            colWidths=[width / n] * n,
        )
        tb.setStyle(
            TableStyle(
                [
                    ("BOX", (0, 0), (-1, -1), 0.6, k.c(LINE)),
                    ("INNERGRID", (0, 0), (-1, -1), 0.6, k.c(LINE)),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        out.append(tb)
    return out


def _grid_style(k: _Kit, extra=()):
    from reportlab.platypus import TableStyle

    return TableStyle(
        [
            ("BACKGROUND", (0, 0), (-1, 0), k.c(DEEP)),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), S.CELL_PAD + 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), S.CELL_PAD + 1),
            ("LINEBELOW", (0, 1), (-1, -1), 0.3, k.c("#D9E2DC")),
            *extra,
        ]
    )


def _unit_kind(load: dict) -> tuple[str, str]:
    loose = load["load_type"] == "loose"
    return ("Loading Line", "loading lines") if loose else ("Pallet", "pallets")


def packing_pdf(h: dict, load: dict) -> bytes:
    """Packing List grouped by pallet or loading line, then item and batch totals
    (preview 10)."""

    def story(k: _Kit, width: float):
        from reportlab.platypus import KeepTogether, Paragraph, Spacer, Table, TableStyle

        one, many = _unit_kind(load)
        loose = load["load_type"] == "loose"
        ex_name, ex_addr, iec = h["exporter"]
        total = load["cartons"]
        marks = " / ".join(marks_for(h, f"1–{_qty(total)}" if total else ""))
        cons_name, cons_rows = h["consignee"]
        container = " · ".join(x for x in [h["container"], h["size"], h["seal"]] if x)
        load_type = f"{'Loose' if loose else 'Palletised'} · {len(load['pallets'])} {many}"
        cells = [
            [
                ("Exporter", ex_name, ", ".join(x for x in [ex_addr, iec and f"IEC {iec}"] if x)),
                ("Invoice No & Date", h["number"], h["date"]),
                ("Buyer's Order", "", h["buyer_order"]),
            ],
            [
                ("Consignee", cons_name, ", ".join(cons_rows)),
                ("Port Of Loading · Discharge", "", h["ports"]),
                ("Vessel / Voyage", "", h["vessel"]),
            ],
            [
                ("Load Type", load_type, ""),
                ("Container · Seal", "", container),
                ("Shipping Marks", "", marks),
                ("Country Of Origin", "", h["origin"]),
            ],
        ]
        out = [*_boxes(k, width, cells), Spacer(1, S.GAP)]
        hd = k.style("h", S.HEAD, True, "#FFFFFF")
        hr = k.style("hr", S.HEAD, True, "#FFFFFF", "right")
        body = k.style("b", S.BODY)
        br = k.style("br", S.BODY, align="right")
        bold = k.style("bo", S.BODY, True)
        boldr = k.style("bor", S.BODY, True, align="right")
        note = k.style("n", S.NOTE, colour=MUTED)
        green = k.style("g", S.BODY, True, DEEP)
        rows = [
            [
                Paragraph(one, hd),
                Paragraph("Carton Nos", hd),
                Paragraph("Description Of Goods", hd),
                Paragraph("Batch", hd),
                Paragraph("Cartons", hr),
                Paragraph("Qty", hr),
                Paragraph("Net kg", hr),
                Paragraph("Gross kg", hr),
            ]
        ]
        extra = []
        totals = {t["pallet_no"]: t for t in load["pallets"]}
        pallet_kg = load["pallet_kg"]
        last = None
        k_rows = load["rows"]
        for i, r in enumerate(k_rows):
            t = totals[r["pallet_no"]]
            first = r["pallet_no"] != last
            pallet_cell = ""
            if first:
                pallet_cell = [Paragraph(f"<b>{k.t(r['pallet'])}</b>", body)]
                if t["size"]:
                    pallet_cell.append(Paragraph(k.t(f"{t['size']} cm"), note))
            desc = [Paragraph(f"<b>{k.t(r['export_name'])}</b>", body)]
            sub = " · ".join(x for x in [r["item_number"], r["hsn"] and f"HS {r['hsn']}"] if x)
            if sub:
                desc.append(Paragraph(k.t(sub), note))
            batch = [Paragraph(k.t(r["batch_number"]), body)]
            if r["best_before"]:
                batch.append(Paragraph(k.t(f"BB {r['best_before']}"), note))
            rows.append(
                [
                    pallet_cell,
                    Paragraph(f"<b>{k.t(r['carton_nos'])}</b>", body),
                    desc,
                    batch,
                    Paragraph(_qty(r["cartons"]), br),
                    Paragraph(k.t(f"{_qty(r['qty'])} {r['unit_name']}"), br),
                    Paragraph(_num(r["net_kg"], 3), br),
                    Paragraph(_num(r["gross_kg"], 3), br),
                ]
            )
            last = r["pallet_no"]
            nxt = k_rows[i + 1]["pallet_no"] if i + 1 < len(k_rows) else None
            if nxt != last:
                n = len(rows)
                kg = f" · pallet {_qty(pallet_kg)} kg" if pallet_kg and not loose else ""
                rows.append(
                    [
                        "",
                        Paragraph(
                            f"{k.t(t['pallet'])} total"
                            f"<font color='{MUTED}' name='{k.regular}'>{kg}</font>",
                            green,
                        ),
                        "",
                        "",
                        Paragraph(_qty(t["cartons"]), boldr),
                        "",
                        Paragraph(_num(t["net_kg"], 3), boldr),
                        Paragraph(_num(t["gross_kg"], 3), boldr),
                    ]
                )
                extra += [
                    ("BACKGROUND", (0, n), (-1, n), k.c(CARD)),
                    ("SPAN", (1, n), (3, n)),
                ]
        n = len(rows)
        rows.append(
            [
                Paragraph(f"Total · {len(load['pallets'])} {many}", bold),
                "",
                "",
                "",
                Paragraph(_qty(load["cartons"]), boldr),
                "",
                Paragraph(_num(load["net_kg"], 3), boldr),
                Paragraph(_num(load["gross_kg"], 3), boldr),
            ]
        )
        extra += [
            ("SPAN", (0, n), (3, n)),
            ("BACKGROUND", (0, n), (-1, n), k.c(CARD)),
            ("LINEABOVE", (0, n), (-1, n), 0.8, k.c(DEEP)),
        ]
        w = [44, 46, None, 56, 40, 56, 50, 54]
        w[2] = width - sum(x for x in w if x)
        tb = Table(rows, colWidths=w, repeatRows=1)
        tb.setStyle(_grid_style(k, extra))
        out.append(tb)
        # Item and batch totals, and the signature beside them.
        lab = k.style("lab", S.BOX_LABEL + 0.5, True, LEAF)
        brows = [
            [
                Paragraph("Item", hd),
                Paragraph("Batch", hd),
                Paragraph("Cartons", hr),
                Paragraph("Qty", hr),
                Paragraph(many.title(), hd),
            ]
        ]
        prev = None
        for b in load["batches"]:
            brows.append(
                [
                    Paragraph(
                        k.t(f"{b['item_number']} {b['item_name']}" if b["line"] != prev else ""),
                        body,
                    ),
                    Paragraph(k.t(b["batch_number"]), body),
                    Paragraph(_qty(b["cartons"]), br),
                    Paragraph(k.t(f"{_qty(b['qty'])} {b['unit_name']}"), br),
                    Paragraph(k.t(b["pallets"]), body),
                ]
            )
            prev = b["line"]
        left_w = width * 0.66
        bt = Table(brows, colWidths=[left_w - 210, 50, 44, 60, 56], repeatRows=1)
        bt.setStyle(_grid_style(k))
        sign = [
            Paragraph(k.t(f"For {h['exporter'][0]}"), k.style("s", S.SIGN, align="right")),
            Spacer(1, 30),
            Paragraph("Authorised Signatory", k.style("s2", S.SIGN, align="center")),
        ]
        sign_t = Table([[sign]], colWidths=[width - left_w - 20])
        sign_t.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, -1), 0, k.c("#FFFFFF"))]))
        pair = Table(
            [[[Paragraph("ITEM AND BATCH TOTALS", lab), Spacer(1, 2), bt], "", sign_t]],
            colWidths=[left_w, 20, width - left_w - 20],
        )
        pair.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        out += [Spacer(1, S.GAP * 2), KeepTogether(pair)]
        return out

    one, _ = _unit_kind(load)
    return _document(h, "PACKING LIST", "Original", story, f"Packing list (by {one.lower()})")


def unloading_pdf(h: dict, load: dict) -> bytes:
    """One page for the container: pallet by pallet in the order it comes out
    (the reverse of the loading order), with Received ticks (preview 11 v2)."""

    def story(k: _Kit, width: float):
        from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

        one, many = _unit_kind(load)
        cells = [
            [
                (
                    "Container · Seal",
                    h["container"],
                    " · ".join(x for x in [h["size"], h["seal"] and f"Seal {h['seal']}"] if x),
                ),
                ("Invoice", "", f"{h['number']} · {h['date']}"),
                ("Consignee", "", h["consignee"][0]),
                ("Your Order", "", h["your_order"]),
            ]
        ]
        note = k.style("n", S.NOTE + 0.5, colour=MUTED)
        word = "stack" if one == "Loading Line" else "pallet"
        out = [
            *_boxes(k, width, cells),
            Spacer(1, S.SMALL_GAP),
            Paragraph(
                f"{many.title()} come out in the reverse of the order they were loaded: the "
                f"last {word} loaded (by number) is first at the doors.",
                note,
            ),
            Spacer(1, S.SMALL_GAP),
        ]
        hd = k.style("h", S.HEAD, True, "#FFFFFF")
        hr = k.style("hr", S.HEAD, True, "#FFFFFF", "right")
        big = k.style("big", S.GRAND + 3, True)
        body = k.style("b", S.BODY + 0.5)
        br = k.style("br", S.BODY + 0.5, align="right")
        boldp = k.style("bo", S.BODY + 0.5, True)
        boldr = k.style("bor", S.BODY + 0.5, True, align="right")
        rows = [
            [
                Paragraph("Out", hd),
                Paragraph(one, hd),
                Paragraph("On It (item · batch · cartons)", hd),
                Paragraph("Gross kg", hr),
                Paragraph("Received", hd),
                Paragraph("Remarks", hd),
            ]
        ]
        by_pallet: dict[int, list[dict]] = {}
        for r in load["rows"]:
            by_pallet.setdefault(r["pallet_no"], []).append(r)
        tick = Table([[""]], colWidths=[11], rowHeights=[11])
        tick.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, k.c(INK))]))
        for n, t in enumerate(reversed(load["pallets"]), start=1):
            on_it = [
                Paragraph(
                    " · ".join(
                        x
                        for x in [
                            k.t(r["item_number"] or r["item_name"]),
                            k.t(r["batch_number"]),
                            r["carton_nos"] and f"C/No {k.t(r['carton_nos'])}",
                            r["cartons"] and f"<b>{_qty(r['cartons'])} {k.t(r['carton_name'])}</b>",
                            f"{_qty(r['qty'])} {k.t(r['unit_name'])}",
                        ]
                        if x
                    ),
                    body,
                )
                for r in by_pallet.get(t["pallet_no"], [])
            ]
            rows.append(
                [
                    Paragraph(str(n), big),
                    Paragraph(k.t(t["pallet"]), k.style("p", S.GRAND + 1, True)),
                    on_it,
                    Paragraph(_num(t["gross_kg"], 1), br),
                    tick,
                    "",
                ]
            )
        n = len(rows)
        rows.append(
            [
                Paragraph(
                    f"{len(load['pallets'])} {many} · {_qty(load['cartons'])} cartons", boldp
                ),
                "",
                "",
                Paragraph(_num(load["gross_kg"], 1), boldr),
                "",
                "",
            ]
        )
        w = [36, 50, None, 50, 44, 90]
        w[2] = width - sum(x for x in w if x)
        tb = Table(rows, colWidths=w, repeatRows=1)
        tb.setStyle(
            _grid_style(
                k,
                [
                    ("SPAN", (0, n), (2, n)),
                    ("BACKGROUND", (0, n), (-1, n), k.c(CARD)),
                    ("TOPPADDING", (0, 1), (-1, n - 1), 5),
                    ("BOTTOMPADDING", (0, 1), (-1, n - 1), 6),
                ],
            )
        )
        out.append(tb)
        line = k.style("l", S.BODY + 0.5)
        fill = Table(
            [
                [
                    Paragraph("Seal found intact: Yes / No", line),
                    Paragraph("Unloaded by: ______________", line),
                    Paragraph("Short / damaged cartons:", line),
                ],
                [
                    Paragraph("Seal no on arrival: ____________", line),
                    Paragraph("Date and time: ______________", line),
                    Paragraph("______________________", line),
                ],
            ],
            colWidths=[width / 3] * 3,
        )
        fill.setStyle(
            TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 8)])
        )
        out += [Spacer(1, S.GAP * 2), fill]
        return out

    return _document(h, "UNLOADING SHEET", "For the buyer's warehouse", story, "Unloading sheet")


def labels_pdf(h: dict, load: dict) -> bytes:
    """One A5 portrait label per pallet (preview 12): our name, P-02 and "Pallet
    2 of 6", the shipping marks with this pallet's carton numbers, the items with
    batch, best before, carton numbers and qty, net and gross, size, container,
    invoice, port of discharge, and a barcode."""
    from reportlab.graphics.barcode import code128
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen.canvas import Canvas

    k = _Kit()
    width, height = A5
    m = 12 * mm
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=A5, pageCompression=1)
    one, _ = _unit_kind(load)
    count = len(load["pallets"])
    by_pallet: dict[int, list[dict]] = {}
    for r in load["rows"]:
        by_pallet.setdefault(r["pallet_no"], []).append(r)
    ex_name, ex_addr, iec = h["exporter"]
    city = h["letterhead"].get("city") or ""
    for n, t in enumerate(load["pallets"], start=1):
        mine = by_pallet.get(t["pallet_no"], [])
        firsts = [r["first_carton"] for r in mine if r["first_carton"]]
        lasts = [r["last_carton"] for r in mine if r["last_carton"]]
        cartons = f"{min(firsts)}–{max(lasts)}" if firsts else ""
        c.setStrokeColor(k.c(DEEP))
        c.setLineWidth(1.5)
        c.rect(6 * mm, 6 * mm, width - 12 * mm, height - 12 * mm)
        y = height - m - 6
        c.setFillColor(k.c(INK))
        c.setFont(k.bold, 12)
        c.drawString(m, y, ex_name[:40])
        c.setFont(k.regular, 7.5)
        c.setFillColor(k.c(MUTED))
        sub = " · ".join(x for x in [city and f"{city}, India", iec and f"IEC {iec}"] if x)
        c.drawString(m, y - 11, sub)
        c.setFillColor(k.c(DEEP))
        c.setFont(k.bold, 40)
        c.drawRightString(width - m, y - 22, t["pallet"])
        c.setFillColor(k.c(INK))
        c.setFont(k.bold, 10)
        c.drawRightString(width - m, y - 36, f"{one} {n} of {count}")
        y -= 50
        marks = marks_for(h, cartons and f"C/No {cartons}")
        if marks and h["export"]:
            if "{cartons}" not in h["marks"] and cartons:
                marks.append(f"C/No {cartons}")
            box_h = 14 * len(marks) + 12
            c.setLineWidth(1.2)
            c.setStrokeColor(k.c(INK))
            c.rect(m, y - box_h, width - 2 * m, box_h)
            c.setFont(k.bold, 12)
            yy = y - 16
            for line in marks:
                c.drawCentredString(width / 2, yy, line.upper()[:40])
                yy -= 14
            y -= box_h + 10
        # Items
        inner = width - 2 * m
        # Item | Batch · Best Before | Carton Nos | Ctn (right) | Qty (right)
        cols = [m, m + inner * 0.42, m + inner * 0.64, m + inner * 0.80, width - m]
        c.setFillColor(k.c(DEEP))
        c.rect(m, y - 14, width - 2 * m, 14, fill=1, stroke=0)
        c.setFillColor(k.c("#FFFFFF"))
        c.setFont(k.bold, 7)
        c.drawString(cols[0] + 3, y - 10, "Item")
        c.drawString(cols[1] + 3, y - 10, "Batch · Best Before")
        c.drawString(cols[2] + 3, y - 10, "Carton Nos")
        c.drawRightString(cols[3] + 14, y - 10, "Ctn")
        c.drawRightString(cols[4] - 3, y - 10, "Qty")
        y -= 26
        prev = None
        c.setFillColor(k.c(INK))
        for r in mine[:7]:
            step = 20
            if r["line"] != prev:
                c.setFont(k.bold, 7.5)
                name = simpleSplit(r["export_name"], k.bold, 7.5, cols[1] - cols[0] - 8)[:2]
                for i, part in enumerate(name):
                    c.drawString(cols[0] + 3, y - 9 * i, part)
                c.setFont(k.regular, 6.5)
                c.setFillColor(k.c(MUTED))
                c.drawString(
                    cols[0] + 3,
                    y - 9 * len(name),
                    " · ".join(x for x in [r["item_number"], r["hsn"] and f"HS {r['hsn']}"] if x),
                )
                c.setFillColor(k.c(INK))
                step = max(step, 9 * len(name) + 13)
            prev = r["line"]
            c.setFont(k.regular, 7.5)
            c.drawString(cols[1] + 3, y, r["batch_number"])
            if r["best_before"]:
                c.setFont(k.regular, 6.5)
                c.setFillColor(k.c(MUTED))
                c.drawString(cols[1] + 3, y - 9, f"BB {r['best_before']}")
                c.setFillColor(k.c(INK))
            c.setFont(k.regular, 7.5)
            c.drawString(cols[2] + 3, y, r["carton_nos"])
            c.drawRightString(cols[3] + 14, y, _qty(r["cartons"]) if r["cartons"] else "")
            c.drawRightString(cols[4] - 3, y, f"{_qty(r['qty'])} {r['unit_name']}")
            y -= step
        c.setFillColor(k.c(CARD))
        c.rect(m, y - 4, width - 2 * m, 14, fill=1, stroke=0)
        c.setFillColor(k.c(INK))
        c.setFont(k.bold, 8)
        c.drawString(cols[0] + 3, y, "Total")
        c.drawRightString(cols[3] + 14, y, _qty(t["cartons"]))
        units = {r["unit_name"] for r in mine}
        if len(units) == 1:
            q = sum((Decimal(r["qty"]) for r in mine), Decimal("0"))
            c.drawRightString(cols[4] - 3, y, f"{_qty(q)} {units.pop()}")
        y -= 26
        facts = [
            ("Net", f"{_num(t['net_kg'], 3)} kg"),
            (
                "Gross (with pallet)" if load["load_type"] != "loose" else "Gross",
                f"{_num(t['gross_kg'], 3)} kg",
            ),
            ("Size", t["size"] and f"{t['size']} cm"),
            ("Container", h["container"]),
            ("Invoice", h["number"]),
            ("Port Of Discharge", h["discharge"]),
        ]
        facts = [(a, b) for a, b in facts if b]
        for i, (a, b) in enumerate(facts):
            x = m if i % 2 == 0 else width / 2 + 4
            yy = y - (i // 2) * 30
            c.setFont(k.bold, 6.5)
            c.setFillColor(k.c(LEAF))
            c.drawString(x, yy, a.upper())
            c.setFont(k.bold if i < 2 else k.regular, 10)
            c.setFillColor(k.c(INK))
            c.drawString(x, yy - 12, b[:38])
        value = f"{h['number']}/{t['pallet']}"
        bc = code128.Code128(value, barHeight=12 * mm, barWidth=0.6)
        bc.drawOn(c, m - 6, 12 * mm)
        c.setFont(k.regular, 6.5)
        c.setFillColor(k.c(MUTED))
        c.drawRightString(
            width - m, 14 * mm, f"Scan = {one.lower()} {t['pallet']} of {h['number']}"
        )
        c.showPage()
    c.save()
    return buf.getvalue()
