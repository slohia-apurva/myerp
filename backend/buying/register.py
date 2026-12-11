"""Reports › Purchase › Purchase Register (Sidharth, 2026-11-30, previews
mockups/purchase-register/1 and 2).

Every submitted purchase bill in the period (by posting date): against goods
receipts, without goods receipt (expense bills) and supplementary bills, with
its taxable value, CGST, SGST, IGST, bill total and TDS. Cancelled bills and
drafts are left out. With ?debit_notes=1 the submitted debit notes join in as
minus amounts, so the totals are the net purchases for the period, as GSTR-2B
shows them. With ?split=1 a bill that carries more than one GST rate shows one
line per rate; its round off and TDS go on its first line so the totals still
agree.

Like the other long lists: 25 rows a page, a search per column on the server,
?sort=key / -key, the totals and the "By GST Rate" box over every row found,
and ?all=1 for Print, Download PDF and Excel. The coloured print is made here
too (register_pdf).
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Exists, Min, OuterRef, Q, Sum
from django.http import HttpResponse
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import VIEW, _check, _company, _letterhead
from buying.models import (
    DebitNote,
    DebitNoteCharge,
    DebitNoteLine,
    PurchaseInvoice,
    PurchaseInvoiceCharge,
    PurchaseInvoiceExpenseLine,
    PurchaseInvoiceLine,
    PurchaseInvoiceRateLine,
)
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import Item

ZERO = Decimal("0")
PAISE = Decimal("0.01")
ALL_LIMIT = 5000

GRN, DIRECT, SUPPLEMENTARY, NOTE = "Against GRN", "Without GRN", "Supplementary", "Debit Note"
# A bill without goods receipt whose every line is a service (Sidharth, 2026-12-01):
# an item of type Service, or a ledger line with a SAC code (99…). Bills for goods
# not kept in stock, or with goods and services together, stay "Without GRN".
SERVICE = "Service Invoice"
KIND_LABELS = {
    PurchaseInvoice.REGULAR: GRN,
    PurchaseInvoice.DIRECT: DIRECT,
    PurchaseInvoice.SUPPLEMENTARY: SUPPLEMENTARY,
}
TYPES = {"grn": PurchaseInvoice.REGULAR, "direct": PurchaseInvoice.DIRECT}
TYPES["supplementary"] = PurchaseInvoice.SUPPLEMENTARY
TYPES["service"] = PurchaseInvoice.DIRECT
GOODS_LINE = (Q(item__isnull=False) & ~Q(item__item_type=Item.SERVICE)) | (
    Q(item__isnull=True) & ~Q(hsn__startswith="99")
)


def _has_goods(link: str = "pk") -> Exists:
    """Does the bill (or the bill a debit note is against) have a line that is not a service?"""
    lines = PurchaseInvoiceExpenseLine.objects.filter(invoice=OuterRef(link)).filter(GOODS_LINE)
    return Exists(lines)


def _kind_q(kind: str, prefix: str = "") -> Q:
    """The bills of a "Bill Type" pick; `prefix` "invoice__" for debit notes."""
    q = Q(**{f"{prefix}kind": TYPES[kind]})
    if kind == "service":
        q &= Q(goods=False)
    elif kind == "direct":
        q &= Q(goods=True)
    return q


def _type_search(word: str) -> Q:
    w = word.lower()
    found = [k for k, label in TYPE_KEYS.items() if w in label.lower()]
    if not found:
        return paging.NOTHING
    q = Q()
    for k in found:
        q |= _kind_q(k)
    return q


MONEY_KEYS = ("taxable", "cgst", "sgst", "igst", "round_off", "total", "tds")

# Column search name -> the fields it looks in, for bills and for debit notes.
BILL_SEARCHES = {
    "number": ["number"],
    "date": [paging.date_search("posting_date")],
    "supplier": ["supplier__name"],
    "gstin": ["supplier__party__gstin"],
    "bill_no": ["bill_no"],
    "bill_date": [paging.date_search("bill_date")],
    "type": [_type_search],
    "branch_name": ["branch__name"],
    "term": ["credit_term__name"],
}


TYPE_KEYS = {"grn": GRN, "service": SERVICE, "direct": DIRECT, "supplementary": SUPPLEMENTARY}


def _note_type(word: str) -> Q:
    return Q() if word.lower() in NOTE.lower() else paging.NOTHING


NOTE_SEARCHES = {
    "number": ["number"],
    "date": [paging.date_search("note_date")],
    "supplier": ["supplier__name"],
    "gstin": ["supplier__party__gstin"],
    "bill_no": ["supplier_note_no", "invoice__bill_no"],
    "bill_date": [paging.date_search("supplier_note_date"), paging.date_search("note_date")],
    "type": [_note_type],
    "branch_name": ["branch__name"],
    "term": [lambda w: paging.NOTHING],
}
SORTS = {
    "number": "number",
    "date": "date",
    "supplier": "supplier",
    "gstin": "gstin",
    "bill_no": "bill_no",
    "bill_date": "bill_date",
    "type": "type",
    "branch": "branch",
    "rate": "rate",
    "term": "term",
    "due": "due",
    **{k: k for k in MONEY_KEYS},
}


def _day(params, name: str) -> datetime.date | None:
    text = params.get(name, "")
    if not text:
        return None
    try:
        return datetime.date.fromisoformat(text)
    except ValueError as err:
        raise ValidationError({name: ["Give the date as YYYY-MM-DD."]}) from err


def _money(v) -> str:
    return str(Decimal(v or 0).quantize(PAISE))


def _bills(company, params):
    rows = PurchaseInvoice.objects.filter(company=company, status=PurchaseInvoice.SUBMITTED)
    rows = rows.annotate(goods=_has_goods())
    if start := _day(params, "from"):
        rows = rows.filter(posting_date__gte=start)
    if end := _day(params, "to"):
        rows = rows.filter(posting_date__lte=end)
    if branch := params.get("branch", ""):
        rows = rows.filter(branch_id=branch) if branch.isdigit() else rows.none()
    kind = params.get("kind", "")
    if kind:
        if kind not in TYPES:
            raise ValidationError({"kind": ["Pick grn, service, direct or supplementary."]})
        rows = rows.filter(_kind_q(kind))
    if params.get("rcm") == "1":  # reverse charge bills only
        rows = rows.filter(reverse_charge=True)
    return paging.search(rows, params, BILL_SEARCHES)


def _notes(company, params):
    if params.get("debit_notes") != "1" or params.get("rcm") == "1":
        return DebitNote.objects.none()
    rows = DebitNote.objects.filter(company=company, status=DebitNote.SUBMITTED)
    if start := _day(params, "from"):
        rows = rows.filter(note_date__gte=start)
    if end := _day(params, "to"):
        rows = rows.filter(note_date__lte=end)
    if branch := params.get("branch", ""):
        rows = rows.filter(branch_id=branch) if branch.isdigit() else rows.none()
    # A debit note goes with the type of the bill it is against.
    if kind := params.get("kind", ""):
        rows = rows.annotate(goods=_has_goods("invoice")) if kind in TYPES else rows
        rows = rows.filter(_kind_q(kind, "invoice__")) if kind in TYPES else rows.none()
    return paging.search(rows, params, NOTE_SEARCHES)


def _bill_rows(bills) -> list[dict]:
    found = bills.annotate(due=Min("dues__due_date")).values(
        "pk",
        "number",
        "posting_date",
        "bill_date",
        "bill_no",
        "kind",
        "supplier__name",
        "supplier__party__gstin",
        "branch__name",
        "credit_term__name",
        "due",
        "goods",
        "taxable_total",
        "cgst_total",
        "sgst_total",
        "igst_total",
        "round_off",
        "total",
        "tds_total",
        "reverse_charge",
    )
    return [
        {
            "id": b["pk"],
            "doc": "bill",
            "number": b["number"],
            "date": b["posting_date"],
            "supplier": b["supplier__name"],
            "gstin": b["supplier__party__gstin"] or "",
            "bill_no": b["bill_no"],
            "bill_date": b["bill_date"],
            "type": SERVICE
            if b["kind"] == PurchaseInvoice.DIRECT and not b["goods"]
            else KIND_LABELS.get(b["kind"], b["kind"]),
            "branch": b["branch__name"],
            "term": b["credit_term__name"] or "",
            "due": b["due"],
            "rate": None,
            "taxable": b["taxable_total"],
            "cgst": b["cgst_total"],
            "sgst": b["sgst_total"],
            "igst": b["igst_total"],
            "round_off": b["round_off"],
            "total": b["total"],
            "tds": b["tds_total"],
            # The GST columns of a reverse charge bill are the tax we pay ourselves.
            "reverse_charge": b["reverse_charge"],
        }
        for b in found
    ]


def _note_rows(notes) -> list[dict]:
    found = notes.values(
        "pk",
        "number",
        "note_date",
        "supplier_note_no",
        "supplier_note_date",
        "invoice__bill_no",
        "supplier__name",
        "supplier__party__gstin",
        "branch__name",
        "taxable_total",
        "cgst_total",
        "sgst_total",
        "igst_total",
        "round_off",
        "total",
        "tds_total",
    )
    return [
        {
            "id": n["pk"],
            "doc": "debit_note",
            "number": n["number"],
            "date": n["note_date"],
            "supplier": n["supplier__name"],
            "gstin": n["supplier__party__gstin"] or "",
            "bill_no": n["supplier_note_no"] or f"Against {n['invoice__bill_no']}".strip(),
            "bill_date": n["supplier_note_date"] or n["note_date"],
            "type": NOTE,
            "branch": n["branch__name"],
            "term": "",
            "due": None,
            "rate": None,
            # A debit note takes the purchase back: every amount is minus.
            "taxable": -n["taxable_total"],
            "cgst": -n["cgst_total"],
            "sgst": -n["sgst_total"],
            "igst": -n["igst_total"],
            "round_off": -n["round_off"],
            "total": -n["total"],
            "tds": -n["tds_total"],
            "reverse_charge": False,
        }
        for n in found
    ]


# The lines that carry a GST rate: (model, link to the document, its taxable field).
BILL_PARTS = [
    (PurchaseInvoiceLine, "invoice", "taxable"),
    (PurchaseInvoiceRateLine, "invoice", "taxable"),
    (PurchaseInvoiceExpenseLine, "invoice", "taxable"),
    (PurchaseInvoiceCharge, "invoice", "amount"),
]
NOTE_PARTS = [(DebitNoteLine, "note", "taxable"), (DebitNoteCharge, "note", "amount")]


def _by_rate(docs, parts, sign: int) -> dict[tuple[int, Decimal], dict]:
    """Each document's taxable value and GST per rate: {(doc id, rate): sums}."""
    out: dict[tuple[int, Decimal], dict] = defaultdict(
        lambda: {"taxable": ZERO, "cgst": ZERO, "sgst": ZERO, "igst": ZERO}
    )
    ids = docs.order_by().values("pk")
    for model, link, taxable in parts:
        sums = (
            model.objects.filter(**{f"{link}__in": ids})
            .values(link, "gst_rate")
            .annotate(t=Sum(taxable), c=Sum("cgst"), s=Sum("sgst"), i=Sum("igst"))
        )
        for r in sums:
            o = out[(r[link], r["gst_rate"])]
            o["taxable"] += sign * (r["t"] or ZERO)
            o["cgst"] += sign * (r["c"] or ZERO)
            o["sgst"] += sign * (r["s"] or ZERO)
            o["igst"] += sign * (r["i"] or ZERO)
    return out


