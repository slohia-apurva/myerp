"""Reports › Sales › Item-wise › Gross Margin (Sidharth, 2026-12-16, previews
mockups/gross-margin/1-3: three views By Item / By Invoice / By Customer, fold-out
lines under the main column headings).

What was earned on goods sold: sales (taxable value) less the cost of the very
batches that went out. Each sales invoice line carries the cost of its delivery
note line (FIFO lots, set on Submit), so the totals match Cost of Goods Sold in
the books. Credit notes (unless "Include Credit Notes" is off), by note date:

* goods coming back take off the sales and their cost (the cost they came back at);
* goods not coming back take off the sales; their cost stays sold;
* a rate difference takes off the sales only.

Charges billed on the invoice (freight) are left out. Only people who may see the
books (Owner, Accounts) can open it, since it shows costs.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.api import _letterhead
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import Batch, ItemGroup, Ledger, SalesPerson
from selling.api import VIEW, _company
from selling.models import (
    CreditNote,
    CreditNoteLine,
    DeliveryNoteBin,
    SalesInvoice,
    SalesInvoiceLine,
)

ZERO = Decimal("0")
HUNDRED = Decimal("100")
LOW = Decimal("10")  # margin % below which "Watch" names an item or invoice
BELOW_AVERAGE = Decimal("5")  # points under the average margin that "Watch" names a customer
SEE_COSTS = "accounts.view"
VIEWS = ("item", "invoice", "customer")
INVOICE, NOTE = "invoice", "note"
_money = ia._money
_dmy = ia._dmy


def _qty(v) -> str:
    t = f"{v:f}"
    return t.rstrip("0").rstrip(".") if "." in t else t


def _pct(margin, sales) -> Decimal | None:
    if not sales:
        return None
    return (margin * HUNDRED / sales).quantize(Decimal("0.1"))


def _pct_text(margin, sales) -> str | None:
    p = _pct(margin, sales)
    return None if p is None else str(p)


def _check(request) -> None:
    user = request.user
    if not (user.can(VIEW) and (user.is_owner or user.can(SEE_COSTS))):
        raise PermissionDenied("Gross Margin shows costs: only Owner and Accounts may open it.")


def _branch_q(branch: str, prefix: str) -> Q:
    b = int(branch)
    return Q(**{f"{prefix}bill_from_id": b}) | Q(
        **{f"{prefix}bill_from__isnull": True, f"{prefix}branch_id": b}
    )


def _salesmen(invoice_ids) -> dict[int, str]:
    """The salesman on each invoice's sales order (the first one found)."""
    out: dict[int, str] = {}
    rows = SalesInvoice.objects.filter(pk__in=set(invoice_ids)).values_list(
        "pk", "delivery_notes__order__salesman__name"
    )
    for pk, name in rows:
        if name and pk not in out:
            out[pk] = name
    return out


