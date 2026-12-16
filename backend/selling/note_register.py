"""Reports › Sales › Registers › Sales Returns and Credit Notes (Sidharth,
2026-12-16, preview mockups/sales-returns-credit-notes/1).

Every submitted credit note to customers dated in the period (cancelled ones on
request, shown but never counted), of its three kinds: goods come back (with the
batch, bin and bags they went back into, and their cost), goods not coming back,
and rate difference. Per note: the invoice it is against and that invoice's
salesman, the kind and reason (the invoice's transporter for "Damaged in
transit"), the taxable value, the GST taken back, the total, the goods back at
cost and whether it has its e-invoice (IRN; not needed for B2C customers).

"Returns % of Sales" compares the credit with the taxable value invoiced in the
same dates (same filters), and with the same days a year before. The boxes:
By Kind and Reason, By Customer (with the credit as a share of that customer's
sales) and Watch (customers over 5%, credit notes without IRN, transit damage by
transporter, the same item coming back again). Group By: Note, Customer, Reason,
Item, Salesman or Month. Like the other long lists: 25 rows a page, a search per
column on the server, ?sort=, ?all=1 for Print, PDF and Excel.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q, Sum
from django.http import HttpResponse
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _letterhead
from buying.note_register import _choice, _dates, _qty, _search, _sort
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from selling.api import VIEW, _check, _company
from selling.models import CreditNote, CreditNoteBag, CreditNoteLine, SalesInvoice
from selling.register import B2C, _kind_of, _salesmen

ZERO = Decimal("0")
HUNDRED = Decimal("100")
ALL_LIMIT = 5000
HIGH_SHARE = Decimal("5")  # a customer's credits above this % of their sales go on Watch
KINDS = {"all", CreditNote.GOODS_BACK, CreditNote.GOODS_KEPT, CreditNote.RATE}
REASONS = dict(CreditNote.REASONS)
KIND_NAMES = {
    CreditNote.GOODS_BACK: "Goods come back",
    CreditNote.GOODS_KEPT: "Goods not coming back",
    CreditNote.RATE: "Rate Difference",
}
GROUPS = {"note", "customer", "reason", "item", "salesman", "month"}
BY_NAMES = {
    "note": "Note",
    "customer": "Customer",
    "reason": "Reason",
    "item": "Item",
    "salesman": "Salesman",
    "month": "Month",
}
MONEY = ("taxable", "gst", "total", "cost")
IRN_LABELS = {"ok": "IRN ✓", "missing": "No IRN", "": "not needed"}


def _money(v) -> str:
    return str((v or ZERO).quantize(Decimal("0.01")))


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def _year_before(d: datetime.date) -> datetime.date:
    try:
        return d.replace(year=d.year - 1)
    except ValueError:  # 29 February
        return d.replace(year=d.year - 1, day=28)


def _filtered(q, params):
    """Branch (Bill From, else despatch), customer and salesman: for notes and for
    the invoices they are compared with."""
    if (b := params.get("branch", "")).isdigit():
        q = q.filter(Q(bill_from_id=int(b)) | Q(bill_from__isnull=True, branch_id=int(b)))
    if (c := params.get("customer", "")).isdigit():
        q = q.filter(customer_id=int(c))
    if s := params.get("salesman", ""):
        found = SalesInvoice.objects.filter(delivery_notes__order__salesman_id=s)
        if not s.isdigit():
            return q.none()
        field = "invoice_id__in" if q.model is CreditNote else "pk__in"
        q = q.filter(**{field: found.values("pk")})
    return q


def _sales(company, start, end, params) -> tuple[Decimal, dict[int, Decimal]]:
    """Taxable invoiced in the dates: in all and per customer."""
    q = SalesInvoice.objects.filter(
        company=company,
        status=SalesInvoice.SUBMITTED,
        invoice_date__gte=start,
        invoice_date__lte=end,
    )
    q = _filtered(q, params)
    per = {
        c: t or ZERO
        for c, t in q.values("customer_id")
        .annotate(t=Sum("taxable_total"))
        .values_list("customer_id", "t")
    }
    return sum(per.values(), ZERO), per


def note_facts(company, start, end, params) -> list[dict]:
    q = CreditNote.objects.filter(company=company, note_date__gte=start, note_date__lte=end)
    statuses = [CreditNote.SUBMITTED]
    if params.get("cancelled") == "1":
        statuses.append(CreditNote.CANCELLED)
    q = _filtered(q.filter(status__in=statuses), params)
    kind = _choice(params, "kind", KINDS, "all")
    if kind != "all":
        q = q.filter(kind=kind)
    if reason := params.get("reason", ""):
        if reason not in REASONS:
            raise ValidationError({"reason": ["Pick a reason from the list."]})
        q = q.filter(reason=reason)
    notes = list(
        q.select_related("customer", "customer__party", "invoice", "invoice__transporter").order_by(
            "note_date", "id"
        )
    )
    salesmen = _salesmen({n.invoice_id for n in notes})
    items: dict[int, list] = defaultdict(list)
    for ln in CreditNoteLine.objects.filter(note__in=notes).select_related("item", "unit"):
        items[ln.note_id].append(ln)
    out = []
    for n in notes:
        party = n.customer.party if n.customer.party_id else None
        gst_type = party.gst_type if party else None
        b2c = _kind_of(gst_type) == B2C
        irn = "" if b2c else ("ok" if n.irn else "missing")
        kind_name = KIND_NAMES.get(n.kind, n.kind)
        reason_name = REASONS.get(n.reason, n.reason)
        transporter = ""
        if n.reason == "damaged" and n.invoice.transporter_id:
            transporter = n.invoice.transporter.name
        gst = n.cgst_total + n.sgst_total + n.igst_total
        mine = items.get(n.pk, [])
        units = {ln.unit.short_name for ln in mine if ln.qty}
        back_qty = None
        if n.kind == CreditNote.GOODS_BACK and len(units) == 1:
            back_qty = sum((ln.qty for ln in mine), ZERO)
        salesman = salesmen.get(n.invoice_id, "")
        out.append(
            {
                "id": n.pk,
                "number": n.number,
                "date": n.note_date,
                "status": n.status,
                "customer_id": n.customer_id,
                "customer": n.customer.name,
                "gstin": party.gstin if party else "",
                "customer_ref": n.customer_ref,
                "invoice_id": n.invoice_id,
                "invoice": n.invoice.number,
                "invoice_date": n.invoice.invoice_date,
                "salesman": salesman,
                "kind": n.kind,
                "kind_name": kind_name,
                "reason": n.reason,
                "reason_name": reason_name,
                "transporter": transporter,
                "group_reason": f"{kind_name}: {reason_name}",
                "taxable": n.taxable_total,
                "cgst": n.cgst_total,
                "sgst": n.sgst_total,
                "igst": n.igst_total,
                "gst": gst,
                "total": n.total,
                "cost": n.cost_total if n.kind == CreditNote.GOODS_BACK else ZERO,
                "back_qty": back_qty,
                "back_unit": next(iter(units)) if back_qty is not None else "",
                "irn": irn,
                "irn_label": IRN_LABELS[irn],
                "lines": mine,
                "month": n.note_date.replace(day=1),
                "number_text": f"{n.number} {n.customer_ref}",
                "customer_text": f"{n.customer.name} {party.gstin if party else ''}",
                "invoice_text": f"{n.invoice.number} {salesman}",
                "kind_text": f"{kind_name} {reason_name} {transporter}",
            }
        )
    return out


SEARCHES = {
    "number": ("number_text",),
    "customer": ("customer_text",),
    "invoice": ("invoice_text",),
    "kind": ("kind_text",),
    "irn": ("irn_label",),
}
SORTS = {
    "date": "date",
    "number": "number",
    "customer": "customer",
    "invoice": "invoice",
    "kind": "group_reason",
    "taxable": "taxable",
    "gst": "gst",
    "total": "total",
    "cost": "cost",
    "irn": "irn_label",
    "name": "name",
    "notes": "notes",
}


def _group(rows: list[dict], by: str) -> list[dict]:
    out: dict = {}

    def add(key, name, x, taxable, gst, cost, qty=None, unit=""):
        g = out.get(key)
        if g is None:
            g = out[key] = {
                "key": f"{by}:{key}",
                "name": name,
                "sort": key,
                "ids": set(),
                "taxable": ZERO,
                "gst": ZERO,
                "total": ZERO,
                "cost": ZERO,
                "qty": ZERO,
                "units": set(),
            }
        g["ids"].add(x["id"])
        g["taxable"] += taxable
        g["gst"] += gst
        g["total"] += taxable + gst if by == "item" else x["total"]
        g["cost"] += cost
        if qty is not None:
            g["qty"] += qty
            g["units"].add(unit)

    for x in rows:
        if x["status"] != CreditNote.SUBMITTED:
            continue
        if by == "item":
            for ln in x["lines"]:
                gst = ln.cgst + ln.sgst + ln.igst
                cost = ln.cost if x["kind"] == CreditNote.GOODS_BACK else ZERO
                qty = ln.qty if x["kind"] != CreditNote.RATE else None
                name = f"{ln.item.item_number} {ln.item.name}".strip()
                add(ln.item_id, name, x, ln.taxable, gst, cost, qty, ln.unit.short_name)
            continue
        if by == "customer":
            key, name = x["customer_id"], x["customer"]
        elif by == "reason":
            key = name = x["group_reason"]
        elif by == "salesman":
            key = name = x["salesman"] or "No salesman"
        else:
            key, name = x["month"], x["month"].strftime("%B %Y")
        add(key, name, x, x["taxable"], x["gst"], x["cost"])
    groups = list(out.values())
    for g in groups:
        g["notes"] = len(g["ids"])
        one = len(g["units"]) == 1
        g["qty_text"] = f"{_qty(g['qty'])} {next(iter(g['units']))}" if one and g["qty"] else ""
    if by == "month":
        groups.sort(key=lambda g: g["sort"])
    else:
        groups.sort(key=lambda g: (-g["total"], str(g["name"]).lower()))
    return groups


def note_out(x: dict) -> dict:
    keep = ("id", "number", "date", "status", "customer_id", "customer", "gstin")
    keep += ("customer_ref", "invoice_id", "invoice", "invoice_date", "salesman", "kind")
    keep += ("kind_name", "reason", "reason_name", "transporter", "irn", "irn_label")
    return {
        "key": f"note:{x['id']}",
        **{k: x[k] for k in keep},
        **{k: _money(x[k]) for k in ("taxable", "cgst", "sgst", "igst", "gst", "total", "cost")},
        "back_qty": None if x["back_qty"] is None else _qty(x["back_qty"]),
        "back_unit": x["back_unit"],
    }


def group_out(g: dict) -> dict:
    return {
        "key": g["key"],
        "name": g["name"],
        "notes": g["notes"],
        "qty": g["qty_text"],
        **{k: _money(g[k]) for k in MONEY},
    }


def note_lines(company, note_id: int) -> list[dict]:
    """A note's lines, with the batch, bin and bags its goods went back into."""
    note = CreditNote.objects.filter(pk=note_id, company=company).first()
    if note is None:
        return []
    bags: dict[int, list[str]] = defaultdict(list)
    for line_id, number in CreditNoteBag.objects.filter(line__note=note).values_list(
        "line_id", "package__number"
    ):
        bags[line_id].append(number)
    back = note.kind == CreditNote.GOODS_BACK
    out = []
    for ln in note.lines.select_related("item", "unit", "batch", "location"):
        out.append(
            {
                "item_id": ln.item_id,
                "code": ln.item.item_number,
                "item": ln.item.name,
                "batch_id": ln.batch_id,
                "batch": ln.batch.number if ln.batch_id else "",
                "bin": ln.location.name if back and ln.location_id else "",
                "qty": _qty(ln.qty),
                "unit": ln.unit.short_name,
                "rate": str(ln.rate.quantize(Decimal("0.01"))),
                "new_rate": None
                if ln.new_rate is None
                else str(ln.new_rate.quantize(Decimal("0.01"))),
                "taxable": _money(ln.taxable),
                "gst_rate": f"{ln.gst_rate.normalize():f}",
                "gst": _money(ln.cgst + ln.sgst + ln.igst),
                "cost": _money(ln.cost) if back else "",
                "bags": bags.get(ln.pk, []),
            }
        )
    return out


