"""Reports › Purchase › Item-wise Purchase Analysis (Sidharth, 2026-12-02, preview
mockups/item-purchase-analysis/1).

What was bought in a period, one line per item (or per item group, brand or HSN):
the net quantity after returns, the average rate (value over quantity) with the
lowest and highest bill rate, the last rate, the value before GST and its share,
set against an earlier period (the one just before, or the same dates a year
back). Supplementary bills (rate revisions) and debit notes for a rate charged
higher change the value, not the quantity; debit notes for goods sent back take
off both. Bills without a GRN count only with "Include Items Not Kept in Stock".

A line is keyed on the item and the unit on the bill, so an item billed in two
units gives two lines. Grouped views add up value; their quantity shows only
when every item in them was billed in one unit.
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

from buying.api import VIEW, _check, _company, _letterhead
from buying.models import (
    DebitNote,
    DebitNoteLine,
    PurchaseInvoice,
    PurchaseInvoiceExpenseLine,
    PurchaseInvoiceLine,
    PurchaseInvoiceRateLine,
)
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import Brand, ItemGroup

ZERO = Decimal("0")
PAISE = Decimal("0.01")
ALL_LIMIT = 5000
WATCH = Decimal("5")  # % a rate may move before the "Watch" box names it
BILL, NOTE, SUPPLEMENTARY = "Bill", "Debit Note", "Supplementary"
GROUPS = {"item", "group", "brand", "hsn"}
COMPARES = {"previous", "last_year", "none"}

_ITEM = [
    "item_id",
    "item__item_number",
    "item__name",
    "item__item_group_id",
    "item__item_group__name",
    "item__brand_id",
    "item__brand__name",
    "item__hsn",
    "unit_id",
    "unit__short_name",
]


def _day(params, name: str) -> datetime.date | None:
    raw = params.get(name, "")
    if not raw:
        return None
    try:
        return datetime.date.fromisoformat(raw)
    except ValueError:
        raise ValidationError({name: ["Give the date as YYYY-MM-DD."]}) from None


def _money(v) -> str:
    return str(Decimal(v).quantize(PAISE))


def _subtree(group_id: int) -> set[int]:
    kids = defaultdict(list)
    for pk, parent in ItemGroup.objects.values_list("id", "parent_id"):
        kids[parent].append(pk)
    out, todo = set(), [group_id]
    while todo:
        g = todo.pop()
        out.add(g)
        todo += kids[g]
    return out


def _filters(params) -> dict:
    """The item, supplier and branch choices, as lookups on a line's own fields."""
    f = {}
    if (g := params.get("group", "")).isdigit():
        f["item__item_group_id__in"] = _subtree(int(g))
    if (b := params.get("brand", "")).isdigit():
        f["item__brand_id"] = int(b)
    return f


def _fact(row: dict, kind: str, doc: str, qty, value, rate) -> dict:
    return {
        "item_id": row["item_id"],
        "code": row["item__item_number"],
        "name": row["item__name"],
        "group_id": row["item__item_group_id"],
        "group": row["item__item_group__name"] or "",
        "brand_id": row["item__brand_id"],
        "brand": row["item__brand__name"] or "",
        "hsn": row["item__hsn"] or "",
        "unit_id": row["unit_id"],
        "unit": row["unit__short_name"] or "",
        "kind": kind,
        "doc_id": row[f"{doc}_id"],
        "number": row[f"{doc}__number"],
        "date": row["day"],
        "supplier_id": row[f"{doc}__supplier_id"],
        "supplier": row[f"{doc}__supplier__name"],
        "ref": row.get(f"{doc}__bill_no") or row.get(f"{doc}__supplier_note_no") or "",
        "qty": qty,
        "value": value,
        "rate": rate,
        "line_id": row["id"],
    }


