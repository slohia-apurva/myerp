"""Reports › Sales › Item-wise › Item-wise Sales Analysis (Sidharth, 2026-12-16,
previews mockups/item-wise-sales-analysis/1 and 2, fold-out lines under the main
column headings).

What each item sold in a period, one line per item and unit (or per item group,
brand or HSN): the quantity net of credit notes, the average rate (value over
quantity) with the lowest and highest invoice rate, the last rate, the value
before GST and its share, the number of customers and the top customer, set
against an earlier period. The figures are rolled up by the same code as
Item-wise Purchase Analysis (buying/item_analysis.py); only the lines differ:

* submitted sales invoices, by invoice date (+ qty, + value);
* submitted credit notes, by note date: goods coming back or not coming back
  take off qty and value, a rate difference only value (unless "Include Credit
  Notes" is off).

The "Watch" box names rates that moved more than 5%, items sold more than 60% to
one customer, items in stock not sold in 90 days, and the fastest growing items.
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

from buying import item_analysis as ia
from buying.api import _letterhead
from core import print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import Brand, Item, ItemGroup
from selling.api import VIEW, _check, _company
from selling.models import CreditNote, CreditNoteLine, SalesInvoice, SalesInvoiceLine

ZERO = Decimal("0")
ONE_CUSTOMER = Decimal("60")  # % of an item's sales to one customer before Watch names it
QUIET_DAYS = 90
INVOICE, NOTE = "Invoice", "Credit Note"
_money = ia._money
_rate = ia._rate
_dmy = ia._dmy


def _qty(v) -> str:
    t = f"{v:f}"
    return t.rstrip("0").rstrip(".") if "." in t else t


def _branch_q(branch: str, prefix: str) -> Q:
    """The billing branch: Bill From, else the despatch branch."""
    b = int(branch)
    return Q(**{f"{prefix}bill_from_id": b}) | Q(
        **{f"{prefix}bill_from__isnull": True, f"{prefix}branch_id": b}
    )


def _fact(r: dict, kind: str, doc: str, qty, value, rate) -> dict:
    return {
        "item_id": r["item_id"],
        "code": r["item__item_number"],
        "name": r["item__name"],
        "group_id": r["item__item_group_id"],
        "group": r["item__item_group__name"] or "",
        "brand_id": r["item__brand_id"],
        "brand": r["item__brand__name"] or "",
        "hsn": r["item__hsn"] or "",
        "unit_id": r["unit_id"],
        "unit": r["unit__short_name"] or "",
        "kind": ia.BILL if kind == INVOICE else ia.NOTE,
        "doc": kind,
        "doc_id": r[f"{doc}_id"],
        "number": r[f"{doc}__number"],
        "date": r[f"{doc}__{'invoice_date' if doc == 'invoice' else 'note_date'}"],
        # The rolled-up code counts "suppliers": here they are the customers.
        "supplier_id": r[f"{doc}__customer_id"],
        "supplier": r[f"{doc}__customer__name"],
        "ref": "",
        "qty": qty,
        "value": value,
        "rate": rate,
        "line_id": r["id"],
    }


def facts(company, start, end, params) -> list[dict]:
    common = ia._filters(params)
    branch = params.get("branch", "")
    customer = params.get("customer", "")
    salesman = params.get("salesman", "")
    if salesman and not salesman.isdigit():
        return []
    out: list[dict] = []

    q = SalesInvoiceLine.objects.filter(
        invoice__company=company,
        invoice__status=SalesInvoice.SUBMITTED,
        invoice__invoice_date__gte=start,
        invoice__invoice_date__lte=end,
        **common,
    )
    if branch.isdigit():
        q = q.filter(_branch_q(branch, "invoice__"))
    if customer.isdigit():
        q = q.filter(invoice__customer_id=int(customer))
    if salesman:
        found = SalesInvoice.objects.filter(delivery_notes__order__salesman_id=int(salesman))
        q = q.filter(invoice_id__in=found.values("pk"))
    fields = [*ia._ITEM, "id", "invoice_id", "invoice__number", "invoice__invoice_date"]
    fields += ["invoice__customer_id", "invoice__customer__name", "qty", "rate", "taxable"]
    for r in q.values(*fields):
        out.append(_fact(r, INVOICE, "invoice", r["qty"], r["taxable"], r["rate"]))

    if params.get("notes", "1") == "1":
        q = CreditNoteLine.objects.filter(
            note__company=company,
            note__status=CreditNote.SUBMITTED,
            note__note_date__gte=start,
            note__note_date__lte=end,
            **common,
        )
        if branch.isdigit():
            q = q.filter(_branch_q(branch, "note__"))
        if customer.isdigit():
            q = q.filter(note__customer_id=int(customer))
        if salesman:
            found = SalesInvoice.objects.filter(delivery_notes__order__salesman_id=int(salesman))
            q = q.filter(note__invoice_id__in=found.values("pk"))
        fields = [*ia._ITEM, "id", "note_id", "note__number", "note__note_date", "note__kind"]
        fields += ["note__customer_id", "note__customer__name", "qty", "rate", "taxable"]
        for r in q.values(*fields):
            back = r["note__kind"] != CreditNote.RATE
            qty = -r["qty"] if back else ZERO
            out.append(_fact(r, NOTE, "note", qty, -r["taxable"], r["rate"]))
    return out


def analysis(company, params) -> dict:
    a = ia.analysis(company, params, facts_fn=facts)
    # Top customer per line: the one with the most value.
    per: dict[str, dict] = defaultdict(lambda: defaultdict(lambda: ZERO))
    names: dict = {}
    for x in a["facts"]:
        key = "-".join(str(v) for v in ia._key(x, a["by"]))
        per[key][x["supplier_id"]] += x["value"]
        names[x["supplier_id"]] = x["supplier"]
    for g in a["every"]:
        by = per.get(g["key"], {})
        top = max(by.items(), key=lambda kv: kv[1], default=(None, ZERO))
        g["top_customer"] = names.get(top[0], "")
        g["top_share"] = (top[1] * 100 / g["value"]).quantize(Decimal("1")) if g["value"] else None
    return a


def _quiet(company, end: datetime.date) -> list[str]:
    """Active items with our own stock and no sale in the last 90 days."""
    from posting.models import StockMove

    held = (
        StockMove.objects.filter(company=company, owner__isnull=True, date__lte=end)
        .values("item_id")
        .annotate(q=Sum("qty"))
        .filter(q__gt=0)
        .values_list("item_id", flat=True)
    )
    since = end - datetime.timedelta(days=QUIET_DAYS)
    sold = SalesInvoiceLine.objects.filter(
        invoice__company=company,
        invoice__status=SalesInvoice.SUBMITTED,
        invoice__invoice_date__gt=since,
        invoice__invoice_date__lte=end,
    ).values("item_id")
    rows = Item.objects.filter(pk__in=held, is_active=True).exclude(pk__in=sold)
    return [f"{i.item_number} {i.name}".strip() for i in rows.order_by("name")]


def summary(company, a: dict) -> dict:
    every, total, prev_total = a["every"], a["total"], a["prev_total"]
    rated = [g for g in every if g["rate_change"] is not None and g["value"] > 0]
    weight = sum((g["value"] for g in rated), ZERO)
    rate_move = None
    if weight:
        rate_move = (sum((g["rate_change"] * g["value"] for g in rated), ZERO) / weight).quantize(
            Decimal("0.1")
        )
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
    quiet = _quiet(company, a["end"])
    watch = []
    for g in sorted(rated, key=lambda g: g["rate_change"]):
        if g["rate_change"] < -ia.WATCH:
            watch.append(
                {
                    "kind": "down",
                    "label": "Rate falling",
                    "name": g["name"],
                    "note": f"average {_rate(g['avg'])} vs {_rate(g['prev_avg'])} in "
                    f"{ia._label(a['span'])} ({g['rate_change']}%)",
                }
            )
    if a["by"] == "item":
        for g in sorted(every, key=lambda g: -g["value"]):
            if (
                g["top_share"] is not None
                and g["top_share"] > ONE_CUSTOMER
                and g["supplier_count"] > 1
            ):
                watch.append(
                    {
                        "kind": "one",
                        "label": "One customer",
                        "name": g["name"],
                        "note": f"{g['top_share']}% sold to {g['top_customer']}",
                    }
                )
    if quiet:
        watch.append(
            {
                "kind": "quiet",
                "label": "Not sold",
                "name": "",
                "note": f"{len(quiet)} active item{'s' if len(quiet) != 1 else ''} with stock and "
                f"no sale in {QUIET_DAYS} days",
            }
        )
    growing = [g for g in every if g["prev_value"] and g["value"] > g["prev_value"]]
    for g in sorted(growing, key=lambda g: -(g["value"] - g["prev_value"]) / g["prev_value"])[:2]:
        pct = ((g["value"] - g["prev_value"]) * 100 / g["prev_value"]).quantize(Decimal("1"))
        if pct > 20:
            watch.append(
                {
                    "kind": "up",
                    "label": "Growing",
                    "name": g["name"],
                    "note": f"+{pct}% on {ia._label(a['span'])}",
                }
            )
    units = {g["unit"] for g in every if g["unit"]}
    qty = None
    if a["by"] == "item" and len(units) == 1 and all(g["qty"] is not None for g in every):
        qty = f"{_qty(sum((g['qty'] for g in every), ZERO))} {next(iter(units))}"
    return {
        "items": len(every),
        "active": Item.objects.filter(is_active=True).count(),
        "qty": qty,
        "value": _money(total),
        "prev_value": _money(prev_total),
        "change": str(ia._change(total, prev_total)) if prev_total else None,
        "compare_label": ia._label(a["span"]),
        "rate_move": None if rate_move is None else str(rate_move),
        "quiet": len(quiet),
        "quiet_names": quiet[:5],
        "by_group": by_group,
        "watch": watch[:8],
    }


def out(g: dict) -> dict:
    row = ia.out(g)
    row["customers"] = row.pop("suppliers")
    row["invoices"] = row.pop("bills")
    row["last_customer"] = row.pop("last_supplier")
    row["top_customer"] = g.get("top_customer", "")
    row["top_share"] = None if g.get("top_share") is None else str(g["top_share"])
    row["value_change"] = (
        None if not g["prev_value"] else str(ia._change(g["value"], g["prev_value"]))
    )
    return row


def lines_of(a: dict, key: str) -> list[dict]:
    """The invoice and credit note lines behind one line, newest first."""
    lines = [x for x in a["facts"] if "-".join(str(v) for v in ia._key(x, a["by"])) == key]
    lines.sort(key=lambda x: (x["date"], x["line_id"]), reverse=True)
    return [
        {
            "kind": "credit_note" if x["doc"] == NOTE else "invoice",
            "id": x["doc_id"],
            "number": x["number"],
            "date": x["date"],
            "customer": x["supplier"],
            "item": f"{x['code']} {x['name']}".strip(),
            "qty": _qty(x["qty"]),
            "unit": x["unit"],
            "rate": None if x["rate"] is None else _money(x["rate"]),
            "value": _money(x["value"]),
        }
        for x in lines
    ]


def _pickers(company) -> dict:
    from core.models import Ledger, SalesPerson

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
        "customers": [
            {"id": pk, "name": name}
            for pk, name in Ledger.objects.filter(
                company=company, sales_invoices__status=SalesInvoice.SUBMITTED
            )
            .distinct()
            .order_by("name")
            .values_list("id", "name")
        ],
        "salesmen": [
            {"id": p.pk, "name": p.name}
            for p in SalesPerson.objects.filter(is_salesman=True).order_by("name", "pk")
        ],
    }


class ItemSalesAnalysisView(APIView):
    """GET companies/<id>/item-sales-analysis/?from=&to=&compare=previous|last_year|none
    &by=item|group|brand|hsn&group=&brand=&customer=&salesman=&branch=&notes=1&page=&sort=
    and the searches (item, group_text, unit). ?all=1: every row. ?lines=<key>: the
    invoices and credit notes of one line."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        a = analysis(company, params)
        if key := params.get("lines", ""):
            return Response({"results": lines_of(a, key)})
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "to": a["end"],
            "by": a["by"],
            "summary": summary(company, a),
            "totals": {"value": _money(sum((g["value"] for g in a["rows"]), ZERO))},
        }
        return ia.paging_response(params, head, a["rows"], out)


