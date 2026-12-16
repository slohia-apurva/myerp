"""Reports › Sales › Orders and Despatch › Order, Delivery and Bill Match (Sidharth,
2026-12-16, preview mockups/order-delivery-bill-match/1; fold-out lines under the
main column headings). The purchase side's Order, Receipt and Bill Match, for sales.

One row per line of a submitted delivery note dated in the period (Bill and Hold and
Goods Stay in Place notes too): what was ordered, sent and billed, and any gap.

* Billed = the quantity on submitted sales invoices made from that note line.
* Gap = sent − billed; its value at the note line's rate (taxable ÷ qty).
* Rate differs: an invoice line's rate is not the order line's rate; its value is
  (invoice rate − order rate) × the quantity billed.
* Match, in this order: "Not billed" (nothing billed), "Billed less", "Billed more",
  "Rate differs", "Short sent" (the note sent less than picked, with its "Why Not
  Sent"), "Matched".
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.api import _letterhead
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import Ledger
from selling.api import VIEW, _check, _company
from selling.models import (
    DeliveryNote,
    DeliveryNoteLine,
    PickListLine,
    SalesInvoice,
    SalesInvoiceLine,
)

ZERO = Decimal("0")
CENT = Decimal("0.005")
OLD_DAYS = 7
NOT_BILLED, LESS, MORE = "not_billed", "billed_less", "billed_more"
RATE, SHORT, MATCHED = "rate_differs", "short_sent", "matched"
MATCHES = {
    NOT_BILLED: "Not billed",
    LESS: "Billed less",
    MORE: "Billed more",
    RATE: "Rate differs",
    SHORT: "Short sent",
    MATCHED: "Matched",
}
SHOWS = ("gaps", "all")
SEARCHES = {
    "number": ["number", "date_text"],
    "customer_text": ["customer"],
    "item_text": ["code", "item"],
    "match_text": ["match_label"],
    "order_text": ["order"],
}
SORTS = {
    "number": "date",
    "customer": "customer",
    "item": "item",
    "ordered": "ordered",
    "delivered": "delivered",
    "billed": "billed",
    "gap": "gap",
    "gap_value": "gap_value",
    "match": "match_label",
    "order": "order",
}
_money = ia._money
_dmy = ia._dmy


def _qty(v) -> str:
    t = f"{Decimal(v).quantize(Decimal('0.001')):f}"
    return t.rstrip("0").rstrip(".") if "." in t else t


def _count(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def _lines(company, start, end, params):
    q = DeliveryNoteLine.objects.filter(
        note__company=company,
        note__status=DeliveryNote.SUBMITTED,
        note__note_date__gte=start,
        note__note_date__lte=end,
    )
    if (b := params.get("branch", "")).isdigit():
        q = q.filter(note__branch_id=int(b))
    if (c := params.get("customer", "")).isdigit():
        q = q.filter(note__customer_id=int(c))
    return q.select_related(
        "note__customer", "order_line__order", "order_line__unit", "item", "unit"
    )


def facts(company, start, end, params, today) -> list[dict]:
    lines = list(
        _lines(company, start, end, params).order_by(
            "note__note_date", "note__number", "position", "pk"
        )
    )
    ids = [ln.pk for ln in lines]
    billed: dict[int, Decimal] = defaultdict(lambda: ZERO)
    invoices: dict[int, list] = defaultdict(list)
    for nl, inv, number, qty, rate in (
        SalesInvoiceLine.objects.filter(
            note_line_id__in=ids, invoice__status=SalesInvoice.SUBMITTED
        )
        .order_by("invoice__invoice_date", "invoice_id")
        .values_list("note_line_id", "invoice_id", "invoice__number", "qty", "rate")
    ):
        billed[nl] += qty
        invoices[nl].append((inv, number, qty, rate))
    notes = {ln.note_id for ln in lines}
    drafts = {}
    for inv, note in (
        SalesInvoice.objects.filter(status=SalesInvoice.DRAFT, delivery_notes__in=notes)
        .order_by("pk")
        .values_list("pk", "delivery_notes")
    ):
        drafts.setdefault(note, inv)
    rows = []
    for ln in lines:
        n = ln.note
        ol = ln.order_line
        sent = ln.qty
        done = billed[ln.pk]
        each = ln.taxable / ln.qty if ln.qty else ZERO
        gap = sent - done
        rate_gap = ZERO
        for _inv, _number, qty, rate in invoices[ln.pk]:
            if abs(rate - ol.rate) >= CENT:
                rate_gap += (rate - ol.rate) * qty
        if done <= 0:
            match = NOT_BILLED
        elif gap > 0:
            match = LESS
        elif gap < 0:
            match = MORE
        elif rate_gap:
            match = RATE
        elif ln.short_reason:
            match = SHORT
        else:
            match = MATCHED
        last = invoices[ln.pk][-1] if invoices[ln.pk] else None
        rows.append(
            {
                "key": str(ln.pk),
                "id": ln.pk,
                "note_id": n.pk,
                "number": n.number,
                "date": n.note_date,
                "date_text": _dmy(n.note_date),
                "age": (today - n.note_date).days,
                "customer": n.customer.name,
                "customer_id": n.customer_id,
                "order_id": ol.order_id,
                "order": ol.order.number,
                "item_id": ln.item_id,
                "code": ln.item.item_number,
                "item": ln.item.name,
                "unit": ln.unit.short_name or ln.unit.name,
                "ordered": ol.qty,
                "delivered": sent,
                "billed": done,
                "gap": gap,
                "gap_value": gap * each,
                "rate_gap": rate_gap,
                "order_rate": ol.rate,
                "match": match,
                "match_label": MATCHES[match],
                "why": ln.short_reason or "",
                "invoice": last[0] if last else None,
                "invoice_number": last[1] if last else "",
                "draft": drafts.get(n.pk),
            }
        )
    return rows


def report_data(company, params) -> dict:
    today = timezone.localdate()
    start = ia._day(params, "from") or today.replace(day=1)
    end = ia._day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    show = params.get("show", "gaps") or "gaps"
    if show not in SHOWS:
        raise ValidationError({"show": ["Pick gaps or all."]})
    every = facts(company, start, end, params, today)
    rows = every if show == "all" else [x for x in every if x["match"] != MATCHED]
    if (m := params.get("match", "")) in MATCHES:
        rows = [x for x in rows if x["match"] == m]
    for field, keys in SEARCHES.items():
        for word in paging.words(params.get(field, "")):
            w = word.lower()
            rows = [x for x in rows if any(w in str(x[k] or "").lower() for k in keys)]
    sort = params.get("sort", "")
    if f := SORTS.get(sort.removeprefix("-")):

        def value(x):
            v = x[f]
            return v.lower() if isinstance(v, str) else v

        have = [x for x in rows if x[f] not in (None, "")]
        empty = [x for x in rows if x[f] in (None, "")]
        have.sort(key=value, reverse=sort.startswith("-"))
        rows = have + empty
    return {"start": start, "end": end, "every": every, "rows": rows}


def summary(a: dict) -> dict:
    every = a["every"]

    def of(m):
        return [x for x in every if x["match"] == m]

    not_billed, less = of(NOT_BILLED), of(LESS)
    rate_all = [x for x in every if x["rate_gap"]]
    by_customer: dict[int, dict] = {}
    for x in every:
        if x["match"] == MATCHED:
            continue
        c = by_customer.setdefault(
            x["customer_id"],
            {
                "id": x["customer_id"],
                "name": x["customer"],
                "lines": 0,
                "not_billed": ZERO,
                "less": ZERO,
            },
        )
        c["lines"] += 1
        if x["match"] == NOT_BILLED:
            c["not_billed"] += x["gap_value"]
        elif x["match"] == LESS:
            c["less"] += x["gap_value"]
    customers = sorted(
        by_customer.values(), key=lambda c: (-(c["not_billed"] + c["less"]), c["name"])
    )
    watch = []
    old = [x for x in not_billed if x["age"] > OLD_DAYS]
    if old:
        notes = {x["note_id"] for x in old}
        value = sum((x["gap_value"] for x in old), ZERO)
        watch.append(
            {
                "kind": "old",
                "label": "Old",
                "note": f"{_count(len(notes), 'delivery note')} over {OLD_DAYS} days not billed "
                f"(₹{printout.indian(_money(value))})",
            }
        )
    if rate_all:
        watch.append(
            {
                "kind": "rate",
                "label": "Rate differs",
                "note": f"{_count(len(rate_all), 'invoice line')} billed at a rate other "
                "than the order's",
            }
        )
    if less:
        watch.append(
            {
                "kind": "less",
                "label": "Billed less",
                "note": f"{_count(len({x['invoice'] for x in less}), 'invoice')} billed less "
                "than delivered",
            }
        )
    if more := of(MORE):
        watch.append(
            {
                "kind": "more",
                "label": "Billed more",
                "note": f"{_count(len(more), 'line')} billed more than delivered",
            }
        )
    return {
        "lines": len(every),
        "matched": len(of(MATCHED)),
        "not_billed": len(not_billed),
        "not_billed_value": _money(sum((x["gap_value"] for x in not_billed), ZERO)),
        "less": len(less),
        "less_value": _money(sum((x["gap_value"] for x in less), ZERO)),
        "rate": len(rate_all),
        "rate_value": _money(sum((x["rate_gap"] for x in rate_all), ZERO)),
        "short": sum(1 for x in every if x["why"]),
        "by_customer": [
            {**c, "not_billed": _money(c["not_billed"]), "less": _money(c["less"])}
            for c in customers[:15]
        ],
        "watch": watch,
    }


def out(x: dict) -> dict:
    gap = x["gap"]
    return {
        "key": x["key"],
        "id": x["id"],
        "note_id": x["note_id"],
        "number": x["number"],
        "date": x["date"],
        "customer": x["customer"],
        "order_id": x["order_id"],
        "order": x["order"],
        "item_id": x["item_id"],
        "code": x["code"],
        "item": x["item"],
        "unit": x["unit"],
        "ordered": _qty(x["ordered"]),
        "delivered": _qty(x["delivered"]),
        "billed": _qty(x["billed"]),
        "gap": _qty(gap) if gap else "",
        "gap_value": _money(x["gap_value"])
        if gap
        else (_money(x["rate_gap"]) if x["rate_gap"] else ""),
        "match": x["match"],
        "match_label": x["match_label"],
        "why": x["why"],
        "invoice": x["invoice"],
        "invoice_number": x["invoice_number"],
        "draft": x["draft"],
    }


def trail_of(company, key: str) -> list[dict]:
    """The order, pick lists, the note and the invoices of one delivery note line."""
    if not key.isdigit():
        return []
    ln = (
        DeliveryNoteLine.objects.filter(pk=int(key), note__company=company)
        .select_related("note__pick_list", "order_line__order", "order_line__unit", "unit")
        .first()
    )
    if ln is None:
        return []
    ol = ln.order_line
    o = ol.order
    unit = ln.unit.short_name or ln.unit.name
    rows = [
        {
            "kind": "order",
            "page": "sales-orders",
            "id": o.pk,
            "number": o.number,
            "date": o.order_date,
            "what": "Sales Order",
            "qty": _qty(ol.qty),
            "unit": ol.unit.short_name or ol.unit.name,
            "rate": _money(ol.rate),
        }
    ]
    pl = ln.note.pick_list
    if pl is not None:
        from selling.picking import factor

        held = sum(
            (
                q
                for q in PickListLine.objects.filter(pick_list=pl, order_line=ol).values_list(
                    "qty", flat=True
                )
            ),
            ZERO,
        )
        rows.append(
            {
                "kind": "pick",
                "page": "pick-lists",
                "id": pl.pk,
                "number": pl.number or "Draft",
                "date": timezone.localdate(pl.submitted_at) if pl.submitted_at else None,
                "what": "Pick List",
                "qty": _qty(held / factor(ol)),
                "unit": unit,
                "rate": None,
            }
        )
    rows.append(
        {
            "kind": "note",
            "page": "delivery-notes",
            "id": ln.note_id,
            "number": ln.note.number,
            "date": ln.note.note_date,
            "what": "Delivery Note"
            + (f" · Why Not Sent: {ln.short_reason}" if ln.short_reason else ""),
            "qty": _qty(ln.qty),
            "unit": unit,
            "rate": _money(ln.rate),
        }
    )
    for i in (
        SalesInvoiceLine.objects.filter(note_line=ln)
        .exclude(invoice__status=SalesInvoice.CANCELLED)
        .select_related("invoice")
        .order_by("invoice__invoice_date", "pk")
    ):
        rows.append(
            {
                "kind": "invoice",
                "page": "sales-invoices",
                "id": i.invoice_id,
                "number": i.invoice.number or "Draft",
                "date": i.invoice.invoice_date,
                "what": "Sales Invoice"
                + ("" if i.invoice.status == SalesInvoice.SUBMITTED else " (draft)"),
                "qty": _qty(i.qty),
                "unit": unit,
                "rate": _money(i.rate),
            }
        )
    return rows


def _pickers(company) -> dict:
    return {
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
        "customers": [
            {"id": pk, "name": n}
            for pk, n in Ledger.objects.filter(
                company=company, delivery_notes__status=DeliveryNote.SUBMITTED
            )
            .values_list("pk", "name")
            .distinct()
            .order_by("name")
        ],
    }


class DeliveryMatchView(APIView):
    """GET companies/<id>/order-delivery-bill-match/?from=&to=&show=gaps|all&customer=
    &branch=&match=&page=&sort= and the searches. ?all=1: every line. ?trail=<delivery
    note line id>: its order, pick list, note and invoices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        if key := params.get("trail", ""):
            return Response({"results": trail_of(company, key)})
        a = report_data(company, params)
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "to": a["end"],
            "summary": summary(a),
            "totals": {
                "gap_value": _money(sum((x["gap_value"] for x in a["rows"] if x["gap"] > 0), ZERO)),
            },
        }
        return ia.paging_response(params, head, a["rows"], out)