def _split(rows: list[dict], rated: dict) -> list[dict]:
    """One line per document and GST rate. The round off and TDS stay on its first line,
    and so does any paisa by which the lines differ from the bill's own totals, so the
    split lines always add up to the bill."""
    per_doc: dict[int, list] = defaultdict(list)
    for (doc, rate), sums in rated.items():
        per_doc[doc].append((rate, sums))
    out = []
    for r in rows:
        parts = sorted(per_doc.get(r["id"], []), key=lambda x: x[0])
        if not parts:
            out.append(r)
            continue
        lines = []
        for n, (rate, s) in enumerate(parts):
            line = {**r, "rate": rate, **s, "part": n}
            line["round_off"] = r["round_off"] if n == 0 else ZERO
            line["tds"] = r["tds"] if n == 0 else ZERO
            line["total"] = s["taxable"] + s["cgst"] + s["sgst"] + s["igst"] + line["round_off"]
            lines.append(line)
        for key in ("taxable", "cgst", "sgst", "igst", "total"):
            lines[0][key] += r[key] - sum((x[key] for x in lines), ZERO)
        out.extend(lines)
    return out


def _rate_box(rated: list[dict]) -> list[dict]:
    box: dict[Decimal, dict] = defaultdict(
        lambda: {"taxable": ZERO, "cgst": ZERO, "sgst": ZERO, "igst": ZERO}
    )
    for d in rated:
        for (_doc, rate), s in d.items():
            for k in s:
                box[rate][k] += s[k]
    return [
        {"rate": _rate(rate), **{k: _money(v) for k, v in s.items()}}
        for rate, s in sorted(box.items())
        if any(s.values())
    ]