def facts(company, start, end, params) -> list[dict]:
    """One fact per invoice line and credit note line in the dates."""
    group = params.get("group", "")
    within = ia._subtree(int(group)) if group.isdigit() else None
    branch = params.get("branch", "")
    customer = params.get("customer", "")
    salesman = params.get("salesman", "")
    if salesman and not salesman.isdigit():
        return []
    by_salesman = (
        SalesInvoice.objects.filter(delivery_notes__order__salesman_id=int(salesman)).values("pk")
        if salesman
        else None
    )
    item = ["item_id", "item__item_number", "item__name", "item__item_group__name"]
    item += ["unit__short_name", "id", "qty", "taxable", "cost"]
    out: list[dict] = []

    q = SalesInvoiceLine.objects.filter(
        invoice__company=company,
        invoice__status=SalesInvoice.SUBMITTED,
        invoice__invoice_date__gte=start,
        invoice__invoice_date__lte=end,
    )
    if within is not None:
        q = q.filter(item__item_group_id__in=within)
    if branch.isdigit():
        q = q.filter(_branch_q(branch, "invoice__"))
    if customer.isdigit():
        q = q.filter(invoice__customer_id=int(customer))
    if by_salesman is not None:
        q = q.filter(invoice_id__in=by_salesman)
    fields = [*item, "invoice_id", "invoice__number", "invoice__invoice_date"]
    fields += ["invoice__customer_id", "invoice__customer__name", "note_line_id"]
    for r in q.values(*fields):
        out.append(
            {
                "kind": INVOICE,
                "doc_id": r["invoice_id"],
                "number": r["invoice__number"],
                "date": r["invoice__invoice_date"],
                "customer_id": r["invoice__customer_id"],
                "customer": r["invoice__customer__name"],
                "invoice_id": r["invoice_id"],
                "note_kind": "",
                "dn_line": r["note_line_id"],
                "batch_id": None,
                "sales": r["taxable"],
                "cost": r["cost"],
                **_item(r, r["qty"]),
            }
        )

    if params.get("notes", "1") == "1":
        q = CreditNoteLine.objects.filter(
            note__company=company,
            note__status=CreditNote.SUBMITTED,
            note__note_date__gte=start,
            note__note_date__lte=end,
        )
        if within is not None:
            q = q.filter(item__item_group_id__in=within)
        if branch.isdigit():
            q = q.filter(_branch_q(branch, "note__"))
        if customer.isdigit():
            q = q.filter(note__customer_id=int(customer))
        if by_salesman is not None:
            q = q.filter(note__invoice_id__in=by_salesman)
        fields = [*item, "note_id", "note__number", "note__note_date", "note__kind"]
        fields += ["note__customer_id", "note__customer__name", "note__invoice_id", "batch_id"]
        for r in q.values(*fields):
            back = r["note__kind"] == CreditNote.GOODS_BACK
            moves = r["note__kind"] != CreditNote.RATE
            out.append(
                {
                    "kind": NOTE,
                    "doc_id": r["note_id"],
                    "number": r["note__number"],
                    "date": r["note__note_date"],
                    "customer_id": r["note__customer_id"],
                    "customer": r["note__customer__name"],
                    "invoice_id": r["note__invoice_id"],
                    "note_kind": r["note__kind"],
                    "dn_line": None,
                    "batch_id": r["batch_id"],
                    "sales": -r["taxable"],
                    "cost": -r["cost"] if back else ZERO,
                    **_item(r, -r["qty"] if moves else ZERO),
                }
            )
    names = _salesmen(f["invoice_id"] for f in out if f["invoice_id"])
    for f in out:
        f["salesman"] = names.get(f["invoice_id"], "")
    return out


def _item(r: dict, qty) -> dict:
    return {
        "line_id": r["id"],
        "item_id": r["item_id"],
        "code": r["item__item_number"],
        "name": r["item__name"],
        "group": r["item__item_group__name"] or "",
        "unit": r["unit__short_name"] or "",
        "qty": qty,
    }


def _key(f: dict, view: str) -> str:
    if view == "item":
        return f"{f['item_id']}-{f['unit']}"
    if view == "invoice":
        return f"{f['kind']}-{f['doc_id']}"
    return str(f["customer_id"])


def _roll(rows: list[dict], view: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for f in rows:
        k = _key(f, view)
        g = out.get(k)
        if g is None:
            g = out[k] = {
                "key": k,
                "kind": f["kind"],
                "doc_id": f["doc_id"],
                "number": f["number"],
                "date": f["date"],
                "note_kind": f["note_kind"],
                "item_id": f["item_id"],
                "code": f["code"],
                "name": f["name"],
                "group": f["group"],
                "unit": f["unit"],
                "customer_id": f["customer_id"],
                "customer": f["customer"],
                "salesman": f["salesman"],
                "qty": ZERO,
                "sales": ZERO,
                "cost": ZERO,
                "invoices": set(),
                "below_cost": 0,
            }
        g["qty"] += f["qty"]
        g["sales"] += f["sales"]
        g["cost"] += f["cost"]
        if f["kind"] == INVOICE:
            g["invoices"].add(f["doc_id"])
            if f["cost"] > f["sales"]:
                g["below_cost"] += 1
        if not g["salesman"]:
            g["salesman"] = f["salesman"]
    for g in out.values():
        g["margin"] = g["sales"] - g["cost"]
        g["pct"] = _pct(g["margin"], g["sales"])
        g["invoice_count"] = len(g["invoices"])
        if view == "item":
            g["label"] = f"{g['code']} {g['name']}"
        elif view == "invoice":
            g["label"] = g["number"]
        else:
            g["label"] = g["customer"]
    return out


SEARCHES = {"name": ("label", "group", "customer", "salesman", "number")}
SORTS = {
    "name": "label",
    "qty": "qty",
    "sales": "sales",
    "cost": "cost",
    "margin": "margin",
    "pct": "pct",
    "last_year": "prev_pct",
    "change": "change",
}


def data(company, params) -> dict:
    today = timezone.localdate()
    start = ia._day(params, "from") or today.replace(day=1)
    end = ia._day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    view = params.get("view", "item") or "item"
    if view not in VIEWS:
        raise ValidationError({"view": [f"Pick one of {', '.join(VIEWS)}."]})
    now = facts(company, start, end, params)
    span = ia._earlier(start, end, "last_year")
    then = facts(company, *span, params)
    rolled = _roll(now, view)
    before = _roll(then, view)
    rows = []
    for k, g in rolled.items():
        p = before.get(k)
        g["prev_pct"] = p["pct"] if p and view != "invoice" else None
        g["change"] = (
            g["pct"] - g["prev_pct"] if g["pct"] is not None and g["prev_pct"] is not None else None
        )
        rows.append(g)
    for word in paging.words(params.get("name", "")):
        w = word.lower()
        rows = [g for g in rows if any(w in str(g[k] or "").lower() for k in SEARCHES["name"])]
    if view == "invoice":
        rows.sort(key=lambda g: (g["date"], g["number"]), reverse=True)
    else:
        rows.sort(key=lambda g: (-g["sales"], g["label"].lower()))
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
        "view": view,
        "span": span,
        "now": now,
        "then": then,
        "rows": rows,
    }


