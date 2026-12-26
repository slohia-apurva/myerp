"""Receipt voucher: money received from one customer (Sidharth, 2026-12-18,
preview mockups/receipt-voucher/1, approved "Both ok").

Entry › Accounts › Receipt, also "Make Receipt" on Accounts Receivable. One
customer per voucher, received into a bank or cash ledger (under Cash-in-Hand,
Bank Accounts or Bank OD). The customer's open bills (sales invoices and opening
bills from the old books) list with what is left on each, exactly as Accounts
Receivable works it out (selling/receivables.py: invoice, less credit notes and
earlier receipts with their TDS). Each ticked bill takes "Received Now" and the
"TDS Deducted" by the customer under a section: the bill is settled by both,
never by more than its balance. What came in over the ticked bills is "On
Account": an advance, a minus line on Accounts Receivable.

Submit posts Dr the bank or cash ledger (what came in), Dr "TDS Receivable"
(the customer's TDS, matched with Form 26AS later), Cr the customer, and gives
the number. The Accounts role saves and submits (accounts.submit); only the
Owner cancels a submitted receipt. The UTR or cheque number is needed to Submit
(not for cash): it is on the bank statement when the receipt is made. Cash of
the dated limit or more from one customer in a day is refused (Income-tax Act
s.269ST, ₹2,00,000 from 1 April 2017: tenancy.GstRule "cash_receipt_limit").

A bill already in another draft shows "in draft"; Submit checks every balance
again, so a bill is never settled twice.

Earlier advances (Sidharth, 2026-12-19, preview mockups/receipt-advances/1):
the customer's submitted "On Account" receipts with something left list as
"Advances To Use"; what is used of them settles the invoices with what came
in now, so the bank gets only the rest. They post nothing more in rupees (the
advance was credited to the customer when it came in). When advances cover it
all the receipt is an "Advance Set-Off": no bank amount, UTR or rate needed,
only TDS posts. Cancelling it (Owner) frees the advance and opens the invoices
again; an advance cannot be cancelled while a receipt uses it. A foreign
currency advance is used in its currency at its own rate; the difference from
the invoices' booked rates is "Exchange Gain or Loss".

A customer whose ledger is in a foreign currency (any, not only USD: Sidharth,
2026-12-18, preview mockups/receipt-voucher/2) pays in it, through the bank:
each bill shows in that currency at the rate it was booked at (an export
invoice's rate, an opening bill's); "Received" and "Bank Charges" (kept by
foreign banks) are typed in the currency and together settle the bill. The
bank's rate is typed from its credit advice. Dr the bank and "Bank Charges" at
the bank rate, Cr the customer at the bills' booked rates; the rest is
"Exchange Gain or Loss", as on the supplier Payment. No TDS. Purpose Code
P0102 (export bills) or P0103 (advance), and the FIRC / e-BRC No (typed after
Submit too) are kept for the export realisation.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.invoices import _text
from buying.payables import Bill, money
from buying.payments import cash_ledgers
from core import attachments, numbering, paging
from core.api import Signed
from core.companies import visible_companies
from core.models import Branch, Company, Ledger
from core.parties import picked_ledgers
from core.tds_sections import check_section, current_sections, label
from posting import accounts, service
from posting import api as posting_api
from posting.service import GLLine, Voucher, gl_balance
from selling import order_advances, receivables
from selling.api import _company
from selling.models import CreditNote, Receipt, ReceiptAdvanceUse, ReceiptLine, SalesInvoice
from tenancy.context import tenant_atomic
from tenancy.models import GstRule

KIND = "receipt"
ZERO = Decimal("0")
VIEW, CREATE, SUBMIT = "accounts.view", "accounts.create", "accounts.submit"
MODE_LABELS = dict(Receipt.MODES)
CASH_LIMIT = GstRule.CASH_RECEIPT_LIMIT


def _check(request, code: str) -> None:
    if not (request.user.is_owner or request.user.can(code)):
        raise PermissionDenied("Your role does not allow this.")


def _dmy(day) -> str:
    return day.strftime("%d-%m-%Y") if day else ""


def _as_on(day: datetime.date | None) -> datetime.date:
    """Bills and receipts counted up to the receipt's date or today, the later."""
    today = timezone.localdate()
    return max(day, today) if day else today


def _is_cash(ledger: Ledger) -> bool:
    return ledger.group.is_under(("cash_in_hand",))


# Bills -----------------------------------------------------------------------


def customer_bills(company: Company, customer: Ledger, day: datetime.date | None) -> list[Bill]:
    """The customer's bills with something left to receive, oldest due first."""
    bills = receivables.customer_bills(company, customer.pk, _as_on(day))
    bills = [b for b in bills if b.balance > 0 and (b.invoice_id or b.opening_id)]
    return sorted(bills, key=lambda b: (b.due_date or b.bill_date, b.bill_date, b.key))


def currency_of(customer: Ledger) -> str:
    return customer.currency.code if customer.currency_id else "INR"


def foreign(r: Receipt) -> bool:
    return r.currency != "INR"


def _inr(value: Decimal, rate: Decimal | None) -> Decimal:
    return Decimal(money(value * rate)) if rate else ZERO


def bill_key(line: ReceiptLine) -> str:
    return f"si-{line.invoice_id}" if line.invoice_id else f"ob-{line.opening_bill_id}"


def _taxable(ids: list[int]) -> dict[int, Decimal]:
    """Each invoice's taxable value less its credit notes': what TDS is worked on."""
    out = dict(SalesInvoice.objects.filter(pk__in=ids).values_list("pk", "taxable_total"))
    for inv_id, value in (
        CreditNote.objects.filter(invoice_id__in=ids, status=CreditNote.SUBMITTED)
        .values("invoice_id")
        .annotate(v=Sum("taxable_total"))
        .values_list("invoice_id", "v")
    ):
        out[inv_id] = out.get(inv_id, ZERO) - (value or ZERO)
    return out


def _bill_out(b: Bill, taxable: dict[int, Decimal], receipt_id: int | None = None) -> dict:
    """A bill as the form's Bills Received table shows it."""
    drafts = [rid for rid, _ in b.drafts if rid != receipt_id]
    made = dict(Receipt.objects.filter(pk__in=drafts).values_list("pk", "created_at"))
    return {
        "key": b.key,
        "invoice": b.invoice_id,
        "opening_bill": b.opening_id,
        "bill_no": b.bill_no,
        "bill_date": b.bill_date,
        "due_date": b.due_date,
        "late": b.late,
        "amount": money(b.amount),
        "taxable": money(taxable[b.invoice_id]) if b.invoice_id in taxable else None,
        "cn": money(b.dn),
        "cn_note": ", ".join(b.dn_notes),
        "received": money(b.paid + b.tds),
        "received_note": ", ".join(b.paid_notes + b.tds_notes),
        "balance": money(b.balance),
        # A foreign currency bill: its figures in the currency at the booked rate.
        "currency": b.currency,
        "rate": b.rate,
        "fc_amount": _fc(b.amount, b),
        "fc_cn": _fc(b.dn, b),
        "fc_received": _fc(b.paid, b),
        "fc_balance": money(b.fc_balance) if b.fc_balance is not None else None,
        "in_draft": [
            {"id": rid, "date": _dmy(timezone.localtime(made[rid]).date())}
            for rid in drafts
            if rid in made
        ],
    }


def _fc(value: Decimal, b: Bill) -> str | None:
    """Rupees of a foreign currency bill back in its currency, at its rate."""
    if b.currency == "INR" or not b.rate:
        return None
    return money(value / b.rate)


# Saving ----------------------------------------------------------------------


