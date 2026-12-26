"""Reports › Purchase › Purchase Returns and Debit Notes (Sidharth, 2026-12-05,
preview mockups/purchase-returns-debit-notes/1).

Two lists in the dates picked:

* Debit Notes: every submitted debit note (cancelled ones on request) with the
  bill it is against, its kind ("Goods returned", "Rate charged higher",
  "Charges claimed back") and the return reasons, the taxable value, the GST
  reversed, the TDS taken back from the bill, and whether the supplier's credit
  note was found in an uploaded GSTR-2B (and whether its taxable value agrees).
* Purchase Returns: every submitted return with its qty and value, transporter
  and e-way bill, and how far debit notes have settled it (as on the returns
  screen, buying/returns.py); one still due gets "Make Debit Note".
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

from buying import item_analysis as ia
from buying.api import VIEW, _check, _company, _letterhead
from buying.models import (
    DebitNote,
    DebitNoteCharge,
    DebitNoteLine,
    Gstr2bLine,
    Gstr2bReturn,
    PurchaseReturn,
    PurchaseReturnLine,
)
from buying.returns import _line_debit, _unit_value, debit_state
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed

ZERO = Decimal("0")
ALL_LIMIT = 5000
NEAR = Decimal("1")  # rupees a GSTR-2B credit note may differ by and still agree
TABS = {"notes", "returns"}
KINDS = {"all", "returned", "rate", "cash", "charges"}
GROUPS = {"note", "supplier", "reason", "month"}
KIND_NAMES = dict(DebitNote.REASONS)
RETURN_REASONS = dict(PurchaseReturn.REASONS)
B2_LABELS = {"found": "In 2B", "differs": "Amount differs", "missing": "Not in 2B yet"}
_money = ia._money
_day = ia._day
_dmy = ia._dmy


def _qty(v: Decimal) -> str:
    return f"{v.normalize():f}" if v else "0"


def _dates(params) -> tuple[datetime.date, datetime.date]:
    today = timezone.localdate()
    start = _day(params, "from") or today.replace(day=1)
    end = _day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    return start, end


def _choice(params, name: str, allowed: set[str], default: str) -> str:
    v = params.get(name, default) or default
    if v not in allowed:
        raise ValidationError({name: [f"Pick one of {', '.join(sorted(allowed))}."]})
    return v


def _filters(q, params, prefix=""):
    if (b := params.get("branch", "")).isdigit():
        q = q.filter(**{f"{prefix}branch_id": int(b)})
    if (s := params.get("supplier", "")).isdigit():
        q = q.filter(**{f"{prefix}supplier_id": int(s)})
    return q


def _search(rows: list[dict], params, searches: dict) -> list[dict]:
    for name, keys in searches.items():
        for word in paging.words(params.get(f"{name}_text", "")):
            w = word.lower()
            rows = [x for x in rows if any(w in str(x.get(k) or "").lower() for k in keys)]
    return rows


def _sort(rows: list[dict], params, sorts: dict) -> list[dict]:
    key = params.get("sort", "")
    field = sorts.get(key.removeprefix("-"))
    if not field or (rows and field not in rows[0]):
        return rows

    def value(x):
        v = x[field]
        return v.lower() if isinstance(v, str) else v

    have = [x for x in rows if x[field] not in (None, "")]
    empty = [x for x in rows if x[field] in (None, "")]
    have.sort(key=value, reverse=key.startswith("-"))
    return have + empty


# Debit notes -----------------------------------------------------------------------


def _gst_2b(company, notes) -> dict[int, tuple[str, Decimal | None]]:
    """Per note: found, differs (with the 2B taxable) or missing; nothing when no
    GSTR-2B has been uploaded or the note carries no GST."""
    if not Gstr2bReturn.objects.filter(company=company).exists():
        return {}
    seen: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for pk, taxable in Gstr2bLine.objects.filter(
        ret__company=company, debit_note__in=[n.pk for n in notes]
    ).values_list("debit_note_id", "taxable"):
        seen[pk] += taxable
    out = {}
    for n in notes:
        if not (n.cgst_total or n.sgst_total or n.igst_total):
            continue
        if n.pk not in seen:
            out[n.pk] = ("missing", None)
        elif abs(seen[n.pk] - n.taxable_total) > NEAR:
            out[n.pk] = ("differs", seen[n.pk])
        else:
            out[n.pk] = ("found", seen[n.pk])
    return out


def note_facts(company, start, end, params) -> list[dict]:
    q = DebitNote.objects.filter(company=company, note_date__gte=start, note_date__lte=end)
    statuses = [DebitNote.SUBMITTED]
    if params.get("cancelled") == "1":
        statuses.append(DebitNote.CANCELLED)
    q = _filters(q.filter(status__in=statuses), params)
    kind = _choice(params, "kind", KINDS, "all")
    if kind != "all":
        q = q.filter(reason=kind)
    notes = list(
        q.select_related("supplier", "supplier__party", "invoice", "branch").order_by(
            "note_date", "id"
        )
    )
    returns: dict[int, dict] = defaultdict(dict)
    for note_id, rid, number, reason in (
        DebitNoteLine.objects.filter(note__in=notes, return_line__isnull=False)
        .values_list("note_id", "return_line__ret_id", "return_line__ret__number",
                     "return_line__ret__reason")
        .distinct()
    ):  # fmt: skip
        returns[note_id][rid] = (number, reason)
    b2 = _gst_2b(company, notes)
    out = []
    for n in notes:
        gst = n.cgst_total + n.sgst_total + n.igst_total
        rets = returns.get(n.pk, {})
        why = sorted({RETURN_REASONS.get(r[1], r[1]) for r in rets.values()})
        state, b2_taxable = b2.get(n.pk, ("", None))
        party = n.supplier.party if n.supplier.party_id else None
        kind_name = KIND_NAMES.get(n.reason, n.reason)
        out.append(
            {
                "id": n.pk,
                "number": n.number,
                "date": n.note_date,
                "status": n.status,
                "supplier_id": n.supplier_id,
                "supplier": n.supplier.name,
                "gstin": party.gstin if party else "",
                "supplier_note": n.supplier_note_no,
                "invoice_id": n.invoice_id,
                "invoice": n.invoice.number,
                "bill_no": n.invoice.bill_no,
                "returns": [{"id": rid, "number": r[0]} for rid, r in rets.items()],
                "kind": n.reason,
                "kind_name": kind_name,
                "why": ", ".join(why),
                "reason_name": f"{kind_name}: {', '.join(why)}" if why else kind_name,
                "taxable": n.taxable_total,
                "cgst": n.cgst_total,
                "sgst": n.sgst_total,
                "igst": n.igst_total,
                "gst": gst,
                "total": n.total,
                "tds": n.tds_total,
                "b2": state,
                "b2_label": B2_LABELS.get(state, ""),
                "b2_taxable": b2_taxable,
                "bill_text": " ".join([n.invoice.number, n.invoice.bill_no]
                                      + [r[0] for r in rets.values()]),
                "kind_text": f"{kind_name} {' '.join(why)}",
                "month": n.note_date.replace(day=1),
            }
        )  # fmt: skip
    return out


NOTE_SEARCHES = {
    "number": ("number", "supplier_note"),
    "supplier": ("supplier", "gstin"),
    "bill": ("bill_text",),
    "kind": ("kind_text",),
    "b2": ("b2_label",),
}
NOTE_SORTS = {
    "date": "date",
    "number": "number",
    "supplier": "supplier",
    "bill": "invoice",
    "kind": "kind_name",
    "taxable": "taxable",
    "total": "total",
    "b2": "b2_label",
    "name": "name",
    "notes": "notes",
    "gst": "gst",
    "tds": "tds",
}


def _group(rows: list[dict], by: str) -> list[dict]:
    out: dict = {}
    for x in rows:
        if x["status"] != DebitNote.SUBMITTED:
            continue
        if by == "supplier":
            key, name = x["supplier_id"], x["supplier"]
        elif by == "reason":
            key = name = x["reason_name"]
        else:
            key, name = x["month"], x["month"].strftime("%B %Y")
        g = out.get(key)
        if g is None:
            g = out[key] = {
                "key": f"{by}:{key}",
                "name": name,
                "sort": key,
                "notes": 0,
                "taxable": ZERO,
                "gst": ZERO,
                "total": ZERO,
                "tds": ZERO,
            }
        g["notes"] += 1
        for k in ("taxable", "gst", "total", "tds"):
            g[k] += x[k]
    groups = list(out.values())
    if by == "month":
        groups.sort(key=lambda g: g["sort"])
    else:
        groups.sort(key=lambda g: (-g["total"], str(g["name"]).lower()))
    return groups


def note_out(x: dict) -> dict:
    return {
        "key": f"note:{x['id']}",
        **{k: x[k] for k in ("id", "number", "date", "status", "supplier_id", "supplier")},
        **{k: x[k] for k in ("gstin", "supplier_note", "invoice_id", "invoice", "bill_no")},
        **{k: x[k] for k in ("returns", "kind", "kind_name", "why", "b2", "b2_label")},
        **{k: _money(x[k]) for k in ("taxable", "cgst", "sgst", "igst", "gst", "total", "tds")},
        "b2_taxable": None if x["b2_taxable"] is None else _money(x["b2_taxable"]),
    }


def group_out(g: dict) -> dict:
    return {
        "key": g["key"],
        "name": g["name"],
        "notes": g["notes"],
        **{k: _money(g[k]) for k in ("taxable", "gst", "total", "tds")},
    }


def note_lines(company, note_id: int) -> dict:
    """A note's item lines and charges, for the fold-out."""
    note = DebitNote.objects.filter(pk=note_id, company=company).first()
    if note is None:
        return {"lines": [], "charges": []}
    lines = []
    for ln in note.lines.select_related("item", "unit", "return_line__ret"):
        ret = ln.return_line.ret if ln.return_line_id else None
        lines.append(
            {
                "item_id": ln.item_id,
                "code": ln.item.item_number,
                "item": ln.item.name,
                "return_id": ret.pk if ret else None,
                "return": ret.number if ret else "",
                "return_date": ret.return_date if ret else None,
                "qty": _qty(ln.qty),
                "unit": ln.unit.short_name,
                "rate": str(ln.rate.quantize(Decimal("0.01"))),
                "new_rate": None
                if ln.new_rate is None
                else str(ln.new_rate.quantize(Decimal("0.01"))),
                "taxable": _money(ln.taxable),
                "gst_rate": f"{ln.gst_rate.normalize():f}",
                "gst": _money(ln.cgst + ln.sgst + ln.igst),
                "note": RETURN_REASONS.get(ret.reason, "") if ret else "",
            }
        )
    charges = [
        {
            "item": c.item.name,
            "taxable": _money(c.amount),
            "gst_rate": f"{c.gst_rate.normalize():f}",
            "gst": _money(c.cgst + c.sgst + c.igst),
        }
        for c in DebitNoteCharge.objects.filter(note=note).select_related("item")
    ]
    return {"lines": lines, "charges": charges}