def _rate(rate: Decimal | None) -> str | None:
    """5.00 as "5", 0.25 as "0.25"."""
    return None if rate is None else f"{Decimal(rate).normalize():f}"


def _sort(rows: list[dict], key: str) -> list[dict]:
    rows.sort(key=lambda r: (r["date"] or datetime.date.min, r["number"], r.get("part", 0)))
    field = SORTS.get(key.removeprefix("-"))
    if not field:
        return rows
    have = [r for r in rows if r.get(field) not in (None, "")]
    empty = [r for r in rows if r.get(field) in (None, "")]

    def value(r):
        v = r[field]
        return v.lower() if isinstance(v, str) else v

    have.sort(key=value, reverse=key.startswith("-"))
    return have + empty  # empty values last either way


def _out(r: dict) -> dict:
    return {
        **{k: r[k] for k in ("id", "doc", "number", "supplier", "gstin", "bill_no", "type")},
        "date": r["date"],
        "bill_date": r["bill_date"],
        "branch": r["branch"],
        "term": r["term"],
        "due": r["due"],
        "rate": _rate(r["rate"]),
        "reverse_charge": r.get("reverse_charge", False),
        **{k: _money(r[k]) for k in MONEY_KEYS},
    }


def register(company, params) -> dict:
    """Every row found, sorted, with the totals and the "By GST Rate" box."""
    bills = _bills(company, params)
    notes = _notes(company, params)
    rated = [_by_rate(bills, BILL_PARTS, 1), _by_rate(notes, NOTE_PARTS, -1)]
    bill_rows, note_rows = _bill_rows(bills), _note_rows(notes)
    if params.get("split") == "1":
        # A bill and a debit note can share an id: each is split by its own sums.
        bill_rows, note_rows = _split(bill_rows, rated[0]), _split(note_rows, rated[1])
    rows = bill_rows + note_rows
    totals = {k: _money(sum((r[k] for r in rows), ZERO)) for k in MONEY_KEYS}
    totals["bills"] = sum(1 for r in rows if r["doc"] == "bill" and not r.get("part"))
    totals["debit_notes"] = sum(1 for r in rows if r["doc"] == "debit_note" and not r.get("part"))
    return {
        "rows": _sort(rows, params.get("sort", "")),
        "totals": totals,
        "by_rate": _rate_box(rated),
    }


