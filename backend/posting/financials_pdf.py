"""The Balance Sheet print in the classic form a chartered accountant signs
(Sidharth chose it on 2026-11-29, previews mockups/balance-sheet/3 and 4):
black and white, boxed, Particulars | Note No. | this date | the date compared
with; the company's name, LLPIN or CIN and address at the top; "Notes on
Accounts 1 to n" and the signature block under the statement; then every note
with the ledger groups (underlined) and ledgers behind its line. Sizes and
spacing come from core/print_sizes.py."""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.http import HttpResponse
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from buying.payables_pdf import _build, _Kit, _width
from core import print_mark, printout
from core import print_sizes as S
from core.api import Signed, _company
from posting.books import _see_books
from posting.financials import _asked, balance_sheet

BLACK = "#000000"
# Amounts In: what the figures are divided by, and how the heading says it.
SCALES = {
    "rupees": (Decimal("1"), "₹"),
    "thousands": (Decimal("1000"), "₹ thousands"),
    "lakhs": (Decimal("100000"), "₹ lakhs"),
    "crores": (Decimal("10000000"), "₹ crores"),
}


def scale_of(request) -> str:
    raw = request.query_params.get("in", "rupees") or "rupees"
    if raw not in SCALES:
        raise ValidationError({"in": "Pick Rupees, Thousands, Lakhs or Crores."})
    return raw


def figure(text: str | None, scale: str = "rupees") -> str:
    """1,23,456.00; a minus in brackets; nil as "-"."""
    if text is None:
        return ""
    v = Decimal(text) / SCALES[scale][0]
    v = v.quantize(Decimal("0.01"))
    if v == 0:
        return "-"
    shown = printout.indian(str(abs(v)))
    return f"({shown})" if v < 0 else shown


def _dots(d: datetime.date) -> str:
    return d.strftime("%d.%m.%Y")


def _long(d: datetime.date) -> str:
    """31st March, 2026."""
    n = d.day
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix} {d.strftime('%B')}, {d.year}"


def _address(company) -> str:
    lines = [x.strip() for x in (company.address or "").split("\n") if x.strip()]
    text = ", ".join(lines)
    if company.city:
        text += (", " if text else "") + company.city
    if company.pincode:
        text += f" - {company.pincode}"
    return text


class _Classic:
    """Paragraphs in black for the boxed print."""

    def __init__(self):
        self.kit = _Kit()

    def p(self, text: str, size=S.BODY, bold=False, align="left", underline=False, raw=False):
        body = text if raw else self.kit.t(text)
        if underline:
            body = f"<u>{body}</u>"
        if bold:
            body = f"<b>{body}</b>"
        return self.kit.p(body, size=size, bold=bold, colour=BLACK, align=align)


def _heads(c: _Classic, data: dict, scale: str, note_col: bool) -> list[list]:
    unit = SCALES[scale][1]
    dates = [data["as_on"]] + ([data["compare"]] if data["compare"] else [])
    top = [c.p("Particulars", S.HEAD, True, "center")]
    if note_col:
        top.append(c.p("Note No.", S.HEAD, True, "center"))
    top += [c.p(f"(all amounts in {unit})", S.HEAD, True, "center") for _ in dates]
    second = [""] + ([""] if note_col else [])
    second += [c.p(f"As on {_dots(d)}", S.HEAD, True, "center") for d in dates]
    return [top, second]


def _widths(width: float, compare: bool, note_col: bool) -> list[float]:
    money = width * (0.2 if compare else 0.24)
    note = width * 0.09 if note_col else 0
    first = width - note - money * (2 if compare else 1)
    return [first] + ([note] if note_col else []) + [money] * (2 if compare else 1)