# Purchase returns --------------------------------------------------------------------


def return_facts(company, start, end, params) -> list[dict]:
    q = PurchaseReturn.objects.filter(
        company=company,
        return_date__gte=start,
        return_date__lte=end,
        status=PurchaseReturn.SUBMITTED,
    )
    q = _filters(q, params)
    rets = list(
        q.select_related("supplier", "receipt", "transporter", "branch").order_by(
            "return_date", "id"
        )
    )
    rows: dict[int, list[PurchaseReturnLine]] = defaultdict(list)
    for ln in PurchaseReturnLine.objects.filter(ret__in=rets).select_related(
        "receipt_line", "item", "unit"
    ):
        rows[ln.ret_id].append(ln)
    notes: dict[int, list] = defaultdict(list)
    drafts: dict[int, int] = {}
    for rid, nid, number, status in (
        DebitNote.objects.filter(lines__return_line__ret__in=rets)
        .exclude(status=DebitNote.CANCELLED)
        .values_list("lines__return_line__ret_id", "id", "number", "status")
        .distinct()
        .order_by("id")
    ):
        if status == DebitNote.SUBMITTED:
            if all(n["id"] != nid for n in notes[rid]):
                notes[rid].append({"id": nid, "number": number})
        else:
            drafts.setdefault(rid, nid)
    today = timezone.localdate()
    out = []
    for r in rets:
        mine = rows.get(r.pk, [])
        names = ", ".join(n["number"] for n in notes.get(r.pk, []))
        state = debit_state(r, mine, names)
        due = ZERO
        for ln in mine:
            if _line_debit(ln) == "due":
                due += (ln.qty - ln.debited_qty) * _unit_value(ln.receipt_line)
        units = {ln.unit.short_name for ln in mine}
        out.append(
            {
                "id": r.pk,
                "number": r.number,
                "date": r.return_date,
                "days": (today - r.return_date).days,
                "supplier_id": r.supplier_id,
                "supplier": r.supplier.name,
                "receipt_id": r.receipt_id,
                "receipt": r.receipt.number,
                "reason": r.reason,
                "reason_name": RETURN_REASONS.get(r.reason, r.reason),
                "items": ", ".join(dict.fromkeys(ln.item.name for ln in mine)),
                "qty": sum((ln.qty for ln in mine), ZERO) if len(units) == 1 else None,
                "unit": next(iter(units)) if len(units) == 1 else "",
                "value": r.value,
                "transporter": r.transporter.name if r.transporter_id else "By Supplier",
                "lr_no": r.lr_no,
                "eway": r.eway_bill_no,
                "debit_state": state["debit_state"],
                "debit_label": state["debit_label"],
                "notes": notes.get(r.pk, []),
                "due": due.quantize(Decimal("0.01")),
                "draft": drafts.get(r.pk),
                "number_text": f"{r.number} {r.lr_no} {r.eway_bill_no}",
                "notes_text": f"{state['debit_label']} {names}",
            }
        )
    return out


