"""Reports › Purchase › TDS Register (Sidharth, 2026-12-01, preview
mockups/tds-register/2 v2).

One line per TDS section on each entry: a submitted bill's TDS lines, a debit
note taking TDS back (minus), and a TDS Adjustment. Each line has the supplier
(deductee) with PAN and type, the section (the Income-tax Act 2025's number
with the old one), the amount credited, the rate, the TDS, the reason code the
quarterly return (Form 140, earlier 26Q) asks for when TDS is higher, lower or
nil, and when it has to be paid: the 7th of the next month, 30 April for March.

Challans are not entered in MyERP yet, so a line is "Deposited" only when its
quarter is marked "Return Filed" (TDS Check); otherwise it is to deposit, or
past due with the interest the Act charges for paying late (1.5% a month or
part of one from the date deducted), for information.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import tds
from buying.api import VIEW, _check, _company, _letterhead
from buying.models import (
    DebitNote,
    PurchaseInvoice,
    PurchaseInvoiceTds,
    TdsAdjustment,
    TdsAdjustmentLine,
    TdsReturnFiled,
)
from buying.tds_certificates import note_parts, parts
from buying.tds_check import quarter_label, quarter_start
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import Party
from core.tds_sections import section_on

ZERO = Decimal("0")
PAISE = Decimal("0.01")
ALL_LIMIT = 5000
LATE_PAYMENT = Decimal("1.5")  # % a month or part of one, for paying TDS late

BILL, NOTE, ADJUSTMENT = "Bill", "Debit Note", "TDS Adjustment"
TYPE_LABELS = {
    Party.COMPANY: "Company",
    Party.FIRM: "Firm",
    Party.INDIVIDUAL: "Individual",
    Party.OTHERS: "Others",
}
# The return's codes for a deduction at other than the usual rate.
NO_PAN = "C"  # higher rate, no PAN (206AA)
BELOW = "Y"  # not deducted: below the limit
CERTIFICATE = "A"  # lower or nil rate under a certificate (197, now 395)
TRANSPORTER = "T"  # no TDS: a transporter's declaration (194C(6))
REASONS = {
    NO_PAN: "C: higher rate, no PAN",
    BELOW: "Y: below limit, no TDS",
    CERTIFICATE: "A: lower or nil rate, certificate",
    TRANSPORTER: "T: transporter's declaration, no TDS",
}

DEPOSITED, TO_DEPOSIT, OVERDUE, NO_TDS = "deposited", "to_deposit", "overdue", "no_tds"
STATUS_LABELS = {
    DEPOSITED: "Deposited",
    TO_DEPOSIT: "To deposit",
    OVERDUE: "Past due",
    NO_TDS: "No TDS",
}
SHOW = {"not_deposited", "overdue", "no_pan", "other_rate"}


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


def _rate(rate) -> str:
    return f"{Decimal(rate).normalize():f}" if rate else "0"


def deposit_by(day: datetime.date) -> datetime.date:
    """TDS deducted in a month is paid by the 7th of the next; March's by 30 April."""
    if day.month == 3:
        return datetime.date(day.year, 4, 30)
    nxt = (day.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    return nxt.replace(day=7)


def return_due(start: datetime.date) -> datetime.date:
    """The quarterly return: 31 July, 31 October, 31 January, 31 May."""
    return {
        4: datetime.date(start.year, 7, 31),
        7: datetime.date(start.year, 10, 31),
        10: datetime.date(start.year + 1, 1, 31),
        1: datetime.date(start.year, 5, 31),
    }[start.month]


def months_late(deducted: datetime.date, today: datetime.date) -> int:
    """Months or part of one from the date deducted to today."""
    months = (today.year - deducted.year) * 12 + today.month - deducted.month
    if today.day >= deducted.day:
        months += 1
    return max(months, 1)


# The lines -----------------------------------------------------------------------


def _party(ledger) -> tuple[str, str]:
    party = ledger.party
    return (party.pan if party else "") or "", TYPE_LABELS[tds.deductee_type(party)]


_SECTIONS: dict = {}  # (code, day) -> the section row, for one request


def _line(kind, doc_id, number, day, ledger, branch_id, code, base, rate, amount, note=""):
    pan, dtype = _party(ledger)
    if (code, day) not in _SECTIONS:
        _SECTIONS[(code, day)] = section_on(code, day)
    sec = _SECTIONS[(code, day)]
    return {
        "kind": kind,
        "id": doc_id,
        "number": number,
        "date": day,
        "supplier_id": ledger.pk,
        "supplier": ledger.name,
        "pan": pan,
        "deductee_type": dtype,
        "branch_id": branch_id,
        "section": code,
        "new_section": sec.new_code if sec else "",
        "section_name": sec.name if sec else "",
        "payment_code": "",
        "base": base,
        "rate": rate,
        "tds": amount,
        "note": note,
        "certificate": "",
        "transporter": False,
    }


def _sentences(note: str) -> list[str]:
    """A bill line's TDS note without where the section came from ("From the item.")."""
    out = []
    for part in note.replace(". ", ".\n").splitlines():
        part = part.strip()
        if part and not part.startswith("From the "):
            out.append(part)
    return out


def _bill_lines(company, start, end, below: bool) -> list[dict]:
    rows = (
        PurchaseInvoiceTds.objects.filter(
            invoice__company=company, invoice__status=PurchaseInvoice.SUBMITTED
        )
        .exclude(section="")
        .select_related("invoice__supplier__party")
    )
    if start:
        rows = rows.filter(invoice__posting_date__gte=start)
    if end:
        rows = rows.filter(invoice__posting_date__lte=end)
    grouped: dict[tuple[int, str, str], dict] = {}
    for r in rows.select_related("certificate").order_by("invoice_id", "position"):
        # One line per rate: a lower TDS certificate's part apart from the rest.
        for base, rate, amount, cert in parts(r):
            number = cert.number if cert else ""
            key = (r.invoice_id, r.section, number)
            g = grouped.get(key)
            if g is None:
                inv = r.invoice
                g = grouped[key] = _line(
                    BILL, inv.pk, inv.number, inv.posting_date, inv.supplier, inv.branch_id,
                    r.section, ZERO, rate, ZERO,
                )  # fmt: skip
                g["notes"] = []
                g["certificate"] = number
            g["transporter"] = g["transporter"] or r.transporter
            g["base"] += base if (amount or cert) else r.taxable
            g["tds"] += amount
            g["rate"] = max(g["rate"], rate)
            for said in _sentences(r.note):
                if said not in g["notes"]:
                    g["notes"].append(said)
    out = []
    for g in grouped.values():
        g["note"] = " ".join(g.pop("notes"))
        if g["tds"] or below or g["certificate"] or g["transporter"]:
            out.append(g)
    return out


def _note_lines(company, start, end) -> list[dict]:
    notes = DebitNote.objects.filter(
        company=company, status=DebitNote.SUBMITTED, invoice__tds_total__gt=0
    ).select_related("supplier__party", "invoice")
    if start:
        notes = notes.filter(note_date__gte=start)
    if end:
        notes = notes.filter(note_date__lte=end)
    out = []
    for note in notes:
        back = tds.note_back(note)
        on: dict[tuple[str, str], list] = {}
        for code, cert, base, rate in note_parts(note):
            if code not in back:
                continue
            g = on.setdefault((code, cert.number if cert else ""), [ZERO, rate, ZERO])
            g[0] += base
            g[2] += base * rate / 100
        # Each part rounded; the section's last part takes what rounding leaves.
        last: dict[str, tuple[str, str]] = {key[0]: key for key in on}
        for (code, number), (base, rate, amount) in on.items():
            if (code, number) == last[code]:
                amount = back[code] - sum(
                    (tds.rupees(v[2]) for k, v in on.items() if k[0] == code and k != last[code]),
                    ZERO,
                )
            else:
                amount = tds.rupees(amount)
            line = _line(
                NOTE, note.pk, note.number, note.note_date, note.supplier, note.branch_id,
                code, -base.quantize(PAISE), rate, -amount,
                f"TDS taken back on {note.invoice.number}",
            )  # fmt: skip
            line["certificate"] = number
            out.append(line)
    return out


def _adjustment_lines(company, start, end) -> list[dict]:
    adjs = TdsAdjustment.objects.filter(
        company=company, status=TdsAdjustment.SUBMITTED
    ).select_related("supplier__party")
    if start:
        adjs = adjs.filter(adj_date__gte=start)
    if end:
        adjs = adjs.filter(adj_date__lte=end)
    sums = defaultdict(lambda: [ZERO, ZERO, ZERO])
    for ln in TdsAdjustmentLine.objects.filter(adjustment__in=adjs):
        s = sums[ln.adjustment_id]
        s[0] += ln.base
        s[1] += ln.amount
        s[2] = max(s[2], ln.rate)
    out = []
    for adj in adjs:
        base, amount, rate = sums[adj.pk]
        if not amount:
            continue  # "Set section only": no TDS moved
        sign = 1 if amount > 0 else -1
        out.append(
            _line(
                ADJUSTMENT,
                adj.pk,
                adj.number,
                adj.adj_date,
                adj.supplier,
                adj.branch_id,
                adj.section,
                sign * base,
                rate,
                amount,
                adj.remarks,
            )  # fmt: skip
        )
    return out


def reason_label(x: dict) -> str:
    """The reason code's words, with the certificate's number for "A"."""
    text = REASONS.get(x["reason"], "")
    if x["reason"] == CERTIFICATE and x.get("certificate"):
        text += f" {x['certificate']}"
    return text


def _finish(lines: list[dict], filed: dict, today: datetime.date) -> None:
    """Reason code, deposit date and status, interest if past due."""
    for x in lines:
        x["reason"] = ""
        if x.get("certificate"):
            x["reason"] = CERTIFICATE
        elif x.get("transporter") and not x["tds"]:
            x["reason"] = TRANSPORTER
        elif not x["tds"]:
            x["reason"] = BELOW
        elif not x["pan"]:
            x["reason"] = NO_PAN
        x["deposit_by"] = deposit_by(x["date"])
        x["interest"] = ZERO
        q = quarter_start(x["date"])
        if not x["tds"]:
            x["status"] = NO_TDS
        elif q in filed:
            x["status"] = DEPOSITED
        elif x["deposit_by"] < today and x["tds"] > 0:
            x["status"] = OVERDUE
            x["interest"] = (
                x["tds"] * LATE_PAYMENT / 100 * months_late(x["date"], today)
            ).quantize(PAISE)
        else:
            x["status"] = TO_DEPOSIT


SEARCHES = {
    "number": ["number", "kind"],
    "supplier": ["supplier", "pan", "deductee_type"],
    "section_text": ["section", "new_section", "section_name"],
    "reason": ["reason_label"],
    "note": ["note"],
    "status": ["status_label"],
    "date": ["date"],
}
SORTS = {
    "date": "date",
    "number": "number",
    "supplier": "supplier",
    "section": "section",
    "base": "base",
    "rate": "rate",
    "tds": "tds",
    "reason": "reason",
    "note": "note",
    "status": "deposit_by",
}


def _text(v) -> str:
    if isinstance(v, datetime.date):
        return v.strftime("%d-%m-%Y")
    return str(v or "")


def lines_for(company, params) -> tuple[list[dict], list[dict]]:
    """(every line in the dates, the lines picked and sorted)."""
    start, end = _day(params, "from"), _day(params, "to")
    below = params.get("below") == "1"
    _SECTIONS.clear()
    every = (
        _bill_lines(company, start, end, below)
        + _note_lines(company, start, end)
        + _adjustment_lines(company, start, end)
    )
    filed = {r.quarter_start: r for r in TdsReturnFiled.objects.filter(company=company)}
    _finish(every, filed, timezone.localdate())
    for x in every:
        x["reason_label"] = reason_label(x)
        x["status_label"] = STATUS_LABELS[x["status"]]
    rows = every
    if branch := params.get("branch", ""):
        rows = [x for x in rows if str(x["branch_id"]) == branch]
    if section := params.get("section", ""):
        rows = [x for x in rows if x["section"] == section]
    show = params.get("show", "")
    if show and show not in SHOW:
        raise ValidationError({"show": [f"Pick one of {', '.join(sorted(SHOW))}."]})
    if show == "not_deposited":
        rows = [x for x in rows if x["status"] in (TO_DEPOSIT, OVERDUE)]
    elif show == "overdue":
        rows = [x for x in rows if x["status"] == OVERDUE]
    elif show == "no_pan":
        rows = [x for x in rows if not x["pan"]]
    elif show == "other_rate":
        rows = [x for x in rows if x["reason"]]
    for name, keys in SEARCHES.items():
        for word in paging.words(params.get(name, "")):
            w = word.lower()
            rows = [x for x in rows if any(w in _text(x[k]).lower() for k in keys)]
    rows.sort(key=lambda x: (x["date"], x["number"], x["section"]))
    key = params.get("sort", "")
    if field := SORTS.get(key.removeprefix("-")):

        def value(x):
            v = x[field]
            return v.lower() if isinstance(v, str) else v

        have = [x for x in rows if x[field] not in (None, "")]
        empty = [x for x in rows if x[field] in (None, "")]
        have.sort(key=value, reverse=key.startswith("-"))
        rows = have + empty
    return every, rows


def _group(rows: list[dict], by: tuple[str, ...]) -> list[dict]:
    out: dict[tuple, dict] = {}
    for x in rows:
        k = tuple(x[b] for b in by)
        g = out.get(k)
        if g is None:
            g = out[k] = {
                **{b: x[b] for b in by},
                "supplier": x["supplier"],
                "pan": x["pan"],
                "deductee_type": x["deductee_type"],
                "new_section": x["new_section"],
                "section_name": x["section_name"],
                "entries": 0,
                "base": ZERO,
                "tds": ZERO,
                "deposit_by": x["deposit_by"],
            }
        g["entries"] += 1
        g["base"] += x["base"]
        g["tds"] += x["tds"]
        g["deposit_by"] = max(g["deposit_by"], x["deposit_by"])
    return sorted(out.values(), key=lambda g: tuple(str(g[b]).lower() for b in by))


def summary(every: list[dict], rows: list[dict], company, params) -> dict:
    today = timezone.localdate()
    end = _day(params, "to") or today
    with_tds = [x for x in rows if x["tds"]]
    due_soon = [x for x in rows if x["status"] == TO_DEPOSIT]
    next_due = min((x["deposit_by"] for x in due_soon), default=None)
    q = quarter_start(end)
    filed = TdsReturnFiled.objects.filter(company=company).order_by("-quarter_start").first()
    months = defaultdict(lambda: {"tds": ZERO, "by_section": defaultdict(lambda: ZERO)})
    status = {}
    for x in with_tds:
        m = x["date"].replace(day=1)
        months[m]["tds"] += x["tds"]
        months[m]["by_section"][x["section"]] += x["tds"]
        status.setdefault(m, set()).add(x["status"])
    deposit = []
    for m in sorted(months):
        s = status[m]
        state = OVERDUE if OVERDUE in s else TO_DEPOSIT if TO_DEPOSIT in s else DEPOSITED
        deposit.append(
            {
                "month": m,
                "due": deposit_by(m),
                "tds": _money(months[m]["tds"]),
                "status": state,
                "status_label": STATUS_LABELS[state],
                "by_section": [
                    {"section": k, "tds": _money(v)}
                    for k, v in sorted(months[m]["by_section"].items())
                    if v
                ],
            }
        )
    deductees = {x["supplier_id"] for x in with_tds}
    no_pan = {x["supplier_id"] for x in with_tds if not x["pan"]}
    return {
        "tds": _money(sum((x["tds"] for x in rows), ZERO)),
        "base": _money(sum((x["base"] for x in with_tds), ZERO)),
        "lines": len(with_tds),
        "below": sum(1 for x in rows if not x["tds"]),
        "deductees": len(deductees),
        "no_pan": len(no_pan),
        "to_deposit": _money(sum((x["tds"] for x in due_soon), ZERO)),
        "to_deposit_by": next_due,
        "overdue": _money(sum((x["tds"] for x in rows if x["status"] == OVERDUE), ZERO)),
        "interest": _money(sum((x["interest"] for x in rows), ZERO)),
        "quarter": quarter_label(q),
        "return_due": return_due(q),
        "last_filed": filed
        and {"quarter": quarter_label(filed.quarter_start), "filed_on": filed.filed_on},
        "by_section": [
            {**g, "base": _money(g["base"]), "tds": _money(g["tds"])}
            for g in _group(with_tds, ("section",))
        ],
        "deposit": deposit,
    }


def out(x: dict) -> dict:
    keep = {k: v for k, v in x.items() if k not in ("branch_id",)}
    for k in ("base", "tds", "interest"):
        if k in keep:
            keep[k] = _money(keep[k])
    if "rate" in keep:
        keep["rate"] = _rate(keep["rate"])
    return keep


def _sections(company) -> list[dict]:
    from core.tds_sections import current_sections, label

    return [{"code": s.code, "label": label(s)} for s in current_sections()]


class TdsRegisterView(APIView):
    """GET companies/<id>/tds-register/?from=&to=&branch=&section=&show=not_deposited|
    overdue|no_pan|other_rate&below=1&view=entries|sections|deductees&page=&sort= and the
    searches (number, supplier, section, reason, note, status, date). ?all=1: every row."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        every, rows = lines_for(company, params)
        view = params.get("view", "entries")
        if view == "sections":
            found = _group(rows, ("section",))
        elif view == "deductees":
            found = _group(rows, ("supplier_id", "section"))
        else:
            found = rows
        head = {
            "company_name": company.name,
            "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
            "sections": _sections(company),
            "summary": summary(every, rows, company, params),
            "totals": {
                "base": _money(sum((x["base"] for x in rows if x["tds"]), ZERO)),
                "tds": _money(sum((x["tds"] for x in rows), ZERO)),
                "interest": _money(sum((x["interest"] for x in rows), ZERO)),
            },
        }
        count = len(found)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError(
                    {"detail": f"{count:,} lines is too many to print. Narrow the dates."}
                )
            return Response({**head, "count": count, "results": [out(x) for x in found]})
        size = paging.PAGE_SIZE
        last = max(1, -(-count // size))
        try:
            page = min(max(1, int(params.get("page", 1))), last)
        except ValueError:
            page = 1
        return Response(
            {
                **head,
                "count": count,
                "page": page,
                "pages": last,
                "page_size": size,
                "results": [out(x) for x in found[(page - 1) * size : page * size]],
            }
        )


# The print -------------------------------------------------------------------------


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


SHOW_NAMES = {
    "not_deposited": "Not yet deposited only",
    "overdue": "Past due only",
    "no_pan": "Suppliers without PAN only",
    "other_rate": "Higher, lower or nil rate only",
}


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

    every, rows = lines_for(company, params)
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(every, rows, company, params)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    start, end = _day(params, "from"), _day(params, "to")
    period = f"{_dmy(start) or 'Start'} to {_dmy(end) or 'today'}"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "TDS REGISTER",
            [period, f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}
    branch = params.get("branch", "")
    bname = (
        company.branches.filter(pk=branch).values_list("name", flat=True).first()
        if branch.isdigit()
        else None
    )
    shown_lines = [bname or "All branches", params.get("section") or "All sections"]
    shown_lines.append(SHOW_NAMES.get(params.get("show", ""), "All lines"))
    if params.get("below") == "1":
        shown_lines.append("Bills below the limit included")
    shown = [kit.p("SHOWN", **cap)] + [kit.p(kit.t(x), size=S.BODY) for x in shown_lines]

    def two(pairs):
        body = [
            [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
            for k, v in pairs
        ]
        k, v = pairs[-1]
        body[-1] = [
            kit.p(kit.t(k), size=S.GRAND, bold=True, colour=DEEP),
            kit.p(kit.t(v), size=S.GRAND, bold=True, colour=DEEP, align="right"),
        ]
        t = Table(body, colWidths=[None, 90])
        t.setStyle(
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
        return t

    totals = [
        kit.p("TOTALS", **cap),
        two(
            [
                ("Lines with TDS", str(s["lines"])),
                (
                    "Deductees",
                    f"{s['deductees']}" + (f" ({s['no_pan']} no PAN)" if s["no_pan"] else ""),
                ),
                ("Amount credited", printout.indian(s["base"])),
                ("Past due", printout.indian(s["overdue"])),
                ("TDS deducted", printout.indian(s["tds"])),
            ]
        ),
    ]
    sec_rows = [
        [kit.p(f"<b>{h}</b>", size=S.HEAD, colour=DEEP, align="left" if i == 0 else "right")
         for i, h in enumerate(("Section", "Credited", "TDS"))]
    ]  # fmt: skip
    for g in s["by_section"]:
        name = f"{g['new_section']} ({g['section']})" if g["new_section"] else g["section"]
        sec_rows.append(
            [
                kit.p(kit.t(name), size=S.BODY),
                kit.p(printout.indian(g["base"]), size=S.BODY, align="right"),
                kit.p(printout.indian(g["tds"]), size=S.BODY, align="right"),
            ]
        )
    sec_table = Table(sec_rows, colWidths=[None, 70, 60])
    sec_table.setStyle(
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
    by_section = [kit.p("BY SECTION", **cap), sec_table]
    third = (width - 20) / 3
    boxes = Table([[shown, "", totals, "", by_section]], colWidths=[third, 10, third, 10, third])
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

    heads = [("Credit Date", False), ("Entry No · Type", False), ("Deductee · PAN · Type", False)]
    heads += [("Section", False), ("Amount Credited ₹", True), ("Rate", True), ("TDS ₹", True)]
    heads += [("Reason", False), ("Deposit", False)]

    def cell(main, note="", right=False, ink=INK):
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

    body = []
    for x in rows:
        ink = RED if x["tds"] < 0 else INK
        sec = f"old {x['section']}" if x["new_section"] else ""
        dep = x["status"]
        when = "" if dep == NO_TDS else f"by {_dmy(x['deposit_by'])}"
        if dep == OVERDUE:
            when += f" · interest {printout.indian(_money(x['interest']))}"
        body.append(
            [
                cell(_dmy(x["date"]), ink=ink),
                cell(x["number"], x["kind"], ink=ink),
                cell(x["supplier"], f"{x['pan'] or 'No PAN'} · {x['deductee_type']}", ink=ink),
                cell(x["new_section"] or x["section"], sec, ink=ink),
                cell(printout.indian(_money(x["base"])), right=True, ink=ink),
                cell(f"{_rate(x['rate'])}%", right=True, ink=ink),
                cell(printout.indian(_money(x["tds"])), right=True, ink=ink),
                cell(reason_label(x), x["note"], ink=ink),
                cell(STATUS_LABELS[dep], when, ink=RED if dep == OVERDUE else ink),
            ]
        )
    total = [kit.cell(f"Total: {len(rows)} line{'s' if len(rows) != 1 else ''}", bold=True)]
    total += [kit.cell("")] * 3
    total += [kit.cell(printout.indian(s["base"]), right=True, bold=True), kit.cell("")]
    total += [
        kit.cell(printout.indian(s["tds"]), right=True, bold=True),
        kit.cell(""),
        kit.cell(""),
    ]
    body.append(total)
    shares = [0.07, 0.13, 0.19, 0.1, 0.1, 0.05, 0.08, 0.15]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares], span=4))
    footer = f"TDS Register · {company.name} · {period}"
    return _build(
        story,
        landscape=True,
        footer_text=footer,
        mark=print_mark.mark(company),
        title="TDS Register",
    )


class TdsRegisterPdfView(APIView):
    """GET companies/<id>/tds-register/pdf/ with the screen's choices (&download=1)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = register_pdf(company, params)
        stem = printout._slug(f"tds-register-{params.get('from', '')}-to-{params.get('to', '')}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
