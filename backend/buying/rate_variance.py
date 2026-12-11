"""Reports › Purchase › Rate Variance (Sidharth, 2026-12-05, preview
mockups/rate-variance/1).

Each billed line against a goods receipt, its bill rate set against the rate
agreed on the purchase order line (or, when asked, the last rate paid for the
item): what the difference cost, how much of it rate debit notes ("Rate charged
higher") have taken back, and what is still to recover. Bills without a goods
receipt have no order rate and are left out.

Variance = (bill rate - order rate) x billed qty, in rupees before GST, plus any
supplementary bill raising that line. "Still to Recover" is the part above the
order rate that no submitted rate debit note covers yet, whichever basis the
variance column uses.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.api import VIEW, _check, _company, _letterhead
from buying.invoices import _receipt_rate
from buying.models import (
    DebitNote,
    DebitNoteLine,
    PurchaseInvoice,
    PurchaseInvoiceLine,
    PurchaseInvoiceRateLine,
    PurchaseOrder,
)
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import ItemGroup, SalesPerson
from core.price_lists import TYPED, is_locked
from posting.service import money

ZERO = Decimal("0")
ALL_LIMIT = 5000
TOLERANCE = Decimal("0.5")  # % a rate may differ before a line is shown
AGAIN = 3  # bills above the agreed rate before "Watch" names a supplier
COMPARES = {"order", "last"}
SHOWS = {"all", "above", "below", "open"}
GROUPS = {"line", "item", "supplier", "purchaser"}
_money = ia._money
_day = ia._day
_dmy = ia._dmy


def _rate(v) -> str:
    return str(Decimal(v).quantize(Decimal("0.01")))


def _tolerance(params) -> Decimal:
    raw = params.get("tol", "")
    if raw == "":
        return TOLERANCE
    try:
        t = Decimal(raw)
    except ArithmeticError:
        raise ValidationError({"tol": ["Give the percent as a number, such as 0.5."]}) from None
    if t < 0 or t > 100:
        raise ValidationError({"tol": ["Give a percent from 0 to 100."]})
    return t


def _lines(company, start, end, params):
    q = PurchaseInvoiceLine.objects.filter(
        invoice__company=company,
        invoice__status=PurchaseInvoice.SUBMITTED,
        invoice__posting_date__gte=start,
        invoice__posting_date__lte=end,
    ).exclude(invoice__kind=PurchaseInvoice.SUPPLEMENTARY)
    if (b := params.get("branch", "")).isdigit():
        q = q.filter(invoice__branch_id=int(b))
    if (g := params.get("group", "")).isdigit():
        q = q.filter(item__item_group_id__in=ia._subtree(int(g)))
    if (p := params.get("purchaser", "")).isdigit():
        q = q.filter(receipt_line__order_line__order__purchaser_id=int(p))
    if params.get("locked") == "1":
        q = q.exclude(receipt_line__order_line__rate_source__in=("", TYPED)).exclude(
            receipt_line__order_line__rate_source__startswith="MRP"
        )
    return q.select_related(
        "invoice",
        "invoice__supplier",
        "item",
        "unit",
        "receipt_line",
        "receipt_line__order_line",
        "receipt_line__order_line__order",
        "receipt_line__order_line__order__purchaser",
    ).order_by("invoice__posting_date", "invoice_id", "position")


def _recovered(ids) -> dict[int, tuple[Decimal, list[str]]]:
    """Per bill line: the taxable taken back by submitted rate debit notes, and their numbers."""
    out: dict[int, list] = defaultdict(lambda: [ZERO, []])
    for pk, taxable, number in DebitNoteLine.objects.filter(
        invoice_line_id__in=ids,
        note__status=DebitNote.SUBMITTED,
        note__reason="rate",
    ).values_list("invoice_line_id", "taxable", "note__number"):
        out[pk][0] += taxable
        if number not in out[pk][1]:
            out[pk][1].append(number)
    return {k: (v[0], v[1]) for k, v in out.items()}


def _raised(ids) -> dict[int, Decimal]:
    """Per bill line: what submitted supplementary bills added."""
    return {
        r["original_line_id"]: r["t"]
        for r in PurchaseInvoiceRateLine.objects.filter(
            original_line_id__in=ids, invoice__status=PurchaseInvoice.SUBMITTED
        )
        .values("original_line_id")
        .annotate(t=Sum("taxable"))
    }


def _drafts(invoice_ids) -> dict[int, int]:
    """Per bill: its saved draft debit note, which the "Make Debit Note" button opens."""
    return dict(
        DebitNote.objects.filter(invoice_id__in=invoice_ids, status=DebitNote.DRAFT)
        .order_by("id")
        .values_list("invoice_id", "id")
    )


def _earlier_rates(company, item_ids, end) -> dict[int, list[tuple]]:
    """Every submitted bill line of these items up to `end`, oldest first:
    (posting date, invoice id, line id, unit id, rate, invoice number)."""
    out: dict[int, list] = defaultdict(list)
    for r in (
        PurchaseInvoiceLine.objects.filter(
            invoice__company=company,
            invoice__status=PurchaseInvoice.SUBMITTED,
            invoice__posting_date__lte=end,
            item_id__in=item_ids,
        )
        .exclude(invoice__kind=PurchaseInvoice.SUPPLEMENTARY)
        .order_by("invoice__posting_date", "invoice_id", "position")
        .values_list("item_id", "invoice__posting_date", "invoice_id", "id", "unit_id", "rate",
                     "invoice__number")
    ):  # fmt: skip
        out[r[0]].append(r[1:])
    return out


def _before(history: list[tuple], line_id: int, unit_id: int, n: int = 1) -> list[tuple]:
    """The last `n` rates paid in the same unit before this line, newest first."""
    seen = []
    for h in history:
        if h[2] == line_id:
            break
        if h[3] == unit_id:
            seen.append(h)
    return list(reversed(seen[-n:]))


def facts(company, start, end, params) -> list[dict]:
    lines = list(_lines(company, start, end, params))
    ids = [ln.pk for ln in lines]
    recovered, raised = _recovered(ids), _raised(ids)
    drafts = _drafts({ln.invoice_id for ln in lines})
    history = _earlier_rates(company, {ln.item_id for ln in lines}, end)
    out = []
    for ln in lines:
        inv = ln.invoice
        ol = ln.receipt_line.order_line
        order = ol.order
        fx = inv.exchange_rate or Decimal("1")
        billed = ln.fc_rate if ln.fc_rate is not None else ln.rate
        agreed = _receipt_rate(ln.receipt_line)
        extra = raised.get(ln.pk, ZERO)
        above_order = money((billed - agreed) * ln.qty * fx) + extra
        back, notes = recovered.get(ln.pk, (ZERO, []))
        last = _before(history[ln.item_id], ln.pk, ln.unit_id)
        last_rate = last[0][4] if last else None
        if params.get("compare") == "last":
            basis = last_rate
            variance = None if basis is None else money((ln.rate - basis) * ln.qty) + extra
            compare_rate = ln.rate
        else:
            basis, variance, compare_rate = agreed, above_order, billed
        pct = ((compare_rate - basis) * 100 / basis).quantize(Decimal("0.1")) if basis else None
        locked = is_locked(ol.rate_source)
        out.append(
            {
                "line_id": ln.pk,
                "invoice_id": inv.pk,
                "number": inv.number,
                "bill_no": inv.bill_no,
                "bill_date": inv.bill_date,
                "posting_date": inv.posting_date,
                "currency": inv.currency,
                "supplier_id": inv.supplier_id,
                "supplier": inv.supplier.name,
                "item_id": ln.item_id,
                "code": ln.item.item_number,
                "item": ln.item.name,
                "unit": ln.unit.short_name or ln.unit.name,
                "qty": ln.qty,
                "order_id": order.pk,
                "order": order.number,
                "source": ol.rate_source or TYPED,
                "locked": locked,
                "purchaser_id": order.purchaser_id,
                "purchaser": order.purchaser.name if order.purchaser_id else "",
                "basis": basis,
                "rate": compare_rate,
                "agreed": agreed,
                "billed": billed,
                "last_rate": last_rate,
                "pct": pct,
                "variance": variance,
                "above": max(above_order, ZERO),
                "recovered": back,
                "notes": notes,
                "left": max(above_order - back, ZERO),
                "draft": drafts.get(inv.pk),
            }
        )
    return out


def _shown(x: dict, tol: Decimal, show: str) -> bool:
    """Whether a line differs enough to show (all lines when the tolerance is 0)."""
    if x["variance"] is None or x["pct"] is None or abs(x["pct"]) < tol:
        return False
    if show == "above":
        return x["variance"] > 0
    if show == "below":
        return x["variance"] < 0
    if show == "open":
        return x["left"] > 0
    return True


SEARCHES = {
    "invoice": ("number", "bill_no"),
    "supplier": ("supplier", "purchaser"),
    "item": ("code", "item"),
    "order": ("order", "source"),
}
SORTS = {
    "date": "posting_date",
    "invoice": "number",
    "supplier": "supplier",
    "item": "item",
    "order": "order",
    "qty": "qty",
    "pct": "pct",
    "variance": "variance",
    "left": "left",
    "lines": "lines",
    "above": "above",
    "recovered": "recovered",
    "below": "below",
    "purchaser": "purchaser",
}


def _group(rows: list[dict], by: str) -> list[dict]:
    keys = {
        "item": ("item_id", "item"),
        "supplier": ("supplier_id", "supplier"),
        "purchaser": ("purchaser_id", "purchaser"),
    }
    pk, name = keys[by]
    out: dict = {}
    for x in rows:
        g = out.get(x[pk])
        if g is None:
            g = out[x[pk]] = {
                "key": f"{by}:{x[pk] or 0}",
                "id": x[pk],
                "name": x[name] or "No purchaser",
                "code": x["code"] if by == "item" else "",
                "unit": x["unit"] if by == "item" else "",
                "lines": 0,
                "qty": ZERO,
                "variance": ZERO,
                "above": ZERO,
                "below": ZERO,
                "recovered": ZERO,
                "left": ZERO,
                "units": set(),
            }
        g["lines"] += 1
        g["qty"] += x["qty"]
        g["units"].add(x["unit"])
        g["variance"] += x["variance"]
        if x["variance"] > 0:
            g["above"] += x["variance"]
        else:
            g["below"] += x["variance"]
        g["recovered"] += x["recovered"]
        g["left"] += x["left"]
    for g in out.values():
        if len(g["units"]) > 1:
            g["qty"] = None
        g["supplier"] = g["item"] = g["purchaser"] = g["name"]
    return list(out.values())


def variance_data(company, params) -> dict:
    today = timezone.localdate()
    start = _day(params, "from") or today.replace(day=1)
    end = _day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    how = params.get("compare", "order") or "order"
    if how not in COMPARES:
        raise ValidationError({"compare": ["Pick order or last."]})
    show = params.get("show", "all") or "all"
    if show not in SHOWS:
        raise ValidationError({"show": [f"Pick one of {', '.join(sorted(SHOWS))}."]})
    by = params.get("by", "line") or "line"
    if by not in GROUPS:
        raise ValidationError({"by": [f"Pick one of {', '.join(sorted(GROUPS))}."]})
    tol = _tolerance(params)
    every = facts(company, start, end, params)
    shown = [x for x in every if _shown(x, tol, show)]
    rows = shown
    for name, keys in SEARCHES.items():
        for word in paging.words(params.get(name, "")):
            w = word.lower()
            rows = [x for x in rows if any(w in str(x[k] or "").lower() for k in keys)]
    if by != "line":
        rows = _group(rows, by)
        rows.sort(key=lambda g: (-g["left"], -g["above"], g["name"].lower()))
    else:
        rows.sort(key=lambda x: (x["posting_date"], x["number"]), reverse=True)
    key = params.get("sort", "")
    if (field := SORTS.get(key.removeprefix("-"))) and (not rows or field in rows[0]):

        def value(x):
            v = x[field]
            return v.lower() if isinstance(v, str) else v

        have = [x for x in rows if x[field] not in (None, "")]
        empty = [x for x in rows if x[field] in (None, "")]
        have.sort(key=value, reverse=key.startswith("-"))
        rows = have + empty
    return {
        "start": start,
        "end": end,
        "how": how,
        "by": by,
        "tol": tol,
        "every": every,
        "shown": shown,
        "rows": rows,
    }


def summary(a: dict) -> dict:
    every, shown = a["every"], a["shown"]
    above = [x for x in shown if x["variance"] > 0]
    below = [x for x in shown if x["variance"] < 0]
    noted = {n for x in every for n in x["notes"]}
    open_ = [x for x in every if x["left"] > 0]
    typed = sorted({x["order"] for x in every if not x["locked"]})
    suppliers: dict = {}
    for x in every:
        if x["above"] <= 0:
            continue
        s = suppliers.setdefault(
            x["supplier_id"],
            {"name": x["supplier"], "lines": 0, "above": ZERO, "recovered": ZERO, "left": ZERO,
             "bills": set()},
        )  # fmt: skip
        s["lines"] += 1
        s["above"] += x["above"]
        s["recovered"] += x["recovered"]
        s["left"] += x["left"]
        s["bills"].add(x["invoice_id"])
    by_supplier = sorted(suppliers.values(), key=lambda s: (-s["left"], -s["above"]))
    today = timezone.localdate()
    watch = []
    for x in sorted(open_, key=lambda x: -x["left"]):
        if x["locked"] and not x["notes"] and len(watch) < 3:
            days = (today - x["posting_date"]).days
            watch.append(
                {
                    "kind": "no_note",
                    "label": "Above, no note",
                    "name": x["supplier"],
                    "note": f"₹{printout.indian(_money(x['left']))} above a locked price on "
                    f"{x['number']}, billed {days} day{'s' if days != 1 else ''} ago, "
                    "no debit note",
                }
            )
    for s in by_supplier:
        if len(s["bills"]) >= AGAIN:
            watch.append(
                {
                    "kind": "again",
                    "label": "Above again",
                    "name": s["name"],
                    "note": f"above the agreed rate on {len(s['bills'])} bills in these dates",
                }
            )
    if typed:
        more = f" and {len(typed) - 3} more" if len(typed) > 3 else ""
        watch.append(
            {
                "kind": "typed",
                "label": "Typed rate",
                "name": f"{len(typed)} order{'s' if len(typed) != 1 else ''}",
                "note": f"{', '.join(typed[:3])}{more}: no supplier price or price list, "
                "so nothing was locked",
            }
        )
    latest: dict = {}
    for x in every:
        latest[x["item_id"]] = x
    ups = []
    for x in latest.values():
        if x["last_rate"]:
            pct = (x["billed"] - x["last_rate"]) * 100 / x["last_rate"]
            if pct >= a["tol"] and pct > 0:
                ups.append((pct, x))
    for pct, x in sorted(ups, key=lambda p: -p[0])[:3]:
        watch.append(
            {
                "kind": "last",
                "label": "Above last rate",
                "name": x["item"],
                "note": f"bill rate {_rate(x['billed'])} is {pct.quantize(Decimal('0.1'))}% "
                f"above the last rate paid ({_rate(x['last_rate'])})",
            }
        )
    return {
        "checked": len(every),
        "differ": len(shown),
        "above": _money(sum((x["variance"] for x in above), ZERO)),
        "above_lines": len(above),
        "above_suppliers": len({x["supplier_id"] for x in above}),
        "recovered": _money(sum((x["recovered"] for x in every), ZERO)),
        "notes": len(noted),
        "left": _money(sum((x["left"] for x in every), ZERO)),
        "left_lines": len(open_),
        "left_unnoted": sum(1 for x in open_ if not x["notes"]),
        "below": _money(-sum((x["variance"] for x in below), ZERO)),
        "below_lines": len(below),
        "typed": len(typed),
        "by_supplier": [
            {
                "name": s["name"],
                "lines": s["lines"],
                "above": _money(s["above"]),
                "recovered": _money(s["recovered"]),
                "left": _money(s["left"]),
            }
            for s in by_supplier[:10]
        ],
        "watch": watch[:8],
    }


def out(x: dict) -> dict:
    return {
        "key": f"line:{x['line_id']}",
        "line_id": x["line_id"],
        "invoice_id": x["invoice_id"],
        "number": x["number"],
        "bill_no": x["bill_no"],
        "bill_date": x["bill_date"],
        "posting_date": x["posting_date"],
        "currency": x["currency"],
        "supplier_id": x["supplier_id"],
        "supplier": x["supplier"],
        "purchaser": x["purchaser"],
        "item_id": x["item_id"],
        "code": x["code"],
        "item": x["item"],
        "qty": f"{x['qty'].normalize():f}",
        "unit": x["unit"],
        "order_id": x["order_id"],
        "order": x["order"],
        "source": x["source"],
        "locked": x["locked"],
        "basis": None if x["basis"] is None else _rate(x["basis"]),
        "rate": _rate(x["rate"]),
        "pct": None if x["pct"] is None else str(x["pct"]),
        "variance": None if x["variance"] is None else _money(x["variance"]),
        "recovered": _money(x["recovered"]),
        "notes": x["notes"],
        "left": _money(x["left"]),
        "draft": x["draft"],
    }


def out_group(g: dict) -> dict:
    return {
        "key": g["key"],
        "id": g["id"],
        "name": g["name"],
        "code": g["code"],
        "lines": g["lines"],
        "qty": None if g["qty"] is None else f"{g['qty'].normalize():f}",
        "unit": g["unit"],
        "variance": _money(g["variance"]),
        "above": _money(g["above"]),
        "below": _money(-g["below"]),
        "recovered": _money(g["recovered"]),
        "left": _money(g["left"]),
    }


def trail(company, line_id: int) -> dict:
    """The rate trail of one bill line: order, receipt, bill, rate notes,
    supplementary bills and the last 3 rates paid before it."""
    ln = (
        PurchaseInvoiceLine.objects.filter(pk=line_id, invoice__company=company)
        .select_related(
            "invoice",
            "unit",
            "receipt_line",
            "receipt_line__receipt",
            "receipt_line__order_line",
            "receipt_line__order_line__order",
        )  # fmt: skip
        .first()
    )
    if ln is None:
        return {"steps": [], "last": []}
    unit = ln.unit.short_name or ln.unit.name
    rl, ol = ln.receipt_line, ln.receipt_line.order_line
    order, grn, inv = ol.order, rl.receipt, ln.invoice
    agreed = _receipt_rate(rl)
    billed = ln.fc_rate if ln.fc_rate is not None else ln.rate
    more = money((billed - agreed) * ln.qty * (inv.exchange_rate or 1))
    source = ol.rate_source or TYPED
    steps = [
        {
            "step": "Agreed",
            "kind": "purchase-orders",
            "id": order.pk,
            "number": order.number,
            "date": order.order_date,
            "qty": f"{ol.qty.normalize():f}",
            "unit": unit,
            "rate": _rate(agreed),
            "note": f"{source}, locked on the order" if is_locked(source) else "typed on the order",
        },
        {
            "step": "Received",
            "kind": "goods-receipts",
            "id": grn.pk,
            "number": grn.number,
            "date": grn.receipt_date,
            "qty": f"{rl.accepted_qty.normalize():f}",
            "unit": unit,
            "rate": _rate(agreed),
            "note": "stock valued at the order rate",
        },
        {
            "step": "Billed",
            "kind": "purchase-invoices",
            "id": inv.pk,
            "number": inv.number,
            "date": inv.posting_date,
            "qty": f"{ln.qty.normalize():f}",
            "unit": unit,
            "rate": _rate(billed),
            "note": (
                f"₹{printout.indian(_money(more))} more than agreed"
                if more > 0
                else f"₹{printout.indian(_money(-more))} less than agreed"
                if more < 0
                else "at the agreed rate"
            ),
        },
    ]
    for dl in DebitNoteLine.objects.filter(
        invoice_line=ln, note__reason="rate", note__status=DebitNote.SUBMITTED
    ).select_related("note"):
        steps.append(
            {
                "step": "Debit Note",
                "kind": "debit-notes",
                "id": dl.note_id,
                "number": dl.note.number,
                "date": dl.note.note_date,
                "qty": f"{dl.qty.normalize():f}",
                "unit": unit,
                "rate": _rate(dl.new_rate if dl.new_rate is not None else dl.rate),
                "note": f"₹{printout.indian(_money(dl.taxable))} taken back",
            }
        )
    for sl in PurchaseInvoiceRateLine.objects.filter(
        original_line=ln, invoice__status=PurchaseInvoice.SUBMITTED
    ).select_related("invoice"):
        steps.append(
            {
                "step": "Supplementary Bill",
                "kind": "purchase-invoices",
                "id": sl.invoice_id,
                "number": sl.invoice.number,
                "date": sl.invoice.posting_date,
                "qty": f"{sl.qty.normalize():f}",
                "unit": unit,
                "rate": _rate(sl.new_rate),
                "note": f"₹{printout.indian(_money(sl.taxable))} more",
            }
        )
    history = _earlier_rates(company, {ln.item_id}, inv.posting_date)[ln.item_id]
    last = [
        {"rate": _rate(h[4]), "date": h[0], "invoice_id": h[1], "number": h[5]}
        for h in _before(history, ln.pk, ln.unit_id, 3)
    ]
    return {"steps": steps, "last": last}


def _pickers(company) -> dict:
    people = SalesPerson.objects.filter(
        pk__in=PurchaseOrder.objects.filter(company=company).values("purchaser_id")
    ).order_by("name")
    return {
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
        "groups": [
            {"id": g.pk, "name": g.name}
            for g in ItemGroup.objects.filter(is_active=True).order_by("name")
        ],
        "purchasers": [{"id": p.pk, "name": p.name} for p in people],
    }


def _totals(a: dict) -> dict:
    rows = a["rows"]
    return {
        "variance": _money(sum((x["variance"] for x in rows), ZERO)),
        "recovered": _money(sum((x["recovered"] for x in rows), ZERO)),
        "left": _money(sum((x["left"] for x in rows), ZERO)),
        "lines": sum(x.get("lines", 1) for x in rows),
    }


class RateVarianceView(APIView):
    """GET companies/<id>/rate-variance/?from=&to=&compare=order|last
    &show=all|above|below|open&tol=0.5&by=line|item|supplier|purchaser&group=&purchaser=
    &branch=&locked=1&page=&sort= and the searches (invoice, supplier, item, order).
    ?all=1: every row. ?trail=<bill line id>: the rate trail of one line."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        if (t := params.get("trail", "")).isdigit():
            return Response(trail(company, int(t)))
        a = variance_data(company, params)
        rows = a["rows"]
        shape = out if a["by"] == "line" else out_group
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "to": a["end"],
            "by": a["by"],
            "summary": summary(a),
            "totals": _totals(a),
        }
        count = len(rows)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError(
                    {"detail": f"{count:,} lines is too many to print. Narrow the dates."}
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

BY_NAMES = {"line": "Bill Line", "item": "Item", "supplier": "Supplier", "purchaser": "Purchaser"}
SHOW_NAMES = {
    "all": "All differences",
    "above": "Billed above",
    "below": "Billed below",
    "open": "Still to recover",
}


def variance_pdf(company, params) -> bytes:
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

    a = variance_data(company, params)
    rows = a["rows"]
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.6
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "RATE VARIANCE",
            [period, f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}
    against = "the last rate paid" if a["how"] == "last" else "the order rate"
    shown_lines = [
        f"Bill rate against {against}",
        SHOW_NAMES[params.get("show", "all") or "all"],
        f"Differences under {a['tol']}% left out",
        f"One line per {BY_NAMES[a['by']].lower()}",
    ]
    if params.get("locked") == "1":
        shown_lines.append("Locked prices only")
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

    totals = [
        kit.p("TOTALS", **cap),
        pairs_table(
            [
                ("Bill lines checked", str(s["checked"])),
                ("Billed above agreed", printout.indian(s["above"])),
                ("Billed below agreed", printout.indian(s["below"])),
                ("Recovered by debit notes", printout.indian(s["recovered"])),
                ("Still to recover", printout.indian(s["left"])),
            ]
        ),
    ]
    sup = [kit.p("BY SUPPLIER: STILL TO RECOVER", **cap)]
    sup.append(
        pairs_table(
            [(x["name"], printout.indian(x["left"])) for x in s["by_supplier"][:6]]
            or [("Nothing billed above agreed", "")],
            last_bold=False,
        )
    )
    third = (width - 20) / 3
    boxes = Table([[shown, "", totals, "", sup]], colWidths=[third, 10, third, 10, third])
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

    def signed(v) -> str:
        return ("+" if v > 0 else "") + printout.indian(_money(v)) if v else "same"

    base_name = "Last Rate ₹" if a["how"] == "last" else "Order Rate ₹"
    if a["by"] == "line":
        heads = [("Bill Date", False), ("Purchase Invoice", False), ("Supplier · Purchaser", False)]
        heads += [("Item", False), ("Order · Price", False), ("Qty", True), (base_name, True)]
        heads += [("Bill Rate ₹", True), ("Variance ₹ · %", True), ("Debit Note", False)]
        heads += [("Still to Recover ₹", True)]
        body = []
        for x in rows:
            v = x["variance"]
            body.append(
                [
                    cell(_dmy(x["bill_date"] or x["posting_date"])),
                    cell(x["number"], f"Bill {x['bill_no']}" if x["bill_no"] else ""),
                    cell(x["supplier"], f"Purchaser: {x['purchaser']}" if x["purchaser"] else ""),
                    cell(f"{x['code']} {x['item']}".strip()),
                    cell(x["order"], ("Locked · " if x["locked"] else "") + x["source"]),
                    cell(f"{printout.indian(f'{x["qty"]:.3f}')} {x['unit']}", right=True),
                    cell("—" if x["basis"] is None else _rate(x["basis"]), right=True),
                    cell(_rate(x["rate"]), right=True),
                    cell(
                        signed(v),
                        "" if x["pct"] is None else f"{'+' if x['pct'] > 0 else ''}{x['pct']}%",
                        right=True,
                        ink=RED if v and v > 0 else (LEAF if v and v < 0 else INK),
                    ),
                    cell(", ".join(x["notes"]), amt(x["recovered"])),
                    cell(amt(x["left"]), right=True, ink=RED),
                ]
            )
        n = len(rows)
        total = [kit.cell(f"Total: {n} line{'s' if n != 1 else ''}", bold=True)]
        total += [kit.cell("") for _ in range(7)]
        total.append(
            kit.cell(signed(sum((x["variance"] for x in rows), ZERO)), right=True, bold=True)
        )
        total.append(kit.cell(amt(sum((x["recovered"] for x in rows), ZERO)), bold=True))
        total.append(kit.cell(amt(sum((x["left"] for x in rows), ZERO)), right=True, bold=True))
        body.append(total)
        shares = [0.075, 0.12, 0.13, 0.13, 0.12, 0.075, 0.06, 0.06, 0.08, 0.07]
    else:
        heads = [(BY_NAMES[a["by"]], False), ("Lines", True)]
        if a["by"] == "item":
            heads.append(("Qty", True))
        heads += [("Above ₹", True), ("Below ₹", True), ("Variance ₹", True)]
        heads += [("Recovered ₹", True), ("Still to Recover ₹", True)]
        body = []
        for g in rows:
            row = [cell(f"{g['code']} {g['name']}".strip()), cell(str(g["lines"]), right=True)]
            if a["by"] == "item":
                q = "" if g["qty"] is None else f"{printout.indian(f'{g["qty"]:.3f}')} {g['unit']}"
                row.append(cell(q, right=True))
            row += [
                cell(amt(g["above"]), right=True, ink=RED),
                cell(amt(-g["below"]), right=True, ink=LEAF),
                cell(signed(g["variance"]), right=True),
                cell(amt(g["recovered"]), right=True),
                cell(amt(g["left"]), right=True, ink=RED),
            ]
            body.append(row)
        total = [kit.cell(f"Total: {len(rows)}", bold=True)]
        total.append(kit.cell(str(sum(g["lines"] for g in rows)), right=True, bold=True))
        if a["by"] == "item":
            total.append(kit.cell(""))
        for v in (
            sum((g["above"] for g in rows), ZERO),
            -sum((g["below"] for g in rows), ZERO),
        ):
            total.append(kit.cell(amt(v), right=True, bold=True))
        total.append(
            kit.cell(signed(sum((g["variance"] for g in rows), ZERO)), right=True, bold=True)
        )
        for v in (sum((g["recovered"] for g in rows), ZERO), sum((g["left"] for g in rows), ZERO)):
            total.append(kit.cell(amt(v), right=True, bold=True))
        body.append(total)
        shares = [0.3, 0.07] + ([0.12] if a["by"] == "item" else [])
        shares += [0.1, 0.1, 0.1, 0.1]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    footer = f"Rate Variance · {company.name} · {period}"
    return _build(
        story,
        landscape=True,
        footer_text=footer,
        mark=print_mark.mark(company),
        title="Rate Variance",
    )


class RateVariancePdfView(APIView):
    """GET companies/<id>/rate-variance/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = variance_pdf(company, params)
        stem = printout._slug(f"rate-variance-{params.get('from', '')}-to-{params.get('to', '')}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
