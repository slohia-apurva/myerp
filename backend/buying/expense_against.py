"""Expense bills tracked against a purchase or sales bill (Sidharth, 2026-12-01,
previews mockups/expense-tracking/1-3, approved "this is ok. just that the
expenses can be tagged on a submitted expense invoice later also").

A bill without goods receipt (freight, loading, clearing, bagging...) may name,
in its "Expense Against" box, the submitted Purchase Invoices or Sales Invoices
it was spent for, each with an amount before GST. One line takes the bill's
whole taxable value when no amount is given; several lines split it, and the
amounts may come to less than the bill but never more. It is tracking only:
nothing posts, and stock cost, GST and the books stay as they are.

The tags are saved with the draft, and can be added or changed after Submit
(PUT purchase-invoices/<id>/expense-against/); each change shows in Activity.
The bill they point to shows them in its Connections box ("Expenses Against
It", posting/connections.py), and Reports › Purchase › Expenses Against Bills
lists them with totals.
"""

from __future__ import annotations

from decimal import Decimal

from django.db.models import Q
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit import recorder
from buying.api import CREATE, VIEW, _check, _company
from buying.models import ExpenseAgainst, PurchaseInvoice
from core import paging
from core.api import Signed
from tenancy.context import tenant_atomic

ZERO = Decimal("0")
PURCHASE, SALES = "purchase_invoice", "sales_invoice"
KINDS = {PURCHASE: "Purchase Invoice", SALES: "Sales Invoice"}
SEARCH_LIMIT = 20
UNLINKED_SHOWN = 100


def _s(value: Decimal | None) -> str:
    return format(value if value is not None else ZERO, ".2f")


def _sales_invoices():
    from selling.models import SalesInvoice

    return SalesInvoice.objects


def bill_date(bill):
    return getattr(bill, "posting_date", None) or getattr(bill, "invoice_date", None)


def bill_party(bill) -> str:
    led = getattr(bill, "supplier", None) or getattr(bill, "customer", None)
    return led.name if led else ""


def bill_out(kind: str, bill) -> dict:
    """A bill an expense can be put against, as the pickers and the box show it."""
    return {
        "kind": kind,
        "kind_label": KINDS[kind],
        "bill": bill.pk,
        "number": bill.number,
        "party": bill_party(bill),
        "bill_no": getattr(bill, "bill_no", ""),  # the supplier's invoice number
        "date": bill_date(bill),
        "value": _s(bill.taxable_total),
        "status": bill.status,
    }


def rows_out(inv: PurchaseInvoice) -> list[dict]:
    out = []
    for a in inv.against.select_related("purchase_invoice__supplier", "sales_invoice__customer"):
        kind = PURCHASE if a.purchase_invoice_id else SALES
        out.append({**bill_out(kind, a.bill), "amount": _s(a.amount)})
    return out


def _target(company, kind: str, pk: int, inv: PurchaseInvoice):
    if kind == PURCHASE:
        bill = PurchaseInvoice.objects.filter(pk=pk, company=company).first()
        if bill is not None and bill.pk == inv.pk:
            raise ValidationError({"against": ["A bill cannot be an expense against itself."]})
    else:
        bill = _sales_invoices().filter(pk=pk, company=company).first()
    if bill is None:
        raise ValidationError({"against": [f"Pick a {KINDS[kind]} of this company."]})
    if bill.status != "submitted":
        raise ValidationError(
            {"against": [f"{bill.number or 'That draft'}: pick a submitted {KINDS[kind]}."]}
        )
    return bill


