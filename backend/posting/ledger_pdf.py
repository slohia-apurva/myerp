"""The Ledger Statement print (Sidharth, 2026-11-29, preview
mockups/ledger-statement/4-ledger-statement-expense-*): the print of the
Reports › Ledger Statement screen, in the coloured look of the other prints.

The company heading with "LEDGER STATEMENT" and the period, a "Ledger" box (a
party's address and numbers, or for any other ledger its group and where that
sits), a "Summary" box (opening, total debit, total credit, closing), then every
entry: date, entry number and type, the other side of the entry with its note,
debit, credit and the balance after it. The small Ganesha image prints at the
top centre of page 1 when the company has "Print Lord Ganesha image" ticked;
each page ends "Page n of m"."""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.http import HttpResponse
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.views import APIView

from buying.api import _letterhead
from buying.payables_pdf import (
    CARD,
    DEEP,
    GREEN,
    LEAF,
    MINT,
    _build,
    _grid,
    _heading,
    _Kit,
    _width,
)
from core import india, print_mark, printout
from core import print_sizes as S
from core.api import Signed, _company
from core.models import Ledger
from posting.books import _period, _see_books, statement
from posting.reports import _id


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def _money(text: str) -> str:
    return printout.indian(str(Decimal(text or "0").quantize(Decimal("0.01"))))


def _amount(text: str) -> str:
    return "" if Decimal(text or "0") == 0 else _money(text)


def _drcr(text: str) -> str:
    v = Decimal(text or "0")
    if v == 0:
        return "0.00"
    return f"{_money(str(abs(v)))} {'Dr' if v > 0 else 'Cr'}"


def _under(ledger: Ledger) -> str:
    """Where the ledger's group sits: "Expenses › Direct Expenses"."""
    names = []
    group = ledger.group
    while group is not None:
        names.insert(0, group.name)
        group = group.parent
    return " › ".join(names)


def _ledger_box(kit: _Kit, ledger: Ledger) -> list:
    out = [
        kit.p("LEDGER", size=S.BOX_LABEL, bold=True, colour=LEAF),
        kit.p(f"<b>{kit.t(ledger.name)}</b>", size=S.PARAGRAPH),
    ]
    party = ledger.party
    facts: list[tuple[str, str]] = [("Group", ledger.group.name)]
    if party:
        place = party.addresses.filter(is_billing=True).first() or party.addresses.first()
        lines = []
        if place:
            lines = [x.strip() for x in place.address.split("\n") if x.strip()]
            city = place.city + (f" - {place.pincode}" if place.pincode else "")
            if city.strip(" -"):
                lines.append(city)
            state = india.STATES.get(place.state_code, "")
            if state:
                lines.append(f"{state} ({place.state_code})")
        if lines:
            out.append(kit.p("<br/>".join(kit.t(x) for x in lines), size=S.BODY))
        code = party.vendor_number if ledger.party_side == "supplier" else party.customer_number
        facts += [
            ("GSTIN", (place.gstin if place and place.gstin else party.gstin)),
            ("PAN", party.pan),
            ("Code", code),
        ]
    else:
        out.append(kit.p(kit.t(ledger.company.name), size=S.BODY))
        facts.append(("Under", _under(ledger)))
        if ledger.bank_name or ledger.account_number:
            facts.append(("Bank", ledger.bank_name))
            facts.append(("A/c No", ledger.account_number))
    rows = [f'<font color="{GREEN}"><b>{k}</b></font>&nbsp;&nbsp;{kit.t(v)}' for k, v in facts if v]
    out.append(kit.p("<br/>".join(rows), size=S.BODY))
    return out


def _summary_box(kit: _Kit, data: dict) -> list:
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle

    rows = [
        (f"Opening on {_dmy(data['from'])}", _drcr(data["opening"])),
        ("Total Debit", _money(data["total_debit"])),
        ("Total Credit", _money(data["total_credit"])),
    ]
    body = [
        [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")] for k, v in rows
    ]
    body.append(
        [
            kit.p(kit.t(f"Closing on {_dmy(data['to'])}"), size=S.GRAND, bold=True, colour=DEEP),
            kit.p(
                kit.t(_drcr(data["closing"])), size=S.GRAND, bold=True, colour=DEEP, align="right"
            ),
        ]
    )
    table = Table(body, colWidths=[None, 105])
    table.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
                ("LINEABOVE", (0, -1), (-1, -1), 1.6, colors.HexColor(LEAF)),
                ("TOPPADDING", (0, -1), (-1, -1), S.HEAD_PAD),
            ]
        )
    )
    return [kit.p("SUMMARY", size=S.BOX_LABEL, bold=True, colour=LEAF), table]