def statement_story(data: dict, company, scale: str) -> list:
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle

    c = _Classic()
    width = _width(False)
    compare = data["compare"] is not None
    cols = 3 + (1 if compare else 0)
    black = colors.black
    rows: list[list] = []
    style: list[tuple] = []

    def full(text, size, bold=True):
        rows.append([c.p(text, size, bold, "center")] + [""] * (cols - 1))
        style.append(("SPAN", (0, len(rows) - 1), (-1, len(rows) - 1)))

    full(company.name.upper(), S.COMPANY)
    if data["registration"]:
        full(data["registration"], S.SECTION)
    if _address(company):
        full(_address(company), S.SECTION)
    head_end = len(rows) - 1
    full(f"Balance Sheet as at {_long(data['as_on'])}", S.SECTION)
    style.append(("LINEABOVE", (0, len(rows) - 1), (-1, len(rows) - 1), 0.8, black))
    heads_at = len(rows)
    rows += _heads(c, data, scale, True)
    style += [
        ("LINEABOVE", (0, heads_at), (-1, heads_at), 0.8, black),
        ("SPAN", (0, heads_at), (0, heads_at + 1)),
        ("SPAN", (1, heads_at), (1, heads_at + 1)),
        ("VALIGN", (0, heads_at), (1, heads_at + 1), "MIDDLE"),
        ("LINEBELOW", (2, heads_at), (-1, heads_at), 0.8, black),
        ("LINEBELOW", (0, heads_at + 1), (-1, heads_at + 1), 0.8, black),
    ]

    def amounts(line: dict, bold=False) -> list:
        out = [c.p(figure(line["now"], scale), S.BODY, bold, "right")]
        if compare:
            out.append(c.p(figure(line["before"], scale), S.BODY, bold, "right"))
        return out

    for side in data["sides"]:
        rows.append([c.p(side["title"], S.BODY, True)] + [""] * (cols - 1))
        for head in side["heads"]:
            rows.append([c.p(head["title"], S.BODY, True, underline=True)] + [""] * (cols - 1))
            for line in head["lines"]:
                indent = "&nbsp;" * (4 if line.get("level") == 2 else 2)
                label = f"{indent}({line['letter']}) {c.kit.t(line['label'])}"
                if line["kind"] == "caption":
                    rows.append([c.p(label, raw=True)] + [""] * (cols - 1))
                    continue
                rows.append(
                    [c.p(label, raw=True), c.p(str(line["note"]), S.BODY, True, "center")]
                    + amounts(line)
                )
        rows.append([c.p("TOTAL", S.TOTAL, True, "center"), ""] + amounts(side, bold=True))
        at = len(rows) - 1
        style += [
            ("LINEABOVE", (2, at), (-1, at), 0.8, black),
            ("LINEBELOW", (2, at), (-1, at), 1.6, black),
        ]
    last = len(rows) - 1
    rows.append(
        [c.p("Notes on Accounts"), c.p(f"1 to {len(data['notes'])}", S.BODY, True, "center")]
        + [""] * (cols - 2)
        if data["notes"]
        else [c.p("Notes on Accounts")] + [""] * (cols - 1)
    )
    notes_at = len(rows) - 1
    sign = data["signature"]
    made = f"Prepared from the books on {datetime.date.today().strftime('%d-%m-%Y')}"
    names = [c.kit.t(x).replace(" ", "&nbsp;") for x in sign["signers"]]
    rows.append([c.p(made), "", c.p(sign["for"], S.SIGN, align="center")] + [""] * (cols - 3))
    sign_at = len(rows) - 1
    if len(names) == cols - 2:  # one signer under each amount column
        rows.append(["", ""] + [c.p(n, S.SIGN, True, "center", raw=True) for n in names])
    else:
        together = c.p("&nbsp;&nbsp;&nbsp;&nbsp;".join(names), S.SIGN, True, "center", raw=True)
        rows.append(["", "", together] + [""] * (cols - 3))
    signed_at = len(rows) - 1
    style += [
        ("BOX", (0, 0), (-1, -1), 0.8, black),
        ("LINEBEFORE", (1, heads_at), (-1, last), 0.8, black),
        ("LINEABOVE", (0, notes_at), (-1, notes_at), 0.8, black),
        ("LINEBEFORE", (1, notes_at), (-1, notes_at), 0.8, black),
        ("LINEABOVE", (0, sign_at), (-1, sign_at), 0.8, black),
        ("SPAN", (0, sign_at), (1, signed_at)),
        ("SPAN", (2, sign_at), (-1, sign_at)),
        ("LINEBEFORE", (2, sign_at), (2, signed_at), 0.8, black),
        ("TOPPADDING", (0, 0), (-1, -1), S.CELL_PAD),
        ("BOTTOMPADDING", (0, 0), (-1, -1), S.CELL_PAD),
        ("TOPPADDING", (0, head_end + 1), (-1, head_end + 1), S.HEAD_PAD),
        ("BOTTOMPADDING", (0, head_end + 1), (-1, head_end + 1), S.HEAD_PAD),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("VALIGN", (0, sign_at), (1, signed_at), "BOTTOM"),
        ("TOPPADDING", (0, sign_at), (-1, sign_at), S.GAP),
        ("TOPPADDING", (2, signed_at), (-1, signed_at), S.GAP * 5),
        ("BOTTOMPADDING", (0, signed_at), (-1, signed_at), S.GAP * 2),
    ]
    if len(names) != cols - 2:
        style.append(("SPAN", (2, signed_at), (-1, signed_at)))
    table = Table(rows, colWidths=_widths(width, compare, True), repeatRows=0)
    table.setStyle(TableStyle(style))
    return [table]