class LineSerializer(serializers.Serializer):
    key = serializers.RegexField(r"^(si|ob)-\d+$")
    amount = serializers.DecimalField(max_digits=18, decimal_places=2, required=False, default=ZERO)
    tds = serializers.DecimalField(max_digits=18, decimal_places=2, required=False, default=ZERO)
    tds_section = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    # A foreign currency bill: kept by foreign banks, in its currency.
    charges = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, default=ZERO
    )


class AdvanceSerializer(serializers.Serializer):
    advance = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=18, decimal_places=2)


class ReceiptSerializer(serializers.Serializer):
    customer = serializers.IntegerField()
    received_in = serializers.IntegerField()
    receipt_date = serializers.DateField()
    mode = serializers.ChoiceField(choices=[m for m, _ in Receipt.MODES])
    reference = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    cheque_date = serializers.DateField(required=False, allow_null=True)
    drawn_on = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    narration = serializers.CharField(required=False, allow_blank=True, default="")
    on_account = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, default=ZERO
    )
    lines = LineSerializer(many=True, required=False, default=list)
    advances = AdvanceSerializer(many=True, required=False, default=list)
    # Advance against sales orders (2026-12-26, preview order-advances/2):
    # `on_account` is then only the part for no particular order.
    orders = order_advances.TagSerializer(many=True, required=False, default=list)
    # A foreign currency customer: the bank's rate, Purpose Code, FIRC / e-BRC.
    exchange_rate = serializers.DecimalField(
        max_digits=18, decimal_places=9, required=False, allow_null=True, default=None
    )
    purpose_code = serializers.ChoiceField(
        choices=[c for c, _ in Receipt.PURPOSES], required=False, allow_blank=True, default=""
    )
    firc_no = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    submit = serializers.BooleanField(required=False, default=False)


def _customer(company: Company, pk: int) -> Ledger:
    found = (
        Ledger.objects.filter(pk=pk, company=company, party_side="customer")
        .select_related("party", "currency")
        .first()
    )
    if found is None:
        raise ValidationError({"customer": ["Pick a customer ledger of this company."]})
    return found


def _received_in(company: Company, pk: int) -> Ledger:
    found = cash_ledgers(company).filter(pk=pk).select_related("group").first()
    if found is None:
        raise ValidationError({"received_in": ["Pick a bank or cash ledger of this company."]})
    return found


def _lines(r: Receipt, wanted: list[dict]) -> list[ReceiptLine]:
    """The ticked bills with what came in and the TDS on each; together no more
    than the bill's balance (other drafts are not counted: Submit checks again).
    For a foreign currency customer what came in and the bank charges are in its
    currency and settle the rupees at each bill's booked rate (all that is left
    clears the rupees exactly); no TDS."""
    open_ = {b.key: b for b in customer_bills(r.company, r.customer, r.receipt_date)}
    if foreign(r):
        return _fc_lines(r, wanted, open_)
    out, seen = [], set()
    for n, w in enumerate(wanted, start=1):
        key = w["key"]
        amount, tds = w.get("amount") or ZERO, w.get("tds") or ZERO
        if key in seen:
            raise ValidationError({"lines": [f"Line {n}: the same bill is ticked twice."]})
        seen.add(key)
        b = open_.get(key)
        if b is None:
            raise ValidationError(
                {"lines": [f"Line {n}: that bill is not an open bill of {r.customer.name}."]}
            )
        if amount < 0 or tds < 0:
            raise ValidationError({"lines": [f"Bill {b.bill_no}: amounts cannot be less than 0."]})
        if amount + tds <= 0:
            raise ValidationError(
                {"lines": [f"Bill {b.bill_no}: type what was received, or the TDS on it."]}
            )
        if amount + tds > b.balance:
            raise ValidationError(
                {
                    "lines": [
                        f"Bill {b.bill_no}: Received Now {money(amount)} and TDS {money(tds)} "
                        f"come to more than its balance {money(b.balance)}."
                    ]
                }
            )
        section = ""
        if tds:
            section = check_section(w.get("tds_section", ""), "lines")
            if not section:
                raise ValidationError(
                    {"lines": [f"Bill {b.bill_no}: pick the TDS section the customer used."]}
                )
        if key.startswith("si-") and b.bill_date > r.receipt_date:
            raise ValidationError(
                {"lines": [f"Bill {b.bill_no} is dated {_dmy(b.bill_date)}, after the receipt."]}
            )
        out.append(
            ReceiptLine(
                receipt=r,
                position=n,
                invoice_id=b.invoice_id,
                opening_bill_id=b.opening_id,
                amount=amount,
                tds=tds,
                tds_section=section,
            )
        )
    return out


def _fc_lines(r: Receipt, wanted: list[dict], open_: dict[str, Bill]) -> list[ReceiptLine]:
    cur = r.currency
    out, seen = [], set()
    for n, w in enumerate(wanted, start=1):
        key = w["key"]
        amount, charges = w.get("amount") or ZERO, w.get("charges") or ZERO
        if key in seen:
            raise ValidationError({"lines": [f"Line {n}: the same bill is ticked twice."]})
        seen.add(key)
        b = open_.get(key)
        if b is None:
            raise ValidationError(
                {"lines": [f"Line {n}: that bill is not an open bill of {r.customer.name}."]}
            )
        if b.currency != cur or not b.rate:
            raise ValidationError(
                {
                    "lines": [
                        f"Bill {b.bill_no} is not booked in {cur} at a rate; "
                        "it cannot be received in this voucher."
                    ]
                }
            )
        if w.get("tds"):
            raise ValidationError(
                {"lines": [f"Bill {b.bill_no}: an overseas customer deducts no Indian TDS."]}
            )
        if amount < 0 or charges < 0:
            raise ValidationError({"lines": [f"Bill {b.bill_no}: amounts cannot be less than 0."]})
        if amount + charges <= 0:
            raise ValidationError(
                {"lines": [f"Bill {b.bill_no}: type the {cur} received against it."]}
            )
        most = b.fc_balance
        if amount + charges > most:
            raise ValidationError(
                {
                    "lines": [
                        f"Bill {b.bill_no}: Received {cur} {money(amount)} and Bank Charges "
                        f"{money(charges)} come to more than its balance {cur} {money(most)}."
                    ]
                }
            )
        if key.startswith("si-") and b.bill_date > r.receipt_date:
            raise ValidationError(
                {"lines": [f"Bill {b.bill_no} is dated {_dmy(b.bill_date)}, after the receipt."]}
            )
        settled = amount + charges
        out.append(
            ReceiptLine(
                receipt=r,
                position=n,
                invoice_id=b.invoice_id,
                opening_bill_id=b.opening_id,
                amount=b.balance if settled == most else _inr(settled, b.rate),
                fc_amount=amount,
                fc_charges=charges,
                rate=b.rate,
            )
        )
    return out


def _branch(r: Receipt, lines: list[ReceiptLine]) -> Branch:
    """The latest invoice's branch, else the head office."""
    ids = [ln.invoice_id for ln in lines if ln.invoice_id]
    inv = SalesInvoice.objects.filter(pk__in=ids).order_by("-invoice_date", "-pk").first()
    if inv is not None:
        return inv.branch
    branch = Branch.objects.filter(company=r.company).order_by("pk").first()
    if branch is None:
        raise ValidationError({"detail": "The company has no branch."})
    return branch