def set_rows(inv: PurchaseInvoice, rows: list[dict]) -> None:
    """Replace the bill's tags. `rows`: [{kind, bill, amount (blank = all of it)}]."""
    if inv.kind != PurchaseInvoice.DIRECT:
        raise ValidationError(
            {"against": ["Only a bill without goods receipt is tracked against another bill."]}
        )
    if inv.status == PurchaseInvoice.CANCELLED:
        raise ValidationError({"against": ["This bill is cancelled."]})
    from buying import landed_cost

    if inv.status == PurchaseInvoice.SUBMITTED and landed_cost.loading_lines(inv):
        raise ValidationError(
            {
                "against": [
                    "This bill's cost was added to the goods named here. To change them, "
                    "cancel the bill and enter it again."
                ]
            }
        )
    made, seen = [], set()
    for n, row in enumerate(rows, start=1):
        kind = row["kind"]
        bill = _target(inv.company, kind, row["bill"], inv)
        landed_cost.check_target(inv, kind, bill)
        if (kind, bill.pk) in seen:
            raise ValidationError({"against": [f"{bill.number} is picked twice."]})
        seen.add((kind, bill.pk))
        amount = row.get("amount")
        if not amount:
            if len(rows) > 1:
                words = f"Line {n}: give the amount for {bill.number}."
                raise ValidationError({"against": [words]})
            amount = landed_cost.stock_cost(inv) or inv.taxable_total
        if amount <= 0:
            raise ValidationError(
                {"against": ["Add the bill's lines first: there is no amount to track yet."]}
            )
        made.append(
            ExpenseAgainst(
                invoice=inv,
                position=n,
                purchase_invoice=bill if kind == PURCHASE else None,
                sales_invoice=bill if kind == SALES else None,
                amount=amount,
            )
        )
    _within(inv, sum((a.amount for a in made), ZERO))
    inv.against.all().delete()
    ExpenseAgainst.objects.bulk_create(made)


def _within(inv: PurchaseInvoice, total: Decimal) -> None:
    if total > inv.taxable_total:
        raise ValidationError(
            {
                "against": [
                    f"The amounts come to ₹{_s(total)}, more than this bill's "
                    f"₹{_s(inv.taxable_total)} before GST."
                ]
            }
        )


def check(inv: PurchaseInvoice) -> None:
    """After a draft's lines change: the tags may not come to more than the bill."""
    _within(inv, sum((a.amount for a in inv.against.all()), ZERO))


def words(inv: PurchaseInvoice) -> str | None:
    """For Activity: "AOL/PI/2627/00031 12000.00; AOL/SI/2627/00012 6500.00"."""
    return (
        "; ".join(
            f"{a.bill.number} {_s(a.amount)}"
            for a in inv.against.select_related("purchase_invoice", "sales_invoice")
        )
        or None
    )


class AgainstSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=list(KINDS))
    bill = serializers.IntegerField()
    amount = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, allow_null=True
    )


class AgainstListSerializer(serializers.Serializer):
    against = AgainstSerializer(many=True)


def _money(v) -> str:
    from buying.invoice_pdf import _money as m

    return m(v)


def print_tables(inv: PurchaseInvoice) -> list[dict]:
    """For the purchase invoice print (buying/invoice_pdf.py): the bills an
    expense bill was spent for, and the expense bills against this bill."""
    tables = []
    if inv.kind == PurchaseInvoice.DIRECT:
        rows = rows_out(inv)
        if rows:
            total = sum((Decimal(r["amount"]) for r in rows), ZERO)
            tables.append(
                {
                    "title": "Expense Against",
                    "heads": [
                        "Against",
                        "Bill",
                        "Party Invoice No",
                        "Party",
                        "Date",
                        "Bill Value ₹",
                        "Amount ₹",
                    ],
                    "right": [False, False, False, False, False, True, True],
                    "widths": [0.12, 0.17, 0.14, 0.23, 0.1, 0.12, 0.12],
                    "rows": [
                        [
                            r["kind_label"],
                            r["number"],
                            r["bill_no"],
                            r["party"],
                            r["date"].strftime("%d-%m-%Y") if r["date"] else "",
                            _money(Decimal(r["value"])),
                            _money(Decimal(r["amount"])),
                        ]
                        for r in rows
                    ],
                    "total": ["Total", "", "", "", "", "", _money(total)],
                    "note": f"₹{_money(total)} of this bill's ₹{_money(inv.taxable_total)} "
                    "before GST. For tracking only: the entries, stock cost and GST do not "
                    "change.",
                }
            )
    if inv.kind != PurchaseInvoice.SUPPLEMENTARY:
        links = [
            a
            for a in inv.expenses_against.select_related("invoice__supplier").prefetch_related(
                "invoice__expense_lines__booked_to"
            )
            if a.invoice.status == PurchaseInvoice.SUBMITTED
        ]
        if links:
            links.sort(key=lambda a: (a.invoice.posting_date or a.invoice.created_at.date(), a.pk))
            spent = sum((a.amount for a in links), ZERO)
            share = f", {spent * 100 / inv.taxable_total:.1f}% of" if inv.taxable_total else " of"
            tables.append(
                {
                    "title": "Expenses Against This Bill",
                    "heads": [
                        "Expense Bill",
                        "Supplier Invoice No",
                        "Date",
                        "Supplier",
                        "Booked To",
                        "Amount ₹",
                    ],
                    "right": [False, False, False, False, False, True],
                    "widths": [0.17, 0.15, 0.1, 0.2, 0.2, 0.18],
                    "rows": [
                        [
                            a.invoice.number,
                            a.invoice.bill_no,
                            a.invoice.posting_date.strftime("%d-%m-%Y")
                            if a.invoice.posting_date
                            else "",
                            a.invoice.supplier.name,
                            _what(a.invoice),
                            _money(a.amount),  # only the share for this bill
                        ]
                        for a in links
                    ],
                    "total": ["Total", "", "", "", "", _money(spent)],
                    "note": f"Expenses before GST ₹{_money(spent)}{share} this bill's "
                    f"₹{_money(inv.taxable_total)} before GST. For tracking only.",
                }
            )
    return tables


