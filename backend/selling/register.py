"""Reports › Sales › Registers › Sales Register (Sidharth, 2026-12-15, preview
mockups/sales-register/1).

Every submitted sales invoice in the period (by invoice date) with its taxable
value, CGST, SGST, IGST and total, the customer's GSTIN and place of supply, and
whether it has its e-invoice (IRN). "Invoice Type" comes from the customer's GST
type, the split GSTR-1 uses: B2B (registered), SEZ, Export (overseas) or B2C
(unregistered or consumer). Cancelled invoices and drafts are left out. With
?credit_notes=1 the submitted credit notes join in as minus amounts, so the
totals are the net sales for the period. With ?split=1 an invoice with more than
one GST rate shows one line per rate (the Purchase Register's own rule: round off
on the first line, totals still agree).

Like the other long lists: 25 rows a page, a search per column on the server,
?sort=key / -key, the totals and the "By GST Rate" and "By Invoice Type" boxes
over every row found, and ?all=1 for Print, Download PDF and Excel. The coloured
print is made here too (register_pdf).
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import CharField, Min, Q, Value
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _letterhead
from buying.register import _by_rate, _day, _money, _rate, _rate_box, _split
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.india import STATES
from core.models import Party
from selling.api import VIEW, _check, _company
from selling.models import (
    CreditNote,
    CreditNoteLine,
    SalesInvoice,
    SalesInvoiceCharge,
    SalesInvoiceLine,
)

ZERO = Decimal("0")
ALL_LIMIT = 5000
MONEY_KEYS = ("taxable", "cgst", "sgst", "igst", "round_off", "total")

B2B, SEZ, EXPORT, B2C, NOTE = "B2B", "SEZ", "Export", "B2C", "Credit Note"
# The customer's GST type -> the invoice type (GSTR-1's split).
KINDS = {"b2b": B2B, "sez": SEZ, "export": EXPORT, "b2c": B2C}
GST_TYPES = {
    "b2b": [Party.REGULAR, Party.COMPOSITION],
    "sez": [Party.SEZ],
    "export": [Party.OVERSEAS],
}
KIND_NAMES = {
    B2B: "B2B (registered customers)",
    SEZ: "SEZ",
    EXPORT: "Export",
    B2C: "B2C (unregistered)",
    NOTE: "Credit Notes",
}


def _kind_q(kind: str, prefix: str = "") -> Q:
    """The customers of an "Invoice Type"; a customer with no party is B2C."""
    field = f"{prefix}customer__party__gst_type"
    if kind == "b2c":
        known = [t for types in GST_TYPES.values() for t in types]
        return ~Q(**{f"{field}__in": known}) | Q(**{f"{prefix}customer__party__isnull": True})
    return Q(**{f"{field}__in": GST_TYPES[kind]})


def _kind_of(gst_type: str | None) -> str:
    for key, types in GST_TYPES.items():
        if gst_type in types:
            return KINDS[key]
    return B2C


def _type_search(word: str) -> Q:
    found = [k for k, label in KINDS.items() if word.lower() in label.lower()]
    if not found:
        return paging.NOTHING
    q = Q()
    for k in found:
        q |= _kind_q(k)
    return q


def _note_type(word: str) -> Q:
    return Q() if word.lower() in NOTE.lower() else paging.NOTHING


def _pos_search(word: str) -> Q:
    """Place of supply as the screen shows it: the state's name, or "Export"."""
    w = word.lower()
    codes = [c for c, name in STATES.items() if w in name.lower() or w == c]
    q = Q(place_of_supply__in=codes) if codes else Q(pk__in=[])
    if w in "export":
        q |= Q(customer__party__gst_type=Party.OVERSEAS)
    return q


