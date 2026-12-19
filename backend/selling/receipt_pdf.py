"""The receipt's prints (Sidharth, 2026-12-18, preview mockups/receipt-voucher/1,
approved): the "Receipt Advice" the customer gets, naming every invoice
received against and, on each, the credit notes, what was received earlier,
what came in now, the TDS the customer deducted (with its section) and what is
still due; and our office "Receipt Voucher", the same with the Ledger Posting
and Prepared / Checked / Approved signatures. Made like the Payment Advice
(buying/payment_pdf.py)."""

from __future__ import annotations

import io
from decimal import Decimal

from buying.po_pdf import CARD_LINE, DEEP, INK, LEAF, MUTED, SUB, _image, _indian_int
from core import print_sizes as S
from core import printout, words
from selling.models import Receipt

ZERO = Decimal("0")


def _dmy(d) -> str:
    if not d:
        return ""
    if isinstance(d, str):
        return "-".join(reversed(d[:10].split("-")))
    return f"{d:%d-%m-%Y}"


def _money(v) -> str:
    d = Decimal(str(v or 0)).quantize(Decimal("0.01"))
    return _indian_int(f"{d:f}")


def _rate(v) -> str:
    text = f"{Decimal(str(v)):f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def receipt_pdf(p: Receipt, office: bool = False) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.fonts import addMapping
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        KeepTogether,
        LongTable,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    from buying.api import _letterhead
    from posting import api as posting_api
    from selling.receipts import _fresh, _plan

    data = _fresh(p)
    lh = _letterhead(p.company)
    regular, bold = printout._font_names()
    rupee = regular != "Helvetica"
    addMapping(regular, 0, 0, regular)
    addMapping(regular, 1, 0, bold)
    addMapping(regular, 0, 1, regular)
    addMapping(regular, 1, 1, bold)
    c = colors.HexColor

    def t(value) -> str:
        value = "" if value is None else str(value)
        value = value if rupee else value.replace("₹", "Rs ")
        return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def style(name, size=8, lead=None, font=None, colour=INK, align=None):
        s = ParagraphStyle(
            name, fontName=font or regular, fontSize=size, leading=min(lead or 99, S.lead(size))
        )
        s.textColor = c(colour)
        if align == "right":
            s.alignment = TA_RIGHT
        elif align == "center":
            s.alignment = TA_CENTER
        return s

    body = style("b", S.BODY)
    body_r = style("br", S.BODY, align="right")
    small = style("s", S.NOTE, colour=MUTED)
    small_r = style("sr", S.NOTE, colour=MUTED, align="right")
    head = style("h", S.HEAD, font=bold, colour="#FFFFFF")
    head_r = style("hr", S.HEAD, font=bold, colour="#FFFFFF", align="right")
    lab = style("l", S.DETAIL, font=bold, colour=LEAF)
    box_t = style("bt", S.BOX_LABEL, font=bold, colour=DEEP)
    tot = style("t", S.TOTAL, font=bold)
    tot_r = style("tr", S.TOTAL, font=bold, align="right")

    page_w, page_h = A4
    left = right = 13 * mm
    width = page_w - left - right
    title = "RECEIPT VOUCHER" if office else "RECEIPT ADVICE"

    # Heading: company at the left, title, number and date at the right.
    addr = " ".join(x.strip() for x in (lh.get("address") or "").split("\n") if x.strip())
    place = ", ".join(x for x in [addr, lh.get("city") or ""] if x)
    if lh.get("pincode"):
        place += f" - {lh['pincode']}"
    numbers = " · ".join(
        f"{k} {v}" for k, v in [("GSTIN", lh.get("gstin")), ("PAN", lh.get("pan"))] if v
    )
    company = [
        Paragraph(t(lh["name"]), style("co", S.COMPANY, 15, bold, DEEP)),
        Paragraph(
            "<br/>".join(t(x) for x in [place, numbers] if x),
            style("ad", S.ADDRESS, 8.5, colour=MUTED),
        ),
    ]
    right_cell = [
        Paragraph(title, style("ti", S.TITLE, 17, bold, DEEP, "right")),
        Paragraph(
            f"No <b>{t(p.number or 'Draft · number on Submit')}</b>",
            style("no", S.NUMBER, 13, align="right"),
        ),
        Paragraph(f"Date <b>{_dmy(p.receipt_date)}</b>", style("dt", S.DATE, 13, align="right")),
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
            [Paragraph(t(k), lab), Paragraph(t(v), body)] for k, v in rows if v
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

    party = p.customer.party
    paid_by = [
        ("Customer", p.customer.name),
        ("Our Code", party.customer_number if party else ""),
        ("GSTIN", party.gstin if party else ""),
        ("PAN", party.pan if party else ""),
    ]
    fc = p.currency != "INR"
    cur = p.currency
    how = [
        ("Mode", data["mode_label"]),
        ("Bank Reference" if fc else "UTR" if p.mode != "cheque" else "Cheque No", p.reference),
        ("Cheque Date", _dmy(p.cheque_date)),
        ("Drawn On", p.drawn_on),
        ("Into", p.received_in.name),
    ]
    if fc:  # a foreign currency receipt: the bank's rate and the realisation papers
        how += [
            ("Bank Rate", f"₹{_rate(p.exchange_rate)} per {cur}" if p.exchange_rate else ""),
            ("Purpose Code", p.purpose_code),
            ("FIRC / e-BRC", p.firc_no),
        ]
    half = (width - 8) / 2
    boxes = Table(
        [[box("Received From", paid_by, half), box("Receipt", how, half)]],
        colWidths=[half + 4, half + 4],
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

    # Invoices settled.
    cols = ["Invoice No", "Date", "Invoice Amount", "Credit Notes", "Received Earlier",
            "Received Now", "TDS Deducted", "Still Due"]  # fmt: skip
    keys = ["amount", "cn", "received_earlier", "received_now", "tds", "still_due"]
    if fc:  # all in the customer's currency; banks' charges instead of TDS
        cols = ["Invoice No", "Date", f"Invoice {cur}", "Credit Notes", "Received Earlier",
                "Received Now", "Bank Charges", "Still Due"]  # fmt: skip
        keys = ["fc_amount", "fc_cn", "fc_received_earlier", "fc_received_now", "fc_charges",
                "fc_still_due"]  # fmt: skip
    widths = [0.15, 0.1, 0.12, 0.12, 0.13, 0.13, 0.13, 0.12]
    rows = [[Paragraph(x, head if n < 2 else head_r) for n, x in enumerate(cols)]]
    sums = [ZERO] * 6
    for ln in data["lines"]:

        def cell(v, note=""):
            out = [Paragraph(_money(v) if Decimal(str(v or 0)) else "", body_r)]
            if note:
                out.append(Paragraph(t(note), small_r))
            return out

        rows.append(
            [
                Paragraph(t(ln["bill_no"]), body),
                Paragraph(_dmy(ln["bill_date"]), body),
                cell(ln.get(keys[0])),
                cell(ln.get(keys[1]), ln["cn_note"]),
                cell(ln.get(keys[2]), ln["received_note"]),
                cell(ln.get(keys[3])),
                cell(ln.get(keys[4]), "" if fc else ln["tds_section"]),
                Paragraph(_money(ln.get(keys[5])), body_r),
            ]
        )
        for i, k in enumerate(keys):
            sums[i] += Decimal(str(ln.get(k) or 0))
    advance = p.fc_on_account if fc else p.on_account
    if advance:
        rows.append(
            [Paragraph("On Account (advance)", body), "", "", "", "",
             Paragraph(_money(advance), body_r), "", ""]
        )  # fmt: skip
        sums[3] += advance
    for u in data.get("advances", []):  # earlier advances used: not money in now
        used = u["fc_amount"] if fc and u.get("fc_amount") is not None else u["amount"]
        rows.append(
            [Paragraph(t(f"Less advance {u['number']} of {_dmy(u['date'])}"), body), "", "",
             "", "", Paragraph(f"− {_money(used)}", body_r), "", ""]
        )  # fmt: skip
        sums[3] -= Decimal(str(used))
    n = len(data["lines"])
    rows.append(
        [Paragraph(f"{n} invoice{'' if n == 1 else 's'}", tot), ""]
        + [Paragraph(_money(v), tot_r) for v in sums]
    )
    bills = LongTable(rows, colWidths=[width * w for w in widths], repeatRows=1)
    bills.setStyle(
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

    if data.get("set_off_only"):
        said = "Settled from your advance above: no money received now"
        shown = f"{cur} 0.00" if fc else ("₹0.00" if rupee else "Rs 0.00")
    elif fc:
        said = f"Amount received into the bank <b>{cur} {_money(p.fc_total)}</b>"
        if p.exchange_rate:
            said += t(f" at ₹{_rate(p.exchange_rate)}, ₹{_money(p.total)}")
        shown = f"{cur} {_money(p.fc_total)}"
    else:
        said = f"Amount received <b>{t(words.amount(p.total))}</b>"
        shown = f"₹{_money(p.total)}" if rupee else f"Rs {_money(p.total)}"
    amount = Table(
        [
            [
                Paragraph(said, body),
                Paragraph(shown, style("am", S.GRAND, 11, bold, DEEP, "right")),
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

    story = [
        band,
        Spacer(1, S.GAP),
        boxes,
        Spacer(1, S.GAP),
        Paragraph("INVOICES SETTLED", box_t),
        Spacer(1, 3),
        bills,
    ]
    story += [Spacer(1, S.GAP), amount]
    if p.tds_total:
        story += [
            Spacer(1, 3),
            Paragraph(
                t(
                    f"TDS of ₹{_money(p.tds_total)} deducted by you is taken as received; "
                    "kindly deposit it and send us the TDS certificate (Form 16A)."
                ),
                small,
            ),
        ]
    if fc and p.fc_bank_charges:
        story += [
            Spacer(1, 3),
            Paragraph(
                t(
                    f"{cur} {_money(p.fc_bank_charges)} kept by the banks on the way is taken "
                    "as received: those invoices are settled in full."
                ),
                small,
            ),
        ]
    if p.narration:
        story += [Spacer(1, S.GAP), Paragraph("NARRATION", box_t), Paragraph(t(p.narration), body)]

    if office:
        if p.status == Receipt.DRAFT:
            posted = [(g.ledger.name, g.debit, g.credit) for g in _plan(p)]
        else:
            posted = [
                (x["ledger_name"], Decimal(x["debit"]), Decimal(x["credit"]))
                for x in posting_api.posted("receipt", p.pk)["rows"]
            ]
        prow = [
            [
                Paragraph(x, head if i == 0 else head_r)
                for i, x in enumerate(["Ledger", "Debit ₹", "Credit ₹"])
            ]
        ]
        prow += [
            [
                Paragraph(t(n), body),
                Paragraph(_money(d) if d else "", body_r),
                Paragraph(_money(cr) if cr else "", body_r),
            ]
            for n, d, cr in posted
        ]
        pt = Table(prow, colWidths=[width * 0.6, width * 0.2, width * 0.2])
        pt.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), c(DEEP)),
                    ("LINEBELOW", (0, 1), (-1, -1), 0.4, c("#E5E7EB")),
                    ("TOPPADDING", (0, 0), (-1, -1), S.CELL_PAD),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), S.CELL_PAD),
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
        signs.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "BOTTOM"),
                    ("LINEABOVE", (0, 0), (-1, 0), 0, c("#FFFFFF")),
                ]
            )
        )
        made = data["created_by_name"]
        story += [
            Spacer(1, S.GAP),
            KeepTogether([Paragraph("LEDGER POSTING", box_t), Spacer(1, 3), pt]),
            Spacer(1, S.GAP),
            Paragraph(t(f"Entered by {made}" if made else ""), small),
            Spacer(1, 22),
            signs,
        ]
    else:
        story += [
            Spacer(1, 14),
            Paragraph(
                "Thank you. For any difference, write to us quoting this advice number.",
                body,
            ),
            Spacer(1, 26),
            Paragraph(t(f"For {lh['name']}"), body_r),
            Spacer(1, 26),
            Paragraph("<b>Authorised Signatory</b>", body_r),
        ]

    mark = _image(lh.get("mark"))
    watermark = {"draft": "DRAFT", "cancelled": "CANCELLED"}.get(p.status, "")
    foot = (
        f"Draft {title.lower()} · not valid until submitted"
        if p.status == "draft"
        else f"{p.number} · Computer-generated {title.lower()}"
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

    buf = io.BytesIO()
    top = 24 * mm if mark is not None else 14 * mm
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=left, rightMargin=right, topMargin=top, bottomMargin=16 * mm
    )

    from reportlab.pdfgen import canvas as canvas_mod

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

    doc.build(story, onFirstPage=decorate, onLaterPages=decorate, canvasmaker=Numbered)
    return buf.getvalue()