# Views -----------------------------------------------------------------------


class ExpenseAgainstView(APIView):
    """PUT {against: [...]}: change the tags of a bill without goods receipt, a
    draft or a submitted one (not a cancelled one)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def put(self, request, pk: int):
        from buying.invoices import _fresh, _invoice

        _check(request, CREATE)
        inv = _invoice(request, pk, lock=True)
        serializer = AgainstListSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        inv.save(update_fields=["notes"])  # opens its Activity entry; the tags fold into it
        set_rows(inv, [dict(r) for r in serializer.validated_data["against"]])
        recorder.touch(inv)
        return Response(_fresh(inv))


class BillSearchView(APIView):
    """GET ?kind=purchase_invoice|sales_invoice&q=...&not=ID: submitted bills of
    the company whose number or party has every word typed, newest first."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        kind = request.query_params.get("kind", PURCHASE)
        if kind == SALES:
            rows = _sales_invoices().filter(company=company).select_related("customer")
            party, order = "customer__name", ("-invoice_date", "-id")
        else:
            kind = PURCHASE
            rows = PurchaseInvoice.objects.filter(company=company).select_related("supplier")
            party, order = "supplier__name", ("-posting_date", "-id")
            if (skip := request.query_params.get("not", "")).isdigit():
                rows = rows.exclude(pk=int(skip))
        rows = rows.filter(status="submitted")
        for word in paging.words(request.query_params.get("q", "")):
            rows = rows.filter(Q(number__icontains=word) | Q(**{f"{party}__icontains": word}))
        return Response([bill_out(kind, b) for b in rows.order_by(*order)[:SEARCH_LIMIT]])


# The report -----------------------------------------------------------------


def _what(inv: PurchaseInvoice) -> str:
    """Where the expense bill was booked: its lines' ledgers."""
    names = []
    for ln in inv.expense_lines.all():
        name = ln.booked_to.name if ln.booked_to_id else (ln.ledger or ln.item or "")
        if str(name) and str(name) not in names:
            names.append(str(name))
    return ", ".join(names)


def _expense_out(inv: PurchaseInvoice, amount: Decimal | None) -> dict:
    return {
        "id": inv.pk,
        "number": inv.number,
        "date": inv.posting_date,
        "supplier": inv.supplier.name,
        "what": _what(inv),
        "taxable": _s(inv.taxable_total),
        "amount": _s(amount if amount is not None else inv.taxable_total),
    }


def _words_match(text: str, q: str) -> bool:
    text = text.lower()
    return all(w.lower() in text for w in paging.words(q))