INVOICE_SEARCHES = {
    "number": ["number"],
    "date": [paging.date_search("invoice_date")],
    "customer": ["customer__name"],
    "gstin": ["customer__party__gstin"],
    "pos": [_pos_search],
    "type": [_type_search],
    "branch_name": ["branch__name"],
    "salesman_name": ["delivery_notes__order__salesman__name"],
}
NOTE_SEARCHES = {
    **INVOICE_SEARCHES,
    "date": [paging.date_search("note_date")],
    "type": [_note_type],
    "salesman_name": ["invoice__delivery_notes__order__salesman__name"],
}
SORTS = (
    "number", "date", "customer", "gstin", "pos", "type", "branch", "salesman",
    "rate", "due", *MONEY_KEYS,
)  # fmt: skip


def _branch_q(branch: str) -> Q:
    """The branch that bills: Bill From, else the despatch branch."""
    if not branch.isdigit():
        return Q(pk__in=[])
    return Q(bill_from_id=branch) | Q(bill_from__isnull=True, branch_id=branch)


def _invoices(company, params):
    rows = SalesInvoice.objects.filter(company=company, status=SalesInvoice.SUBMITTED)
    if start := _day(params, "from"):
        rows = rows.filter(invoice_date__gte=start)
    if end := _day(params, "to"):
        rows = rows.filter(invoice_date__lte=end)
    if branch := params.get("branch", ""):
        rows = rows.filter(_branch_q(branch))
    if kind := params.get("kind", ""):
        if kind not in KINDS:
            raise ValidationError({"kind": ["Pick b2b, sez, export or b2c."]})
        rows = rows.filter(_kind_q(kind))
    if salesman := params.get("salesman", ""):
        found = SalesInvoice.objects.filter(delivery_notes__order__salesman_id=salesman)
        rows = rows.filter(pk__in=found.values("pk")) if salesman.isdigit() else rows.none()
    return paging.search(rows, params, INVOICE_SEARCHES).distinct()


def _notes(company, params):
    if params.get("credit_notes") != "1":
        return CreditNote.objects.none()
    rows = CreditNote.objects.filter(company=company, status=CreditNote.SUBMITTED)
    if start := _day(params, "from"):
        rows = rows.filter(note_date__gte=start)
    if end := _day(params, "to"):
        rows = rows.filter(note_date__lte=end)
    if branch := params.get("branch", ""):
        rows = rows.filter(_branch_q(branch))
    # A credit note goes with its customer's type and the salesman of its invoice.
    if kind := params.get("kind", ""):
        rows = rows.filter(_kind_q(kind)) if kind in KINDS else rows.none()
    if salesman := params.get("salesman", ""):
        found = SalesInvoice.objects.filter(delivery_notes__order__salesman_id=salesman)
        rows = rows.filter(invoice__in=found.values("pk")) if salesman.isdigit() else rows.none()
    return paging.search(rows, params, NOTE_SEARCHES).distinct()


def _salesmen(invoice_ids) -> dict[int, str]:
    """Each invoice's salesmen, from the orders of its delivery notes."""
    names: dict[int, set[str]] = defaultdict(set)
    found = (
        SalesInvoice.objects.filter(pk__in=invoice_ids)
        .filter(delivery_notes__order__salesman__isnull=False)
        .values_list("pk", "delivery_notes__order__salesman__name")
        .distinct()
    )
    for pk, name in found:
        names[pk].add(name)
    return {pk: ", ".join(sorted(n)) for pk, n in names.items()}


def _place(code: str, gst_type: str | None) -> str:
    if gst_type == Party.OVERSEAS:
        return "Export"
    return STATES.get(code or "", code or "")