def _save(r: Receipt, data: dict) -> None:
    company = r.company
    r.customer = _customer(company, data["customer"])
    r.received_in = _received_in(company, data["received_in"])
    r.receipt_date = data["receipt_date"]
    r.mode = data["mode"]
    r.currency = currency_of(r.customer)
    if foreign(r):
        return _save_fc(r, data)
    _rupee_only(r)
    cash = r.mode == "cash"
    if cash != _is_cash(r.received_in):
        raise ValidationError(
            {
                "mode": [
                    "Cash goes into a cash ledger, and a bank mode into a bank ledger: "
                    "change the Mode or Received In."
                ]
            }
        )
    r.reference = "" if cash else data.get("reference", "").strip()
    cheque = r.mode == "cheque"
    r.cheque_date = data.get("cheque_date") if cheque else None
    r.drawn_on = data.get("drawn_on", "").strip() if cheque else ""
    r.narration = data.get("narration", "").strip()
    r.on_account = data.get("on_account") or ZERO
    if r.on_account < 0:
        raise ValidationError({"on_account": ["On Account cannot be less than 0."]})
    # Advance against orders: held in the advance with any untagged part.
    tags = order_advances.tags(r, data.get("orders") or [], None)
    r.on_account += order_advances.typed(tags, False)
    lines = _lines(r, data.get("lines") or [])
    uses = _uses(r, data.get("advances") or [])
    received = sum((ln.amount for ln in lines), ZERO)
    r.tds_total = sum((ln.tds for ln in lines), ZERO)
    r.advance_used = _check_uses(r, uses, received, r.on_account, uses_fc=False)
    r.total = received + r.on_account - r.advance_used
    if received + r.on_account + r.tds_total <= 0:
        raise ValidationError(
            {"lines": ["Type what was received against a bill, or put an amount On Account."]}
        )
    r.branch = _branch(r, lines)
    r.save()
    r.lines.all().delete()
    ReceiptLine.objects.bulk_create(lines)
    _keep_uses(r, uses)
    order_advances.save_tags(r, tags)


def _check_uses(
    r: Receipt, uses: list[ReceiptAdvanceUse], received: Decimal, on_account: Decimal, uses_fc: bool
) -> Decimal:
    """The advances used come off what the invoices receive; answers their rupees."""
    used = sum(((u.fc_amount if uses_fc else u.amount) for u in uses), ZERO)
    if uses and on_account:
        raise ValidationError(
            {"on_account": ["Use an earlier advance or take a new one On Account, not both."]}
        )
    if used > received:
        raise ValidationError(
            {
                "advances": [
                    f"The advances used, {money(used)}, are more than the invoices "
                    f"receive, {money(received)}."
                ]
            }
        )
    return sum((u.amount for u in uses), ZERO)


def _keep_uses(r: Receipt, uses: list[ReceiptAdvanceUse]) -> None:
    r.advances_used.all().delete()
    for u in uses:
        u.receipt = r
    ReceiptAdvanceUse.objects.bulk_create(uses)


def set_off_only(r: Receipt) -> bool:
    """Earlier advances cover the invoices: no money comes in now."""
    return r.total == 0 and r.advance_used > 0


# Advances To Use --------------------------------------------------------------


def _used_elsewhere(advance: Receipt, r: Receipt | None, fc: bool = False) -> Decimal:
    """What other submitted receipts used of the advance (in its currency when `fc`)."""
    rows = ReceiptAdvanceUse.objects.filter(advance=advance, receipt__status=Receipt.SUBMITTED)
    if r is not None and r.pk:
        rows = rows.exclude(receipt=r)
    field = "fc_amount" if fc else "amount"
    return sum((v or ZERO for v in rows.values_list(field, flat=True)), ZERO)


def _advances(company: Company, customer: Ledger, day: datetime.date | None):
    """The customer's submitted "On Account" receipts dated by `day`."""
    rows = Receipt.objects.filter(
        company=company, customer=customer, status=Receipt.SUBMITTED, on_account__gt=0
    )
    if day is not None:
        rows = rows.filter(receipt_date__lte=day)
    return rows.order_by("receipt_date", "pk")


def open_advances(company, customer, day, receipt: Receipt | None = None) -> list[dict]:
    """For the form's "Advances To Use": each advance with what is left."""
    out = []
    for a in _advances(company, customer, day):
        if receipt is not None and a.pk == receipt.pk:
            continue
        fc = a.currency != "INR"
        earlier = _used_elsewhere(a, receipt, fc=fc)
        got = a.fc_on_account if fc else a.on_account
        # What its sales order tags keep (and invoices adjusted) is not free.
        kept = order_advances.held(a, fc)
        left = got - earlier - kept
        if left <= 0:
            continue
        drafts = (
            ReceiptAdvanceUse.objects.filter(advance=a, receipt__status=Receipt.DRAFT)
            .exclude(receipt=receipt if receipt is not None and receipt.pk else None)
            .values_list("receipt_id", "receipt__created_at")
        )
        used_on = (
            ReceiptLine.objects.filter(
                receipt__advances_used__advance=a, receipt__status=Receipt.SUBMITTED
            )
            .exclude(receipt=receipt if receipt is not None and receipt.pk else None)
            .select_related("invoice", "opening_bill")
        )
        out.append(
            {
                "advance": a.pk,
                "number": a.number,
                "date": a.receipt_date,
                "reference": a.reference,
                "purpose_code": a.purpose_code,
                "received": money(got),
                "currency": a.currency,
                "rate": a.exchange_rate if fc else None,
                "used_earlier": money(earlier + kept),
                "used_on": ", ".join(sorted({_line_bill_no(ln) for ln in used_on})),
                "left": money(left),
                "in_draft": [
                    {"id": rid, "date": _dmy(timezone.localtime(at).date())} for rid, at in drafts
                ],
            }
        )
    return out


def _uses(r: Receipt, wanted: list[dict]) -> list[ReceiptAdvanceUse]:
    """The advances ticked, each no more than what is left of it."""
    out, seen = [], set()
    fc = foreign(r)
    for n, w in enumerate(wanted, start=1):
        a = (
            Receipt.objects.filter(
                pk=w["advance"], company=r.company, customer=r.customer, on_account__gt=0
            )
            .exclude(pk=r.pk)
            .first()
        )
        if a is None or a.status != Receipt.SUBMITTED:
            raise ValidationError(
                {"advances": [f"Line {n}: pick a submitted advance of {r.customer.name}."]}
            )
        if a.pk in seen:
            raise ValidationError({"advances": [f"{a.number} is ticked twice."]})
        seen.add(a.pk)
        if a.receipt_date > r.receipt_date:
            raise ValidationError(
                {"advances": [f"{a.number} is dated {_dmy(a.receipt_date)}, after this receipt."]}
            )
        amount = w["amount"]
        if amount <= 0:
            raise ValidationError({"advances": [f"{a.number}: Use Now must be more than 0."]})
        if a.currency != r.currency:
            raise ValidationError({"advances": [f"{a.number} came in {a.currency}."]})
        kept = order_advances.held(a, fc)
        left = (a.fc_on_account if fc else a.on_account) - _used_elsewhere(a, r, fc=fc) - kept
        if amount > left:
            raise ValidationError(
                {
                    "advances": [
                        f"{a.number}: Use Now {money(amount)} is more than the "
                        f"{money(left)} left of it."
                    ]
                }
            )
        if fc:  # its rupees at the advance's own rate; all of what is left clears it
            inr = (
                a.on_account - _used_elsewhere(a, r) - order_advances.held(a)
                if amount == left
                else _inr(amount, a.exchange_rate)
            )
            out.append(
                ReceiptAdvanceUse(receipt=r, position=n, advance=a, amount=inr, fc_amount=amount)
            )
        else:
            out.append(ReceiptAdvanceUse(receipt=r, position=n, advance=a, amount=amount))
    return out