def report(company, params) -> dict:
    """One row per submitted purchase or sales bill with submitted expense bills
    against it, dated in the period, with those bills under it; and the expense
    bills of the period not put against any bill."""
    start, end = params.get("from") or None, params.get("to") or None
    kind = params.get("kind", "")
    ledger = params.get("ledger", "")
    q = params.get("q", "").strip()

    links = ExpenseAgainst.objects.filter(
        invoice__company=company, invoice__status=PurchaseInvoice.SUBMITTED
    ).select_related(
        "invoice__supplier",
        "purchase_invoice__supplier",
        "sales_invoice__customer",
    )
    if ledger.isdigit():
        links = links.filter(invoice__expense_lines__booked_to_id=int(ledger)).distinct()
    purchase = Q(purchase_invoice__status="submitted")
    sales = Q(sales_invoice__status="submitted")
    if start:
        purchase &= Q(purchase_invoice__posting_date__gte=start)
        sales &= Q(sales_invoice__invoice_date__gte=start)
    if end:
        purchase &= Q(purchase_invoice__posting_date__lte=end)
        sales &= Q(sales_invoice__invoice_date__lte=end)
    if kind == "purchase":
        links = links.filter(purchase)
    elif kind == "sales":
        links = links.filter(sales)
    else:
        links = links.filter(purchase | sales)
    links = list(links.prefetch_related("invoice__expense_lines__booked_to"))

    groups: dict[tuple[str, int], dict] = {}
    for a in links:
        k = PURCHASE if a.purchase_invoice_id else SALES
        bill = a.bill
        g = groups.get((k, bill.pk))
        if g is None:
            g = groups[(k, bill.pk)] = {
                **bill_out(k, bill),
                "id": bill.pk,
                "bills": [],
                "_value": bill.taxable_total,
                "_spent": ZERO,
            }
        g["bills"].append(_expense_out(a.invoice, a.amount))
        g["_spent"] += a.amount
    rows = []
    for g in groups.values():
        names = [g["number"], g["party"]] + [f"{b['number']} {b['supplier']}" for b in g["bills"]]
        if q and not _words_match(" ".join(names), q):
            continue
        value, spent = g.pop("_value"), g.pop("_spent")
        g["bills"].sort(key=lambda b: (str(b["date"] or ""), b["number"]))
        g["expenses"] = _s(spent)
        g["share"] = _s(spent * 100 / value) if value else ""
        g["with_expenses"] = _s(value + spent) if g["kind"] == PURCHASE else ""
        rows.append(g)
    rows.sort(key=lambda r: (str(r["date"] or ""), r["number"]))

    value = sum((Decimal(r["value"]) for r in rows), ZERO)
    spent = sum((Decimal(r["expenses"]) for r in rows), ZERO)
    expense_bills = {b["id"] for r in rows for b in r["bills"]}
    totals = {
        "bills": len(rows),
        "value": _s(value),
        "expense_bills": len(expense_bills),
        "expenses": _s(spent),
        "share": _s(spent * 100 / value) if value else "",
    }

    unlinked = None
    if params.get("unlinked") == "1":
        loose = (
            PurchaseInvoice.objects.filter(
                company=company, kind=PurchaseInvoice.DIRECT, status=PurchaseInvoice.SUBMITTED
            )
            .filter(against__isnull=True)
            .select_related("supplier")
            .prefetch_related("expense_lines__booked_to")
        )
        if start:
            loose = loose.filter(posting_date__gte=start)
        if end:
            loose = loose.filter(posting_date__lte=end)
        if ledger.isdigit():
            loose = loose.filter(expense_lines__booked_to_id=int(ledger)).distinct()
        found = [
            b
            for b in loose.order_by("posting_date", "id")
            if not q or _words_match(f"{b.number} {b.supplier.name}", q)
        ]
        unlinked = {
            "count": len(found),
            "amount": _s(sum((b.taxable_total for b in found), ZERO)),
            "bills": [_expense_out(b, None) for b in found[:UNLINKED_SHOWN]],
        }

    from core.models import Ledger

    used = Ledger.objects.filter(
        company=company,
        pk__in=PurchaseInvoice.objects.filter(company=company, kind=PurchaseInvoice.DIRECT)
        .exclude(expense_lines__booked_to__isnull=True)
        .values("expense_lines__booked_to"),
    ).order_by("name")

    if params.get("all") == "1":
        page = {"count": len(rows), "page": 1, "pages": 1, "page_size": len(rows) or 1}
        shown = rows
    else:
        size = paging.PAGE_SIZE
        pages = max(1, -(-len(rows) // size))
        try:
            n = min(max(1, int(params.get("page", 1))), pages)
        except ValueError:
            n = 1
        page = {"count": len(rows), "page": n, "pages": pages, "page_size": size}
        shown = rows[(n - 1) * size : n * size]
    return {
        **page,
        "results": shown,
        "totals": totals,
        "unlinked": unlinked,
        "company_name": company.name,
        "ledgers": [{"id": led.pk, "name": led.name} for led in used],
    }


class ExpenseReportView(APIView):
    """GET ?from&to&kind=purchase|sales&ledger=ID&q=&unlinked=1&page=N (or all=1)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        return Response(report(company, request.query_params))