# The print -------------------------------------------------------------------------


def analysis_pdf(company, params) -> bytes:
    from reportlab.platypus import Spacer

    from buying.payables_pdf import INK, LEAF, RED, SUB, _build, _grid, _heading, _Kit, _width

    a = analysis(company, params)
    rows = a["rows"]
    if len(rows) > ia.ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(company, a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    shown = [f"One line per {ia.BY_NAMES[a['by']].lower()}"]
    shown.append(f"Compared with {s['compare_label']}" if s["compare_label"] else "No comparison")
    shown.append(
        "Less credit notes" if params.get("notes", "1") == "1" else "Credit notes left out"
    )
    story = [
        _heading(
            kit,
            _letterhead(company),
            "ITEM-WISE SALES ANALYSIS",
            [period, " · ".join(shown), f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]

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

    compare = bool(s["compare_label"])
    heads = [(ia.BY_NAMES[a["by"]], False), ("Qty Sold (net)", True), ("Avg Rate ₹", True)]
    heads += [("Low – High ₹", True), ("Last Rate ₹", True), ("Sales Value ₹", True)]
    heads += [("Share", True)]
    if compare:
        heads.append((f"vs {s['compare_label']}", True))
    heads += [("Customers", True), ("Top Customer", False)]
    body = []
    for g in rows:
        x = out(g)
        name = f"{x['code']} · {x['name']}" if x["code"] else (x["name"] or "None")
        qty = "" if x["qty"] is None else f"{printout.indian(x['qty'])} {x['unit']}"
        spread = "" if x["low"] == x["high"] else f"{_rate(g['low'])} – {_rate(g['high'])}"
        row = [
            cell(name, x["group"] if a["by"] == "item" else f"{x['items']} items"),
            cell(qty, f"returned {x['returned']}" if x["returned"] else "", True, note_ink=RED),
            cell(_rate(g["avg"]), right=True),
            cell(spread, right=True),
            cell(_rate(g["last_rate"]), _dmy(g["last_date"]), right=True),
            cell(printout.indian(x["value"]), right=True),
            cell(f"{x['share']}%", right=True),
        ]
        if compare:
            ch = x["value_change"]
            row.append(
                cell(
                    "new"
                    if x["new"]
                    else ("" if ch is None else f"{'+' if Decimal(ch) >= 0 else ''}{ch}%"),
                    right=True,
                    ink=RED if ch and Decimal(ch) < 0 else LEAF if ch else INK,
                )
            )
        row += [cell(str(x["customers"]), right=True), cell(x["top_customer"])]
        body.append(row)
    total = [kit.cell(f"Total: {len(rows)} line{'s' if len(rows) != 1 else ''}", bold=True)]
    total += [kit.cell("")] * 4
    value = sum((g["value"] for g in rows), ZERO)
    total += [kit.cell(printout.indian(_money(value)), right=True, bold=True), kit.cell("")]
    if compare:
        ch = s["change"]
        total.append(kit.cell("" if ch is None else f"{ch}%", right=True, bold=True))
    total += [kit.cell(""), kit.cell("")]
    body.append(total)
    shares = [0.24, 0.1, 0.08, 0.12, 0.09, 0.11, 0.05]
    if compare:
        shares.append(0.07)
    shares.append(0.06)
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    return _build(
        story,
        landscape=True,
        footer_text=f"Item-wise Sales Analysis · {company.name} · {period}",
        mark=print_mark.mark(company),
        title="Item-wise Sales Analysis",
    )


class ItemSalesAnalysisPdfView(APIView):
    """GET companies/<id>/item-sales-analysis/pdf/ with the screen's choices (&download=1)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = analysis_pdf(company, params)
        stem = printout._slug(
            f"item-sales-analysis-{params.get('from', '')}-to-{params.get('to', '')}"
        )
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
