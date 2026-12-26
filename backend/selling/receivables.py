"""Reports › Sales › Accounts Receivable (Sidharth, 2026-11-28, previews
mockups/accounts-receivable/1 to 4): what each customer owes the company on a
day, invoice by invoice, aged by days past the due date. It mirrors Accounts
Payable (buying/payables.py) and shares its working.

An open bill is a submitted sales invoice or a customer's opening bill from the
old books (Dr side). What is still owed on it is its total, less:
* credit notes against it (returns and rate differences);
* receipts (selling/receipts.py), with any TDS the customer deducted on them.
That is exactly what the invoice debited to the customer's ledger, less what the
notes and receipts credited. A receipt's "On Account" advance is a line of its
own (minus) until set against bills. Due dates are the invoice's own (its credit term's parts);
credit notes come off the latest due date first.

The customers view adds the customer's Credit Limit (on its ledger, 0 = none)
and marks "Over Limit" when Total Due is above it; ?over_limit=1 keeps only
those customers.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.db.models import Q
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.payables import (
    BILL_LABELS,
    DUE_LABELS,
    ZERO,
    Bill,
    _day,
    _number,
    _page,
    _search,
    _sort,
    dmy,
    group_ids,
    money,
    party_groups,
)
from core.api import Signed
from core.models import DR, Ledger, LedgerOpeningBill, SalesPerson
from selling.api import VIEW, _check, _company
from selling.models import CreditNote, SalesInvoice


@dataclass
class Asked:
    as_on: object
    by_bill: bool
    branch: int | None
    salesman: int | None
    customer: int | None
    overdue: bool
    over_limit: bool
    group: int | None = None

    @property
    def labels(self) -> list[str]:
        return BILL_LABELS if self.by_bill else DUE_LABELS


def asked(params) -> Asked:
    import datetime

    age_by = params.get("age_by", "due")
    if age_by not in ("due", "bill"):
        raise ValidationError({"age_by": ["Pick Due Date or Invoice Date."]})
    return Asked(
        as_on=_day(params, "as_on", datetime.date.today()),
        by_bill=age_by == "bill",
        branch=_number(params, "branch"),
        salesman=_number(params, "salesman"),
        customer=_number(params, "ledger"),
        overdue=params.get("overdue") == "1",
        over_limit=params.get("over_limit") == "1",
        group=_number(params, "group"),
    )


def open_bills(company, a: Asked, settled: bool = False) -> list[Bill]:
    """Every customer invoice with something still owed (or overpaid) on the day.
    Bill.supplier holds the customer's ledger; Bill.our_no the customer's PO."""
    invoices = (
        SalesInvoice.objects.filter(
            company=company, status=SalesInvoice.SUBMITTED, invoice_date__lte=a.as_on
        )
        .select_related("customer__party__credit_term", "customer__salesman")
        .prefetch_related("dues", "delivery_notes__order")
    )
    ledgers = Ledger.objects.filter(company=company, party_side="customer")
    if a.branch:
        invoices = invoices.filter(branch_id=a.branch)
    if a.salesman:
        invoices = invoices.filter(customer__salesman_id=a.salesman)
        ledgers = ledgers.filter(salesman_id=a.salesman)
    if a.customer:
        invoices = invoices.filter(customer_id=a.customer)
        ledgers = ledgers.filter(pk=a.customer)
    within = group_ids(company, "sundry_debtors", a.group)
    if within is not None:
        invoices = invoices.filter(customer__group_id__in=within)
        ledgers = ledgers.filter(group_id__in=within)
    bills: dict[int, Bill] = {}
    for inv in invoices:
        pos = []
        for dn in inv.delivery_notes.all():
            po = dn.order.customer_po_no
            if po and po not in pos:
                pos.append(po)
        bills[inv.pk] = Bill(
            key=f"si-{inv.pk}",
            supplier=inv.customer,
            invoice_id=inv.pk,
            bill_no=inv.number,
            our_no=", ".join(pos),
            bill_date=inv.invoice_date,
            amount=inv.total,
            parts=[[d.due_date, d.amount] for d in inv.dues.all()],
            branch_id=inv.branch_id,
            # An export in the customer's currency, booked at the invoice's rate:
            # a receipt settles it in that currency (selling/receipts.py).
            currency=_fc(inv.export_currency),
            rate=inv.export_rate if _fc(inv.export_currency) != "INR" else None,
        )
    if bills:
        for inv_id, number, total in (
            CreditNote.objects.filter(
                invoice_id__in=list(bills), status=CreditNote.SUBMITTED, note_date__lte=a.as_on
            )
            .order_by("note_date", "id")
            .values_list("invoice_id", "number", "total")
        ):
            b = bills[inv_id]
            b.dn += total
            b.dn_notes.append(number)
    out = list(bills.values())
    # Opening bills from the old books: no branch, so only for all branches.
    if not a.branch:
        for ob in (
            LedgerOpeningBill.objects.filter(ledger__in=ledgers, bill_date__lte=a.as_on)
            .select_related("ledger__party__credit_term", "ledger__salesman", "ledger__currency")
            .order_by("bill_date", "id")
        ):
            signed = ob.amount if ob.side == DR else -ob.amount
            out.append(
                Bill(
                    key=f"ob-{ob.pk}",
                    supplier=ob.ledger,
                    invoice_id=None,
                    bill_no=ob.ref,
                    our_no="Opening",
                    bill_date=ob.bill_date,
                    amount=signed,
                    parts=[[ob.due_date or ob.bill_date, signed]],
                    opening_id=ob.pk,
                    currency=_fc(ob.ledger.currency.code if ob.ledger.currency_id else ""),
                    rate=ob.rate if ob.ledger.currency_id else None,
                )
            )
    _receipts(company, a, out, ledgers)
    from posting.journal import bill_lines

    bill_lines(company, a.as_on, out, ledgers, a.branch, "customer")
    for b in out:
        b.settle(a.as_on, a.by_bill)
    if not settled:  # the receipt advice shows bills a receipt settled in full
        out = [b for b in out if b.balance != 0]
    if a.overdue:
        out = [b for b in out if b.late > 0 and b.balance > 0]
    return out


def _receipts(company, a: Asked, out: list[Bill], ledgers) -> None:
    """Receipts set against the bills (submitted, dated by the day): what came
    in goes to "Received", the customer's TDS to `tds`; bills already in a draft
    receipt; and each receipt's "On Account" advance as a line of its own."""
    from selling.models import Receipt, ReceiptAdvanceUse, ReceiptLine

    by_inv = {b.invoice_id: b for b in out if b.invoice_id}
    by_ob = {b.opening_id: b for b in out if b.opening_id}
    if by_inv or by_ob:
        lines = ReceiptLine.objects.filter(
            Q(invoice_id__in=list(by_inv)) | Q(opening_bill_id__in=list(by_ob))
        ).exclude(receipt__status=Receipt.CANCELLED)
        for inv_id, ob_id, rid, number, status, day, amount, tds, section in lines.order_by(
            "receipt__receipt_date", "receipt_id"
        ).values_list(
            "invoice_id",
            "opening_bill_id",
            "receipt_id",
            "receipt__number",
            "receipt__status",
            "receipt__receipt_date",
            "amount",
            "tds",
            "tds_section",
        ):
            b = by_inv.get(inv_id) if inv_id else by_ob.get(ob_id)
            if b is None:
                continue
            if status == Receipt.DRAFT:
                b.drafts.append((rid, amount + tds))
            elif day <= a.as_on:
                b.paid += amount
                b.paid_notes.append(number)
                if tds:
                    b.tds += tds
                    b.tds_notes.append(f"TDS {section} {money(tds)}".replace("  ", " "))
    # Advances against sales orders adjusted on the invoices (2026-12-26,
    # preview order-advances/2): they settle the invoice like a receipt.
    from selling import order_advances

    for inv_id, _adv, adv_no, _inv_no, amount, _used in order_advances.adjustments(
        list(by_inv), a.as_on
    ):
        b = by_inv[inv_id]
        b.paid += amount
        b.paid_notes.append(f"advance {adv_no}")
    advances = Receipt.objects.filter(
        company=company,
        status=Receipt.SUBMITTED,
        receipt_date__lte=a.as_on,
        on_account__gt=0,
        customer__in=ledgers,
    ).select_related("customer__party__credit_term", "customer__salesman")
    if a.branch:
        advances = advances.filter(branch_id=a.branch)
    # What later receipts used of each advance (Advances To Use, 2026-12-19).
    used: dict[int, Decimal] = defaultdict(Decimal)
    used_notes: dict[int, list[str]] = defaultdict(list)
    drafts: dict[int, list] = defaultdict(list)
    for adv, rid, number, status, day, amount in (
        ReceiptAdvanceUse.objects.filter(advance__in=advances)
        .exclude(receipt__status=Receipt.CANCELLED)
        .order_by("receipt__receipt_date", "receipt_id")
        .values_list(
            "advance_id",
            "receipt_id",
            "receipt__number",
            "receipt__status",
            "receipt__receipt_date",
            "amount",
        )
    ):
        if status == Receipt.DRAFT:
            drafts[adv].append((rid, amount))
        elif day <= a.as_on:
            used[adv] += amount
            used_notes[adv].append(number)
    for adv, inv_no, amount in order_advances.used_on_invoices([r.pk for r in advances], a.as_on):
        used[adv] += amount
        used_notes[adv].append(inv_no)
    against = order_advances.order_numbers([r.pk for r in advances])
    for r in advances:
        if r.on_account - used[r.pk] <= 0:
            continue
        out.append(
            Bill(
                key=f"rv-{r.pk}",
                supplier=r.customer,
                invoice_id=None,
                bill_no=r.number,
                our_no="On Account"
                + (f" · against {', '.join(against[r.pk])}" if against[r.pk] else ""),
                bill_date=r.receipt_date,
                amount=-r.on_account,
                paid=-used[r.pk],
                paid_notes=used_notes[r.pk],
                parts=[[r.receipt_date, -r.on_account]],
                branch_id=r.branch_id,
                drafts=drafts[r.pk],
                currency=r.currency,
                rate=r.exchange_rate if r.currency != "INR" else None,
            )
        )