def _months(now: list[dict], then: list[dict], start, end) -> list[dict]:
    def by_month(rows, shift: int):
        out: dict = defaultdict(lambda: [ZERO, ZERO])
        for f in rows:
            m = (f["date"].year + shift, f["date"].month)
            out[m][0] += f["sales"]
            out[m][1] += f["cost"]
        return out

    a, b = by_month(now, 0), by_month(then, 1)
    months = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month) and len(months) < 24:
        s, c = a.get((y, m), [ZERO, ZERO])
        ps, pc = b.get((y, m), [ZERO, ZERO])
        months.append(
            {
                "month": f"{y}-{m:02d}",
                "short": datetime.date(y, m, 1).strftime("%b"),
                "sales": _money(s),
                "cost": _money(c),
                "margin": _money(s - c),
                "pct": _pct_text(s - c, s),
                "last_year": _pct_text(ps - pc, ps),
            }
        )
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return months


def summary(a: dict) -> dict:
    now, then = a["now"], a["then"]
    sales = sum((f["sales"] for f in now), ZERO)
    cost = sum((f["cost"] for f in now), ZERO)
    psales = sum((f["sales"] for f in then), ZERO)
    pcost = sum((f["cost"] for f in then), ZERO)
    pct = _pct(sales - cost, sales)
    items = _roll(now, "item")
    invoices = _roll([f for f in now if f["kind"] == INVOICE], "invoice")
    customers = _roll(now, "customer")
    low_items = sorted(
        (g for g in items.values() if g["sales"] > 0 and g["pct"] is not None and g["pct"] < LOW),
        key=lambda g: g["pct"],
    )
    low_invoices = [g for g in invoices.values() if g["pct"] is not None and g["pct"] < LOW]
    below = [f for f in now if f["kind"] == INVOICE and f["cost"] > f["sales"]]
    watch = []
    for g in low_items[:3]:
        watch.append(
            {
                "kind": "low",
                "label": f"Below {LOW:.0f}%",
                "name": g["label"],
                "note": f"{g['pct']}% margin on ₹{printout.indian(_money(g['sales']))}",
            }
        )
    if below:
        numbers = sorted({f["number"] for f in below})
        more = f" and {len(numbers) - 3} more" if len(numbers) > 3 else ""
        watch.append(
            {
                "kind": "below",
                "label": "Sold below cost",
                "name": f"{len(below)} invoice line{'s' if len(below) != 1 else ''}",
                "note": f"({', '.join(numbers[:3])}{more}) under batch cost",
            }
        )
    if pct is not None:
        weak = sorted(
            (
                g
                for g in customers.values()
                if g["sales"] > 0 and g["pct"] is not None and g["pct"] < pct - BELOW_AVERAGE
            ),
            key=lambda g: -g["sales"],
        )
        for g in weak[:3]:
            watch.append(
                {
                    "kind": "customer",
                    "label": "Customer margin",
                    "name": g["customer"],
                    "note": f"{g['pct']}% vs {pct}% average",
                }
            )
    notes = [f for f in now if f["kind"] == NOTE]
    if notes:
        took = -sum((f["sales"] for f in notes), ZERO)
        back = -sum((f["cost"] for f in notes), ZERO)
        watch.append(
            {
                "kind": "notes",
                "label": "Credit notes",
                "name": "",
                "note": f"Returns took ₹{printout.indian(_money(took))} of sales and "
                f"₹{printout.indian(_money(back))} of cost back",
            }
        )
    return {
        "sales": _money(sales),
        "cost": _money(cost),
        "margin": _money(sales - cost),
        "pct": None if pct is None else str(pct),
        "last_year": _pct_text(psales - pcost, psales),
        "low_items": len(low_items),
        "low_invoices": len(low_invoices),
        "below_cost": len(below),
        "months": _months(now, then, a["start"], a["end"]),
        "watch": watch,
    }


