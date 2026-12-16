"""Reports › Sales › Item-wise › Rate Variance (Sidharth, 2026-12-16, preview
mockups/sales-rate-variance/1; fold-out lines under the main column headings).

Every sale made below the price list or party price, and every rate-difference
credit note, with what it gave away. Order rates from a party price or a price
list are locked (no override), so a sale goes below list only where no price was
found and the rate was typed, or by a rate-difference credit note afterwards.

* "Compare With" "Price list on the day": a locked line's list rate is its order
  rate; a typed line's is what the customer's price list gave on the invoice
  date (none: nothing to compare). "Last rate to this customer": the rate on the
  customer's previous invoice line of the same item and unit.
* A rate-difference credit note is a line of its own (by note date): list rate
  = the rate billed, sold at = the new rate, given away = its taxable value.
* Given away = (compare rate − rate sold at) × qty, in the line's own unit.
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
from core.models import ItemGroup, Ledger, PartyItemPrice, PriceList, SalesPerson
from core.price_lists import find_price, is_locked
from selling.api import VIEW, _check, _company
from selling.item_analysis import _branch_q
from selling.models import CreditNote, CreditNoteLine, SalesInvoice, SalesInvoiceLine

ZERO = Decimal("0")
HUNDRED = Decimal("100")
CENT = Decimal("0.005")
COMPARES = ("list", "last")
TYPED, BELOW_LAST, RATE_NOTE = "Typed", "Below last rate", "Rate credit note"
_money = ia._money
_dmy = ia._dmy


def _qty(v) -> str:
    t = f"{v:f}"
    return t.rstrip("0").rstrip(".") if "." in t else t


def _rate(v) -> str | None:
    return None if v is None else str(Decimal(v).quantize(Decimal("0.01")))


def _pct(part, whole) -> Decimal | None:
    if not whole:
        return None
    return (part * HUNDRED / whole).quantize(Decimal("0.1"))


def _lines(company, start, end, params):
    q = SalesInvoiceLine.objects.filter(
        invoice__company=company,
        invoice__status=SalesInvoice.SUBMITTED,
        invoice__invoice_date__gte=start,
        invoice__invoice_date__lte=end,
    )
    if (b := params.get("branch", "")).isdigit():
        q = q.filter(_branch_q(b, "invoice__"))
    if (c := params.get("customer", "")).isdigit():
        q = q.filter(invoice__customer_id=int(c))
    if (m := params.get("salesman", "")).isdigit():
        q = q.filter(note_line__order_line__order__salesman_id=int(m))
    if (g := params.get("group", "")).isdigit():
        q = q.filter(item__item_group_id__in=ia._subtree(int(g)))
    return q


def facts(company, start, end, params) -> tuple[list[dict], dict]:
    """The lines below the compare rate, and the counts the tiles need."""
    how = params.get("compare", "list") or "list"
    if how not in COMPARES:
        raise ValidationError({"compare": ["Pick list or last."]})
    lines = list(
        _lines(company, start, end, params).select_related(
            "invoice__customer__party",
            "item",
            "unit",
            "note_line__order_line__order__salesman",
        )
    )
    counts = {"lines": len(lines), "typed": 0, "above": 0, "typed_items": set()}
    sales_by_salesman: dict[str, Decimal] = defaultdict(lambda: ZERO)
    earlier: dict[tuple, list] = defaultdict(list)
    if how == "last":
        before = SalesInvoiceLine.objects.filter(
            invoice__company=company,
            invoice__status=SalesInvoice.SUBMITTED,
            invoice__invoice_date__lte=end,
            invoice__customer_id__in={ln.invoice.customer_id for ln in lines},
            item_id__in={ln.item_id for ln in lines},
        ).values_list(
            "id", "invoice__customer_id", "item_id", "unit_id", "invoice__invoice_date", "rate"
        )
        for pk, cust, item, unit, day, rate in before:
            earlier[(cust, item, unit)].append((day, pk, rate))
        for v in earlier.values():
            v.sort()
    found: dict = {}
    out = []
    for ln in lines:
        inv = ln.invoice
        ol = ln.note_line.order_line
        order = ol.order
        salesman = order.salesman.name if order.salesman else ""
        sales_by_salesman[salesman] += ln.taxable
        typed = not is_locked(ol.rate_source)
        if typed:
            counts["typed"] += 1
            counts["typed_items"].add(ln.item_id)
        if how == "list":
            if not typed:
                listed = ol.rate
            else:
                party = inv.customer.party
                key = (
                    party.pk if party else None,
                    ln.item_id,
                    ln.unit_id,
                    inv.invoice_date,
                    ln.qty,
                )
                if key not in found:
                    found[key] = find_price(party, ln.item, ln.unit, ln.qty, inv.invoice_date).rate
                listed = found[key] or None
        else:
            prior = [
                r
                for d, pk, r in earlier.get((inv.customer_id, ln.item_id, ln.unit_id), [])
                if (d, pk) < (inv.invoice_date, ln.pk)
            ]
            listed = prior[-1] if prior else None
        if listed is None:
            continue
        diff = ln.rate - listed
        if diff >= CENT:
            counts["above"] += 1
            continue
        if diff > -CENT:
            continue
        out.append(
            {
                "key": f"invoice-{ln.pk}",
                "kind": "invoice",
                "id": inv.pk,
                "line_id": ln.pk,
                "number": inv.number,
                "date": inv.invoice_date,
                "customer_id": inv.customer_id,
                "customer": inv.customer.name,
                "salesman": salesman,
                "item_id": ln.item_id,
                "unit_id": ln.unit_id,
                "code": ln.item.item_number,
                "item": ln.item.name,
                "qty": ln.qty,
                "unit": ln.unit.short_name or ln.unit.name,
                "list": listed,
                "rate": ln.rate,
                "given": ((listed - ln.rate) * ln.qty).quantize(Decimal("0.01")),
                "how": TYPED if how == "list" else BELOW_LAST,
                "order_id": order.pk,
                "order": order.number,
                "source": ol.rate_source or TYPED,
            }
        )
    notes = []
    if params.get("notes", "1") == "1":
        q = CreditNoteLine.objects.filter(
            note__company=company,
            note__status=CreditNote.SUBMITTED,
            note__kind=CreditNote.RATE,
            note__note_date__gte=start,
            note__note_date__lte=end,
        )
        if (b := params.get("branch", "")).isdigit():
            q = q.filter(_branch_q(b, "note__"))
        if (c := params.get("customer", "")).isdigit():
            q = q.filter(note__customer_id=int(c))
        if (m := params.get("salesman", "")).isdigit():
            q = q.filter(invoice_line__note_line__order_line__order__salesman_id=int(m))
        if (g := params.get("group", "")).isdigit():
            q = q.filter(item__item_group_id__in=ia._subtree(int(g)))
        for cl in q.select_related(
            "note__customer",
            "item",
            "unit",
            "invoice_line__note_line__order_line__order__salesman",
        ):
            order = cl.invoice_line.note_line.order_line.order
            new = cl.new_rate if cl.new_rate is not None else cl.rate
            notes.append(
                {
                    "key": f"note-{cl.pk}",
                    "kind": "note",
                    "id": cl.note_id,
                    "line_id": cl.invoice_line_id,
                    "number": cl.note.number,
                    "date": cl.note.note_date,
                    "customer_id": cl.note.customer_id,
                    "customer": cl.note.customer.name,
                    "salesman": order.salesman.name if order.salesman else "",
                    "item_id": cl.item_id,
                    "unit_id": cl.unit_id,
                    "code": cl.item.item_number,
                    "item": cl.item.name,
                    "qty": cl.qty,
                    "unit": cl.unit.short_name or cl.unit.name,
                    "list": cl.invoice_line.rate,
                    "rate": new,
                    "given": cl.taxable,
                    "how": RATE_NOTE,
                    "order_id": order.pk,
                    "order": order.number,
                    "source": "",
                }
            )
    counts["sales_by_salesman"] = dict(sales_by_salesman)
    counts["notes"] = len({n["id"] for n in notes})
    counts["notes_total"] = sum((n["given"] for n in notes), ZERO)
    counts["note_numbers"] = sorted({n["number"] for n in notes})
    for x in out + notes:
        x["diff"] = x["rate"] - x["list"]
        x["pct"] = _pct(x["diff"], x["list"])
    return out + notes, counts


SEARCHES = {
    "date_text": ("date_text",),
    "number": ("number",),
    "customer_text": ("customer",),
    "salesman_text": ("salesman",),
    "item_text": ("code", "item"),
}
SORTS = {
    "date": "date",
    "number": "number",
    "customer": "customer",
    "salesman": "salesman",
    "item": "item",
    "qty": "qty",
    "list": "list",
    "rate": "rate",
    "diff": "diff",
    "pct": "pct",
    "given": "given",
}


def report_data(company, params) -> dict:
    today = timezone.localdate()
    start = ia._day(params, "from") or today.replace(day=1)
    end = ia._day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    every, counts = facts(company, start, end, params)
    for x in every:
        x["date_text"] = _dmy(x["date"])
    rows = list(every)
    for field, keys in SEARCHES.items():
        for word in paging.words(params.get(field, "")):
            w = word.lower()
            rows = [x for x in rows if any(w in str(x[k] or "").lower() for k in keys)]
    rows.sort(key=lambda x: (x["date"], x["number"]), reverse=True)
    sort = params.get("sort", "")
    if f := SORTS.get(sort.removeprefix("-")):

        def value(x):
            v = x[f]
            return v.lower() if isinstance(v, str) else v

        have = [x for x in rows if x[f] not in (None, "")]
        empty = [x for x in rows if x[f] in (None, "")]
        have.sort(key=value, reverse=sort.startswith("-"))
        rows = have + empty
    return {"start": start, "end": end, "every": every, "counts": counts, "rows": rows}


def _share(given, sales) -> str | None:
    if not sales:
        return None
    return str((given * HUNDRED / sales).quantize(Decimal("0.01")))


def _expired_prices(today) -> int:
    """Customers' own prices whose Valid Upto has passed with no newer price for
    the same item and unit: orders at them stop at rate 0."""
    rows = PartyItemPrice.objects.filter(side=PriceList.SELLING).values_list(
        "party_id", "item_id", "unit_id", "from_date", "valid_upto"
    )
    latest: dict[tuple, tuple] = {}
    for party, item, unit, start, upto in rows:
        k = (party, item, unit)
        if k not in latest or start > latest[k][0]:
            latest[k] = (start, upto)
    return sum(1 for start, upto in latest.values() if upto is not None and upto < today)


def summary(a: dict) -> dict:
    every, c = a["every"], a["counts"]
    invoice_rows = [x for x in every if x["kind"] == "invoice"]
    given = sum((x["given"] for x in every), ZERO)
    at_list = sum((x["list"] * x["qty"] for x in every), ZERO)
    salesmen: dict[str, dict] = {}
    customers: dict[int, dict] = {}
    for x in every:
        s = salesmen.setdefault(x["salesman"], {"lines": 0, "given": ZERO})
        s["lines"] += 1
        s["given"] += x["given"]
        cu = customers.setdefault(
            x["customer_id"], {"name": x["customer"], "lines": 0, "given": ZERO}
        )
        cu["lines"] += 1
        cu["given"] += x["given"]
    by_salesman = [
        {
            "name": name or "No salesman",
            "lines": s["lines"],
            "given": _money(s["given"]),
            "share": None
            if not c["sales_by_salesman"].get(name)
            else str(
                (s["given"] * HUNDRED / c["sales_by_salesman"][name]).quantize(Decimal("0.01"))
            ),
        }
        for name, s in sorted(salesmen.items(), key=lambda kv: -kv[1]["given"])
    ]
    by_customer = [
        {"id": pk, "name": cu["name"], "lines": cu["lines"], "given": _money(cu["given"])}
        for pk, cu in sorted(customers.items(), key=lambda kv: -kv[1]["given"])
    ]
    watch = []
    if c["notes"]:
        nums = ", ".join(c["note_numbers"][:3]) + (" …" if len(c["note_numbers"]) > 3 else "")
        watch.append(
            {
                "kind": "notes",
                "label": "Rate credit notes",
                "note": f"₹{printout.indian(_money(c['notes_total']))} given back after billing "
                f"({nums})",
            }
        )
    if c["typed_items"]:
        n = len(c["typed_items"])
        watch.append(
            {
                "kind": "noprice",
                "label": "No price",
                "note": f"{n} item{'s' if n != 1 else ''} sold with no price list rate: "
                "rate typed freely",
            }
        )
    if expired := _expired_prices(timezone.localdate()):
        watch.append(
            {
                "kind": "expired",
                "label": "Expired price",
                "note": f"{expired} party price{'s' if expired != 1 else ''} expired: "
                "orders will stop at rate 0",
            }
        )
    return {
        "below": len(invoice_rows),
        "lines": c["lines"],
        "given": _money(given),
        "typed": c["typed"],
        "notes": c["notes"],
        "notes_total": _money(c["notes_total"]),
        "above": c["above"],
        "discount": None if _pct(given, at_list) is None else str(_pct(given, at_list)),
        "by_salesman": by_salesman,
        "by_customer": by_customer[:10],
        "watch": watch,
    }


def out(x: dict) -> dict:
    return {
        "key": x["key"],
        "kind": x["kind"],
        "id": x["id"],
        "number": x["number"],
        "date": x["date"],
        "customer": x["customer"],
        "salesman": x["salesman"],
        "item_id": x["item_id"],
        "code": x["code"],
        "item": x["item"],
        "qty": _qty(x["qty"]),
        "unit": x["unit"],
        "list": _rate(x["list"]),
        "rate": _rate(x["rate"]),
        "diff": _rate(x["diff"]),
        "pct": None if x["pct"] is None else str(x["pct"]),
        "given": _money(x["given"]),
        "how": x["how"],
    }


def trail_of(company, a: dict, key: str) -> list[dict]:
    """Under one line: its order, then the last 3 rates to this customer for the
    same item and unit before it."""
    x = next((r for r in a["every"] if r["key"] == key), None)
    if x is None:
        return []
    rows = [
        {
            "kind": "order",
            "id": x["order_id"],
            "number": x["order"],
            "date": None,
            "qty": "",
            "unit": "",
            "rate": None,
            "note": x["source"] or "Typed",
        }
    ]
    q = (
        SalesInvoiceLine.objects.filter(
            invoice__company=company,
            invoice__status=SalesInvoice.SUBMITTED,
            invoice__customer_id=x["customer_id"],
            item_id=x["item_id"],
            unit_id=x["unit_id"],
            invoice__invoice_date__lte=x["date"],
        )
        .exclude(pk=x["line_id"])
        .order_by("-invoice__invoice_date", "-pk")
        .values("invoice_id", "invoice__number", "invoice__invoice_date", "qty", "rate")[:3]
    )
    for r in q:
        rows.append(
            {
                "kind": "invoice",
                "id": r["invoice_id"],
                "number": r["invoice__number"],
                "date": r["invoice__invoice_date"],
                "qty": _qty(r["qty"]),
                "unit": x["unit"],
                "rate": _rate(r["rate"]),
                "note": "earlier rate",
            }
        )
    return rows


def _pickers(company) -> dict:
    return {
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
        "groups": [
            {"id": g.pk, "name": g.name}
            for g in ItemGroup.objects.filter(is_active=True).order_by("name")
        ],
        "customers": [
            {"id": pk, "name": n}
            for pk, n in Ledger.objects.filter(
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


class SalesRateVarianceView(APIView):
    """GET companies/<id>/sales-rate-variance/?from=&to=&compare=list|last&customer=
    &salesman=&group=&branch=&notes=1&page=&sort= and the searches. ?all=1: every
    line. ?trail=<key>: the order and earlier rates under one line."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        a = report_data(company, params)
        if key := params.get("trail", ""):
            return Response({"results": trail_of(company, a, key)})
        rows = a["rows"]
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "to": a["end"],
            "summary": summary(a),
            "totals": {"given": _money(sum((x["given"] for x in rows), ZERO))},
        }
        return ia.paging_response(params, head, rows, out)