# The whole report --------------------------------------------------------------------


def register_data(company, params) -> dict:
    start, end = _dates(params)
    by = _choice(params, "by", GROUPS, "note")
    notes = note_facts(company, start, end, params)
    rows = _search(notes, params, SEARCHES)
    if by != "note":
        rows = _group(rows, by)
    else:
        rows.sort(key=lambda x: (x["date"], x["id"]), reverse=True)
    rows = _sort(rows, params, SORTS)
    return {"start": start, "end": end, "by": by, "notes": notes, "rows": rows}


def _share(part: Decimal, whole: Decimal) -> str | None:
    if not whole:
        return None
    return str((part * HUNDRED / whole).quantize(Decimal("0.01")))


def summary(company, a: dict, params) -> dict:
    live = [x for x in a["notes"] if x["status"] == CreditNote.SUBMITTED]
    taxable = sum((x["taxable"] for x in live), ZERO)
    sold, per_customer = _sales(company, a["start"], a["end"], params)
    sold_before, _ = _sales(company, _year_before(a["start"]), _year_before(a["end"]), params)
    kinds = {k: sum(1 for x in live if x["kind"] == k) for k in KIND_NAMES}
    units = {x["back_unit"] for x in live if x["back_qty"] is not None}
    back = [x for x in live if x["kind"] == CreditNote.GOODS_BACK]
    back_qty = None
    if len(units) == 1 and all(x["back_qty"] is not None for x in back):
        qty = sum((x["back_qty"] for x in back), ZERO)
        back_qty = f"{_qty(qty)} {next(iter(units))}"

    reasons: dict = {}
    customers: dict = {}
    for x in live:
        r = reasons.setdefault(x["group_reason"], {"name": x["group_reason"], "notes": 0,
                                                    "taxable": ZERO})  # fmt: skip
        r["notes"] += 1
        r["taxable"] += x["taxable"]
        c = customers.setdefault(x["customer_id"], {"id": x["customer_id"],
                                                    "name": x["customer"], "notes": 0,
                                                    "taxable": ZERO, "total": ZERO})  # fmt: skip
        c["notes"] += 1
        c["taxable"] += x["taxable"]
        c["total"] += x["total"]
    for c in customers.values():
        c["share"] = _share(c["taxable"], per_customer.get(c["id"], ZERO))

    watch = []
    for c in sorted(customers.values(), key=lambda c: -c["taxable"]):
        if c["share"] is not None and Decimal(c["share"]) > HIGH_SHARE:
            watch.append(
                {
                    "kind": "high",
                    "label": "High returns",
                    "ref_kind": "",
                    "ref_id": None,
                    "ref": c["name"],
                    "text": f"credits are {Decimal(c['share']):.1f}% of their sales "
                    f"in these dates (over {HIGH_SHARE:.0f}%)",
                }
            )
    for x in [x for x in live if x["irn"] == "missing"][:3]:
        watch.append(
            {
                "kind": "irn",
                "label": "No IRN",
                "ref_kind": "credit-notes",
                "ref_id": x["id"],
                "ref": x["number"],
                "text": f"{x['customer']}: a registered customer's credit note needs its "
                "e-invoice before GSTR-1",
            }
        )
    damaged: dict[str, int] = defaultdict(int)
    for x in live:
        if x["reason"] == "damaged":
            damaged[x["transporter"] or "By Customer"] += 1
    for name, n in sorted(damaged.items(), key=lambda t: -t[1]):
        if n >= 2 and name != "By Customer":
            watch.append(
                {
                    "kind": "transit",
                    "label": "Transit damage",
                    "ref_kind": "",
                    "ref_id": None,
                    "ref": "",
                    "text": f'{n} "Damaged in transit" notes went with {name}: think of a '
                    "claim on the transporter or insurer",
                }
            )
    seen: dict[int, dict] = {}
    for x in live:
        if x["kind"] == CreditNote.RATE:
            continue
        for item_id in {ln.item_id for ln in x["lines"]}:
            ln = next(ln for ln in x["lines"] if ln.item_id == item_id)
            s = seen.setdefault(item_id, {"name": f"{ln.item.item_number} {ln.item.name}",
                                          "notes": set(), "customers": set()})  # fmt: skip
            s["notes"].add(x["id"])
            s["customers"].add(x["customer_id"])
    for s in sorted(seen.values(), key=lambda s: -len(s["notes"])):
        if len(s["notes"]) >= 3:
            n, c = len(s["notes"]), len(s["customers"])
            watch.append(
                {
                    "kind": "item",
                    "label": "Same item",
                    "ref_kind": "",
                    "ref_id": None,
                    "ref": s["name"],
                    "text": f"came back {n} times from {c} customer{'' if c == 1 else 's'}",
                }
            )
    taxable_before = sum(_earlier(company, a, params), ZERO)
    return {
        "notes": len(live),
        "customers": len(customers),
        "taxable": _money(taxable),
        "gst": _money(sum((x["gst"] for x in live), ZERO)),
        "total": _money(sum((x["total"] for x in live), ZERO)),
        "cost": _money(sum((x["cost"] for x in live), ZERO)),
        "back_qty": back_qty,
        "kinds": kinds,
        "sold": _money(sold),
        "share": _share(taxable, sold),
        "share_before": _share(taxable_before, sold_before),
        "no_irn": sum(1 for x in live if x["irn"] == "missing"),
        "by_reason": [
            {"name": r["name"], "notes": r["notes"], "taxable": _money(r["taxable"])}
            for r in sorted(reasons.values(), key=lambda r: -r["taxable"])
        ],
        "by_customer": [
            {
                "name": c["name"],
                "notes": c["notes"],
                "total": _money(c["total"]),
                "share": c["share"],
            }
            for c in sorted(customers.values(), key=lambda c: -c["total"])[:10]
        ],
        "watch": watch[:8],
    }