def _rupee_only(r: Receipt) -> None:
    r.exchange_rate = None
    r.fc_total = r.fc_on_account = r.fc_bank_charges = ZERO
    r.bank_charges = r.exchange_difference = ZERO
    r.purpose_code = r.firc_no = ""


def _save_fc(r: Receipt, data: dict) -> None:
    """A foreign currency receipt: amounts typed in the customer's currency."""
    cur = r.currency
    if r.mode == "cash" or _is_cash(r.received_in):
        raise ValidationError(
            {"mode": [f"A {cur} receipt comes through the bank: pick a bank ledger and mode."]}
        )
    r.reference = data.get("reference", "").strip()
    r.cheque_date = data.get("cheque_date") if r.mode == "cheque" else None
    r.drawn_on = data.get("drawn_on", "").strip() if r.mode == "cheque" else ""
    r.narration = data.get("narration", "").strip()
    r.exchange_rate = data.get("exchange_rate")
    if r.exchange_rate is not None and r.exchange_rate <= 0:
        raise ValidationError({"exchange_rate": ["The bank rate must be more than 0."]})
    r.fc_on_account = data.get("on_account") or ZERO
    if r.fc_on_account < 0:
        raise ValidationError({"on_account": ["On Account cannot be less than 0."]})
    tags = order_advances.tags(r, data.get("orders") or [], r.exchange_rate)
    r.fc_on_account += order_advances.typed(tags, True)
    lines = _lines(r, data.get("lines") or [])
    uses = _uses(r, data.get("advances") or [])
    r.fc_bank_charges = sum((ln.fc_charges for ln in lines), ZERO)
    received = sum((ln.fc_amount for ln in lines), ZERO)
    if received + r.fc_on_account + r.fc_bank_charges <= 0:
        raise ValidationError(
            {"lines": [f"Type the {cur} received against a bill, or put an amount On Account."]}
        )
    r.advance_used = _check_uses(r, uses, received, r.fc_on_account, uses_fc=True)
    used = sum((u.fc_amount for u in uses), ZERO)
    r.fc_total = received + r.fc_on_account - used
    rate = r.exchange_rate
    r.tds_total = ZERO
    r.on_account = _inr(r.fc_on_account, rate)
    r.total = _inr(r.fc_total, rate)
    r.bank_charges = _inr(r.fc_bank_charges, rate)
    booked = sum((ln.amount for ln in lines), ZERO) + r.on_account - r.advance_used
    # Without the bank's rate yet only an Advance Set-Off knows its difference.
    known = rate or not (r.fc_total or r.fc_bank_charges)
    r.exchange_difference = booked - r.total - r.bank_charges if known else ZERO
    r.purpose_code = data.get("purpose_code") or ("P0102" if lines else "P0103")
    r.firc_no = data.get("firc_no", "").strip()
    r.branch = _branch(r, lines)
    r.save()
    r.lines.all().delete()
    ReceiptLine.objects.bulk_create(lines)
    _keep_uses(r, uses)
    order_advances.save_tags(r, tags)


def _side(ledger: Ledger, value: Decimal, remarks: str) -> GLLine:
    if value >= 0:
        return GLLine(ledger, debit=value, remarks=remarks)
    return GLLine(ledger, credit=-value, remarks=remarks)


def _fc_plan(r: Receipt) -> list[GLLine]:
    """Dr the bank and "Bank Charges" at the bank rate, Cr the customer at the
    bills' booked rates (an advance at the bank rate); the rest is exchange gain
    (Cr) or loss (Dr)."""
    lines = list(r.lines.select_related("invoice", "opening_bill"))
    bills = ", ".join(_line_bill_no(ln) for ln in lines)
    cur = r.currency
    rate = f" at {_plain(r.exchange_rate)}" if r.exchange_rate else ""
    what = f"{cur} {money(r.fc_total + r.fc_bank_charges - r.fc_on_account)}{rate}"
    what = f"Received {what} against {bills}" if bills else "Received on account"
    if r.fc_on_account:
        what += f"; {cur} {money(r.fc_on_account)} on account"
    if orders := ", ".join(r.orders.values_list("order__number", flat=True)):
        what += f" (against {orders})"
    how = " ".join(x for x in [MODE_LABELS.get(r.mode, ""), r.reference] if x)
    gl = []
    if r.total:
        gl.append(
            GLLine(
                r.received_in,
                debit=r.total,
                remarks=f"{how} {cur} {money(r.fc_total)}{rate} from {r.customer.name}",
            )
        )
    if r.bank_charges:
        gl.append(
            GLLine(
                accounts.system_ledger(r.company, accounts.BANK_CHARGES),
                debit=r.bank_charges,
                remarks=f"{cur} {money(r.fc_bank_charges)} kept by foreign banks "
                f"on {r.customer.name}'s remittance",
            )
        )
    if r.exchange_difference:
        gl.append(
            _side(
                accounts.system_ledger(r.company, accounts.EXCHANGE_DIFFERENCE),
                r.exchange_difference,
                f"{cur} received{rate} against the bills' own rates",
            )
        )
    booked = sum((ln.amount for ln in lines), ZERO) + r.on_account - r.advance_used
    if r.advance_used:
        what += f"; less advance {_used_names(r)}"
    if booked:
        gl.append(_side(r.customer, -booked, what))
    return gl


def _used_names(r: Receipt) -> str:
    return ", ".join(u.advance.number for u in r.advances_used.select_related("advance"))


def _plain(v: Decimal) -> str:
    text = f"{v:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _plan(r: Receipt) -> list[GLLine]:
    if foreign(r):
        return _fc_plan(r)
    lines = list(r.lines.select_related("invoice", "opening_bill"))
    bills = ", ".join(_line_bill_no(ln) for ln in lines)
    what = f"Received against {bills}" if bills else "Received on account"
    if orders := ", ".join(r.orders.values_list("order__number", flat=True)):
        what += f"; advance against {orders}"
    if bills and r.on_account:
        what += f"; {money(r.on_account)} on account"
    if r.tds_total:
        what += f"; TDS {money(r.tds_total)}"
    if r.advance_used:
        what += f"; less advance {_used_names(r)} {money(r.advance_used)}"
    how = " ".join(x for x in [MODE_LABELS.get(r.mode, ""), r.reference] if x)
    gl = []
    if r.total:
        gl.append(GLLine(r.received_in, debit=r.total, remarks=f"{how} from {r.customer.name}"))
    if r.tds_total:
        sections = ", ".join(sorted({ln.tds_section for ln in lines if ln.tds}))
        gl.append(
            GLLine(
                accounts.system_ledger(r.company, accounts.TDS_RECEIVABLE),
                debit=r.tds_total,
                remarks=f"TDS {sections} deducted by {r.customer.name} on {bills}",
            )
        )
    if r.total + r.tds_total:
        gl.append(GLLine(r.customer, credit=r.total + r.tds_total, remarks=what))
    return gl


def _line_bill_no(ln: ReceiptLine) -> str:
    return ln.invoice.number if ln.invoice_id else ln.opening_bill.ref


def _cash_check(r: Receipt) -> None:
    """Cash of the dated limit or more from one customer in a day is refused."""
    if r.mode != "cash":
        return
    limit = GstRule.on(CASH_LIMIT, r.receipt_date)
    if not limit:
        return
    earlier = (
        Receipt.objects.filter(
            company=r.company,
            customer=r.customer,
            receipt_date=r.receipt_date,
            mode="cash",
            status=Receipt.SUBMITTED,
        )
        .exclude(pk=r.pk)
        .aggregate(v=Sum("total"))["v"]
        or ZERO
    )
    if earlier + r.total >= limit:
        said = f" ({money(earlier)} already that day)" if earlier else ""
        raise ValidationError(
            {
                "mode": [
                    f"Cash of ₹{money(limit)} or more from one customer in a day is not "
                    f"allowed (Income-tax Act s.269ST){said}. Take it through the bank."
                ]
            }
        )