def facts(company, start, end, params) -> list[dict]:
    """Every item line in the dates: bills (+), supplementary bills (value only),
    debit notes (-), and bills without a GRN when asked."""
    from django.db.models import F

    common = _filters(params)
    branch = params.get("branch", "")
    supplier = params.get("supplier", "")
    out: list[dict] = []

    def bills(model, extra=()):
        q = model.objects.filter(
            invoice__company=company,
            invoice__status=PurchaseInvoice.SUBMITTED,
            invoice__posting_date__gte=start,
            invoice__posting_date__lte=end,
            item__isnull=False,
            **common,
        )
        if branch.isdigit():
            q = q.filter(invoice__branch_id=int(branch))
        if supplier.isdigit():
            q = q.filter(invoice__supplier_id=int(supplier))
        fields = [*_ITEM, "id", "invoice_id", "invoice__number", "invoice__supplier_id"]
        fields += ["invoice__supplier__name", "invoice__bill_no", "qty", "rate", "taxable", *extra]
        return q.annotate(day=F("invoice__posting_date")).values(*fields, "day")

    for r in bills(PurchaseInvoiceLine):
        out.append(_fact(r, BILL, "invoice", r["qty"], r["taxable"], r["rate"]))
    for r in bills(PurchaseInvoiceRateLine):
        out.append(_fact(r, SUPPLEMENTARY, "invoice", ZERO, r["taxable"], None))
    if params.get("expense") == "1":
        for r in bills(PurchaseInvoiceExpenseLine):
            if r["unit_id"] is None:
                r["unit__short_name"] = ""
            out.append(_fact(r, BILL, "invoice", r["qty"], r["taxable"], r["rate"]))
    if params.get("notes", "1") == "1":
        q = DebitNoteLine.objects.filter(
            note__company=company,
            note__status=DebitNote.SUBMITTED,
            note__note_date__gte=start,
            note__note_date__lte=end,
            **common,
        )
        if branch.isdigit():
            q = q.filter(note__branch_id=int(branch))
        if supplier.isdigit():
            q = q.filter(note__supplier_id=int(supplier))
        fields = [*_ITEM, "id", "note_id", "note__number", "note__supplier_id"]
        fields += ["note__supplier__name", "note__supplier_note_no", "note__reason", "qty"]
        fields += ["rate", "taxable"]
        for r in q.annotate(day=F("note__note_date")).values(*fields, "day"):
            returned = r["note__reason"] != "rate"
            qty = -r["qty"] if returned else ZERO
            out.append(_fact(r, NOTE, "note", qty, -r["taxable"], r["rate"]))
    return out


def _key(x: dict, by: str) -> tuple:
    if by == "group":
        return (x["group_id"],)
    if by == "brand":
        return (x["brand_id"],)
    if by == "hsn":
        return (x["hsn"],)
    return (x["item_id"], x["unit_id"])


def _roll(rows: list[dict], by: str) -> dict[tuple, dict]:
    out: dict[tuple, dict] = {}
    for x in rows:
        k = _key(x, by)
        g = out.get(k)
        if g is None:
            g = out[k] = {
                "key": "-".join(str(v) for v in k),
                "item_id": x["item_id"] if by == "item" else None,
                "code": x["code"] if by == "item" else "",
                "name": {"item": x["name"], "group": x["group"], "brand": x["brand"]}.get(
                    by, x["hsn"]
                ),
                "group": x["group"] if by in ("item", "group") else "",
                "unit_id": x["unit_id"],
                "units": set(),
                "items": set(),
                "bills": set(),
                "suppliers": set(),
                "qty": ZERO,
                "returned": ZERO,
                "value": ZERO,
                "low": None,
                "high": None,
                "last": None,
                "rates": [],
            }
        g["units"].add(x["unit"])
        g["items"].add(x["item_id"])
        g["value"] += x["value"]
        g["qty"] += x["qty"]
        if x["kind"] == NOTE and x["qty"]:
            g["returned"] -= x["qty"]
        if x["kind"] == BILL:
            g["bills"].add(x["doc_id"])
            g["suppliers"].add(x["supplier_id"])
            r = x["rate"]
            g["low"] = r if g["low"] is None else min(g["low"], r)
            g["high"] = r if g["high"] is None else max(g["high"], r)
            g["rates"].append(x)
            if g["last"] is None or (x["date"], x["line_id"]) > (
                g["last"]["date"],
                g["last"]["line_id"],
            ):
                g["last"] = x
    for g in out.values():
        one_unit = len(g["units"]) == 1
        g["unit"] = next(iter(g["units"])) if one_unit else ""
        if not one_unit:
            g["qty"] = g["returned"] = None
        g["avg"] = (g["value"] / g["qty"]).quantize(PAISE) if g["qty"] else None
    return out


def _earlier(start: datetime.date, end: datetime.date, how: str):
    if how == "none":
        return None
    if how == "last_year":

        def back(d):
            try:
                return d.replace(year=d.year - 1)
            except ValueError:  # 29 February
                return d.replace(year=d.year - 1, day=28)

        return back(start), back(end)
    days = (end - start).days + 1
    return start - datetime.timedelta(days=days), start - datetime.timedelta(days=1)


