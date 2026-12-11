"""Reports › Purchase › Supplier-wise Purchase Summary (Sidharth, 2026-12-02, preview
mockups/supplier-purchase-summary/1).

What was bought from each supplier in a period: bills, items, taxable value,
GST, debit notes, net purchases and share, set against an earlier period, the
TDS deducted, and what the supplier is still owed today (from Accounts
Payable, whatever the bills' dates) with the overdue part.

One line per supplier ledger; "Same PAN as One Supplier" joins the ledgers
whose parties share a PAN. With an item group picked, the figures come from the
bill lines of that group only (TDS is then left blank, as it is worked out per
bill, not per line).
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import F, Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.api import VIEW, _check, _company, _letterhead
from buying.models import (
    DebitNote,
    DebitNoteLine,
    PurchaseInvoice,
    PurchaseInvoiceExpenseLine,
    PurchaseInvoiceLine,
    PurchaseInvoiceRateLine,
)
from buying.payables import open_bills
from core import india, paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import ItemGroup, Ledger

ZERO = Decimal("0")
ALL_LIMIT = 5000
ONE_SUPPLIER = Decimal("30")  # % of the value one supplier may hold before "Watch" names it
_money = ia._money
_day = ia._day


def _bills(company, start, end, params):
    q = PurchaseInvoice.objects.filter(
        company=company,
        status=PurchaseInvoice.SUBMITTED,
        posting_date__gte=start,
        posting_date__lte=end,
    )
    if (b := params.get("branch", "")).isdigit():
        q = q.filter(branch_id=int(b))
    if params.get("direct", "1") != "1":
        q = q.exclude(kind=PurchaseInvoice.DIRECT)
    if (s := params.get("state", "")) and s in india.STATES:
        q = q.filter(supplier__party__state_code=s)
    return q


def _notes(company, start, end, params):
    q = DebitNote.objects.filter(
        company=company, status=DebitNote.SUBMITTED, note_date__gte=start, note_date__lte=end
    )
    if (b := params.get("branch", "")).isdigit():
        q = q.filter(branch_id=int(b))
    if params.get("direct", "1") != "1":
        q = q.exclude(invoice__kind=PurchaseInvoice.DIRECT)
    if (s := params.get("state", "")) and s in india.STATES:
        q = q.filter(supplier__party__state_code=s)
    return q


def figures(company, start, end, params) -> dict[int, dict]:
    """Per supplier ledger: bills, items, taxable, GST, debit notes, TDS, last bill."""
    out: dict[int, dict] = defaultdict(
        lambda: {
            "bills": set(),
            "items": set(),
            "taxable": ZERO,
            "gst": ZERO,
            "notes": ZERO,
            "tds": ZERO,
            "last": None,
        }
    )
    bills = _bills(company, start, end, params)
    group = params.get("group", "")
    within = ia._subtree(int(group)) if group.isdigit() else None
    gst = F("cgst") + F("sgst") + F("igst")
    for model in (PurchaseInvoiceLine, PurchaseInvoiceRateLine, PurchaseInvoiceExpenseLine):
        lines = model.objects.filter(invoice__in=bills)
        if within is not None:
            lines = lines.filter(item__item_group_id__in=within)
        for r in lines.values("invoice__supplier_id", "invoice_id", "item_id").annotate(
            taxable=Sum("taxable"), gst=Sum(gst)
        ):
            f = out[r["invoice__supplier_id"]]
            if r["item_id"]:
                f["items"].add(r["item_id"])
            if within is not None:
                f["bills"].add(r["invoice_id"])
                f["taxable"] += r["taxable"]
                f["gst"] += r["gst"]
    if within is None:
        for inv in bills.values(
            "id", "supplier_id", "posting_date", "taxable_total", "cgst_total", "sgst_total",
            "igst_total", "tds_total",
        ):  # fmt: skip
            f = out[inv["supplier_id"]]
            f["bills"].add(inv["id"])
            f["taxable"] += inv["taxable_total"]
            f["gst"] += inv["cgst_total"] + inv["sgst_total"] + inv["igst_total"]
            f["tds"] += inv["tds_total"]
    for inv, pk, day in bills.values_list("id", "supplier_id", "posting_date"):
        if pk in out and inv in out[pk]["bills"]:
            out[pk]["last"] = max(out[pk]["last"] or day, day)
    if params.get("notes", "1") == "1":
        notes = _notes(company, start, end, params)
        if within is None:
            for pk, taxable, tds in notes.values_list("supplier_id", "taxable_total", "tds_total"):
                out[pk]["notes"] += taxable
                out[pk]["tds"] -= tds
        else:
            lines = DebitNoteLine.objects.filter(
                note__in=notes, item__item_group_id__in=within
            ).values("note__supplier_id")
            for r in lines.annotate(taxable=Sum("taxable")):
                out[r["note__supplier_id"]]["notes"] += r["taxable"]
    return dict(out)


def _key(ledger: Ledger, same_pan: bool) -> str:
    from buying.tds import pan_of

    if same_pan and (pan := pan_of(ledger)):
        return f"pan:{pan}"
    return f"ledger:{ledger.pk}"


def _roll(company, figs: dict[int, dict], same_pan: bool) -> dict[str, dict]:
    ledgers = Ledger.objects.filter(pk__in=figs).select_related("party").order_by("name")
    out: dict[str, dict] = {}
    for led in ledgers:
        f = figs[led.pk]
        if not f["bills"] and not f["notes"]:
            continue
        k = _key(led, same_pan)
        party = led.party
        g = out.get(k)
        if g is None:
            g = out[k] = {
                "key": k,
                "ids": [],
                "names": [],
                "gstin": (party.gstin if party else "") or "",
                "pan": (party.pan if party else "") or "",
                "state_code": (party.state_code if party else "") or "",
                "bills": set(),
                "items": set(),
                "taxable": ZERO,
                "gst": ZERO,
                "notes": ZERO,
                "tds": ZERO,
                "last": None,
            }
        g["ids"].append(led.pk)
        g["names"].append(led.name)
        if not g["gstin"] and party and party.gstin:
            g["gstin"] = party.gstin
        g["bills"] |= f["bills"]
        g["items"] |= f["items"]
        for n in ("taxable", "gst", "notes", "tds"):
            g[n] += f[n]
        if f["last"]:
            g["last"] = max(g["last"] or f["last"], f["last"])
    for g in out.values():
        g["net"] = g["taxable"] - g["notes"]
        g["name"] = g["names"][0] + (
            f" + {len(g['names']) - 1} more" if len(g["names"]) > 1 else ""
        )
        g["state"] = india.STATES.get(g["state_code"], "")
    return out


def _owed(company, params) -> dict[int, tuple[Decimal, Decimal]]:
    branch = params.get("branch", "")
    bills = open_bills(
        company, timezone.localdate(), branch=int(branch) if branch.isdigit() else None
    )
    out: dict[int, list] = defaultdict(lambda: [ZERO, ZERO])
    for b in bills:
        out[b.supplier.pk][0] += b.balance
        if b.balance > 0:
            out[b.supplier.pk][1] += b.overdue
    return {k: (v[0], v[1]) for k, v in out.items()}


SEARCHES = {"supplier": ("name", "gstin", "state", "pan"), "last": ("last_text",)}
SORTS = {
    "supplier": "name",
    "bills": "bill_count",
    "items": "item_count",
    "taxable": "taxable",
    "gst": "gst",
    "notes": "notes",
    "net": "net",
    "share": "net",
    "earlier": "prev_net",
    "tds": "tds",
    "owed": "owed",
    "last": "last",
}


def summary_data(company, params) -> dict:
    today = timezone.localdate()
    start = _day(params, "from") or today.replace(day=1)
    end = _day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    how = params.get("compare", "previous") or "previous"
    if how not in ia.COMPARES:
        raise ValidationError({"compare": [f"Pick one of {', '.join(sorted(ia.COMPARES))}."]})
    same_pan = params.get("same_pan") == "1"
    rolled = _roll(company, figures(company, start, end, params), same_pan)
    span = ia._earlier(start, end, how)
    before = _roll(company, figures(company, *span, params), same_pan) if span else {}
    owed = _owed(company, params)
    total = sum((g["net"] for g in rolled.values()), ZERO)
    rows = []
    for k, g in rolled.items():
        p = before.get(k)
        g["prev_net"] = p["net"] if p else None
        g["change"] = ia._change(g["net"], g["prev_net"])
        g["new"] = bool(span) and not p
        g["share"] = (g["net"] * 100 / total).quantize(Decimal("0.1")) if total else ZERO
        g["bill_count"] = len(g["bills"])
        g["item_count"] = len(g["items"])
        g["owed"] = sum((owed.get(i, (ZERO, ZERO))[0] for i in g["ids"]), ZERO)
        g["overdue"] = sum((owed.get(i, (ZERO, ZERO))[1] for i in g["ids"]), ZERO)
        g["last_text"] = g["last"].strftime("%d-%m-%Y") if g["last"] else ""
        rows.append(g)
    dropped = [p for k, p in before.items() if k not in rolled]
    every = list(rows)
    for name, keys in SEARCHES.items():
        for word in paging.words(params.get(name, "")):
            w = word.lower()
            rows = [g for g in rows if any(w in str(g[k] or "").lower() for k in keys)]
    rows.sort(key=lambda g: (-g["net"], g["name"].lower()))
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
        "span": span,
        "every": every,
        "rows": rows,
        "total": total,
        "prev_total": sum((g["net"] for g in before.values()), ZERO),
        "dropped": dropped,
        "home": company.state_code,
    }


def summary(a: dict) -> dict:
    every, total = a["every"], a["total"]
    ranked = sorted(every, key=lambda g: -g["net"])
    top5 = sum((g["net"] for g in ranked[:5]), ZERO)
    states: dict = defaultdict(lambda: {"suppliers": 0, "net": ZERO})
    for g in every:
        s = states[g["state_code"]]
        s["suppliers"] += 1
        s["net"] += g["net"]
    by_state = [
        {
            "state": india.STATES.get(code, "") or "No state",
            "home": code == a["home"],
            "suppliers": s["suppliers"],
            "net": _money(s["net"]),
            "share": str((s["net"] * 100 / total).quantize(Decimal("0.1"))) if total else "0",
        }
        for code, s in sorted(states.items(), key=lambda kv: -kv[1]["net"])
    ]
    watch = []
    for g in ranked:
        if total and g["share"] > ONE_SUPPLIER:
            watch.append(
                {
                    "kind": "big",
                    "label": f"One supplier {g['share']}%",
                    "name": g["name"],
                    "note": "a large share of the buying in these dates from one supplier",
                }
            )
    for g in sorted(every, key=lambda g: -g["overdue"]):
        if g["overdue"] > 0:
            watch.append(
                {
                    "kind": "overdue",
                    "label": "Overdue",
                    "name": g["name"],
                    "note": f"₹{printout.indian(_money(g['overdue']))} past its due date",
                }
            )
    for g in every:
        if not g["gstin"]:
            watch.append(
                {
                    "kind": "unregistered",
                    "label": "Unregistered",
                    "name": g["name"],
                    "note": "no GSTIN: no input GST; reverse charge if it applies",
                }
            )
    if a["dropped"]:
        names = ", ".join(p["name"] for p in a["dropped"][:3])
        more = f" and {len(a['dropped']) - 3} more" if len(a["dropped"]) > 3 else ""
        watch.append(
            {
                "kind": "dropped",
                "label": "Not bought",
                "name": f"{len(a['dropped'])} from {ia._label(a['span'])}",
                "note": f"{names}{more}: nothing in these dates",
            }
        )
    overdue = [g for g in every if g["overdue"] > 0]
    big = ranked[0] if ranked else None
    return {
        "suppliers": len(every),
        "new": sum(1 for g in every if g["new"]),
        "unregistered": sum(1 for g in every if not g["gstin"]),
        "net": _money(total),
        "notes": _money(sum((g["notes"] for g in every), ZERO)),
        "taxable": _money(sum((g["taxable"] for g in every), ZERO)),
        "gst": _money(sum((g["gst"] for g in every), ZERO)),
        "tds": _money(sum((g["tds"] for g in every), ZERO)),
        "prev_net": _money(a["prev_total"]),
        "change": str(ia._change(total, a["prev_total"])) if a["prev_total"] else None,
        "compare_label": ia._label(a["span"]),
        "top5": str((top5 * 100 / total).quantize(Decimal("1"))) if total else "0",
        "top_name": big["name"] if big else "",
        "top_share": str(big["share"]) if big else "0",
        "owed": _money(sum((g["owed"] for g in every), ZERO)),
        "overdue": _money(sum((g["overdue"] for g in every), ZERO)),
        "overdue_suppliers": len(overdue),
        "bills": sum(g["bill_count"] for g in every),
        "by_state": by_state,
        "watch": watch[:8],
    }


def out(g: dict, grouped: bool) -> dict:
    return {
        "key": g["key"],
        "ledger_id": g["ids"][0],
        "ids": g["ids"],
        "name": g["name"],
        "names": g["names"],
        "gstin": g["gstin"],
        "state": g["state"],
        "bills": g["bill_count"],
        "items": g["item_count"],
        "taxable": _money(g["taxable"]),
        "gst": _money(g["gst"]),
        "notes": _money(-g["notes"]),
        "net": _money(g["net"]),
        "share": str(g["share"]),
        "prev_net": None if g["prev_net"] is None else _money(g["prev_net"]),
        "change": None if g["change"] is None else str(g["change"]),
        "new": g["new"],
        "tds": None if grouped else _money(g["tds"]),
        "owed": _money(g["owed"]),
        "overdue": _money(g["overdue"]),
        "last": g["last"],
    }


def items_of(company, a: dict, key: str, params) -> list[dict]:
    """The items bought from one line's supplier(s), biggest value first."""
    g = next((x for x in a["every"] if x["key"] == key), None)
    if g is None:
        return []
    asked = {
        "notes": params.get("notes", "1"),
        "expense": "1" if params.get("direct", "1") == "1" else "0",
        "branch": params.get("branch", ""),
        "group": params.get("group", ""),
    }
    lines = []
    for pk in g["ids"]:
        lines += ia.facts(company, a["start"], a["end"], {**asked, "supplier": str(pk)})
    rolled = ia._roll(lines, "item")
    total = sum((x["value"] for x in rolled.values()), ZERO)
    rows = sorted(rolled.values(), key=lambda x: -x["value"])
    return [
        {
            "item_id": x["item_id"],
            "code": x["code"],
            "name": x["name"],
            "bills": len(x["bills"]),
            "qty": None if x["qty"] is None else f"{x['qty']:f}",
            "unit": x["unit"],
            "avg": None if x["avg"] is None else _money(x["avg"]),
            "value": _money(x["value"]),
            "share": str((x["value"] * 100 / total).quantize(Decimal("0.1"))) if total else "0",
        }
        for x in rows
    ]