def _submit(r: Receipt, user) -> None:
    attachments.require_file(r, KIND)
    if foreign(r) and not r.exchange_rate and not set_off_only(r):
        raise ValidationError(
            {"exchange_rate": [f"Type the bank's rate: rupees per {r.currency}, from its advice."]}
        )
    if r.mode != "cash" and not r.reference and not set_off_only(r):
        what = "cheque number" if r.mode == "cheque" else "UTR from the bank statement"
        raise ValidationError({"reference": [f"Type the {what} before Submit."]})
    # The balances again, as they stand now: another receipt may have settled a bill.
    wanted = [_wanted(ln) for ln in r.lines.all()]
    lines = _lines(r, wanted)
    r.lines.all().delete()
    ReceiptLine.objects.bulk_create(lines)
    # And what is left of each advance used: another receipt may have used it.
    Receipt.objects.select_for_update().filter(
        pk__in=[u.advance_id for u in r.advances_used.all()]
    ).exists()
    had = list(r.advances_used.all())
    uses = _uses(r, [{"advance": u.advance_id, "amount": u.fc_amount or u.amount} for u in had])
    if [u.amount for u in uses] != [u.amount for u in had]:
        changed = "An advance changed since this was saved: Save again."
        raise ValidationError({"advances": [changed]})
    _cash_check(r)
    r.number = numbering.next_document_number(r.company, KIND, r.receipt_date, r.branch, doc=r)
    r.save()
    if gl := _plan(r):
        voucher = Voucher(r.company, r.branch, r.receipt_date, KIND, r.pk, r.number, user)
        service.post(voucher, gl=gl)
    r.status = Receipt.SUBMITTED
    r.submitted_at = timezone.now()
    r.submitted_by = user
    r.save()


def _wanted(ln: ReceiptLine) -> dict:
    """A saved line as the form would send it again."""
    if ln.fc_amount is not None:
        return {"key": bill_key(ln), "amount": ln.fc_amount, "charges": ln.fc_charges or ZERO}
    return {"key": bill_key(ln), "amount": ln.amount, "tds": ln.tds, "tds_section": ln.tds_section}


def _cancel(r: Receipt, user, reason: str) -> None:
    using = (
        ReceiptAdvanceUse.objects.filter(advance=r)
        .exclude(receipt__status=Receipt.CANCELLED)
        .exclude(receipt=r)
        .select_related("receipt")
    )
    if using:
        names = ", ".join(sorted({u.receipt.number or "a draft receipt" for u in using}))
        raise ValidationError({"detail": f"Its advance is used on {names}; cancel that first."})
    order_advances.receipt_guard(r)
    if r.status == Receipt.SUBMITTED and _plan(r):
        service.cancel(KIND, r.pk, user)
    r.status = Receipt.CANCELLED
    r.cancel_reason = reason[:200]
    r.save()


# Out -------------------------------------------------------------------------


def _receipts(company: Company):
    return Receipt.objects.filter(company=company).select_related(
        "customer__party",
        "received_in",
        "branch",
        "created_by",
        "submitted_by",
        "company",
    )


def _out(r: Receipt, lines: bool = True) -> dict:
    data = {
        "id": r.pk,
        "company": r.company_id,
        "number": r.number,
        "status": r.status,
        "status_label": r.get_status_display(),
        "customer": r.customer_id,
        "customer_name": r.customer.name,
        "customer_number": r.customer.party.customer_number if r.customer.party_id else "",
        "received_in": r.received_in_id,
        "received_in_name": r.received_in.name,
        "branch_name": r.branch.name,
        "receipt_date": r.receipt_date,
        "mode": r.mode,
        "mode_label": r.get_mode_display(),
        "reference": r.reference,
        "cheque_date": r.cheque_date,
        "drawn_on": r.drawn_on,
        "narration": r.narration,
        "on_account": r.on_account,
        # The part of the advance for no particular order, as typed: in the
        # currency for a foreign customer.
        "untagged": money(
            (r.fc_on_account if foreign(r) else r.on_account)
            - order_advances.typed(list(r.orders.all()), foreign(r))
        ),
        "orders": order_advances.tags_out(r),
        "tds_total": r.tds_total,
        "total": r.total,
        "settled": r.total + r.tds_total + r.advance_used,
        "advance_used": r.advance_used,
        "set_off_only": set_off_only(r),
        "advances": [
            {
                "advance": u.advance_id,
                "number": u.advance.number,
                "date": u.advance.receipt_date,
                "amount": u.amount,
                "fc_amount": u.fc_amount,
                "rate": u.advance.exchange_rate if u.fc_amount is not None else None,
            }
            for u in r.advances_used.select_related("advance")
        ],
        "currency": r.currency,
        "exchange_rate": r.exchange_rate,
        "fc_total": r.fc_total,
        "fc_on_account": r.fc_on_account,
        "fc_bank_charges": r.fc_bank_charges,
        "bank_charges": r.bank_charges,
        "exchange_difference": r.exchange_difference,
        "purpose_code": r.purpose_code,
        "firc_no": r.firc_no,
        "cancel_reason": r.cancel_reason,
        "created_by_name": r.created_by.display_name if r.created_by else "",
        "created_at": r.created_at,
        "submitted_at": r.submitted_at,
        "submitted_by_name": r.submitted_by.display_name if r.submitted_by else "",
    }
    if lines:
        data["lines"] = lines_out(r)
    return _text(data)


def lines_out(r: Receipt) -> list[dict]:
    """Each bill received against, with what made its balance: the Receipt
    Advice prints these. On a submitted receipt "Received Earlier" leaves out
    this receipt and later ones."""
    rows = list(r.lines.select_related("invoice", "opening_bill"))
    if not rows:
        return []
    every = receivables.customer_bills(r.company, r.customer_id, _as_on(r.receipt_date), True)
    by_key = {b.key: b for b in every}
    done = r.status == Receipt.SUBMITTED
    out = []
    for ln in rows:
        b = by_key.get(bill_key(ln))
        before = (b.paid + b.tds) if b else ZERO
        if done:
            before -= ln.amount + ln.tds + _after(ln, r)
        balance = (b.amount - b.dn - before) if b else ZERO
        out.append(
            {
                "key": bill_key(ln),
                "invoice": ln.invoice_id,
                "opening_bill": ln.opening_bill_id,
                "bill_no": _line_bill_no(ln),
                "bill_date": ln.invoice.invoice_date
                if ln.invoice_id
                else ln.opening_bill.bill_date,
                "due_date": b.due_date if b else None,
                "amount": money(b.amount) if b else "0.00",
                "cn": money(b.dn) if b else "0.00",
                "cn_note": ", ".join(b.dn_notes) if b else "",
                "received_earlier": money(before),
                "received_note": ", ".join(
                    n for n in (b.paid_notes if b else []) if n and n != r.number
                ),
                "balance": money(balance),
                "received_now": money(ln.amount),
                "tds": money(ln.tds),
                "tds_section": ln.tds_section,
                "still_due": money(balance - ln.amount - ln.tds),
            }
        )
        if ln.rate:  # a foreign currency bill: the same in its currency
            rate = ln.rate
            fc_balance = money(balance / rate)
            out[-1].update(
                {
                    "rate": rate,
                    "fc_amount": money(b.amount / rate) if b else "0.00",
                    "fc_cn": money(b.dn / rate) if b else "0.00",
                    "fc_received_earlier": money(before / rate),
                    "fc_balance": fc_balance,
                    "fc_received_now": money(ln.fc_amount or ZERO),
                    "fc_charges": money(ln.fc_charges or ZERO),
                    "fc_still_due": money(
                        Decimal(fc_balance) - (ln.fc_amount or ZERO) - (ln.fc_charges or ZERO)
                    ),
                    "realisation": _realisation(ln, r),
                }
            )
    return out