def _change(now, then) -> Decimal | None:
    if now is None or not then:
        return None
    return ((now - then) * 100 / then).quantize(Decimal("0.1"))


SEARCHES = {"item": ("code", "name"), "group_text": ("group",), "unit": ("unit",)}
SORTS = {
    "item": "name",
    "group": "group",
    "bills": "bill_count",
    "suppliers": "supplier_count",
    "qty": "qty",
    "avg": "avg",
    "last": "last_rate",
    "value": "value",
    "share": "value",
    "prev_avg": "prev_avg",
    "qty_change": "qty_change",
}


def analysis(company, params, facts_fn=None) -> dict:
    """`facts_fn` gives the lines (default: purchase bills); sales pass their own."""
    facts_fn = facts_fn or facts
    today = timezone.localdate()
    start = _day(params, "from") or today.replace(day=1)
    end = _day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    by = params.get("by", "item") or "item"
    if by not in GROUPS:
        raise ValidationError({"by": [f"Pick one of {', '.join(sorted(GROUPS))}."]})
    how = params.get("compare", "previous") or "previous"
    if how not in COMPARES:
        raise ValidationError({"compare": [f"Pick one of {', '.join(sorted(COMPARES))}."]})
    now = facts_fn(company, start, end, params)
    rolled = _roll(now, by)
    span = _earlier(start, end, how)
    before = _roll(facts_fn(company, *span, params), by) if span else {}
    total = sum((g["value"] for g in rolled.values()), ZERO)
    rows = []
    for k, g in rolled.items():
        p = before.get(k)
        g["prev_avg"] = p["avg"] if p else None
        g["prev_qty"] = p["qty"] if p else None
        g["prev_value"] = p["value"] if p else ZERO
        g["rate_change"] = _change(g["avg"], g["prev_avg"])
        g["qty_change"] = _change(g["qty"], g["prev_qty"])
        g["new"] = bool(span) and not p
        g["share"] = (g["value"] * 100 / total).quantize(Decimal("0.1")) if total else ZERO
        g["bill_count"] = len(g["bills"])
        g["supplier_count"] = len(g["suppliers"])
        g["item_count"] = len(g["items"])
        last = g["last"]
        g["last_rate"] = last["rate"] if last else None
        g["last_date"] = last["date"] if last else None
        g["last_supplier"] = last["supplier"] if last else ""
        rows.append(g)
    prev_total = sum((g["value"] for g in before.values()), ZERO)
    every = list(rows)
    for name, keys in SEARCHES.items():
        for word in paging.words(params.get(name, "")):
            w = word.lower()
            rows = [g for g in rows if any(w in str(g[k] or "").lower() for k in keys)]
    rows.sort(key=lambda g: (-g["value"], str(g["name"]).lower()))
    key = params.get("sort", "")
    if field := SORTS.get(key.removeprefix("-")):

        def value(g):
            v = g[field]
            return v.lower() if isinstance(v, str) else v

        have = [g for g in rows if g[field] not in (None, "")]
        empty = [g for g in rows if g[field] in (None, "")]
        have.sort(key=value, reverse=key.startswith("-"))
        rows = have + empty
    return {
        "start": start,
        "end": end,
        "by": by,
        "span": span,
        "every": every,
        "rows": rows,
        "total": total,
        "prev_total": prev_total,
        "facts": now,
    }


def _label(span) -> str:
    if not span:
        return ""
    a, b = span
    if (
        a.day == 1
        and (b + datetime.timedelta(days=1)).day == 1
        and (a.year, a.month)
        == (
            b.year,
            b.month,
        )
    ):
        return a.strftime("%b %Y")
    return f"{a:%d-%m-%Y} to {b:%d-%m-%Y}"