def _invoice_rows(invoices) -> list[dict]:
    found = invoices.annotate(
        due=Min("dues__due_date"),
        billing=Coalesce("bill_from__name", "branch__name", output_field=CharField()),
        gst_type=Coalesce("customer__party__gst_type", Value(""), output_field=CharField()),
    ).values(
        "pk", "number", "invoice_date", "customer__name", "customer__party__gstin",
        "place_of_supply", "gst_type", "billing", "due", "irn", "eway_bill_no",
        "taxable_total", "cgst_total", "sgst_total", "igst_total", "round_off", "total",
    )  # fmt: skip
    found = list(found)
    salesmen = _salesmen([b["pk"] for b in found])
    return [
        {
            "id": b["pk"],
            "doc": "invoice",
            "number": b["number"],
            "date": b["invoice_date"],
            "customer": b["customer__name"],
            "gstin": b["customer__party__gstin"] or "",
            "pos": _place(b["place_of_supply"], b["gst_type"]),
            "type": _kind_of(b["gst_type"]),
            "branch": b["billing"],
            "salesman": salesmen.get(b["pk"], ""),
            "against": "",
            "due": b["due"],
            "irn": bool(b["irn"]),
            "eway": b["eway_bill_no"],
            "rate": None,
            "taxable": b["taxable_total"],
            "cgst": b["cgst_total"],
            "sgst": b["sgst_total"],
            "igst": b["igst_total"],
            "round_off": b["round_off"],
            "total": b["total"],
        }
        for b in found
    ]


def _note_rows(notes) -> list[dict]:
    found = notes.annotate(
        billing=Coalesce("bill_from__name", "branch__name", output_field=CharField()),
        gst_type=Coalesce("customer__party__gst_type", Value(""), output_field=CharField()),
    ).values(
        "pk", "number", "note_date", "customer__name", "customer__party__gstin",
        "place_of_supply", "gst_type", "billing", "irn", "invoice_id", "invoice__number",
        "taxable_total", "cgst_total", "sgst_total", "igst_total", "round_off", "total",
    )  # fmt: skip
    found = list(found)
    salesmen = _salesmen([n["invoice_id"] for n in found])
    return [
        {
            "id": n["pk"],
            "doc": "credit_note",
            "number": n["number"],
            "date": n["note_date"],
            "customer": n["customer__name"],
            "gstin": n["customer__party__gstin"] or "",
            "pos": _place(n["place_of_supply"], n["gst_type"]),
            "type": NOTE,
            "customer_type": _kind_of(n["gst_type"]),
            "branch": n["billing"],
            "salesman": salesmen.get(n["invoice_id"], ""),
            "against": n["invoice__number"],
            "due": None,
            "irn": bool(n["irn"]),
            "eway": "",
            "rate": None,
            # A credit note takes the sale back: every amount is minus.
            **{k: -n[f"{k}_total"] for k in ("taxable", "cgst", "sgst", "igst")},
            "round_off": -n["round_off"],
            "total": -n["total"],
        }
        for n in found
    ]


INVOICE_PARTS = [
    (SalesInvoiceLine, "invoice", "taxable"),
    (SalesInvoiceCharge, "invoice", "amount"),
]
NOTE_PARTS = [(CreditNoteLine, "note", "taxable")]


def _kind_box(rows: list[dict]) -> list[dict]:
    """Count and sums per invoice type, credit notes last."""
    box: dict[str, dict] = {}
    for r in rows:
        k = r["type"]
        b = box.setdefault(k, {"count": 0, "taxable": ZERO, "gst": ZERO, "total": ZERO})
        if not r.get("part"):
            b["count"] += 1
        b["taxable"] += r["taxable"]
        b["gst"] += r["cgst"] + r["sgst"] + r["igst"]
        b["total"] += r["total"]
    order = [B2B, SEZ, B2C, EXPORT, NOTE]
    return [
        {
            "type": k,
            "label": KIND_NAMES[k],
            "count": box[k]["count"],
            **{f: _money(box[k][f]) for f in ("taxable", "gst", "total")},
        }
        for k in order
        if k in box
    ]