def out(g: dict) -> dict:
    return {
        "key": g["key"],
        "kind": g["kind"],
        "id": g["doc_id"],
        "number": g["number"],
        "date": g["date"],
        "note_kind": g["note_kind"],
        "item_id": g["item_id"],
        "code": g["code"],
        "name": g["name"],
        "group": g["group"],
        "unit": g["unit"],
        "customer_id": g["customer_id"],
        "customer": g["customer"],
        "salesman": g["salesman"],
        "invoices": g["invoice_count"],
        "qty": _qty(g["qty"]),
        "sales": _money(g["sales"]),
        "cost": _money(g["cost"]),
        "margin": _money(g["margin"]),
        "pct": None if g["pct"] is None else str(g["pct"]),
        "last_year": None if g["prev_pct"] is None else str(g["prev_pct"]),
        "change": None if g["change"] is None else str(g["change"]),
        "below_cost": g["below_cost"],
    }


def _batches(dn_lines) -> dict[int, list[str]]:
    out: dict[int, list[str]] = defaultdict(list)
    rows = DeliveryNoteBin.objects.filter(line_id__in=set(dn_lines), batch__isnull=False)
    for line, number in rows.values_list("line_id", "batch__number").distinct():
        if number not in out[line]:
            out[line].append(number)
    return out


def lines_of(a: dict, key: str) -> list[dict]:
    """What sits under one line: By Item → its invoice lines; By Invoice → its item
    lines with batches; By Customer → its invoices."""
    view = a["view"]
    mine = [f for f in a["now"] if _key(f, view) == key]
    if view == "customer":
        rolled = sorted(_roll(mine, "invoice").values(), key=lambda g: (g["date"], g["number"]))
        return [
            {
                "kind": g["kind"],
                "id": g["doc_id"],
                "number": g["number"],
                "date": g["date"],
                "item_id": None,
                "code": "",
                "name": "",
                "batches": [],
                "qty": "",
                "unit": "",
                "sales": _money(g["sales"]),
                "cost": _money(g["cost"]),
                "margin": _money(g["margin"]),
                "pct": None if g["pct"] is None else str(g["pct"]),
                "customer": "",
                "below_cost": g["below_cost"] > 0,
            }
            for g in reversed(rolled)
        ]
    batches = _batches(f["dn_line"] for f in mine if f["dn_line"])
    note_batches = dict(
        Batch.objects.filter(pk__in={f["batch_id"] for f in mine if f["batch_id"]}).values_list(
            "pk", "number"
        )
    )
    mine.sort(key=lambda f: (f["date"], f["number"], f["line_id"]), reverse=view == "item")
    return [
        {
            "kind": f["kind"],
            "id": f["doc_id"],
            "number": f["number"],
            "date": f["date"],
            "item_id": f["item_id"],
            "code": f["code"],
            "name": f["name"],
            "batches": batches.get(f["dn_line"], [])
            if f["dn_line"]
            else [note_batches[f["batch_id"]]]
            if f["batch_id"] in note_batches
            else [],
            "qty": _qty(f["qty"]) if f["qty"] else "",
            "unit": f["unit"],
            "sales": _money(f["sales"]),
            "cost": _money(f["cost"]),
            "margin": _money(f["sales"] - f["cost"]),
            "pct": _pct_text(f["sales"] - f["cost"], f["sales"]),
            "customer": f["customer"],
            "below_cost": f["kind"] == INVOICE and f["cost"] > f["sales"],
        }
        for f in mine
    ]


def _pickers(company) -> dict:
    return {
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
        "groups": [
            {"id": g.pk, "name": g.name}
            for g in ItemGroup.objects.filter(is_active=True).order_by("name")
        ],
        "customers": [
            {"id": pk, "name": name}
            for pk, name in Ledger.objects.filter(
                company=company, sales_invoices__status=SalesInvoice.SUBMITTED
            )
            .values_list("pk", "name")
            .distinct()
            .order_by("name")
        ],
        "salesmen": [
            {"id": p.pk, "name": p.name}
            for p in SalesPerson.objects.filter(is_salesman=True).order_by("name", "pk")
        ],
    }