def summary(a: dict) -> dict:
    every, total, prev_total = a["every"], a["total"], a["prev_total"]
    rated = [g for g in every if g["rate_change"] is not None]
    up = sorted((g for g in rated if g["rate_change"] > 0), key=lambda g: -g["rate_change"])
    down = sorted((g for g in rated if g["rate_change"] < 0), key=lambda g: g["rate_change"])
    top3 = sum(sorted((g["value"] for g in every), reverse=True)[:3], ZERO)
    groups: dict = defaultdict(lambda: {"items": set(), "value": ZERO})
    for x in a["facts"]:
        groups[x["group"]]["items"].add(x["item_id"])
        groups[x["group"]]["value"] += x["value"]
    by_group = [
        {
            "group": k or "No group",
            "items": len(v["items"]),
            "value": _money(v["value"]),
            "share": str((v["value"] * 100 / total).quantize(Decimal("0.1"))) if total else "0",
        }
        for k, v in sorted(groups.items(), key=lambda kv: -kv[1]["value"])
    ]
    watch = []
    for g in every:
        if g["rate_change"] is not None and abs(g["rate_change"]) > WATCH:
            word = "up" if g["rate_change"] > 0 else "down"
            watch.append(
                {
                    "kind": word,
                    "change": str(g["rate_change"]),
                    "name": g["name"],
                    "note": f"{_rate(g['prev_avg'])} in {_label(a['span'])} to {_rate(g['avg'])}",
                }
            )
        elif g["low"] and g["high"] and (g["high"] - g["low"]) * 100 / g["low"] > WATCH:
            spread = ((g["high"] - g["low"]) * 100 / g["low"]).quantize(Decimal("0.1"))
            watch.append(
                {
                    "kind": "spread",
                    "change": str(spread),
                    "name": g["name"],
                    "note": f"bills from {_rate(g['low'])} to {_rate(g['high'])} in these dates",
                }
            )
    watch.sort(key=lambda w: -abs(Decimal(w["change"])))
    single = sum(1 for g in every if g["supplier_count"] == 1)
    return {
        "items": len(every),
        "new": sum(1 for g in every if g["new"]),
        "value": _money(total),
        "prev_value": _money(prev_total),
        "change": str(_change(total, prev_total)) if prev_total else None,
        "compare_label": _label(a["span"]),
        "up": len(up),
        "up_names": [f"{g['name']} +{g['rate_change']}%" for g in up[:2]],
        "down": len(down),
        "down_names": [f"{g['name']} {g['rate_change']}%" for g in down[:2]],
        "top3": str((top3 * 100 / total).quantize(Decimal("1"))) if total else "0",
        "by_group": by_group,
        "watch": watch[:6],
        "single_supplier": single,
    }


def _rate(v) -> str:
    return "" if v is None else printout.indian(_money(v))


def out(g: dict) -> dict:
    def q(v):
        if v is None:
            return None
        t = f"{v:f}"
        return t.rstrip("0").rstrip(".") if "." in t else t

    return {
        "key": g["key"],
        "item_id": g["item_id"],
        "unit_id": g["unit_id"],
        "code": g["code"],
        "name": g["name"],
        "group": g["group"],
        "unit": g["unit"],
        "items": g["item_count"],
        "bills": g["bill_count"],
        "suppliers": g["supplier_count"],
        "qty": q(g["qty"]),
        "returned": q(g["returned"]) if g["returned"] else None,
        "avg": None if g["avg"] is None else _money(g["avg"]),
        "low": None if g["low"] is None else _money(g["low"]),
        "high": None if g["high"] is None else _money(g["high"]),
        "last_rate": None if g["last_rate"] is None else _money(g["last_rate"]),
        "last_date": g["last_date"],
        "last_supplier": g["last_supplier"],
        "value": _money(g["value"]),
        "share": str(g["share"]),
        "prev_avg": None if g["prev_avg"] is None else _money(g["prev_avg"]),
        "rate_change": None if g["rate_change"] is None else str(g["rate_change"]),
        "qty_change": None if g["qty_change"] is None else str(g["qty_change"]),
        "new": g["new"],
    }


def bills_of(a: dict, key: str) -> list[dict]:
    """The bills and debit notes behind one line, newest first."""
    lines = [x for x in a["facts"] if "-".join(str(v) for v in _key(x, a["by"])) == key]
    lines.sort(key=lambda x: (x["date"], x["line_id"]), reverse=True)
    return [
        {
            "kind": x["kind"],
            "id": x["doc_id"],
            "number": x["number"],
            "date": x["date"],
            "supplier": x["supplier"],
            "ref": x["ref"],
            "item": f"{x['code']} {x['name']}",
            "qty": str(x["qty"]),
            "unit": x["unit"],
            "rate": None if x["rate"] is None else _money(x["rate"]),
            "value": _money(x["value"]),
        }
        for x in lines
    ]


def _pickers(company) -> dict:
    from core.models import Ledger

    return {
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
        "groups": [
            {"id": g.pk, "name": g.name}
            for g in ItemGroup.objects.filter(is_active=True).order_by("name")
        ],
        "brands": [
            {"id": b.pk, "name": b.name}
            for b in Brand.objects.filter(is_active=True).order_by("name")
        ],
        "suppliers": [
            {"id": pk, "name": name}
            for pk, name in Ledger.objects.filter(
                company=company, purchase_invoices__status=PurchaseInvoice.SUBMITTED
            )
            .distinct()
            .order_by("name")
            .values_list("id", "name")
        ],
    }