# The print -------------------------------------------------------------------------


def variance_pdf(company, params) -> bytes:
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
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    how = "Price list on the day" if params.get("compare", "list") != "last" else "Last rate"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "SALES RATE VARIANCE",
            [period, f"Compared with: {how}", f"Given away ₹{printout.indian(s['given'])}"],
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

    heads = [("Date", False), ("Invoice / Credit Note", False), ("Customer", False)]
    heads += [("Salesman", False), ("Item", False), ("Qty", True), ("List Rate ₹", True)]
    heads += [("Sold At ₹", True), ("Diff ₹", True), ("Diff %", True), ("Given Away ₹", True)]
    heads.append(("How", False))
    body = []
    for x in rows:
        body.append(
            [
                cell(_dmy(x["date"])),
                cell(x["number"]),
                cell(x["customer"]),
                cell(x["salesman"]),
                cell(f"{x['code']} {x['item']}".strip()),
                cell(f"{_qty(x['qty'])} {x['unit']}", right=True),
                cell(_rate(x["list"]), right=True),
                cell(_rate(x["rate"]), right=True),
                cell(_rate(x["diff"]), right=True, ink=RED),
                cell("" if x["pct"] is None else f"{x['pct']}%", right=True, ink=RED),
                cell(printout.indian(_money(x["given"])), right=True, ink=RED),
                cell(x["how"]),
            ]
        )
    total = sum((x["given"] for x in rows), ZERO)
    body.append(
        [kit.cell(f"Total: {len(rows)} line{'s' if len(rows) != 1 else ''}", bold=True)]
        + [kit.cell("")] * 9
        + [kit.cell(printout.indian(_money(total)), right=True, bold=True), kit.cell("")]
    )
    shares = [0.06, 0.11, 0.13, 0.07, 0.17, 0.07, 0.07, 0.07, 0.06, 0.05, 0.07]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    return _build(
        story,
        landscape=True,
        footer_text=f"Sales Rate Variance · {company.name} · {period}",
        mark=print_mark.mark(company),
        title="Sales Rate Variance",
    )


class SalesRateVariancePdfView(APIView):
    """GET companies/<id>/sales-rate-variance/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        pdf = variance_pdf(company, params)
        stem = printout._slug(
            f"sales-rate-variance-{params.get('from', '')}-to-{params.get('to', '')}"
        )
        response = HttpResponse(pdf, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