def _sort(rows: list[dict], key: str) -> list[dict]:
    rows.sort(key=lambda r: (r["date"] or datetime.date.min, r["number"], r.get("part", 0)))
    field = key.removeprefix("-")
    if field not in SORTS:
        return rows
    have = [r for r in rows if r.get(field) not in (None, "")]
    empty = [r for r in rows if r.get(field) in (None, "")]

    def value(r):
        v = r[field]
        return v.lower() if isinstance(v, str) else v

    have.sort(key=value, reverse=key.startswith("-"))
    return have + empty  # empty values last either way


def _out(r: dict) -> dict:
    keep = ("id", "doc", "number", "customer", "gstin", "pos", "type", "branch", "salesman")
    return {
        **{k: r[k] for k in keep},
        "against": r["against"],
        "date": r["date"],
        "due": r["due"],
        "irn": r["irn"],
        "eway": r["eway"],
        "rate": _rate(r["rate"]),
        **{k: _money(r[k]) for k in MONEY_KEYS},
    }


def register(company, params) -> dict:
    """Every row found, sorted, with the totals and the two boxes."""
    invoices = _invoices(company, params)
    notes = _notes(company, params)
    ids = invoices.order_by().values("pk")
    rated = [
        _by_rate(SalesInvoice.objects.filter(pk__in=ids), INVOICE_PARTS, 1),
        _by_rate(CreditNote.objects.filter(pk__in=notes.order_by().values("pk")), NOTE_PARTS, -1),
    ]
    inv_rows, note_rows = _invoice_rows(invoices), _note_rows(notes)
    if params.get("split") == "1":
        for r in inv_rows + note_rows:
            r["tds"] = ZERO  # _split keeps a TDS on the first line; sales have none
        inv_rows, note_rows = _split(inv_rows, rated[0]), _split(note_rows, rated[1])
    rows = inv_rows + note_rows
    totals = {k: _money(sum((r[k] for r in rows), ZERO)) for k in MONEY_KEYS}
    totals["invoices"] = sum(1 for r in rows if r["doc"] == "invoice" and not r.get("part"))
    totals["credit_notes"] = sum(1 for r in rows if r["doc"] == "credit_note" and not r.get("part"))
    # B2B and SEZ invoices must carry an e-invoice (IRN).
    totals["no_irn"] = sum(
        1 for r in inv_rows if r["type"] in (B2B, SEZ) and not r["irn"] and not r.get("part")
    )
    return {
        "rows": _sort(rows, params.get("sort", "")),
        "totals": totals,
        "by_rate": _rate_box(rated),
        "by_type": _kind_box(rows),
    }