class ItemAnalysisView(APIView):
    """GET companies/<id>/item-purchase-analysis/?from=&to=&compare=previous|last_year|none
    &by=item|group|brand|hsn&group=&brand=&supplier=&branch=&notes=1&expense=1&page=&sort=
    and the searches (item, group, unit). ?all=1: every row. ?lines=<key>: the bills of
    one line."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        from buying.purchase_mis_years import YEARS

        if (how := params.get("compare", "")) in YEARS:
            return _years_response(company, params, YEARS[how])
        a = analysis(company, params)
        if key := params.get("lines", ""):
            return Response({"results": bills_of(a, key)})
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "to": a["end"],
            "summary": summary(a),
            "totals": {"value": _money(sum((g["value"] for g in a["rows"]), ZERO))},
        }
        rows = a["rows"]
        count = len(rows)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError(
                    {"detail": f"{count:,} lines is too many to print. Narrow the dates."}
                )
            return Response({**head, "count": count, "results": [out(g) for g in rows]})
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
                "results": [out(g) for g in rows[(page - 1) * size : page * size]],
            }
        )


def _years_response(company, params, n: int) -> Response:
    from buying import item_analysis_years as iy

    a = iy.years_analysis(company, params, n)
    rows = a["rows"]
    head = {
        "company_name": company.name,
        **_pickers(company),
        "from": a["start"],
        "to": a["end"],
        "summary": None,
        "years": iy.years_summary(a),
        "totals": {
            "values": [
                _money(sum((g["cells"][i]["value"] for g in rows if g["cells"][i]), ZERO))
                for i in range(n)
            ]
        },
    }
    return paging_response(params, head, rows, iy.years_out)


def paging_response(params, head: dict, rows: list, out_one) -> Response:
    count = len(rows)
    if params.get("all") == "1":
        if count > ALL_LIMIT:
            raise ValidationError(
                {"detail": f"{count:,} lines is too many to print. Narrow the dates."}
            )
        return Response({**head, "count": count, "results": [out_one(g) for g in rows]})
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
            "results": [out_one(g) for g in rows[(page - 1) * size : page * size]],
        }
    )


# The print -------------------------------------------------------------------------


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


BY_NAMES = {"item": "Item", "group": "Item Group", "brand": "Brand", "hsn": "HSN"}


def analysis_pdf(company, params) -> bytes:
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

    a = analysis(company, params)
    rows = a["rows"]
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "ITEM-WISE PURCHASE ANALYSIS",
            [period, f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}
    shown_lines = [f"One line per {BY_NAMES[a['by']].lower()}"]
    shown_lines.append(
        f"Compared with {s['compare_label']}" if s["compare_label"] else "No comparison"
    )
    shown_lines.append(
        "Less debit notes" if params.get("notes", "1") == "1" else "Debit notes left out"
    )
    if params.get("expense") == "1":
        shown_lines.append("Items not kept in stock included")
    shown = [kit.p("SHOWN", **cap)] + [kit.p(kit.t(x), size=S.BODY) for x in shown_lines]

    def pairs_table(pairs, last_bold=True):
        body = [
            [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
            for k, v in pairs
        ]
        if last_bold:
            k, v = pairs[-1]
            body[-1] = [
                kit.p(kit.t(k), size=S.GRAND, bold=True, colour=DEEP),
                kit.p(kit.t(v), size=S.GRAND, bold=True, colour=DEEP, align="right"),
            ]
        t = Table(body, colWidths=[None, 90])
        style = [
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 1.2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2),
        ]
        if last_bold:
            style += [
                ("LINEABOVE", (0, -1), (-1, -1), 1.6, colors.HexColor(LEAF)),
                ("TOPPADDING", (0, -1), (-1, -1), S.HEAD_PAD),
            ]
        t.setStyle(TableStyle(style))
        return t

    totals_pairs = [("Lines", str(len(rows))), ("Rates up / down", f"{s['up']} / {s['down']}")]
    if s["compare_label"]:
        change = f" ({'+' if s['change'] and Decimal(s['change']) >= 0 else ''}{s['change']}%)"
        totals_pairs.append(("Earlier value", printout.indian(s["prev_value"])))
        totals_pairs.append(
            ("Value" + (change if s["change"] else ""), printout.indian(s["value"]))
        )
    else:
        totals_pairs.append(("Value before GST", printout.indian(s["value"])))
    totals = [kit.p("TOTALS", **cap), pairs_table(totals_pairs)]
    groups = [kit.p("BY ITEM GROUP", **cap)]
    groups.append(
        pairs_table(
            [
                (g["group"], f"{printout.indian(g['value'])}  {g['share']}%")
                for g in s["by_group"][:6]
            ]
            or [("Nothing in these dates", "")],
            last_bold=False,
        )
    )
    third = (width - 20) / 3
    boxes = Table([[shown, "", totals, "", groups]], colWidths=[third, 10, third, 10, third])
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

    label = BY_NAMES[a["by"]]
    compare = s["compare_label"]
    heads = [(label, False), ("Unit", False), ("Bills", True), ("Net Qty", True)]
    heads += [("Avg Rate ₹", True), ("Last Rate ₹", True), ("Value ₹", True), ("Share", True)]
    if compare:
        heads += [("Earlier Avg ₹", True), ("Qty vs Earlier", True)]

    def cell(main, note="", right=False, ink=INK, note_ink=SUB):
        text = kit.t(main)
        if note:
            text += f'<br/><font size="{S.NOTE}" color="{note_ink}">{kit.t(note)}</font>'
        return kit.p(
            text,
            size=kit.size,
            lead=kit.size * 1.25,
            colour=ink,
            align="right" if right else "left",
        )

    body = []
    for g in rows:
        x = out(g)
        name = f"{x['code']} · {x['name']}" if x["code"] else (x["name"] or "None")
        spread = "" if x["low"] == x["high"] else f"{_rate(g['low'])} – {_rate(g['high'])}"
        qty = "" if x["qty"] is None else printout.indian(x["qty"])
        row = [
            cell(name, x["group"] if a["by"] == "item" else f"{x['items']} items"),
            cell(x["unit"] or "mixed"),
            cell(str(x["bills"]), right=True),
            cell(
                qty, f"returned {x['returned']}" if x["returned"] else "", right=True, note_ink=RED
            ),
            cell(_rate(g["avg"]), spread, right=True),
            cell(_rate(g["last_rate"]), _dmy(g["last_date"]), right=True),
            cell(printout.indian(x["value"]), right=True),
            cell(f"{x['share']}%", right=True),
        ]
        if compare:
            ch = x["rate_change"]
            row.append(
                cell(
                    _rate(g["prev_avg"]) or "—",
                    "" if ch is None else f"{'+' if Decimal(ch) >= 0 else ''}{ch}%",
                    right=True,
                    note_ink=RED if ch and Decimal(ch) > 0 else LEAF,
                )
            )
            qc = x["qty_change"]
            row.append(
                cell(
                    "new"
                    if x["new"]
                    else ("" if qc is None else f"{'+' if Decimal(qc) >= 0 else ''}{qc}%"),
                    right=True,
                )
            )
        body.append(row)
    total = [kit.cell(f"Total: {len(rows)} line{'s' if len(rows) != 1 else ''}", bold=True)]
    total += [kit.cell("")] * 5
    value = sum((g["value"] for g in rows), ZERO)
    total += [kit.cell(printout.indian(_money(value)), right=True, bold=True), kit.cell("")]
    if compare:
        total += [kit.cell(""), kit.cell("")]
    body.append(total)
    shares = [0.27, 0.05, 0.05, 0.1, 0.11, 0.1, 0.11, 0.06]
    if compare:
        shares += [0.09]
    shares.append(1 - sum(shares))
    if not compare:
        shares = shares[:-1]
        shares[0] += 1 - sum(shares)
    story.append(_grid(kit, heads, body, [width * x for x in shares], span=6))
    footer = f"Item-wise Purchase Analysis · {company.name} · {period}"
    return _build(
        story,
        landscape=True,
        footer_text=footer,
        mark=print_mark.mark(company),
        title="Item-wise Purchase Analysis",
    )


class ItemAnalysisPdfView(APIView):
    """GET companies/<id>/item-purchase-analysis/pdf/ with the screen's choices (&download=1)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        from buying.purchase_mis_years import YEARS

        if (how := params.get("compare", "")) in YEARS:
            from buying.item_analysis_years import item_years_pdf

            data = item_years_pdf(company, params, YEARS[how])
        else:
            data = analysis_pdf(company, params)
        stem = printout._slug(
            f"item-purchase-analysis-{params.get('from', '')}-to-{params.get('to', '')}"
        )
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