def _fc(code: str) -> str:
    return code or "INR"


def customer_bills(company, customer: int, as_on, settled: bool = False) -> list[Bill]:
    """One customer's bills on a day, for the Receipt form (with `settled`,
    those already settled too)."""
    a = Asked(
        as_on=as_on,
        by_bill=False,
        branch=None,
        salesman=None,
        customer=customer,
        overdue=False,
        over_limit=False,
    )
    return open_bills(company, a, settled)


# --- rows -------------------------------------------------------------------


def _code(ledger: Ledger) -> str:
    return ledger.party.customer_number if ledger.party_id else ""


def _term(ledger: Ledger) -> str:
    party = ledger.party if ledger.party_id else None
    return party.credit_term.name if party and party.credit_term_id else ""


def bill_row(b: Bill, labels: list[str]) -> dict:
    c = b.supplier
    kind = next((i for i, v in enumerate(b.buckets) if v), 0)
    return {
        "id": b.key,
        "invoice": b.invoice_id,
        "customer_id": c.pk,
        "customer": c.name,
        "code": _code(c),
        "term": _term(c),
        "salesman": c.salesman.name if c.salesman_id else "",
        "invoice_no": b.bill_no,
        "opening": b.invoice_id is None,
        # An advance against sales orders names them (order_advances.py).
        "po": b.our_no if b.invoice_id or " · against " in b.our_no else "",
        "invoice_date": b.bill_date,
        "due_date": b.due_date,
        "amount": money(b.amount),
        "cn": money(b.dn),
        "cn_note": ", ".join(b.dn_notes),
        "received": money(b.paid + b.tds),
        "received_note": ", ".join(b.paid_notes + b.tds_notes),
        "balance": money(b.balance),
        "late": b.late,
        "age": labels[kind],
        "age_index": kind,
        "buckets": [money(v) for v in b.buckets],
    }


