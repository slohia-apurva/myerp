"""Reports › Purchase › Reverse Charge Register (Sidharth, 2026-12-01, preview
mockups/reverse-charge/4).

One row per submitted reverse charge bill (buying/reverse_charge.py) whose
posting date is in the dates: the supplier and whether it is registered,
unregistered or abroad, what was bought, the taxable value, the GST we pay,
whether its input credit can be claimed, our Self Invoice and whether the bill
is in GSTR-2B. Under it the figures for GSTR-3B: table 3.1(d) (inward supplies
liable to reverse charge, the tax paid in cash) and the input credit in 4A(2)
(import of services) and 4A(3) (other reverse charge).
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import reverse_charge
from buying.api import VIEW, _check, _company
from buying.models import Gstr2bLine, PurchaseInvoice
from core import paging
from core.api import Signed
from core.models import Party

ZERO = Decimal("0")
PAISE = Decimal("0.01")
ALL_LIMIT = 5000

REGISTERED, UNREGISTERED, ABROAD = "Registered", "Unregistered", "Abroad"
MATCHED, NOT_YET, NO_GSTIN = "Matched", "Not in 2B yet", "Not in 2B (no GSTIN)"
SHOW = {"unregistered", "abroad", "not_in_2b", "no_credit"}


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


def _who(party: Party | None) -> str:
    if party is not None and party.gst_type == Party.OVERSEAS:
        return ABROAD
    return UNREGISTERED if reverse_charge.needs_self_invoice(party) else REGISTERED


def _bills(company, params) -> list[dict]:
    start, end = _day(params, "from"), _day(params, "to")
    bills = PurchaseInvoice.objects.filter(
        company=company, status=PurchaseInvoice.SUBMITTED, reverse_charge=True
    ).select_related("supplier__party")
    if start:
        bills = bills.filter(posting_date__gte=start)
    if end:
        bills = bills.filter(posting_date__lte=end)
    if branch := params.get("branch", ""):
        bills = bills.filter(branch_id=branch if branch.isdigit() else 0)
    bills = list(
        bills.prefetch_related(
            "expense_lines__item", "expense_lines__ledger", "expense_lines__asset"
        )
    )
    in_2b = set(Gstr2bLine.objects.filter(invoice__in=bills).values_list("invoice_id", flat=True))
    out = []
    for inv in bills:
        party = inv.supplier.party
        who = _who(party)
        names = []
        for ln in inv.expense_lines.all():
            name = ln.label
            if name not in names:
                names.append(name)
        rate = max((ln.gst_rate for ln in inv.expense_lines.all()), default=ZERO)
        if inv.pk in in_2b:
            gstr2b = MATCHED
        else:
            gstr2b = NOT_YET if who == REGISTERED else NO_GSTIN
        out.append(
            {
                "id": inv.pk,
                "number": inv.number,
                "date": inv.posting_date,
                "bill_no": inv.bill_no,
                "bill_date": inv.bill_date,
                "supplier": inv.supplier.name,
                "gstin": (party.gstin if party else "") or "",
                "who": who,
                "service": ", ".join(names),
                "rate": f"{rate.normalize():f}" if rate else "0",
                "taxable": inv.taxable_total,
                "igst": inv.igst_total,
                "cgst": inv.cgst_total,
                "sgst": inv.sgst_total,
                "tax": inv.igst_total + inv.cgst_total + inv.sgst_total,
                "input_credit": inv.rcm_input_credit,
                "self_invoice_no": inv.self_invoice_no,
                "gstr2b": gstr2b,
            }
        )
    return out


SEARCHES = {
    "number": ["number", "bill_no", "self_invoice_no"],
    "supplier": ["supplier", "gstin", "who"],
    "service": ["service"],
    "gstr2b": ["gstr2b"],
    "date": ["date", "bill_date"],
}
SORTS = {
    "date": "date",
    "number": "number",
    "supplier": "supplier",
    "service": "service",
    "taxable": "taxable",
    "igst": "igst",
    "cgst": "cgst",
    "sgst": "sgst",
    "self_invoice": "self_invoice_no",
    "gstr2b": "gstr2b",
}


def _text(v) -> str:
    if isinstance(v, datetime.date):
        return v.strftime("%d-%m-%Y")
    return str(v or "")


def rows_for(company, params) -> tuple[list[dict], list[dict]]:
    """(every bill in the dates and branch, the bills picked and sorted)."""
    every = _bills(company, params)
    rows = every
    show = params.get("show", "")
    if show and show not in SHOW:
        raise ValidationError({"show": [f"Pick one of {', '.join(sorted(SHOW))}."]})
    if show == "unregistered":
        rows = [x for x in rows if x["who"] == UNREGISTERED]
    elif show == "abroad":
        rows = [x for x in rows if x["who"] == ABROAD]
    elif show == "not_in_2b":
        rows = [x for x in rows if x["gstr2b"] == NOT_YET]
    elif show == "no_credit":
        rows = [x for x in rows if not x["input_credit"]]
    for name, keys in SEARCHES.items():
        for word in paging.words(params.get(name, "")):
            w = word.lower()
            rows = [x for x in rows if any(w in _text(x[k]).lower() for k in keys)]
    rows.sort(key=lambda x: (x["date"], x["number"]))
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


def gstr3b(rows: list[dict]) -> dict:
    """The GSTR-3B figures of these bills: 3.1(d) the tax to pay on reverse
    charge; 4A(2) and 4A(3) the input credit that can be claimed back."""

    def add(pick) -> dict:
        got = [x for x in rows if pick(x)]
        return {
            k: _money(sum((x[k] for x in got), ZERO)) for k in ("taxable", "igst", "cgst", "sgst")
        } | {"bills": len(got)}

    return {
        "liability": add(lambda x: True),
        "import_credit": add(lambda x: x["input_credit"] and x["who"] == ABROAD),
        "other_credit": add(lambda x: x["input_credit"] and x["who"] != ABROAD),
        "no_credit": add(lambda x: not x["input_credit"]),
    }


def out(x: dict) -> dict:
    keep = dict(x)
    for k in ("taxable", "igst", "cgst", "sgst", "tax"):
        keep[k] = _money(keep[k])
    return keep


class RcmRegisterView(APIView):
    """GET companies/<id>/reverse-charge-register/?from=&to=&branch=&show=unregistered|
    abroad|not_in_2b|no_credit&page=&sort= and the searches (number, supplier, service,
    gstr2b, date). ?all=1: every row. The GSTR-3B box counts every bill in the dates
    and branch, whatever is picked below it."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        every, rows = rows_for(company, params)
        head = {
            "company_name": company.name,
            "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
            "gstr3b": gstr3b(every),
            "totals": {
                k: _money(sum((x[k] for x in rows), ZERO))
                for k in ("taxable", "igst", "cgst", "sgst", "tax")
            },
        }
        count = len(rows)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError(
                    {"detail": f"{count:,} bills is too many to print. Narrow the dates."}
                )
            return Response({**head, "count": count, "results": [out(x) for x in rows]})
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
                "results": [out(x) for x in rows[(page - 1) * size : page * size]],
            }
        )