def _realisation(ln: ReceiptLine, r: Receipt) -> dict | None:
    """An export invoice's realisation: its shipping bill, FOB declared, what
    receipts (this one included) brought in, and the 9 months it must come in."""
    from selling.export_licences import invoice_fob

    inv = ln.invoice
    if inv is None:
        return None
    fob, _ = invoice_fob(inv)
    rows = ReceiptLine.objects.filter(invoice=inv).filter(
        Q(receipt__status=Receipt.SUBMITTED) | Q(receipt_id=r.pk)
    )
    pairs = rows.values_list("fc_amount", "fc_charges")
    got = sum(((a or ZERO) + (c or ZERO) for a, c in pairs), ZERO)
    total = money(inv.total / ln.rate)
    sb_day = inv.shipping_bill_date
    return {
        "shipping_bill_no": inv.shipping_bill_no,
        "shipping_bill_date": sb_day,
        "fob": money(fob) if fob is not None else None,
        "invoice_value": total,
        "realised": money(got),
        "full": got >= Decimal(total),
        "due_by": _months_on(sb_day or inv.invoice_date, 9),
    }


def _months_on(day: datetime.date, months: int) -> datetime.date:
    import calendar

    m = day.month - 1 + months
    y, m = day.year + m // 12, m % 12 + 1
    return day.replace(year=y, month=m, day=min(day.day, calendar.monthrange(y, m)[1]))


def _after(ln: ReceiptLine, r: Receipt) -> Decimal:
    """What later submitted receipts settled on the same bill."""
    rows = ReceiptLine.objects.filter(
        receipt__status=Receipt.SUBMITTED, receipt__receipt_date__lte=_as_on(r.receipt_date)
    ).filter(
        Q(receipt__receipt_date__gt=r.receipt_date)
        | Q(receipt__receipt_date=r.receipt_date, receipt_id__gt=r.pk)
    )
    if ln.invoice_id:
        rows = rows.filter(invoice_id=ln.invoice_id)
    else:
        rows = rows.filter(opening_bill_id=ln.opening_bill_id)
    return sum((a + t for a, t in rows.values_list("amount", "tds")), ZERO)


def _fresh(r: Receipt) -> dict:
    return _out(_receipts(r.company).get(pk=r.pk))


def _receipt(request, pk: int, lock: bool = False) -> Receipt:
    rows = Receipt.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    r = rows.select_related("company", "customer", "received_in__group").first()
    if r is None:
        raise NotFound("No such receipt.")
    return r


def _apply(request, r: Receipt):
    serializer = ReceiptSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = dict(serializer.validated_data)
    _save(r, data)
    if data.get("submit"):
        _check(request, SUBMIT)
        if refused := attachments.refuse_submit(r, KIND):
            return refused
        _submit(r, request.user)
    return None


# Lists -----------------------------------------------------------------------

SEARCHES = {
    "number": ["number", paging.draft_number],
    "date": [paging.date_search("receipt_date")],
    "customer": ["customer__name", "customer__party__customer_number"],
    "received_in": ["received_in__name"],
    "mode": [paging.choice_search("mode", Receipt.MODES)],
    "reference": ["reference"],
    "tds": [paging.amount_search("tds_total")],
    "total": [paging.amount_search("total")],
    "status": [paging.choice_search("status", Receipt.STATUSES)],
}
SORTS = {
    "number": "number",
    "date": "receipt_date",
    "customer": "customer__name",
    "received_in": "received_in__name",
    "mode": "mode",
    "reference": "reference",
    "tds": "tds_total",
    "total": "total",
    "status": "status",
}


