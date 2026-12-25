"""The office print of an accounts voucher that moves money between ledgers
only, such as the Contra Voucher (Sidharth, 2026-12-25, print previews
mockups/accounts-layout/7 and 8, approved): the Payment Voucher's look
(buying/payment_pdf.py): company and title band, two titled boxes, the
voucher's lines with Dr and Cr, the amount in words, the narration, who
entered it and Prepared / Checked / Approved signatures. The Lord Ganesha
image prints when the company prints it; a draft or cancelled voucher carries
a watermark. Sizes and spacing from core/print_sizes.py."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from decimal import Decimal

from buying.po_pdf import CARD_LINE, DEEP, INK, LEAF, MUTED, SUB, _image, _indian_int
from core import print_sizes as S
from core import printout, words


def dmy(d) -> str:
    return f"{d:%d-%m-%Y}" if d else ""


def money(v) -> str:
    d = Decimal(str(v or 0)).quantize(Decimal("0.01"))
    return _indian_int(f"{d:f}") if d else ""


@dataclass
class Line:
    """One row of the voucher's table: the ledger in bold with a grey note under
    it, then the other cells (text), then Dr and Cr."""

    ledger: str
    note: str = ""
    cells: list[str] = field(default_factory=list)
    debit: Decimal = Decimal("0")
    credit: Decimal = Decimal("0")


@dataclass
class Print:
    company: object
    title: str  # "CONTRA VOUCHER"
    number: str
    date: object
    status: str  # draft, submitted, cancelled
    boxes: list[tuple[str, list[tuple[str, str]]]]  # two (title, [(label, value)])
    section: str  # "LEDGER POSTING"
    columns: list[str]  # headings of the text cells between Ledger and Dr
    widths: list[float]  # Ledger, the text cells, Dr, Cr: shares of the width
    lines: list[Line]
    total_label: str
    amount: Decimal
    narration: str = ""
    made_by: str = ""
    numbered: bool = False  # a "#" column before Ledger


def voucher_pdf(v: Print) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.fonts import addMapping
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas as canvas_mod
    from reportlab.platypus import (
        LongTable,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    from buying.api import _letterhead

    lh = _letterhead(v.company)
    regular, bold = printout._font_names()
    rupee = regular != "Helvetica"
    for b, i in ((0, 0), (1, 0), (0, 1), (1, 1)):
        addMapping(regular, b, i, bold if b else regular)
    c = colors.HexColor

    def t(value) -> str:
        value = "" if value is None else str(value)
        value = value if rupee else value.replace("₹", "Rs ")
        return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def style(name, size, font=None, colour=INK, align=None):
        s = ParagraphStyle(name, fontName=font or regular, fontSize=size, leading=S.lead(size))
        s.textColor = c(colour)
        s.alignment = {"right": TA_RIGHT, "center": TA_CENTER}.get(align, 0)
        return s

    body = style("b", S.BODY)
    body_r = style("br", S.BODY, align="right")
    small = style("s", S.NOTE, colour=MUTED)
    head = style("h", S.HEAD, bold, "#FFFFFF")
    head_r = style("hr", S.HEAD, bold, "#FFFFFF", "right")
    lab = style("l", S.DETAIL, bold, LEAF)
    box_t = style("bt", S.BOX_LABEL, bold, DEEP)
    tot = style("t", S.TOTAL, bold)
    tot_r = style("tr", S.TOTAL, bold, align="right")

    page_w, page_h = A4
    left = right = 13 * mm
    width = page_w - left - right

    addr = " ".join(x.strip() for x in (lh.get("address") or "").split("\n") if x.strip())
    place = ", ".join(x for x in [addr, lh.get("city") or ""] if x)
    if lh.get("pincode"):
        place += f" - {lh['pincode']}"
    ids = " · ".join(
        f"{k} {x}" for k, x in [("GSTIN", lh.get("gstin")), ("PAN", lh.get("pan"))] if x
    )
    company = [
        Paragraph(t(lh["name"]), style("co", S.COMPANY, bold, DEEP)),
        Paragraph(
            "<br/>".join(t(x) for x in [place, ids] if x), style("ad", S.ADDRESS, colour=MUTED)
        ),
    ]
    right_cell = [
        Paragraph(v.title, style("ti", S.TITLE, bold, DEEP, "right")),
        Paragraph(
            f"No <b>{t(v.number or 'Draft · number on Submit')}</b>",
            style("no", S.NUMBER, align="right"),
        ),
        Paragraph(f"Date <b>{dmy(v.date)}</b>", style("dt", S.DATE, align="right")),
    ]
    band = Table([[company, right_cell]], colWidths=[width * 0.6, width * 0.4])
    band.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                ("LINEBELOW", (0, 0), (-1, 0), 2.2, c(LEAF)),
                ("BOTTOMPADDING", (0, 0), (-1, -1), S.BOX_PAD),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )

    def box(title_text: str, rows: list[tuple[str, str]], w: float):
        inner = [[Paragraph(t(title_text.upper()), box_t), ""]] + [
            [Paragraph(t(k), lab), Paragraph(t(x), body)] for k, x in rows if x
        ]
        tb = Table(inner, colWidths=[w * 0.3, w * 0.7])
        tb.setStyle(
            TableStyle(
                [
                    ("SPAN", (0, 0), (-1, 0)),
                    ("BACKGROUND", (0, 0), (-1, 0), c(SUB)),
                    ("BOX", (0, 0), (-1, -1), 0.6, c(CARD_LINE)),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), S.CELL_PAD),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), S.CELL_PAD),
                ]
            )
        )
        return tb

    half = (width - 8) / 2
    boxes = Table(
        [[box(title, rows, half) for title, rows in v.boxes]], colWidths=[half + 4, half + 4]
    )
    boxes.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )

    # The lines.
    lead = ["#"] if v.numbered else []
    headings = lead + ["Ledger", *v.columns, "Dr ₹", "Cr ₹"]
    texts = len(lead) + 1 + len(v.columns)
    rows = [[Paragraph(t(x), head if n < texts else head_r) for n, x in enumerate(headings)]]
    dr = cr = Decimal("0")
    for n, ln in enumerate(v.lines, 1):
        who = [Paragraph(f"<b>{t(ln.ledger)}</b>", body)]
        if ln.note:
            who.append(Paragraph(t(ln.note), small))
        rows.append(
            ([Paragraph(str(n), body)] if v.numbered else [])
            + [who]
            + [Paragraph(t(x) or "—", body) for x in ln.cells]
            + [Paragraph(money(ln.debit), body_r), Paragraph(money(ln.credit), body_r)]
        )
        dr += ln.debit
        cr += ln.credit
    rows.append(
        ([""] if v.numbered else [])
        + [Paragraph(t(v.total_label), tot)]
        + [""] * len(v.columns)
        + [Paragraph(money(dr), tot_r), Paragraph(money(cr), tot_r)]
    )
    table = LongTable(rows, colWidths=[width * w for w in v.widths], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), c(DEEP)),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 1), (-1, -2), 0.4, c("#E5E7EB")),
                ("LINEABOVE", (0, -1), (-1, -1), 1.2, c(DEEP)),
                ("BACKGROUND", (0, -1), (-1, -1), c("#F3F8F5")),
                ("TOPPADDING", (0, 0), (-1, -1), S.CELL_PAD),
                ("BOTTOMPADDING", (0, 0), (-1, -1), S.CELL_PAD),
                ("LEFTPADDING", (0, 0), (-1, -1), 3),
                ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )

    amount = Table(
        [
            [
                Paragraph(f"Amount <b>{t(words.amount(v.amount))}</b>", body),
                Paragraph(
                    f"₹{money(v.amount)}" if rupee else f"Rs {money(v.amount)}",
                    style("am", S.GRAND, bold, DEEP, "right"),
                ),
            ]
        ],
        colWidths=[width * 0.7, width * 0.3],
    )
    amount.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 1.4, c(LEAF)),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), S.BOX_PAD),
                ("BOTTOMPADDING", (0, 0), (-1, -1), S.BOX_PAD),
                ("LEFTPADDING", (0, 0), (-1, -1), 9),
                ("RIGHTPADDING", (0, 0), (-1, -1), 9),
            ]
        )
    )
    signs = Table(
        [
            [
                Paragraph(f"<b>{x}</b>", style("sg" + x, S.SIGN, align="center"))
                for x in ("Prepared By", "Checked By", "Approved By")
            ]
        ],
        colWidths=[width / 3] * 3,
        rowHeights=[46],
    )
    signs.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))

    story = [band, Spacer(1, S.GAP), boxes, Spacer(1, S.GAP), Paragraph(t(v.section), box_t)]
    story += [Spacer(1, 3), table, Spacer(1, S.GAP), amount]
    if v.narration:
        story += [Spacer(1, S.GAP), Paragraph("NARRATION", box_t), Paragraph(t(v.narration), body)]
    story += [
        Spacer(1, S.GAP),
        Paragraph(t(f"Entered by {v.made_by}" if v.made_by else ""), small),
        Spacer(1, 22),
        signs,
    ]

    mark = _image(lh.get("mark"))
    watermark = {"draft": "DRAFT", "cancelled": "CANCELLED"}.get(v.status, "")
    name = v.title.lower()
    foot = (
        f"Draft {name} · not valid until submitted"
        if v.status == "draft"
        else f"{v.number} · Computer-generated {name}"
    )

    def decorate(canvas, doc):
        canvas.saveState()
        if watermark:
            canvas.setFont(bold, 100 if watermark == "DRAFT" else 66)
            canvas.setFillColor(c("#DC2626"), alpha=0.1)
            canvas.translate(page_w / 2, page_h / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, -30, watermark)
        canvas.restoreState()
        if doc.page == 1 and mark is not None:
            iw, ih = mark.getSize()
            h = 13 * mm
            w = h * iw / ih
            canvas.drawImage(mark, (page_w - w) / 2, page_h - 8 * mm - h, w, h, mask="auto")

    class Numbered(canvas_mod.Canvas):
        """ "Page n of m" at the foot of every page."""

        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._saved = []

        def showPage(self):
            self._saved.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved)
            for state in self._saved:
                self.__dict__.update(state)
                self.setFont(regular, S.FOOTER)
                self.setFillColor(c("#7B8794"))
                self.drawString(left, 7 * mm, foot)
                self.setFont(bold, S.PAGE)
                self.setFillColor(c(DEEP))
                self.drawRightString(page_w - right, 7 * mm, f"Page {self._pageNumber} of {total}")
                super().showPage()
            super().save()

    buf = io.BytesIO()
    top = 24 * mm if mark is not None else 14 * mm
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=left, rightMargin=right, topMargin=top, bottomMargin=16 * mm
    )
    doc.build(story, onFirstPage=decorate, onLaterPages=decorate, canvasmaker=Numbered)
    return buf.getvalue()