def _earlier(company, a: dict, params):
    """The taxable of last year's credit notes in the same days (same filters)."""
    q = CreditNote.objects.filter(
        company=company,
        status=CreditNote.SUBMITTED,
        note_date__gte=_year_before(a["start"]),
        note_date__lte=_year_before(a["end"]),
    )
    q = _filtered(q, params)
    if (kind := params.get("kind", "all") or "all") != "all":
        q = q.filter(kind=kind)
    if reason := params.get("reason", ""):
        q = q.filter(reason=reason)
    return q.values_list("taxable_total", flat=True)


def _totals(a: dict) -> dict:
    rows = a["rows"]
    if a["by"] == "note":
        live = [x for x in rows if x["status"] == CreditNote.SUBMITTED]
        count = len(live)
    else:
        live = rows
        count = len({i for g in rows for i in g["ids"]})
    return {"lines": count, **{k: _money(sum((x[k] for x in live), ZERO)) for k in MONEY}}


def _customers(company) -> list[dict]:
    from core.models import Ledger

    ids = set(CreditNote.objects.filter(company=company).values_list("customer_id", flat=True))
    return [
        {"id": s.pk, "name": s.name} for s in Ledger.objects.filter(pk__in=ids).order_by("name")
    ]


def _salesman_list() -> list[dict]:
    from core.models import SalesPerson

    rows = SalesPerson.objects.filter(is_salesman=True).order_by("name", "pk")
    return [{"id": p.pk, "name": p.name} for p in rows]