# The print -------------------------------------------------------------------------


def match_pdf(company, params) -> bytes:
    from reportlab.platypus import Spacer

    from buying.payables_pdf import INK, RED, SUB, _build, _grid, _heading, _Kit, _width

    a = report_data(company, params)
    rows = a["rows"]
    if len(rows) > ia.ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    period = f"Delivery notes {_dmy(a['start'])} to {_dmy(a['end'])}"
    show = "Gaps only" if (params.get("show", "gaps") or "gaps") == "gaps" else "All lines"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "ORDER, DELIVERY AND BILL MATCH",
            [period, f"Show: {show}", f"Not billed ₹{printout.indian(s['not_billed_value'])}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]

    def cell(main, note="", right=False, ink=INK):
        text = kit.t(main)
        if note:
            text += f'<br/><font size="{S.NOTE}" color="{SUB}">{kit.t(note)}</font>'
        align = "right" if right else "left"
        return kit.p(text, size=kit.size, lead=kit.size * 1.25, colour=ink, align=align)

    heads = [
        ("Delivery Note · Date", False),
        ("Customer", False),
        ("Order", False),
        ("Item", False),
    ]
    heads += [("Ordered", True), ("Delivered", True), ("Billed", True), ("Gap", True)]
    heads += [("Gap Value ₹", True), ("Match", False)]
    body = []
    for x in rows:
        o = out(x)
        bad = x["match"] in (NOT_BILLED, LESS, MORE, RATE)
        body.append(
            [
                cell(o["number"], _dmy(o["date"])),
                cell(o["customer"]),
                cell(o["order"]),
                cell(f"{o['code']} {o['item']}".strip()),
                cell(o["ordered"], right=True),
                cell(f"{o['delivered']} {o['unit']}", right=True),
                cell(o["billed"], right=True),
                cell(o["gap"], right=True, ink=RED if bad else INK),
                cell(
                    printout.indian(o["gap_value"]) if o["gap_value"] else "",
                    right=True,
                    ink=RED if bad else INK,
                ),
                cell(o["match_label"], o["why"] and f"Why Not Sent: {o['why']}"),
            ]
        )
    body.append([kit.cell(f"Total: {_count(len(rows), 'line')}", bold=True)] + [kit.cell("")] * 9)
    shares = [0.12, 0.14, 0.11, 0.19, 0.07, 0.08, 0.07, 0.06, 0.08]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    return _build(
        story,
        landscape=True,
        footer_text=f"Order, Delivery and Bill Match · {company.name} · {period}",
        mark=print_mark.mark(company),
        title="Order, Delivery and Bill Match",
    )


class DeliveryMatchPdfView(APIView):
    """GET companies/<id>/order-delivery-bill-match/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        pdf = match_pdf(company, params)
        stem = printout._slug(
            f"order-delivery-bill-match-{params.get('from', '')}-to-{params.get('to', '')}"
        )
        response = HttpResponse(pdf, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