def customer_rows(bills: list[Bill]) -> list[dict]:
    by: dict[int, dict] = {}
    for b in bills:
        c = b.supplier
        r = by.get(c.pk)
        if r is None:
            r = by[c.pk] = {
                "id": c.pk,
                "customer": c.name,
                "code": _code(c),
                "term": _term(c),
                "salesman": c.salesman.name if c.salesman_id else "",
                "limit": c.credit_limit,
                "bills": 0,
                "b": [ZERO] * 5,
                "due": ZERO,
                "overdue": ZERO,
                "oldest": 0,
            }
        r["bills"] += 1
        r["b"] = [x + y for x, y in zip(r["b"], b.buckets, strict=True)]
        r["due"] += b.balance
        r["overdue"] += b.overdue
        r["oldest"] = max(r["oldest"], b.late)
    for r in by.values():
        r["over_limit"] = bool(r["limit"]) and r["due"] > r["limit"]
    return list(by.values())


def _customer_out(r: dict) -> dict:
    return {
        **r,
        "limit": money(r["limit"]),
        "b": [money(v) for v in r["b"]],
        "due": money(r["due"]),
        "overdue": money(r["overdue"]),
        "over_by": money(r["due"] - r["limit"]) if r["over_limit"] else "0.00",
    }


# --- searching, sorting, paging ---------------------------------------------