class GrossMarginView(APIView):
    """GET companies/<id>/gross-margin/?from=&to=&view=item|invoice|customer&group=
    &customer=&salesman=&branch=&notes=1&name=&sort=&page=. ?all=1: every row.
    ?lines=<key>: what sits under one line."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request)
        company = _company(request, pk)
        params = request.query_params
        a = data(company, params)
        if key := params.get("lines", ""):
            return Response({"results": lines_of(a, key)})
        rows = a["rows"]
        sales = sum((g["sales"] for g in rows), ZERO)
        cost = sum((g["cost"] for g in rows), ZERO)
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "to": a["end"],
            "view": a["view"],
            "summary": summary(a),
            "totals": {
                "sales": _money(sales),
                "cost": _money(cost),
                "margin": _money(sales - cost),
                "pct": _pct_text(sales - cost, sales),
            },
        }
        return ia.paging_response(params, head, rows, out)


# The print -------------------------------------------------------------------------

VIEW_NAMES = {"item": "By Item", "invoice": "By Invoice", "customer": "By Customer"}


def margin_pdf(company, params) -> bytes:
    from reportlab.platypus import Spacer

    from buying.payables_pdf import DEEP, INK, LEAF, RED, SUB, _build, _grid, _heading, _Kit, _width

    a = data(company, params)
    rows = a["rows"]
    if len(rows) > ia.ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(a)
    view = a["view"]
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    shown = [VIEW_NAMES[view]]
    shown.append(
        "Less credit notes" if params.get("notes", "1") == "1" else "Credit notes left out"
    )
    story = [
        _heading(
            kit,
            _letterhead(company),
            "GROSS MARGIN",
            [period, " · ".join(shown), f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]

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

    def pct(v) -> str:
        return "" if v is None else f"{v}%"

    first = {
        "item": "Item · Group",
        "invoice": "Invoice · Customer · Salesman",
        "customer": "Customer · Salesman",
    }[view]
    heads = [(first, False), ("Qty", True), ("Sales ₹", True), ("Cost of Goods Sold ₹", True)]
    heads += [("Gross Margin ₹", True), ("Margin %", True)]
    if view != "invoice":
        heads += [("Last Year %", True), ("Change", True)]
    body = []
    for g in rows:
        if view == "item":
            lead = cell(g["label"], g["group"])
        elif view == "invoice":
            who = " · ".join(x for x in (g["customer"], g["salesman"]) if x)
            lead = cell(f"{g['number']} {_dmy(g['date'])}", who)
        else:
            lead = cell(g["customer"], f"{g['salesman']} · {g['invoice_count']} invoices")
        low = g["pct"] is not None and g["pct"] < LOW
        row = [
            lead,
            cell(
                f"{_qty(g['qty'])} {g['unit']}" if view == "item" and g["qty"] else "", right=True
            ),
            cell(amt(g["sales"]), right=True),
            cell(amt(g["cost"]), right=True),
            cell(amt(g["margin"]), right=True, ink=RED if g["margin"] < 0 else INK),
            cell(pct(g["pct"]), right=True, ink=RED if low else DEEP),
        ]
        if view != "invoice":
            ch = g["change"]
            row += [
                cell(pct(g["prev_pct"]), right=True),
                cell(
                    "" if ch is None else f"{'+' if ch >= 0 else ''}{ch}",
                    right=True,
                    ink=RED if ch is not None and ch < 0 else LEAF,
                ),
            ]
        body.append(row)
    sales = sum((g["sales"] for g in rows), ZERO)
    cost = sum((g["cost"] for g in rows), ZERO)
    total = [kit.cell(f"Total: {len(rows)} line{'s' if len(rows) != 1 else ''}", bold=True)]
    total += [kit.cell("")]
    for v in (sales, cost, sales - cost):
        total.append(kit.cell(amt(v), right=True, bold=True))
    total.append(kit.cell(pct(_pct(sales - cost, sales)), right=True, bold=True))
    if view != "invoice":
        total += [kit.cell(pct(s["last_year"]), right=True), kit.cell("")]
    body.append(total)
    shares = [0.30, 0.09, 0.13, 0.14, 0.13, 0.08]
    if view != "invoice":
        shares += [0.07]
        shares.append(1 - sum(shares))
    else:
        shares[0] += 1 - sum(shares)
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    return _build(
        story,
        landscape=True,
        footer_text=f"Gross Margin · {company.name} · {period}",
        mark=print_mark.mark(company),
        title="Gross Margin",
    )


class GrossMarginPdfView(APIView):
    """GET companies/<id>/gross-margin/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request)
        company = _company(request, pk)
        params = request.query_params
        pdf = margin_pdf(company, params)
        stem = printout._slug(f"gross-margin-{params.get('from', '')}-to-{params.get('to', '')}")
        response = HttpResponse(pdf, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