HEADS = [
    ("Date", False),
    ("Entry", False),
    ("Particulars", False),
    ("Debit ₹", True),
    ("Credit ₹", True),
    ("Balance ₹", True),
]


def statement_pdf(company, ledger: Ledger, data: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.platypus import Spacer, Table, TableStyle

    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(False)
    period = f"{_dmy(data['from'])} to {_dmy(data['to'])}"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "LEDGER STATEMENT",
            [period, f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    boxes = Table(
        [[_ledger_box(kit, ledger), "", _summary_box(kit, data)]],
        colWidths=[width * 0.5, 10, width * 0.5 - 10],
    )
    boxes.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), colors.HexColor(CARD)),
                ("BACKGROUND", (2, 0), (2, 0), colors.HexColor(CARD)),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), S.BOX_PAD),
                ("BOTTOMPADDING", (0, 0), (-1, -1), S.BOX_PAD),
                ("LEFTPADDING", (1, 0), (1, 0), 0),
                ("RIGHTPADDING", (1, 0), (1, 0), 0),
            ]
        )
    )
    story += [boxes, Spacer(1, S.GAP)]

    body = [
        [
            kit.cell(_dmy(data["from"]), bold=True),
            kit.cell("Opening Balance", bold=True),
            kit.cell(""),
            kit.cell(""),
            kit.cell(""),
            kit.cell(_drcr(data["opening"]), right=True, bold=True),
        ]
    ]
    for r in data["rows"]:
        kind = r["entry"]["type_label"] + (" (cancelled)" if r["cancel"] else "")
        body.append(
            [
                kit.cell(_dmy(r["date"])),
                kit.cell(r["entry"]["number"], kind),
                kit.cell(r["particulars"], r["remarks"]),
                kit.cell(_amount(r["debit"]), right=True),
                kit.cell(_amount(r["credit"]), right=True),
                kit.cell(_drcr(r["balance"]), right=True),
            ]
        )
    body.append(
        [
            kit.cell(_dmy(data["to"]), bold=True),
            kit.cell("Closing Balance", bold=True),
            kit.cell("Totals for the period", bold=True),
            kit.cell(_money(data["total_debit"]), right=True, bold=True),
            kit.cell(_money(data["total_credit"]), right=True, bold=True),
            kit.cell(_drcr(data["closing"]), right=True, bold=True),
        ]
    )
    widths = [width * x for x in (0.115, 0.2, 0.29, 0.12, 0.12, 0.155)]
    grid = _grid(kit, HEADS, body, widths)
    grid.setStyle(TableStyle([("BACKGROUND", (0, 1), (-1, 1), colors.HexColor(MINT))]))
    story.append(grid)
    footer = f"Ledger Statement · {ledger.name} · {company.name} · {period}"
    return _build(
        story,
        landscape=False,
        footer_text=footer,
        mark=print_mark.mark(company),
        title=f"Ledger Statement: {ledger.name}",
    )


class LedgerStatementPdfView(APIView):
    """GET companies/<id>/ledger-statement/pdf/?ledger=&from=&to= (&download=1)"""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see_books(request)
        company = _company(request, pk)
        ledger_id = _id(request, "ledger")
        if ledger_id is None:
            raise ValidationError({"ledger": "Pick a ledger."})
        ledger = (
            Ledger.objects.filter(pk=ledger_id, company=company)
            .select_related("group", "party", "company")
            .first()
        )
        if ledger is None:
            raise NotFound("No such ledger.")
        start, end = _period(request, company)
        data = statement_pdf(company, ledger, statement(company, ledger, start, end))
        name = printout._slug(f"ledger-statement-{ledger.name}-{start}-to-{end}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if request.query_params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{name}.pdf"'
        return response