CUSTOMER_SEARCH = {
    "customer": "customer",
    "code": "code",
    "term": "term",
    "salesman_text": "salesman",
}
BILL_SEARCH = {
    "customer": "customer",
    "invoice_no": "invoice_no",
    "po": "po",
    "invoice_date": "invoice_date_text",
    "due_date": "due_date_text",
    "age": "age",
}
CUSTOMER_SORT = {
    "customer": lambda r: r["customer"].lower(),
    "code": lambda r: r["code"],
    "term": lambda r: r["term"].lower(),
    "salesman": lambda r: r["salesman"].lower(),
    "limit": lambda r: r["limit"],
    "bills": lambda r: r["bills"],
    "b0": lambda r: r["b"][0],
    "b1": lambda r: r["b"][1],
    "b2": lambda r: r["b"][2],
    "b3": lambda r: r["b"][3],
    "b4": lambda r: r["b"][4],
    "due": lambda r: r["due"],
    "oldest": lambda r: r["oldest"],
}
BILL_SORT = {
    "customer": lambda r: (r["customer"].lower(), r["invoice_date"]),
    "invoice_no": lambda r: r["invoice_no"].lower(),
    "po": lambda r: r["po"].lower(),
    "invoice_date": lambda r: r["invoice_date"],
    "due_date": lambda r: r["due_date"],
    "amount": lambda r: Decimal(r["amount"]),
    "cn": lambda r: Decimal(r["cn"]),
    "received": lambda r: Decimal(r["received"]),
    "balance": lambda r: Decimal(r["balance"]),
    "late": lambda r: r["late"],
    "age": lambda r: r["age_index"],
}
SUMS = ("amount", "cn", "received", "balance")


def _limited(company, a: Asked) -> set[int] | None:
    """With "Over Credit Limit Only", the customers whose whole Total Due (on
    every branch and bill, overdue or not) is above their limit."""
    if not a.over_limit:
        return None
    whole = Asked(a.as_on, a.by_bill, None, a.salesman, a.customer, False, False, a.group)
    return {r["id"] for r in customer_rows(open_bills(company, whole)) if r["over_limit"]}