def _pickers(company) -> dict:
    states = (
        Ledger.objects.filter(company=company, purchase_invoices__status=PurchaseInvoice.SUBMITTED)
        .exclude(party__state_code="")
        .values_list("party__state_code", flat=True)
        .distinct()
    )
    return {
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
        "groups": [
            {"id": g.pk, "name": g.name}
            for g in ItemGroup.objects.filter(is_active=True).order_by("name")
        ],
        "states": sorted(
            ({"id": c, "name": india.STATES[c]} for c in set(states) if c in india.STATES),
            key=lambda s: s["name"],
        ),
    }


class SupplierSummaryView(APIView):
    """GET companies/<id>/supplier-purchase-summary/?from=&to=&compare=previous|last_year|none
    &group=&state=&branch=&notes=1&direct=1&same_pan=1&page=&sort= and the searches
    (supplier, last). ?all=1: every row. ?items=<key>: the items of one line."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        from buying.purchase_mis_years import YEARS

        if (how := params.get("compare", "")) in YEARS:
            return _years_response(company, params, YEARS[how])
        a = summary_data(company, params)
        if key := params.get("items", ""):
            return Response({"results": items_of(company, a, key, params)})
        grouped = params.get("group", "").isdigit()
        rows = a["rows"]
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "to": a["end"],
            "summary": summary(a),
            "tds_shown": not grouped,
            "totals": {
                "bills": sum(g["bill_count"] for g in rows),
                "taxable": _money(sum((g["taxable"] for g in rows), ZERO)),
                "gst": _money(sum((g["gst"] for g in rows), ZERO)),
                "notes": _money(-sum((g["notes"] for g in rows), ZERO)),
                "net": _money(sum((g["net"] for g in rows), ZERO)),
                "prev_net": _money(sum((g["prev_net"] or ZERO for g in rows), ZERO)),
                "tds": _money(sum((g["tds"] for g in rows), ZERO)),
                "owed": _money(sum((g["owed"] for g in rows), ZERO)),
            },
        }
        count = len(rows)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError(
                    {"detail": f"{count:,} lines is too many to print. Narrow the dates."}
                )
            return Response({**head, "count": count, "results": [out(g, grouped) for g in rows]})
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
                "results": [out(g, grouped) for g in rows[(page - 1) * size : page * size]],
            }
        )


def _years_response(company, params, n: int) -> Response:
    from buying import supplier_summary_years as sy

    a = sy.years_data(company, params, n)
    if key := params.get("detail", ""):
        return Response({"results": sy.detail(company, a, key, params)})
    rows = a["rows"]
    head = {
        "company_name": company.name,
        **_pickers(company),
        "from": a["start"],
        "to": a["end"],
        "summary": None,
        "years": sy.years_summary(a),
        "totals": {
            "values": [
                _money(sum((g["cells"][i]["net"] for g in rows if g["cells"][i]), ZERO))
                for i in range(n)
            ]
        },
    }
    return ia.paging_response(params, head, rows, sy.years_out)


# The print -------------------------------------------------------------------------


def summary_pdf(company, params) -> bytes:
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

    a = summary_data(company, params)
    rows = a["rows"]
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(a)
    grouped = params.get("group", "").isdigit()
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.6
    width = _width(True)
    period = f"{ia._dmy(a['start'])} to {ia._dmy(a['end'])}"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "SUPPLIER-WISE PURCHASE SUMMARY",
            [period, f"Printed {ia._dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}
    shown_lines = [
        f"Compared with {s['compare_label']}" if s["compare_label"] else "No comparison",
        "Less debit notes" if params.get("notes", "1") == "1" else "Debit notes left out",
        "Bills without GRN included"
        if params.get("direct", "1") == "1"
        else "Bills without GRN left out",
    ]
    if params.get("same_pan") == "1":
        shown_lines.append("Ledgers of one PAN joined")
    if grouped:
        shown_lines.append("One item group only")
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

    pairs = [
        ("Suppliers", str(s["suppliers"])),
        ("Taxable", printout.indian(s["taxable"])),
        ("Debit notes", printout.indian(_money(-Decimal(s["notes"])))),
    ]
    if s["compare_label"]:
        pairs.append(("Earlier", printout.indian(s["prev_net"])))
    change = f" ({'+' if Decimal(s['change']) >= 0 else ''}{s['change']}%)" if s["change"] else ""
    pairs.append((f"Net purchases{change}", printout.indian(s["net"])))
    totals = [kit.p("TOTALS", **cap), pairs_table(pairs)]
    states = [kit.p("BY STATE", **cap)]
    states.append(
        pairs_table(
            [(x["state"], f"{printout.indian(x['net'])}  {x['share']}%") for x in s["by_state"][:6]]
            or [("Nothing in these dates", "")],
            last_bold=False,
        )
    )
    third = (width - 20) / 3
    boxes = Table([[shown, "", totals, "", states]], colWidths=[third, 10, third, 10, third])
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

    compare = bool(s["compare_label"])
    heads = [("Supplier · GSTIN · State", False), ("Bills", True), ("Taxable ₹", True)]
    heads += [("GST ₹", True), ("Debit Notes ₹", True), ("Net Purchases ₹", True), ("Share", True)]
    if compare:
        heads.append(("Earlier ₹", True))
    if not grouped:
        heads.append(("TDS ₹", True))
    heads += [("Still Owed ₹", True), ("Last Bill", False)]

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

    def amt(v) -> str:
        return printout.indian(_money(v)) if v else ""

    body = []
    for g in rows:
        sub = " · ".join(x for x in (g["gstin"] or "Unregistered", g["state"]) if x)
        row = [
            cell(g["name"], sub),
            cell(str(g["bill_count"]), right=True),
            cell(amt(g["taxable"]), right=True),
            cell(amt(g["gst"]), right=True),
            cell(amt(-g["notes"]), right=True, ink=RED),
            cell(printout.indian(_money(g["net"])), right=True),
            cell(f"{g['share']}%", right=True),
        ]
        if compare:
            ch = g["change"]
            row.append(
                cell(
                    "—" if g["prev_net"] is None else printout.indian(_money(g["prev_net"])),
                    "new" if g["new"] else ("" if ch is None else f"{'+' if ch >= 0 else ''}{ch}%"),
                    right=True,
                )
            )
        if not grouped:
            row.append(cell(amt(g["tds"]), right=True))
        row += [
            cell(
                amt(g["owed"]),
                f"overdue {amt(g['overdue'])}" if g["overdue"] > 0 else "",
                right=True,
                note_ink=RED,
            ),
            cell(ia._dmy(g["last"])),
        ]
        body.append(row)
    n = len(rows)
    total = [kit.cell(f"Total: {n} supplier{'s' if n != 1 else ''}", bold=True)]
    total += [kit.cell(str(sum(g["bill_count"] for g in rows)), right=True, bold=True)]
    for v in (
        sum((g["taxable"] for g in rows), ZERO),
        sum((g["gst"] for g in rows), ZERO),
        -sum((g["notes"] for g in rows), ZERO),
        sum((g["net"] for g in rows), ZERO),
    ):
        total.append(kit.cell(printout.indian(_money(v)), right=True, bold=True))
    total.append(kit.cell(""))
    if compare:
        prev = sum((g["prev_net"] or ZERO for g in rows), ZERO)
        total.append(kit.cell(printout.indian(_money(prev)), right=True, bold=True))
    if not grouped:
        tds = sum((g["tds"] for g in rows), ZERO)
        total.append(kit.cell(printout.indian(_money(tds)), right=True, bold=True))
    owed = sum((g["owed"] for g in rows), ZERO)
    total += [kit.cell(printout.indian(_money(owed)), right=True, bold=True), kit.cell("")]
    body.append(total)
    shares = [0.23, 0.05, 0.1, 0.08, 0.08, 0.1, 0.05]
    if compare:
        shares.append(0.09)
    if not grouped:
        shares.append(0.07)
    shares.append(0.09)
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    footer = f"Supplier-wise Purchase Summary · {company.name} · {period}"
    return _build(
        story,
        landscape=True,
        footer_text=footer,
        mark=print_mark.mark(company),
        title="Supplier-wise Purchase Summary",
    )


class SupplierSummaryPdfView(APIView):
    """GET companies/<id>/supplier-purchase-summary/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        from buying.purchase_mis_years import YEARS

        if (how := params.get("compare", "")) in YEARS:
            from buying.supplier_summary_years import supplier_years_pdf

            data = supplier_years_pdf(company, params, YEARS[how])
        else:
            data = summary_pdf(company, params)
        stem = printout._slug(
            f"supplier-purchase-summary-{params.get('from', '')}-to-{params.get('to', '')}"
        )
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