RETURN_SEARCHES = {
    "number": ("number_text",),
    "supplier": ("supplier",),
    "receipt": ("receipt", "items"),
    "reason": ("reason_name",),
    "debit": ("notes_text",),
}
RETURN_SORTS = {
    "date": "date",
    "number": "number",
    "supplier": "supplier",
    "receipt": "receipt",
    "reason": "reason_name",
    "value": "value",
    "due": "due",
    "debit": "debit_label",
}


def return_out(x: dict) -> dict:
    return {
        "key": f"return:{x['id']}",
        **{k: x[k] for k in ("id", "number", "date", "days", "supplier_id", "supplier")},
        **{k: x[k] for k in ("receipt_id", "receipt", "reason", "reason_name", "items")},
        "qty": None if x["qty"] is None else _qty(x["qty"]),
        **{k: x[k] for k in ("unit", "transporter", "lr_no", "eway", "debit_state")},
        **{k: x[k] for k in ("debit_label", "notes", "draft")},
        "value": _money(x["value"]),
        "due": _money(x["due"]),
    }


# The whole report --------------------------------------------------------------------


def register_data(company, params) -> dict:
    start, end = _dates(params)
    tab = _choice(params, "tab", TABS, "notes")
    by = _choice(params, "by", GROUPS, "note")
    notes = note_facts(company, start, end, params)
    rets = return_facts(company, start, end, params)
    if tab == "notes":
        rows = _search(notes, params, NOTE_SEARCHES)
        if by != "note":
            rows = _group(rows, by)
        else:
            rows.sort(key=lambda x: (x["date"], x["id"]), reverse=True)
        rows = _sort(rows, params, NOTE_SORTS)
    else:
        rows = _search(rets, params, RETURN_SEARCHES)
        rows.sort(key=lambda x: (x["date"], x["id"]), reverse=True)
        rows = _sort(rows, params, RETURN_SORTS)
    return {"start": start, "end": end, "tab": tab, "by": by, "notes": notes,
            "returns": rets, "rows": rows}  # fmt: skip