def report_bills(company, a: Asked) -> list[Bill]:
    bills = open_bills(company, a)
    keep = _limited(company, a)
    if keep is not None:
        bills = [b for b in bills if b.supplier.pk in keep]
    return bills


def customers_view(company, params, a: Asked) -> tuple[list[dict], dict]:
    rows = customer_rows(report_bills(company, a))
    rows = _search(rows, params, CUSTOMER_SEARCH)
    totals = {
        "customers": len(rows),
        "bills": sum(r["bills"] for r in rows),
        "b": [money(sum((r["b"][i] for r in rows), ZERO)) for i in range(5)],
        "due": money(sum((r["due"] for r in rows), ZERO)),
        "over_limit": sum(1 for r in rows if r["over_limit"]),
    }
    rows = _sort(rows, params.get("sort", ""), CUSTOMER_SORT, lambda r: (-r["due"], r["customer"]))
    return [_customer_out(r) for r in rows], totals


def bills_view(company, params, a: Asked) -> tuple[list[dict], dict, dict]:
    rows = [bill_row(b, a.labels) for b in report_bills(company, a)]
    for r in rows:
        r["invoice_date_text"], r["due_date_text"] = dmy(r["invoice_date"]), dmy(r["due_date"])
    rows = _search(rows, params, BILL_SEARCH)

    def add(rs, key):
        return money(sum((Decimal(r[key]) for r in rs), ZERO))

    totals = {
        "bills": len(rows),
        "customers": len({r["customer_id"] for r in rows}),
        **{k: add(rows, k) for k in SUMS},
    }
    by_customer = defaultdict(list)
    for r in rows:
        by_customer[r["customer_id"]].append(r)
    groups = {
        cid: {"bills": len(rs), **{k: add(rs, k) for k in SUMS}} for cid, rs in by_customer.items()
    }
    rows = _sort(
        rows,
        params.get("sort", ""),
        BILL_SORT,
        lambda r: (r["customer"].lower(), r["invoice_date"], r["invoice_no"]),
    )
    for r in rows:
        r.pop("invoice_date_text")
        r.pop("due_date_text")
    return rows, totals, groups


def _choices(company) -> dict:
    used = (
        Ledger.objects.filter(company=company, party_side="customer", salesman__isnull=False)
        .values_list("salesman_id", flat=True)
        .distinct()
    )
    return {
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name", "pk")],
        "account_groups": party_groups(company, "sundry_debtors"),
        "salesmen": [
            {"id": p.pk, "name": p.name}
            for p in SalesPerson.objects.filter(pk__in=used).order_by("name", "pk")
        ],
    }


class ReceivablesView(APIView):
    """GET companies/<id>/accounts-receivable/?view=customers|bills&as_on=
    &age_by=due|bill&branch=&salesman=&ledger=&overdue=1&over_limit=1&page=&sort=
    and a search per column. ?all=1 gives every row, for Print, PDF and Excel."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        a = asked(params)
        view = params.get("view", "customers")
        out = {
            "company_name": company.name,
            "as_on": a.as_on,
            "age_by": "bill" if a.by_bill else "due",
            "labels": a.labels,
            **_choices(company),
        }
        if view == "customers":
            rows, totals = customers_view(company, params, a)
            return Response({**out, "totals": totals, **_page(rows, params)})
        if view == "bills":
            rows, totals, groups = bills_view(company, params, a)
            page = _page(rows, params)
            shown = {r["customer_id"] for r in page["results"]}
            return Response(
                {
                    **out,
                    "totals": totals,
                    "groups": {str(k): v for k, v in groups.items() if k in shown},
                    **page,
                }
            )
        raise ValidationError({"view": ["Pick customers or bills."]})