class ReceiptListView(APIView):
    """GET ?view=submitted|draft|cancelled|all (paged with ?page=). POST makes
    a draft (with "submit": true, also submits it, for those who may)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = _receipts(company)
        view = request.query_params.get("view", "submitted")
        if view in (Receipt.DRAFT, Receipt.SUBMITTED, Receipt.CANCELLED):
            rows = rows.filter(status=view)
        if customer := request.query_params.get("customer"):
            rows = rows.filter(customer_id=int(customer) if customer.isdigit() else 0)
        if "page" in request.query_params:
            return Response(
                paging.entry_page(
                    rows,
                    request.query_params,
                    lambda shown: [_out(x, lines=False) for x in shown],
                    searches=SEARCHES,
                    sorts=SORTS,
                    then=("-receipt_date", "-pk"),
                    totals={"total": "total", "tds": "tds_total"},
                )
            )
        return Response([_out(x, lines=False) for x in rows[:1000]])

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        r = Receipt(company=company, created_by=request.user)
        if refused := _apply(request, r):
            return refused
        return Response(_fresh(r), status=status.HTTP_201_CREATED)


class ReceiptDetailView(APIView):
    """GET one receipt; PATCH a draft (with "submit": true, submits it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(_fresh(_receipt(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        r = _receipt(request, pk, lock=True)
        if r.status != Receipt.DRAFT:
            raise ValidationError(
                {"detail": "A submitted receipt cannot be changed. Cancel it instead."}
            )
        if refused := _apply(request, r):
            return refused
        return Response(_fresh(r))


class ReceiptCancelView(APIView):
    """A draft is dropped by whoever may make one; a submitted receipt only by
    the Owner (its entries are reversed and the bills open again)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, VIEW)
        r = _receipt(request, pk, lock=True)
        if r.status == Receipt.DRAFT:
            _check(request, CREATE)
        elif not request.user.is_owner:
            raise PermissionDenied("Only the Owner may cancel a submitted receipt.")
        if r.status == Receipt.CANCELLED:
            raise ValidationError({"detail": "This receipt is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(r, request.user, reason)
        return Response(_fresh(r))


class ReceiptOrdersView(APIView):
    """POST {orders: [{order, amount}]}: "Tag to Order" on a submitted receipt
    (Owner; it posts nothing): which sales orders its advance is against, each
    at least what invoices adjusted of it."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, VIEW)
        r = _receipt(request, pk, lock=True)
        if not request.user.is_owner:
            raise PermissionDenied("Only the Owner may tag a submitted receipt to orders.")
        if r.status != Receipt.SUBMITTED:
            raise ValidationError({"detail": "Tag a submitted receipt; a draft is saved as usual."})
        if not r.on_account:
            raise ValidationError({"detail": "This receipt has no advance On Account."})
        s = order_advances.TagSerializer(data=request.data.get("orders") or [], many=True)
        s.is_valid(raise_exception=True)
        order_advances.retag(r, list(s.validated_data))
        return Response(_fresh(r))


class ReceiptFircView(APIView):
    """POST {firc_no}: the FIRC / e-BRC No of a foreign currency receipt, which
    the bank often issues days after the money came in; typed on a submitted
    receipt too (it posts nothing)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        r = _receipt(request, pk, lock=True)
        if not foreign(r):
            raise ValidationError({"firc_no": ["Only a foreign currency receipt has an e-BRC."]})
        if r.status == Receipt.CANCELLED:
            raise ValidationError({"detail": "This receipt is cancelled."})
        r.firc_no = str(request.data.get("firc_no") or "").strip()[:40]
        r.save(update_fields=["firc_no"])
        return Response(_fresh(r))


class ReceiptPostingView(APIView):
    """GET: the "Ledger Posting" section."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        r = _receipt(request, pk)
        note = (
            "Advance Set-Off: nothing posts. The advance was credited to the customer when "
            "it came in; this only sets it against the invoices."
            if set_off_only(r)
            else ""
        )
        if r.status != Receipt.DRAFT:
            out = posting_api.posted(KIND, r.pk)
            if not out["rows"]:
                out["note"] = note
            return Response(out)
        rows = [posting_api.ledger_row(g.ledger, g.debit, g.credit) for g in _plan(r)]
        return Response(posting_api.preview(rows, note))


def _sections(day: datetime.date) -> list[dict]:
    return [
        {"value": s.code, "label": label(s), "rate": str(s.rate_other)}
        for s in current_sections(day)
    ]


class ReceiptSetupView(APIView):
    """GET: the pickers. Customers come as the person types (?search=1&q=&ids=,
    core.parties.picked_ledgers); the bank and cash ledgers with their balances
    today; the modes; the TDS sections with their rates."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        customers = (
            picked_ledgers(
                Ledger.objects.filter(company=company, party_side="customer"),
                request.query_params,
            )
            .select_related("party", "currency")
            .order_by("name")
        )
        out = {
            "customers": [
                {
                    "id": c.pk,
                    "name": c.name,
                    "is_active": c.is_active,
                    "customer_number": c.party.customer_number if c.party_id else "",
                    "currency": c.currency.code if c.currency_id else "INR",
                }
                for c in customers
            ]
        }
        if request.query_params.get("q") is None:
            today = timezone.localdate()
            out["received_in"] = [
                {
                    "id": x.pk,
                    "name": x.name,
                    "cash": _is_cash(x),
                    "balance": money(gl_balance(x, today)),
                }
                for x in cash_ledgers(company)
                .filter(is_active=True)
                .select_related("group")
                .order_by("name")
            ]
            out["modes"] = [{"value": v, "label": lbl} for v, lbl in Receipt.MODES]
            out["purposes"] = [{"value": v, "label": lbl} for v, lbl in Receipt.PURPOSES]
            out["sections"] = _sections(today)
            limit = GstRule.on(CASH_LIMIT, today)
            out["cash_limit"] = money(limit) if limit else None
        return Response(_text(out))


class ReceiptBillsView(APIView):
    """GET ?customer=ID&date=YYYY-MM-DD&receipt=ID: the customer's open bills
    for the form, with its totals (Total Due, Overdue, Advance On Account)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        q = request.query_params
        customer = _customer(company, int(q.get("customer") or 0))
        try:
            day = datetime.date.fromisoformat(q.get("date", "")) if q.get("date") else None
        except ValueError:
            raise ValidationError({"date": ["Give the date as YYYY-MM-DD."]}) from None
        receipt_id = int(q.get("receipt") or 0) or None
        every = receivables.customer_bills(company, customer.pk, _as_on(day))
        bills = customer_bills(company, customer, day)
        taxable = _taxable([b.invoice_id for b in bills if b.invoice_id])
        party = customer.party
        return Response(
            _text(
                {
                    "bills": [_bill_out(b, taxable, receipt_id) for b in bills],
                    "advances": open_advances(
                        company,
                        customer,
                        day,
                        Receipt.objects.filter(pk=receipt_id).first() if receipt_id else None,
                    ),
                    "orders": order_advances.open_orders(
                        company,
                        customer,
                        Receipt.objects.filter(pk=receipt_id).first() if receipt_id else None,
                    ),
                    "total_due": money(sum((b.balance for b in every), ZERO)),
                    "overdue": money(sum((b.overdue for b in bills), ZERO)),
                    "advance": money(-sum((b.balance for b in every if b.balance < 0), ZERO)),
                    "credit_limit": money(customer.credit_limit or ZERO),
                    "credit_term": party.credit_term.name if party and party.credit_term_id else "",
                    "salesman": customer.salesman.name if customer.salesman_id else "",
                    "pan": party.pan if party else "",
                    "currency": currency_of(customer),
                    "fc_total_due": _fc_sum(every, customer),
                    "fc_advance": _fc_sum([b for b in every if b.balance < 0], customer, -1),
                }
            )
        )


def _fc_sum(bills: list[Bill], customer: Ledger, sign: int = 1) -> str | None:
    """Balances in the customer's currency, each at its own rate."""
    if currency_of(customer) == "INR":
        return None
    return money(sign * sum((b.fc_balance or ZERO for b in bills), ZERO))


# Make Receipt from Accounts Receivable ----------------------------------------


class MakeReceiptView(APIView):
    """POST {bills: ["si-12", "ob-3", …]}: the ticked bills of ONE customer
    become a draft receipt, each bill in full; the person then types what came
    in and the TDS. A customer with a saved draft gets the bills added to it
    instead (Open Saved Draft). Answers {"id": …}."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        keys = request.data.get("bills") or []
        if not isinstance(keys, list) or not keys:
            raise ValidationError({"bills": ["Tick the invoices received against."]})
        wanted = {str(k) for k in keys}
        found = [
            b
            for b in receivables.open_bills(
                company,
                receivables.Asked(
                    as_on=timezone.localdate(),
                    by_bill=False,
                    branch=None,
                    salesman=None,
                    customer=None,
                    overdue=False,
                    over_limit=False,
                ),
            )
            if b.key in wanted and b.balance > 0
        ]
        customers = {b.supplier.pk for b in found}
        if len(customers) > 1:
            raise ValidationError(
                {"bills": ["Tick the invoices of one customer: a receipt is from one customer."]}
            )
        if len(found) != len(wanted):
            raise ValidationError(
                {"bills": ["Some ticked invoices are no longer open. Load the list again."]}
            )
        customer = found[0].supplier
        draft = (
            Receipt.objects.filter(company=company, customer=customer, status=Receipt.DRAFT)
            .order_by("-created_at")
            .first()
        )
        if draft is not None:
            have = [_wanted(ln) for ln in draft.lines.all()]
            keys_had = {h["key"] for h in have}
            have += [{"key": b.key, "amount": _full(b)} for b in found if b.key not in keys_had]
            _save(
                draft,
                {
                    "customer": customer.pk,
                    "received_in": draft.received_in_id,
                    "receipt_date": draft.receipt_date,
                    "mode": draft.mode,
                    "reference": draft.reference,
                    "cheque_date": draft.cheque_date,
                    "drawn_on": draft.drawn_on,
                    "narration": draft.narration,
                    # The untagged part; the order tags go back as they were.
                    "on_account": (draft.fc_on_account if foreign(draft) else draft.on_account)
                    - order_advances.typed(list(draft.orders.all()), foreign(draft)),
                    "orders": [
                        {"order": t.order_id, "amount": t.fc_amount if foreign(draft) else t.amount}
                        for t in draft.orders.all()
                    ],
                    "exchange_rate": draft.exchange_rate,
                    "purpose_code": draft.purpose_code,
                    "firc_no": draft.firc_no,
                    "lines": have,
                    "advances": [
                        {"advance": u.advance_id, "amount": u.fc_amount or u.amount}
                        for u in draft.advances_used.all()
                    ],
                },
            )
            return Response({"id": draft.pk, "saved_draft": True})
        bank = next(
            (
                x
                for x in cash_ledgers(company)
                .filter(is_active=True)
                .select_related("group")
                .order_by("name")
                if not _is_cash(x)
            ),
            None,
        )
        if bank is None:
            raise ValidationError({"detail": "The company has no bank ledger to receive into."})
        r = Receipt(company=company, created_by=request.user)
        _save(
            r,
            {
                "customer": customer.pk,
                "received_in": bank.pk,
                "receipt_date": timezone.localdate(),
                "mode": "neft" if currency_of(customer) == "INR" else "swift",
                "lines": [{"key": b.key, "amount": _full(b)} for b in found],
            },
        )
        return Response({"id": r.pk, "saved_draft": False}, status=status.HTTP_201_CREATED)


def _full(b: Bill) -> Decimal:
    """What settles the bill in full, in its own currency."""
    return b.fc_balance if b.fc_balance is not None else b.balance


def covering(inv: SalesInvoice) -> str:
    """Submitted receipts against the invoice: it cannot be cancelled before them."""
    rows = Receipt.objects.filter(lines__invoice=inv, status=Receipt.SUBMITTED).values_list(
        "number", flat=True
    )
    return ", ".join(sorted(set(rows)))


class ReceiptPdfView(APIView):
    """GET (&layout=voucher for our office copy, &download=1): the Receipt
    Advice (selling/receipt_pdf.py)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from buying.purchase_prints import _respond
        from selling.receipt_pdf import receipt_pdf

        _check(request, VIEW)
        r = _receipt(request, pk)
        office = request.query_params.get("layout") == "voucher"
        stem = "draft-receipt-voucher" if office else "draft-receipt-advice"
        return _respond(receipt_pdf(r, office), r.number, stem, request)


# Email Customer --------------------------------------------------------------


def _contacts(r: Receipt):
    """The customer's contacts with an email, accounts people first."""
    if not r.customer.party_id:
        return []
    people = list(r.customer.party.contacts.exclude(email="").order_by("-is_primary", "name"))
    return sorted(people, key=lambda c: "accounts" not in (c.kinds or []))


def _advice_file(r: Receipt) -> tuple[str, bytes, str]:
    from selling.receipt_pdf import receipt_pdf

    name = f"receipt-advice-{(r.number or 'draft').replace('/', '-')}.pdf"
    return name, receipt_pdf(r), "application/pdf"


def _rupees(v) -> str:
    from core.printout import indian

    return "₹" + indian(f"{Decimal(v or 0):.2f}")


def _received(r: Receipt) -> str:
    """What came in: rupees, or the customer's currency."""
    if foreign(r):
        from core.printout import indian

        return f"{r.currency} " + indian(f"{r.fc_total:.2f}")
    return _rupees(r.total)


def mail_subject(r: Receipt) -> str:
    if set_off_only(r):
        return f"Receipt {r.number}: your advance set against our invoices"
    return f"Receipt {r.number} of {_received(r)} - thank you"


def mail_message(r: Receipt) -> str:
    how = MODE_LABELS.get(r.mode, "")
    ref = "Cheque No" if r.mode == "cheque" else "UTR"
    bills = [_line_bill_no(ln) for ln in r.lines.select_related("invoice", "opening_bill")]
    if set_off_only(r):
        text = f"On {_dmy(r.receipt_date)} we have set your advance {_used_names(r)}"
    else:
        text = f"We have received {_received(r)} on {_dmy(r.receipt_date)} by {how}"
        if r.reference:
            text += f", {ref} {r.reference}"
        if r.advance_used:
            text += f", and set your advance {_used_names(r)} with it"
    if bills:
        text += f", against our invoice{'s' if len(bills) > 1 else ''} {', '.join(bills)}"
    if r.tds_total:
        text += f", with TDS of {_rupees(r.tds_total)} deducted by you"
    if foreign(r) and r.fc_bank_charges:
        text += f" ({r.currency} {money(r.fc_bank_charges)} more was kept by the banks)"
    if foreign(r) and r.fc_on_account:
        text += f" ({r.currency} {money(r.fc_on_account)} kept as an advance)"
    elif r.on_account:
        text += f" ({_rupees(r.on_account)} kept on account)"
    text += ". Thank you."
    if r.tds_total:
        text += (
            "\n\nKindly deposit the TDS and send us the TDS certificate (Form 16A) for it, "
            "so that it shows against our PAN."
        )
    return text + "\n\nThe receipt advice attached shows each invoice and what is still due."


class ReceiptMailView(APIView):
    """ "Email Customer": GET the draft (to, cc, subject, message); POST {to, cc,
    subject, message} sends it from the company's mailbox with the Receipt
    Advice attached, and writes a copy to the receipt's activity."""

    permission_classes = [Signed]

    def _submitted(self, request, pk: int) -> Receipt:
        r = _receipt(request, pk)
        if r.status != Receipt.SUBMITTED:
            raise ValidationError({"detail": "Only a submitted receipt is mailed to the customer."})
        return r

    def get(self, request, pk: int):
        from core import mail

        _check(request, CREATE)
        r = self._submitted(request, pk)
        contacts = _contacts(r)
        acct = mail.account_of(r.company)
        return Response(
            {
                "customer_name": r.customer.name,
                "mail_ready": bool(acct and acct.password),
                "from": acct.address if acct else "",
                "to": [{"name": c.name, "email": c.email} for c in contacts[:1]],
                "to_options": [
                    {"name": c.name, "email": c.email, "of": "Customer"} for c in contacts
                ],
                "cc": [{"name": request.user.display_name, "email": request.user.email}]
                if request.user.email
                else [],
                "cc_options": [
                    {"name": c.name, "email": c.email, "of": "Customer"} for c in contacts
                ],
                "subject": mail_subject(r),
                "message": mail_message(r),
                "signature": f"{request.user.display_name}\n{r.company.name}",
                "attachment": _advice_file(r)[0],
            }
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        import html

        from audit.models import AuditEntry
        from buying.supplier_mail import _emails
        from core import mail

        _check(request, CREATE)
        r = self._submitted(request, pk)
        data = request.data
        to = _emails(data.get("to"), "to")
        if not to:
            raise ValidationError({"to": ["Give at least one address to send to."]})
        cc = [e for e in _emails(data.get("cc"), "cc") if e not in to]
        subject = str(data.get("subject") or "").strip()[:200]
        if not subject:
            raise ValidationError({"subject": ["Give the subject."]})
        message = str(data.get("message") or "").strip()
        names = {c.email.lower(): c.name for c in _contacts(r)}
        greeting = names.get(to[0].lower(), "Sir/Madam")
        signature = f"{request.user.display_name}\n{r.company.name}"
        text = f"Dear {greeting},\n\n{message}\n\nRegards,\n{signature}\n"
        para = '<p style="margin:0 0 10px">{}</p>'
        body = (
            '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#1f2933">'
            + "".join(
                para.format(html.escape(x).replace("\n", "<br>"))
                for x in [f"Dear {greeting},", *message.split("\n\n"), f"Regards,\n{signature}"]
                if x.strip()
            )
            + "</div>"
        )
        try:
            mail.send(
                r.company,
                to=to,
                cc=cc,
                subject=subject,
                text=text,
                html=body,
                reply_to=[request.user.email] if request.user.email else [],
                files=[_advice_file(r)],
            )
        except mail.NotSetUp as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        record = f'Receipt advice mailed: "{subject}" to {", ".join(to)}' + (
            f", copy to {', '.join(cc)}" if cc else ""
        )
        AuditEntry.objects.create(
            user=request.user,
            user_name=request.user.display_name[:150],
            company=r.company,
            record_type=KIND,
            record_id=r.pk,
            record_name=str(r)[:200],
            action=AuditEntry.UPDATE,
            changes=[{"field": "receipt_mail", "label": "Mail", "old": None, "new": record}],
        )
        return Response({"sent_to": to, "cc": cc})