def summary(a: dict) -> dict:
    live = [x for x in a["notes"] if x["status"] == DebitNote.SUBMITTED]
    kinds = {
        k: sum(1 for x in live if x["kind"] == k) for k in ("returned", "rate", "cash", "charges")
    }
    due = [r for r in a["returns"] if r["due"] > 0]
    missing = [x for x in live if x["b2"] == "missing"]
    differs = [x for x in live if x["b2"] == "differs"]
    no_number = [x for x in live if not x["supplier_note"]]
    reasons: dict = {}
    suppliers: dict = {}
    for x in live:
        r = reasons.setdefault(x["reason_name"], {"name": x["reason_name"], "notes": 0,
                                                  "taxable": ZERO})  # fmt: skip
        r["notes"] += 1
        r["taxable"] += x["taxable"]
        s = suppliers.setdefault(x["supplier_id"], {"name": x["supplier"], "notes": 0,
                                                    "total": ZERO})  # fmt: skip
        s["notes"] += 1
        s["total"] += x["total"]
    watch = []
    for r in sorted(due, key=lambda r: -r["days"])[:3]:
        what = f"{_qty(r['qty'])} {r['unit']} " if r["qty"] is not None else ""
        watch.append(
            {
                "kind": "due",
                "label": "Not debited",
                "ref_kind": "purchase-returns",
                "ref_id": r["id"],
                "ref": r["number"],
                "text": f"{r['supplier']}: {what}sent back {r['days']} days ago, "
                f"₹{printout.indian(_money(r['due']))} still to debit",
                "return_id": r["id"],
                "draft": r["draft"],
            }
        )
    for x in differs[:3]:
        watch.append(
            {
                "kind": "differs",
                "label": "Amount differs",
                "ref_kind": "debit-notes",
                "ref_id": x["id"],
                "ref": x["number"],
                "text": f"the supplier's credit note in GSTR-2B is "
                f"₹{printout.indian(_money(x['b2_taxable']))}, ours "
                f"₹{printout.indian(_money(x['taxable']))}",
            }
        )
    if no_number:
        watch.append(
            {
                "kind": "number",
                "label": "No supplier note no.",
                "ref_kind": "",
                "ref_id": None,
                "ref": "",
                "text": f"{len(no_number)} note{'s have' if len(no_number) != 1 else ' has'} "
                "no supplier credit note number yet",
            }
        )
    return {
        "notes": len(live),
        "suppliers": len({x["supplier_id"] for x in live}),
        "taxable": _money(sum((x["taxable"] for x in live), ZERO)),
        "gst": _money(sum((x["gst"] for x in live), ZERO)),
        "tds": _money(sum((x["tds"] for x in live), ZERO)),
        "kinds": kinds,
        "returns": len(a["returns"]),
        "due": _money(sum((r["due"] for r in due), ZERO)),
        "due_returns": len(due),
        "oldest": max((r["days"] for r in due), default=0),
        "missing": len(missing),
        "differs": len(differs),
        "by_reason": [
            {"name": r["name"], "notes": r["notes"], "taxable": _money(r["taxable"])}
            for r in sorted(reasons.values(), key=lambda r: -r["taxable"])
        ],
        "by_supplier": [
            {"name": s["name"], "notes": s["notes"], "total": _money(s["total"])}
            for s in sorted(suppliers.values(), key=lambda s: -s["total"])[:10]
        ],
        "watch": watch[:8],
    }