def _branches(company) -> list[dict]:
    return [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name", "pk")]


def _salesman_list(company) -> list[dict]:
    from core.models import SalesPerson

    rows = SalesPerson.objects.filter(is_salesman=True).order_by("name", "pk")
    return [{"id": p.pk, "name": p.name} for p in rows]


class SalesRegisterView(APIView):
    """GET companies/<id>/sales-register/?from=&to=&branch=&kind=b2b|sez|export|b2c
    &salesman=&credit_notes=1&split=1&page=&sort= and a search per column (number,
    date, customer, gstin, pos, type, branch_name, salesman_name). ?all=1 gives every row,
    for printing."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = register(company, params)
        rows = data["rows"]
        out = {
            "company_name": company.name,
            "branches": _branches(company),
            "salesmen": _salesman_list(company),
            "totals": data["totals"],
            "by_rate": data["by_rate"],
            "by_type": data["by_type"],
        }
        count = len(rows)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError(
                    {"detail": f"{count:,} lines is too many to print. Narrow the dates."}
                )
            return Response({**out, "results": [_out(r) for r in rows]})
        size = paging.PAGE_SIZE
        last = max(1, -(-count // size))
        try:
            page = min(max(1, int(params.get("page", 1))), last)
        except ValueError:
            page = 1
        return Response(
            {
                **out,
                "count": count,
                "page": page,
                "pages": last,
                "page_size": size,
                "results": [_out(r) for r in rows[(page - 1) * size : page * size]],
            }
        )


# The print -------------------------------------------------------------------------
# Landscape A4 in the coloured look of the Purchase Register: the company heading
# with "SALES REGISTER" and the period, "Shown", "Totals" and "By GST Rate" boxes,
# then the invoices (customer with its GSTIN under it), headings on every page,
# "Page n of m".

TYPE_NAMES = {k: f"{KIND_NAMES[v]} only" for k, v in KINDS.items()}


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def _shown(company, params) -> list[str]:
    branch = params.get("branch", "")
    name = (
        company.branches.filter(pk=branch).values_list("name", flat=True).first()
        if branch.isdigit()
        else None
    )
    lines = [name or "All branches", TYPE_NAMES.get(params.get("kind", ""), "All invoice types")]
    salesman = params.get("salesman", "")
    if salesman.isdigit():
        from core.models import SalesPerson

        who = SalesPerson.objects.filter(pk=salesman).values_list("name", flat=True).first()
        if who:
            lines.append(f"Salesman: {who}")
    lines.append(
        "Credit notes included as minus"
        if params.get("credit_notes") == "1"
        else "Credit notes left out"
    )
    if params.get("split") == "1":
        lines.append("One line per GST rate")
    lines.append("Cancelled invoices left out")
    return lines


def register_pdf(company, params) -> bytes:
    from reportlab.lib import colors
    from reportlab.platypus import Spacer, Table, TableStyle

    from buying.payables_pdf import (
        CARD,
        DEEP,
        INK,
        LEAF,
        RED,
        SUB,
        _build,
        _grid,
        _heading,
        _Kit,
        _width,
    )

    data = register(company, params)
    rows, t = data["rows"], data["totals"]
    if len(rows) > ALL_LIMIT:
        raise ValidationError(
            {"detail": f"{len(rows):,} lines is too many to print. Narrow the dates."}
        )
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    start, end = _day(params, "from"), _day(params, "to")
    period = f"{_dmy(start) or 'Start'} to {_dmy(end) or 'today'}"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "SALES REGISTER",
            [period, f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}
    shown = [kit.p("SHOWN", **cap)] + [
        kit.p(kit.t(x), size=S.BODY) for x in _shown(company, params)
    ]

    def two(rows_):
        body = [
            [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
            for k, v in rows_
        ]
        k, v = rows_[-1]
        body[-1] = [
            kit.p(kit.t(k), size=S.GRAND, bold=True, colour=DEEP),
            kit.p(kit.t(v), size=S.GRAND, bold=True, colour=DEEP, align="right"),
        ]
        table = Table(body, colWidths=[None, 90])
        table.setStyle(
            TableStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 1.2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2),
                    ("LINEABOVE", (0, -1), (-1, -1), 1.6, colors.HexColor(LEAF)),
                    ("TOPPADDING", (0, -1), (-1, -1), S.HEAD_PAD),
                ]
            )
        )
        return table

    notes = t["credit_notes"]
    count = f"{t['invoices']}" + (
        f" + {notes} credit note{'s' if notes != 1 else ''}" if notes else ""
    )
    gst = Decimal(t["cgst"]) + Decimal(t["sgst"]) + Decimal(t["igst"])
    totals = [
        kit.p("TOTALS", **cap),
        two(
            [
                ("Invoices", count),
                ("Taxable value", printout.indian(t["taxable"])),
                ("GST", printout.indian(_money(gst))),
                ("Invoice total", printout.indian(t["total"])),
            ]
        ),
    ]
    rate_rows = [
        [
            kit.p(f"<b>{h}</b>", size=S.HEAD, colour=DEEP, align="left" if i == 0 else "right")
            for i, h in enumerate(("Rate", "Taxable", "CGST", "SGST", "IGST"))
        ]
    ]
    for r in data["by_rate"]:
        rate_rows.append(
            [kit.p(f"{r['rate']}%", size=S.BODY)]
            + [
                kit.p(printout.indian(r[k]), size=S.BODY, align="right")
                for k in ("taxable", "cgst", "sgst", "igst")
            ]
        )
    rate_table = Table(rate_rows, colWidths=[30, None, None, None, None])
    rate_table.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 1.2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2),
                ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.HexColor("#CFE0D4")),
            ]
        )
    )
    by_rate = [kit.p("BY GST RATE", **cap), rate_table]
    third = (width - 20) / 3
    boxes = Table([[shown, "", totals, "", by_rate]], colWidths=[third, 10, third, 10, third])
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), S.BOX_PAD),
        ("BOTTOMPADDING", (0, 0), (-1, -1), S.BOX_PAD),
    ]
    for col in (0, 2, 4):
        style.append(("BACKGROUND", (col, 0), (col, 0), colors.HexColor(CARD)))
    for col in (1, 3):
        style += [("LEFTPADDING", (col, 0), (col, 0), 0), ("RIGHTPADDING", (col, 0), (col, 0), 0)]
    boxes.setStyle(TableStyle(style))
    story += [boxes, Spacer(1, S.GAP)]

    split = params.get("split") == "1"
    heads = [("Invoice Date", False), ("Invoice No", False), ("Customer · GSTIN", False)]
    heads += [("Place of Supply", False), ("Type", False)]
    if split:
        heads.append(("GST %", True))
    heads += [(f"{x} ₹", True) for x in ("Taxable", "CGST", "SGST", "IGST", "Invoice Total")]
    body = []
    for r in rows:
        ink = RED if r["doc"] == "credit_note" else INK

        def cell(main, note="", right=False, ink=ink):
            text = kit.t(main)
            if note:
                text += f'<br/><font size="{S.NOTE}" color="{SUB}">{kit.t(note)}</font>'
            return kit.p(
                text,
                size=kit.size,
                lead=kit.size * 1.25,
                colour=ink,
                align="right" if right else "left",
            )

        line = [
            cell(_dmy(r["date"])),
            cell(r["number"], f"Against {r['against']}" if r["against"] else ""),
            cell(r["customer"], r["gstin"]),
            cell(r["pos"]),
            cell(r["type"]),
        ]
        if split:
            line.append(cell(f"{_rate(r['rate'])}%" if r["rate"] is not None else "", right=True))
        for k in ("taxable", "cgst", "sgst", "igst", "total"):
            line.append(cell(printout.indian(_money(r[k])) if r[k] else "", right=True))
        body.append(line)
    label = f"Total: {t['invoices']} invoice{'s' if t['invoices'] != 1 else ''}"
    if notes:
        label += f", {notes} credit note{'s' if notes != 1 else ''}"
    first = 6 if split else 5
    total = [kit.cell(label, bold=True)] + [kit.cell("")] * (first - 1)
    total += [
        kit.cell(printout.indian(t[k]), right=True, bold=True)
        for k in ("taxable", "cgst", "sgst", "igst", "total")
    ]
    body.append(total)
    if split:
        shares = [0.075, 0.125, 0.2, 0.1, 0.075, 0.05, 0.085, 0.07, 0.07, 0.07]
    else:
        shares = [0.08, 0.13, 0.22, 0.11, 0.08, 0.09, 0.075, 0.075, 0.075]
    shares.append(1 - sum(shares))  # the invoice total takes what is left
    grid = _grid(kit, heads, body, [width * x for x in shares], span=first)
    story.append(grid)
    footer = f"Sales Register · {company.name} · {period}"
    return _build(
        story,
        landscape=True,
        footer_text=footer,
        mark=print_mark.mark(company),
        title="Sales Register",
    )


class SalesRegisterPdfView(APIView):
    """GET companies/<id>/sales-register/pdf/ with the screen's filters (&download=1)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = register_pdf(company, params)
        stem = printout._slug(f"sales-register-{params.get('from', '')}-to-{params.get('to', '')}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