def notes_story(data: dict, company, scale: str) -> list:
    from reportlab.lib import colors
    from reportlab.platypus import CondPageBreak, PageBreak, Spacer, Table, TableStyle

    if not data["notes"]:
        return []
    c = _Classic()
    width = _width(False)
    compare = data["compare"] is not None
    cols = 2 + (1 if compare else 0)
    black = colors.black
    story: list = [PageBreak()]
    for note in data["notes"]:
        rows: list[list] = [
            [
                c.p(
                    f"<b>NOTE {note['number']}:&nbsp;&nbsp;&nbsp;<u>"
                    f"{c.kit.t(note['title'].upper())}</u></b>",
                    S.SECTION,
                    raw=True,
                )
            ]
            + [""] * (cols - 1)
        ]
        style: list[tuple] = [("SPAN", (0, 0), (-1, 0))]
        rows += _heads(c, data, scale, False)
        style += [
            ("LINEABOVE", (0, 1), (-1, 1), 0.8, black),
            ("SPAN", (0, 1), (0, 2)),
            ("VALIGN", (0, 1), (0, 2), "MIDDLE"),
            ("LINEBELOW", (1, 1), (-1, 1), 0.8, black),
            ("LINEBELOW", (0, 2), (-1, 2), 0.8, black),
        ]
        for r in note["rows"]:
            pad = "&nbsp;" * (3 * r["depth"])
            group = r["kind"] == "group"
            label = c.kit.t(r["name"])
            if group:
                label = f"<b><u>{label}</u></b>"
            cells = [c.p(pad + label, raw=True)]
            if group:
                cells += [""] * (cols - 1)  # the group's sum shows in its ledgers
            else:
                cells.append(c.p(figure(r["now"], scale), align="right"))
                if compare:
                    cells.append(c.p(figure(r["before"], scale), align="right"))
            rows.append(cells)
        total = [
            c.p("TOTAL", S.TOTAL, True, "center"),
            c.p(figure(note["now"], scale), S.TOTAL, True, "right"),
        ]
        if compare:
            total.append(c.p(figure(note["before"], scale), S.TOTAL, True, "right"))
        rows.append(total)
        style += [
            ("BOX", (0, 0), (-1, -1), 0.8, black),
            ("LINEBEFORE", (1, 1), (-1, -1), 0.8, black),
            ("LINEABOVE", (0, -1), (-1, -1), 0.8, black),
            ("LINEBELOW", (1, -1), (-1, -1), 1.6, black),
            ("TOPPADDING", (0, 0), (-1, -1), S.CELL_PAD),
            ("BOTTOMPADDING", (0, 0), (-1, -1), S.CELL_PAD),
            ("TOPPADDING", (0, 0), (-1, 0), S.BOX_PAD),
            ("BOTTOMPADDING", (0, 0), (-1, 0), S.BOX_PAD),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]
        table = Table(rows, colWidths=_widths(width, compare, False), repeatRows=3)
        table.setStyle(TableStyle(style))
        story += [CondPageBreak(80), table, Spacer(1, S.GAP * 2)]
    return story


def balance_sheet_pdf(company, data: dict, scale: str) -> bytes:
    story = statement_story(data, company, scale) + notes_story(data, company, scale)
    footer = f"Balance Sheet · {company.name} · as at {_dots(data['as_on'])}"
    return _build(
        story,
        landscape=False,
        footer_text=footer,
        mark=print_mark.mark(company),
        title=f"Balance Sheet as at {_dots(data['as_on'])}",
    )


class BalanceSheetPdfView(APIView):
    """GET companies/<id>/balance-sheet/pdf/?as_on=&compare=&in= (&download=1)"""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see_books(request)
        company = _company(request, pk)
        on, compare = _asked(request, company)
        scale = scale_of(request)
        data = balance_sheet_pdf(company, balance_sheet(company, on, compare), scale)
        name = printout._slug(f"balance-sheet-{company.name}-{on}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if request.query_params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{name}.pdf"'
        return response