def _totals(a: dict) -> dict:
    rows = a["rows"]
    if a["tab"] == "returns":
        return {"lines": len(rows), "value": _money(sum((r["value"] for r in rows), ZERO)),
                "due": _money(sum((r["due"] for r in rows), ZERO))}  # fmt: skip
    live = [x for x in rows if x.get("status", DebitNote.SUBMITTED) == DebitNote.SUBMITTED]
    return {
        "lines": sum(x.get("notes", 1) for x in live),
        **{k: _money(sum((x[k] for x in live), ZERO)) for k in ("taxable", "gst", "total", "tds")},
    }


def _shape(a: dict):
    if a["tab"] == "returns":
        return return_out
    return note_out if a["by"] == "note" else group_out


class NoteRegisterView(APIView):
    """GET companies/<id>/purchase-returns-debit-notes/?tab=notes|returns&from=&to=
    &kind=all|returned|rate|cash|charges&supplier=&branch=&by=note|supplier|reason|month
    &cancelled=1&page=&sort= and the column searches. ?all=1: every row.
    ?lines=<debit note id>: that note's lines."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        if (n := params.get("lines", "")).isdigit():
            return Response(note_lines(company, int(n)))
        a = register_data(company, params)
        rows, shape = a["rows"], _shape(a)
        head = {
            "company_name": company.name,
            "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
            "suppliers": _suppliers(company),
            "from": a["start"],
            "to": a["end"],
            "tab": a["tab"],
            "by": a["by"],
            "summary": summary(a),
            "totals": _totals(a),
        }
        count = len(rows)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError(
                    {"detail": f"{count:,} rows is too many to print. Narrow the dates."}
                )
            return Response({**head, "count": count, "results": [shape(x) for x in rows]})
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
                "results": [shape(x) for x in rows[(page - 1) * size : page * size]],
            }
        )


def _suppliers(company) -> list[dict]:
    from core.models import Ledger

    ids = set(DebitNote.objects.filter(company=company).values_list("supplier_id", flat=True))
    ids |= set(PurchaseReturn.objects.filter(company=company).values_list("supplier_id", flat=True))
    return [
        {"id": s.pk, "name": s.name} for s in Ledger.objects.filter(pk__in=ids).order_by("name")
    ]


# The print -------------------------------------------------------------------------

KIND_LABELS = {
    "all": "All debit notes",
    "returned": "Goods returned",
    "rate": "Rate charged higher",
    "cash": "Cash discount",
    "charges": "Charges claimed back",
}
BY_NAMES = {"note": "Note", "supplier": "Supplier", "reason": "Reason", "month": "Month"}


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

    a = register_data(company, params)
    rows = a["rows"]
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} rows is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.6
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    title = "DEBIT NOTE REGISTER" if a["tab"] == "notes" else "PURCHASE RETURNS"
    story = [
        _heading(
            kit,
            _letterhead(company),
            title,
            [period, f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}

    def pairs_table(pairs):
        body = [
            [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
            for k, v in pairs
        ]
        t = Table(body, colWidths=[None, 90])
        t.setStyle(
            TableStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 1.2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2),
                ]
            )
        )
        return t

    shown_lines = [f"Dates {period}"]
    if a["tab"] == "notes":
        shown_lines.append(KIND_LABELS[params.get("kind", "all") or "all"])
        shown_lines.append(f"One line per {BY_NAMES[a['by']].lower()}")
        if params.get("cancelled") == "1":
            shown_lines.append("Cancelled notes shown, not counted")
    else:
        shown_lines.append("Submitted purchase returns")
    shown = [kit.p("SHOWN", **cap)] + [kit.p(kit.t(x), size=S.BODY) for x in shown_lines]
    k = s["kinds"]
    totals = [
        kit.p("TOTALS", **cap),
        pairs_table(
            [
                ("Debit notes", str(s["notes"])),
                (
                    "Returns · rate · cash discount · charges",
                    f"{k['returned']} · {k['rate']} · {k['cash']} · {k['charges']}",
                ),
                ("Taxable", printout.indian(s["taxable"])),
                ("GST reversed", printout.indian(s["gst"])),
                ("TDS taken back", printout.indian(s["tds"])),
                ("Returned, not debited", printout.indian(s["due"])),
            ]
        ),
    ]
    reasons = [kit.p("BY KIND AND REASON", **cap)]
    reasons.append(
        pairs_table(
            [(x["name"], printout.indian(x["taxable"])) for x in s["by_reason"][:6]]
            or [("No debit notes", "")]
        )
    )
    third = (width - 20) / 3
    boxes = Table([[shown, "", totals, "", reasons]], colWidths=[third, 10, third, 10, third])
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

    def amt(v) -> str:
        return printout.indian(_money(v)) if v else ""

    if a["tab"] == "returns":
        heads = [("Date", False), ("Return", False), ("Supplier", False), ("Goods Receipt", False)]
        heads += [("Items", False), ("Reason", False), ("Qty", True), ("Value ₹", True)]
        heads += [("Transport", False), ("Debit Note", False), ("Still to Debit ₹", True)]
        body = []
        for r in rows:
            qty = "" if r["qty"] is None else f"{printout.indian(_qty(r['qty']))} {r['unit']}"
            bits = (
                f"LR {r['lr_no']}" if r["lr_no"] else "",
                f"e-way {r['eway']}" if r["eway"] else "",
            )
            transport = " · ".join(x for x in bits if x)
            body.append(
                [
                    cell(_dmy(r["date"])),
                    cell(r["number"]),
                    cell(r["supplier"]),
                    cell(r["receipt"]),
                    cell(r["items"]),
                    cell(r["reason_name"]),
                    cell(qty, right=True),
                    cell(amt(r["value"]), right=True),
                    cell(r["transporter"], transport),
                    cell(r["debit_label"], ", ".join(n["number"] for n in r["notes"])),
                    cell(amt(r["due"]), right=True, ink=RED),
                ]
            )
        n = len(rows)
        total = [kit.cell("Total", bold=True), kit.cell(f"{n} return{'' if n == 1 else 's'}")]
        total += [kit.cell("") for _ in range(5)]
        total.append(kit.cell(amt(sum((r["value"] for r in rows), ZERO)), right=True, bold=True))
        total += [kit.cell(""), kit.cell("")]
        total.append(kit.cell(amt(sum((r["due"] for r in rows), ZERO)), right=True, bold=True))
        body.append(total)
        shares = [0.07, 0.12, 0.12, 0.12, 0.1, 0.09, 0.06, 0.07, 0.07, 0.1]
    elif a["by"] == "note":
        heads = [("Date", False), ("Debit Note", False), ("Supplier · GSTIN", False)]
        heads += [("Against Bill", False), ("Kind · Reason", False), ("Taxable ₹", True)]
        heads += [("GST ₹", True), ("Total ₹", True), ("TDS Back ₹", True), ("GSTR-2B", False)]
        body = []
        for x in rows:
            gone = x["status"] != DebitNote.SUBMITTED
            ink = SUB if gone else INK
            body.append(
                [
                    cell(_dmy(x["date"]), ink=ink),
                    cell(
                        x["number"] + (" (cancelled)" if gone else ""),
                        f"Supplier note {x['supplier_note']}" if x["supplier_note"] else "",
                        ink=ink,
                    ),
                    cell(x["supplier"], x["gstin"], ink=ink),
                    cell(
                        x["invoice"],
                        ", ".join(f"Return {r['number']}" for r in x["returns"]),
                        ink=ink,
                    ),
                    cell(x["kind_name"], x["why"], ink=ink),
                    cell(amt(x["taxable"]), right=True, ink=ink),
                    cell(
                        amt(x["gst"]),
                        "IGST" if x["igst"] else "CGST + SGST" if x["gst"] else "",
                        right=True,
                        ink=ink,
                    ),  # fmt: skip
                    cell(amt(x["total"]), right=True, ink=ink),
                    cell(amt(x["tds"]), right=True, ink=ink),
                    cell(x["b2_label"], ink=RED if x["b2"] in ("differs", "missing") else DEEP),
                ]
            )
        t = _totals(a)
        n = t["lines"]
        total = [kit.cell("Total", bold=True), kit.cell(f"{n} note{'' if n == 1 else 's'}")]
        total += [kit.cell("") for _ in range(3)]
        for key in ("taxable", "gst", "total", "tds"):
            total.append(kit.cell(printout.indian(t[key]), right=True, bold=True))
        total.append(kit.cell(""))
        body.append(total)
        shares = [0.07, 0.12, 0.17, 0.11, 0.13, 0.08, 0.08, 0.08, 0.07]
    else:
        heads = [(BY_NAMES[a["by"]], False), ("Notes", True), ("Taxable ₹", True)]
        heads += [("GST ₹", True), ("Total ₹", True), ("TDS Back ₹", True)]
        body = [
            [
                cell(str(g["name"])),
                cell(str(g["notes"]), right=True),
                cell(amt(g["taxable"]), right=True),
                cell(amt(g["gst"]), right=True),
                cell(amt(g["total"]), right=True),
                cell(amt(g["tds"]), right=True),
            ]
            for g in rows
        ]
        t = _totals(a)
        total = [kit.cell("Total", bold=True), kit.cell(str(t["lines"]), right=True, bold=True)]
        for key in ("taxable", "gst", "total", "tds"):
            total.append(kit.cell(printout.indian(t[key]), right=True, bold=True))
        body.append(total)
        shares = [0.4, 0.08, 0.13, 0.13, 0.13]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    name = "Debit Note Register" if a["tab"] == "notes" else "Purchase Returns"
    return _build(
        story,
        landscape=True,
        footer_text=f"{name} · {company.name} · {period}",
        mark=print_mark.mark(company),
        title=name,
    )


class NoteRegisterPdfView(APIView):
    """GET companies/<id>/purchase-returns-debit-notes/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = register_pdf(company, params)
        stem = printout._slug(
            f"{'debit-notes' if params.get('tab', 'notes') != 'returns' else 'purchase-returns'}"
            f"-{params.get('from', '')}-to-{params.get('to', '')}"
        )
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