def _branches(company) -> list[dict]:
    return [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name", "pk")]


class PurchaseRegisterView(APIView):
    """GET companies/<id>/purchase-register/?from=&to=&branch=&kind=grn|direct|supplementary
    &debit_notes=1&split=1&page=&sort= and a search per column (number, date, supplier,
    gstin, bill_no, bill_date, type, branch, term). ?all=1 gives every row, for printing."""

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
            "totals": data["totals"],
            "by_rate": data["by_rate"],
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
# Landscape A4 in the coloured look of the Ledger Statement and Accounts Payable
# prints: the company heading with "PURCHASE REGISTER" and the period, "Shown",
# "Totals" and "By GST Rate" boxes, then the bills (supplier with its GSTIN under
# it, bill number with its date under it), headings on every page, "Page n of m".

TYPE_NAMES = {"grn": "Against GRN only", "service": "Service invoices only"}
TYPE_NAMES["direct"] = "Without GRN (goods not in stock) only"
TYPE_NAMES["supplementary"] = "Supplementary bills only"


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def _shown(company, params) -> list[str]:
    branch = params.get("branch", "")
    name = (
        company.branches.filter(pk=branch).values_list("name", flat=True).first()
        if branch.isdigit()
        else None
    )
    lines = [name or "All branches", TYPE_NAMES.get(params.get("kind", ""), "All bill types")]
    if params.get("rcm") == "1":
        lines.append("Reverse charge bills only")
    lines.append(
        "Debit notes included as minus"
        if params.get("debit_notes") == "1" and params.get("rcm") != "1"
        else "Debit notes left out"
    )
    if params.get("split") == "1":
        lines.append("One line per GST rate")
    lines.append("Cancelled bills left out")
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
            "PURCHASE REGISTER",
            [period, f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}
    shown = [kit.p("SHOWN", **cap)] + [
        kit.p(kit.t(x), size=S.BODY) for x in _shown(company, params)
    ]

    def two(rows_, last_bold=True):
        body = [
            [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
            for k, v in rows_
        ]
        if last_bold:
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

    count = f"{t['bills']}" + (
        f" + {t['debit_notes']} debit note{'s' if t['debit_notes'] != 1 else ''}"
        if t["debit_notes"]
        else ""
    )
    gst = Decimal(t["cgst"]) + Decimal(t["sgst"]) + Decimal(t["igst"])
    totals = [
        kit.p("TOTALS", **cap),
        two(
            [
                ("Bills", count),
                ("Taxable value", printout.indian(t["taxable"])),
                ("GST", printout.indian(_money(gst))),
                ("TDS deducted", printout.indian(t["tds"])),
                ("Bill total", printout.indian(t["total"])),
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
    heads = [("Posting Date", False), ("Entry No", False), ("Supplier · GSTIN", False)]
    heads += [("Bill No · Date", False), ("Type", False)]
    if split:
        heads.append(("GST %", True))
    heads += [(f"{x} ₹", True) for x in ("Taxable", "CGST", "SGST", "IGST", "Bill Total", "TDS")]
    body = []
    for r in rows:
        ink = RED if r["doc"] == "debit_note" else INK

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
            cell(r["number"]),
            cell(r["supplier"], r["gstin"]),
            cell(r["bill_no"], _dmy(r["bill_date"])),
            cell(r["type"]),
        ]
        if split:
            line.append(cell(f"{_rate(r['rate'])}%" if r["rate"] is not None else "", right=True))
        for k in ("taxable", "cgst", "sgst", "igst", "total", "tds"):
            line.append(cell(printout.indian(_money(r[k])) if r[k] else "", right=True))
        body.append(line)
    label = f"Total: {t['bills']} bill{'s' if t['bills'] != 1 else ''}"
    if t["debit_notes"]:
        label += f", {t['debit_notes']} debit note{'s' if t['debit_notes'] != 1 else ''}"
    first = 6 if split else 5
    total = [kit.cell(label, bold=True)] + [kit.cell("")] * (first - 1)
    total += [
        kit.cell(printout.indian(t[k]), right=True, bold=True)
        for k in ("taxable", "cgst", "sgst", "igst", "total", "tds")
    ]
    body.append(total)
    if split:
        shares = [0.07, 0.115, 0.18, 0.12, 0.07, 0.04, 0.075, 0.06, 0.06, 0.06, 0.075]
    else:
        shares = [0.08, 0.12, 0.2, 0.125, 0.075, 0.08, 0.065, 0.065, 0.065, 0.075]
    shares.append(1 - sum(shares))  # TDS takes what is left
    grid = _grid(kit, heads, body, [width * x for x in shares], span=first)
    story.append(grid)
    footer = f"Purchase Register · {company.name} · {period}"
    return _build(
        story,
        landscape=True,
        footer_text=footer,
        mark=print_mark.mark(company),
        title="Purchase Register",
    )


class PurchaseRegisterPdfView(APIView):
    """GET companies/<id>/purchase-register/pdf/ with the screen's filters (&download=1)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = register_pdf(company, params)
        stem = printout._slug(
            f"purchase-register-{params.get('from', '')}-to-{params.get('to', '')}"
        )
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