class SalesNoteRegisterView(APIView):
    """GET companies/<id>/sales-returns-credit-notes/?from=&to=&kind=all|goods_back|
    goods_kept|rate&reason=&customer=&salesman=&branch=&by=note|customer|reason|item|
    salesman|month&cancelled=1&page=&sort= and the column searches. ?all=1: every row.
    ?lines=<credit note id>: that note's lines."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        if (n := params.get("lines", "")).isdigit():
            return Response({"lines": note_lines(company, int(n))})
        a = register_data(company, params)
        rows = a["rows"]
        shape = note_out if a["by"] == "note" else group_out
        head = {
            "company_name": company.name,
            "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
            "customers": _customers(company),
            "salesmen": _salesman_list(),
            "reasons": [{"id": k, "name": v} for k, v in CreditNote.REASONS],
            "from": a["start"],
            "to": a["end"],
            "by": a["by"],
            "summary": summary(company, a, params),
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


# The print -------------------------------------------------------------------------

KIND_LABELS = {"all": "All credit notes", **KIND_NAMES}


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
    s = summary(company, a, params)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.6
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "SALES RETURNS AND CREDIT NOTES",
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

    shown_lines = [f"Dates {period}", KIND_LABELS[params.get("kind", "all") or "all"]]
    if reason := params.get("reason", ""):
        shown_lines.append(REASONS.get(reason, reason))
    shown_lines.append(f"One line per {BY_NAMES[a['by']].lower()}")
    if params.get("cancelled") == "1":
        shown_lines.append("Cancelled notes shown, not counted")
    shown = [kit.p("SHOWN", **cap)] + [kit.p(kit.t(x), size=S.BODY) for x in shown_lines]
    k = s["kinds"]
    share = f"{s['share']}%" if s["share"] is not None else "–"
    totals = [
        kit.p("TOTALS", **cap),
        pairs_table(
            [
                ("Credit notes", str(s["notes"])),
                (
                    "Back · not back · rate",
                    f"{k[CreditNote.GOODS_BACK]} · {k[CreditNote.GOODS_KEPT]} · "
                    f"{k[CreditNote.RATE]}",
                ),
                ("Taxable", printout.indian(s["taxable"])),
                ("GST taken back", printout.indian(s["gst"])),
                ("Goods back at cost", printout.indian(s["cost"])),
                ("Returns % of sales", share),
            ]
        ),
    ]
    reasons = [kit.p("BY KIND AND REASON", **cap)]
    reasons.append(
        pairs_table(
            [(x["name"], printout.indian(x["taxable"])) for x in s["by_reason"][:6]]
            or [("No credit notes", "")]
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

    t = _totals(a)
    if a["by"] == "note":
        heads = [("Date", False), ("Credit Note", False), ("Customer · GSTIN", False)]
        heads += [("Against Invoice", False), ("Kind · Reason", False), ("Taxable ₹", True)]
        heads += [("GST ₹", True), ("Total ₹", True), ("Goods Back at Cost ₹", True)]
        heads += [("E-invoice", False)]
        body = []
        for x in rows:
            gone = x["status"] != CreditNote.SUBMITTED
            ink = SUB if gone else INK
            why = x["reason_name"] + (f" · {x['transporter']}" if x["transporter"] else "")
            gst_kind = "IGST" if x["igst"] else "CGST + SGST" if x["gst"] else ""
            body.append(
                [
                    cell(_dmy(x["date"]), ink=ink),
                    cell(x["number"] + gone * " (cancelled)", x["customer_ref"], ink=ink),
                    cell(x["customer"], x["gstin"], ink=ink),
                    cell(
                        x["invoice"],
                        " · ".join(b for b in (_dmy(x["invoice_date"]), x["salesman"]) if b),
                        ink=ink,
                    ),
                    cell(x["kind_name"], why, ink=ink),
                    cell(amt(x["taxable"]), right=True, ink=ink),
                    cell(amt(x["gst"]), gst_kind, right=True, ink=ink),
                    cell(amt(x["total"]), right=True, ink=ink),
                    cell(amt(x["cost"]), right=True, ink=ink),
                    cell(x["irn_label"], ink=RED if x["irn"] == "missing" else DEEP),
                ]
            )
        n = t["lines"]
        total = [kit.cell("Total", bold=True), kit.cell(f"{n} note{'' if n == 1 else 's'}")]
        total += [kit.cell("") for _ in range(3)]
        for key in MONEY:
            total.append(kit.cell(printout.indian(t[key]), right=True, bold=True))
        total.append(kit.cell(""))
        body.append(total)
        shares = [0.07, 0.12, 0.16, 0.12, 0.15, 0.08, 0.08, 0.08, 0.08]
    else:
        heads = [(BY_NAMES[a["by"]], False), ("Notes", True)]
        if a["by"] == "item":
            heads.append(("Qty", True))
        heads += [("Taxable ₹", True), ("GST ₹", True), ("Total ₹", True)]
        heads += [("Goods Back at Cost ₹", True)]
        body = []
        for g in rows:
            line = [cell(str(g["name"])), cell(str(g["notes"]), right=True)]
            if a["by"] == "item":
                line.append(cell(g["qty_text"], right=True))
            line += [cell(amt(g[k]), right=True) for k in MONEY]
            body.append(line)
        total = [kit.cell("Total", bold=True), kit.cell(str(t["lines"]), right=True, bold=True)]
        if a["by"] == "item":
            total.append(kit.cell(""))
        for key in MONEY:
            total.append(kit.cell(printout.indian(t[key]), right=True, bold=True))
        body.append(total)
        shares = [0.36, 0.08] + ([0.1] if a["by"] == "item" else []) + [0.12, 0.1, 0.12]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    name = "Sales Returns and Credit Notes"
    return _build(
        story,
        landscape=True,
        footer_text=f"{name} · {company.name} · {period}",
        mark=print_mark.mark(company),
        title=name,
    )


class SalesNoteRegisterPdfView(APIView):
    """GET companies/<id>/sales-returns-credit-notes/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = register_pdf(company, params)
        stem = printout._slug(f"credit-notes-{params.get('from', '')}-to-{params.get('to', '')}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
