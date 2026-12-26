"""Payment voucher: money paid to one supplier (Sidharth, 2026-12-10, previews
mockups/payment-voucher/1-3, approved "all looks ok to start with").

Entry › Accounts › Payment. One supplier per voucher, paid from a bank or cash
ledger (under Cash-in-Hand, Bank Accounts or Bank OD). The supplier's open
bills (purchase invoices and opening bills from the old books) are listed with
what is left on each, exactly as Accounts Payable works it out
(buying/payables.py: bill, less TDS, debit notes and earlier payments). Each
ticked bill takes "Pay Now", its balance or less (a part payment). What is
paid over the bills is "On Account": an advance, shown on Accounts Payable as
a minus line until set against bills.

Submit posts Dr supplier, Cr the bank or cash ledger, and gives the number.
Submit and Cancel are the Owner's (critical entries are admin-only,
Sidharth 2026-12-01); anyone with accounts rights saves drafts. The UTR or
cheque number is not needed to Submit: the bank pays after the voucher is
made, so it is filled in later ("Set UTR"), also on a submitted payment.

"Make Payment" on Accounts Payable (and Payment Due / Cash Outflow) takes
ticked bills of many suppliers and makes ONE draft payment PER SUPPLIER
(Sidharth, 2026-11-28). A supplier that already has a saved draft gets the
ticked bills added to it instead of a second draft (Open Saved Draft rule).

A bill already in another draft shows "in draft"; Submit checks every
balance again, so a bill is never paid twice.
"""

from __future__ import annotations

import datetime
from collections import OrderedDict
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import order_advances, payables
from buying.api import _company
from buying.invoices import _text
from buying.models import Payment, PaymentAdvanceUse, PaymentLine, PurchaseInvoice
from core import attachments, numbering, paging
from core.api import Signed
from core.companies import visible_companies
from core.models import Branch, Company, Ledger, LedgerGroup, PartyBankAccount
from core.parties import picked_ledgers
from posting import api as posting_api
from posting import service
from posting.service import GLLine, Voucher, gl_balance
from tenancy.context import tenant_atomic

KIND = "payment"
ZERO = Decimal("0")
VIEW, CREATE = "accounts.view", "accounts.create"
# Where money is paid from.
CASH_CODES = ("cash_in_hand", "bank_accounts", "bank_od")
MODE_LABELS = dict(Payment.MODES)


def _check(request, code: str) -> None:
    if not (request.user.is_owner or request.user.can(code)):
        raise PermissionDenied("Your role does not allow this.")


def _owner(request, what: str) -> None:
    if not request.user.is_owner:
        raise PermissionDenied(f"Only the Owner may {what} a payment.")


def _dmy(day) -> str:
    return day.strftime("%d-%m-%Y") if day else ""


# Ledgers and bills -----------------------------------------------------------


def cash_ledgers(company: Company):
    groups = [
        g.pk
        for g in LedgerGroup.objects.filter(company=company).select_related("parent")
        if g.is_under(CASH_CODES)
    ]
    return Ledger.objects.filter(company=company, group_id__in=groups)


def _is_cash(ledger: Ledger) -> bool:
    return ledger.group.is_under(("cash_in_hand",))


def _as_on(day: datetime.date | None) -> datetime.date:
    """Bills and payments counted up to the payment's date or today, the later."""
    today = timezone.localdate()
    return max(day, today) if day else today


def supplier_bills(company: Company, supplier: Ledger, day: datetime.date | None):
    """The supplier's bills with something left to pay, oldest due first."""
    bills = payables.open_bills(company, _as_on(day), supplier=supplier.pk)
    bills = [b for b in bills if b.balance > 0 and (b.invoice_id or b.opening_id)]
    return sorted(bills, key=lambda b: (b.due_date or b.bill_date, b.bill_date, b.key))


def bill_key(line: PaymentLine) -> str:
    return f"pi-{line.invoice_id}" if line.invoice_id else f"ob-{line.opening_bill_id}"


def _bill_out(b: payables.Bill, payment_id: int | None = None) -> dict:
    """A bill as the form's Bills Paid table shows it."""
    drafts = [pid for pid, _ in b.drafts if pid != payment_id]
    numbers = dict(
        Payment.objects.filter(pk__in=drafts).values_list("pk", "created_at")
    )  # drafts have no number yet: shown by date
    return {
        "key": b.key,
        "invoice": b.invoice_id,
        "opening_bill": b.opening_id,
        "bill_no": b.bill_no,
        "our_no": b.our_no,
        "bill_date": b.bill_date,
        "due_date": b.due_date,
        "late": b.late,
        "amount": payables.money(b.amount),
        "tds": payables.money(b.tds),
        "tds_note": ", ".join(b.tds_notes),
        "dn": payables.money(b.dn),
        "dn_note": ", ".join(b.dn_notes),
        "paid": payables.money(b.paid),
        "paid_note": ", ".join(b.paid_notes),
        "balance": payables.money(b.balance),
        "currency": b.currency,
        "rate": b.rate,
        "fc_balance": payables.money(b.fc_balance) if b.fc_balance is not None else None,
        "in_draft": [
            {"id": pid, "date": _dmy(timezone.localtime(numbers[pid]).date())}
            for pid in drafts
            if pid in numbers
        ],
    }


# Saving ----------------------------------------------------------------------


class AdvanceSerializer(serializers.Serializer):
    advance = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=18, decimal_places=2)


class LineSerializer(serializers.Serializer):
    key = serializers.RegexField(r"^(pi|ob)-\d+$")
    amount = serializers.DecimalField(max_digits=18, decimal_places=2)


class PaymentSerializer(serializers.Serializer):
    supplier = serializers.IntegerField()
    paid_from = serializers.IntegerField()
    pay_date = serializers.DateField()
    mode = serializers.ChoiceField(choices=[m for m, _ in Payment.MODES])
    bank_account = serializers.IntegerField(required=False, allow_null=True)
    reference = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    cheque_date = serializers.DateField(required=False, allow_null=True)
    narration = serializers.CharField(required=False, allow_blank=True, default="")
    on_account = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, default=ZERO
    )
    lines = LineSerializer(many=True, required=False, default=list)
    advances = AdvanceSerializer(many=True, required=False, default=list)
    # Advance against purchase orders (2026-12-26, preview order-advances/1):
    # `on_account` is then only the part for no particular order.
    orders = order_advances.TagSerializer(many=True, required=False, default=list)
    # A foreign currency supplier: the bank's rate and its charges.
    exchange_rate = serializers.DecimalField(
        max_digits=18, decimal_places=9, required=False, allow_null=True, default=None
    )
    bank_charges = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, default=ZERO
    )
    submit = serializers.BooleanField(required=False, default=False)


def _supplier(company: Company, pk: int) -> Ledger:
    found = (
        Ledger.objects.filter(pk=pk, company=company, party_side="supplier")
        .select_related("party")
        .first()
    )
    if found is None:
        raise ValidationError({"supplier": ["Pick a supplier ledger of this company."]})
    return found


def _paid_from(company: Company, pk: int) -> Ledger:
    found = cash_ledgers(company).filter(pk=pk).select_related("group").first()
    if found is None:
        raise ValidationError({"paid_from": ["Pick a bank or cash ledger of this company."]})
    return found


# Foreign currency suppliers (Sidharth, 2026-12-12, preview advances-forex/1):
# each bill is paid in its currency at the rate it was booked at (the import
# bill / bill of entry rate); the bank pays at today's bank rate; the
# difference is exchange gain or loss.


def currency_of(supplier: Ledger) -> str:
    return supplier.currency.code if supplier.currency_id else "INR"


def foreign(p: Payment) -> bool:
    return p.currency != "INR"


def _fx(value: Decimal, rate: Decimal | None) -> Decimal:
    return payables.money(value * rate) if rate else ZERO


def _inr(value: Decimal, rate: Decimal | None) -> Decimal:
    return Decimal(_fx(value, rate))


def pay_amount(b: payables.Bill) -> Decimal:
    """What paying the bill in full takes, in the supplier's currency."""
    return b.fc_balance if b.fc_balance is not None else b.balance


def line_input(ln: PaymentLine) -> Decimal:
    """A line's Pay Now as typed: in the currency for a foreign supplier."""
    return ln.fc_amount if ln.fc_amount is not None else ln.amount


def _lines(p: Payment, wanted: list[dict]) -> list[PaymentLine]:
    """The ticked bills with their Pay Now, each no more than the bill's balance
    (other draft payments are not counted: Submit checks again). For a foreign
    supplier Pay Now is in its currency, turned into rupees at each bill's own
    booked rate (paying all of it clears the rupees exactly)."""
    fc = foreign(p)
    open_ = {b.key: b for b in supplier_bills(p.company, p.supplier, p.pay_date)}
    out, seen = [], set()
    for n, w in enumerate(wanted, start=1):
        key, amount = w["key"], w["amount"]
        if key in seen:
            raise ValidationError({"lines": [f"Line {n}: the same bill is ticked twice."]})
        seen.add(key)
        b = open_.get(key)
        if b is None:
            raise ValidationError(
                {"lines": [f"Line {n}: that bill is not an open bill of {p.supplier.name}."]}
            )
        if amount <= 0:
            raise ValidationError({"lines": [f"Bill {b.bill_no}: Pay Now must be more than 0."]})
        if fc and (b.currency != p.currency or not b.rate):
            raise ValidationError(
                {
                    "lines": [
                        f"Bill {b.bill_no} is not booked in {p.currency} at a rate; "
                        "it cannot be paid in this voucher."
                    ]
                }
            )
        most = pay_amount(b) if fc else b.balance
        if amount > most:
            raise ValidationError(
                {
                    "lines": [
                        f"Bill {b.bill_no}: Pay Now {payables.money(amount)} is more than "
                        f"its balance {payables.money(most)}."
                    ]
                }
            )
        if b.bill_date > p.pay_date and key.startswith("pi-"):
            raise ValidationError(
                {"lines": [f"Bill {b.bill_no} is dated {_dmy(b.bill_date)}, after the payment."]}
            )
        out.append(
            PaymentLine(
                payment=p,
                position=n,
                invoice_id=b.invoice_id,
                opening_bill_id=b.opening_id,
                amount=(b.balance if amount == most else _inr(amount, b.rate)) if fc else amount,
                fc_amount=amount if fc else None,
                rate=b.rate if fc else None,
            )
        )
    return out


# Advances used (Sidharth, 2026-12-12, preview mockups/advances-forex/1) -------


def _used_elsewhere(
    advance: Payment, p: Payment | None, drafts: bool = False, fc: bool = False
) -> Decimal:
    """What other vouchers used of the advance: submitted ones (and drafts too
    when `drafts`); in its currency when `fc`."""
    rows = PaymentAdvanceUse.objects.filter(advance=advance)
    rows = rows.exclude(payment__status=Payment.CANCELLED)
    if not drafts:
        rows = rows.filter(payment__status=Payment.SUBMITTED)
    if p is not None and p.pk:
        rows = rows.exclude(payment=p)
    return sum(
        (v or ZERO for v in rows.values_list("fc_amount" if fc else "amount", flat=True)), ZERO
    )


def _advances(company: Company, supplier: Ledger, day: datetime.date | None):
    """The supplier's submitted "On Account" advances paid by `day`."""
    rows = Payment.objects.filter(
        company=company, supplier=supplier, status=Payment.SUBMITTED, on_account__gt=0
    )
    if day is not None:
        rows = rows.filter(pay_date__lte=day)
    return rows.order_by("pay_date", "pk")


def open_advances(company, supplier, day, payment: Payment | None = None) -> list[dict]:
    """For the form's "Advances To Use": each advance with what is left."""
    out = []
    for a in _advances(company, supplier, day):
        fc = a.currency != "INR"
        earlier = _used_elsewhere(a, payment, fc=fc)
        # What its purchase order tags keep (and bills adjusted) is not free.
        kept = order_advances.held(a, fc)
        left = (a.fc_on_account if fc else a.on_account) - earlier - kept
        if left <= 0:
            continue
        drafts = (
            PaymentAdvanceUse.objects.filter(advance=a, payment__status=Payment.DRAFT)
            .exclude(payment=payment if payment is not None and payment.pk else None)
            .values_list("payment_id", "payment__created_at")
        )
        out.append(
            {
                "advance": a.pk,
                "number": a.number,
                "date": a.pay_date,
                "paid": payables.money(a.fc_on_account if fc else a.on_account),
                "currency": a.currency,
                "rate": a.exchange_rate if fc else None,
                "used_earlier": payables.money(earlier + kept),
                "left": payables.money(left),
                "in_draft": [
                    {"id": pid, "date": _dmy(timezone.localtime(at).date())} for pid, at in drafts
                ],
            }
        )
    return out


def _uses(p: Payment, wanted: list[dict]) -> list[PaymentAdvanceUse]:
    """The advances ticked, each no more than what is left of it."""
    out, seen = [], set()
    for n, w in enumerate(wanted, start=1):
        a = (
            Payment.objects.filter(
                pk=w["advance"], company=p.company, supplier=p.supplier, on_account__gt=0
            )
            .exclude(pk=p.pk)
            .first()
        )
        if a is None or a.status != Payment.SUBMITTED:
            raise ValidationError(
                {"advances": [f"Line {n}: pick a submitted advance of {p.supplier.name}."]}
            )
        if a.pk in seen:
            raise ValidationError({"advances": [f"{a.number} is ticked twice."]})
        seen.add(a.pk)
        if a.pay_date > p.pay_date:
            raise ValidationError(
                {"advances": [f"{a.number} is dated {_dmy(a.pay_date)}, after this voucher."]}
            )
        amount = w["amount"]
        if amount <= 0:
            raise ValidationError({"advances": [f"{a.number}: Use Now must be more than 0."]})
        if a.currency != p.currency:
            raise ValidationError({"advances": [f"{a.number} was paid in {a.currency}."]})
        fc = foreign(p)
        kept = order_advances.held(a, fc)
        left = (a.fc_on_account if fc else a.on_account) - _used_elsewhere(a, p, fc=fc) - kept
        if amount > left:
            raise ValidationError(
                {
                    "advances": [
                        f"{a.number}: Use Now {payables.money(amount)} is more than the "
                        f"{payables.money(left)} left of it."
                    ]
                }
            )
        if fc:  # its rupees at the advance's own rate; all of what is left clears it
            inr = (
                a.on_account - _used_elsewhere(a, p) - order_advances.held(a)
                if amount == left
                else _inr(amount, a.exchange_rate)
            )
            use = PaymentAdvanceUse(payment=p, position=n, advance=a, amount=inr, fc_amount=amount)
        else:
            use = PaymentAdvanceUse(payment=p, position=n, advance=a, amount=amount)
        out.append(use)
    return out


def _branch(p: Payment, lines: list[PaymentLine]) -> Branch:
    """The latest bill's branch, else the head office."""
    ids = [ln.invoice_id for ln in lines if ln.invoice_id]
    inv = PurchaseInvoice.objects.filter(pk__in=ids).order_by("-posting_date", "-pk").first()
    if inv is not None:
        return inv.branch
    branch = Branch.objects.filter(company=p.company).first()
    if branch is None:
        raise ValidationError({"detail": "The company has no branch."})
    return branch


def _save(p: Payment, data: dict) -> None:
    company = p.company
    p.supplier = _supplier(company, data["supplier"])
    p.paid_from = _paid_from(company, data["paid_from"])
    p.pay_date = data["pay_date"]
    p.mode = data["mode"]
    p.reference = data.get("reference", "").strip()
    p.cheque_date = data.get("cheque_date") if p.mode == "cheque" else None
    p.narration = data.get("narration", "").strip()
    p.currency = currency_of(p.supplier)
    on_account = data.get("on_account") or ZERO
    if on_account < 0:
        raise ValidationError({"on_account": ["On Account cannot be less than 0."]})
    fc = foreign(p)
    p.exchange_rate = data.get("exchange_rate") if fc else None
    if p.exchange_rate is not None and p.exchange_rate <= 0:
        raise ValidationError({"exchange_rate": ["The bank rate must be more than 0."]})
    # Advance against orders: held in the advance with any untagged part.
    tags = order_advances.tags(p, data.get("orders") or [], p.exchange_rate)
    on_account += order_advances.typed(tags, fc)
    p.bank_charges = (data.get("bank_charges") or ZERO) if fc else ZERO
    if p.bank_charges < 0:
        raise ValidationError({"bank_charges": ["Bank charges cannot be less than 0."]})
    p.fc_on_account = on_account if fc else ZERO
    p.on_account = _inr(on_account, p.exchange_rate) if fc else on_account
    account = data.get("bank_account")
    p.bank_account = None
    if account and p.mode != "cash":
        p.bank_account = PartyBankAccount.objects.filter(
            pk=account, party_id=p.supplier.party_id
        ).first()
        if p.bank_account is None:
            raise ValidationError({"bank_account": ["Pick one of the supplier's bank accounts."]})
    lines = _lines(p, data.get("lines") or [])
    uses = _uses(p, data.get("advances") or [])
    # Typed amounts: in the currency for a foreign supplier.
    bills = sum((line_input(ln) for ln in lines), ZERO)
    used = sum(((u.fc_amount if fc else u.amount) for u in uses), ZERO)
    if bills + on_account <= 0:
        raise ValidationError({"lines": ["Tick a bill to pay, or put an amount On Account."]})
    p.advance_used = sum((u.amount for u in uses), ZERO)
    if uses and on_account:
        raise ValidationError(
            {"on_account": ["Use an earlier advance or pay a new one On Account, not both."]}
        )
    if used > bills:
        raise ValidationError(
            {
                "advances": [
                    f"The advances used, {payables.money(used)}, are more than the "
                    f"bills ticked, {payables.money(bills)}."
                ]
            }
        )
    if fc:
        p.fc_total = bills + on_account - used
        cash = _inr(p.fc_total, p.exchange_rate)
        p.total = cash + p.bank_charges
        booked = sum((ln.amount for ln in lines), ZERO) + p.on_account - p.advance_used
        p.exchange_difference = cash - booked if (p.exchange_rate or not p.fc_total) else ZERO
    else:
        p.fc_total = ZERO
        p.total = bills + on_account - used
        p.exchange_difference = ZERO
    p.branch = _branch(p, lines)
    p.save()
    p.lines.all().delete()
    PaymentLine.objects.bulk_create(lines)
    p.advances_used.all().delete()
    for u in uses:
        u.payment = p
    PaymentAdvanceUse.objects.bulk_create(uses)
    order_advances.save_tags(p, tags)


def set_off_only(p: Payment) -> bool:
    """Earlier advances cover the bills: no money moves (in rupees nothing
    posts; in a foreign currency only the exchange difference)."""
    return p.total == 0 and p.advance_used > 0


def _side(ledger: Ledger, value: Decimal, remarks: str) -> GLLine:
    if value >= 0:
        return GLLine(ledger, debit=value, remarks=remarks)
    return GLLine(ledger, credit=-value, remarks=remarks)


def _plan(p: Payment) -> list[GLLine]:
    if foreign(p):
        return _foreign_plan(p)
    if set_off_only(p):
        return []
    bills = ", ".join(_line_bill_no(ln) for ln in p.lines.select_related("invoice", "opening_bill"))
    what = f"Paid against {bills}" if bills else "Paid on account"
    if orders := ", ".join(p.orders.values_list("order__number", flat=True)):
        what += f"; advance against {orders}"
    if bills and p.on_account:
        what += f"; {payables.money(p.on_account)} on account"
    if p.advance_used:
        used = ", ".join(u.advance.number for u in p.advances_used.select_related("advance"))
        what += f"; less advance {used} {payables.money(p.advance_used)}"
    how = " ".join(x for x in [MODE_LABELS.get(p.mode, ""), p.reference] if x)
    return [
        GLLine(p.supplier, debit=p.total, remarks=what),
        GLLine(p.paid_from, credit=p.total, remarks=f"{how} to {p.supplier.name}".strip()),
    ]


def _foreign_plan(p: Payment) -> list[GLLine]:
    """Dr the supplier at the bills' booked rates (less advances at theirs),
    Dr bank charges, Cr the bank at the bank rate; the rest is exchange gain
    (Cr) or loss (Dr)."""
    from posting import accounts

    lines = list(p.lines.select_related("invoice", "opening_bill"))
    bills = ", ".join(_line_bill_no(ln) for ln in lines)
    booked = sum((ln.amount for ln in lines), ZERO) + p.on_account - p.advance_used
    cur = p.currency
    rate = f" at {payables._plain(p.exchange_rate)}" if p.exchange_rate else ""
    what = f"{cur} {payables.money(p.fc_total)}{rate}"
    if bills:
        what += f" against {bills}"
    if p.fc_on_account:
        what += f"; {cur} {payables.money(p.fc_on_account)} on account"
    if p.advance_used:
        used = ", ".join(u.advance.number for u in p.advances_used.select_related("advance"))
        what += f"; less advance {used}"
    gl = []
    if booked:
        gl.append(_side(p.supplier, booked, what))
    if p.bank_charges:
        gl.append(
            GLLine(
                accounts.system_ledger(p.company, accounts.BANK_CHARGES),
                debit=p.bank_charges,
                remarks=f"On payment to {p.supplier.name}",
            )
        )
    if p.exchange_difference:
        gl.append(
            _side(
                accounts.system_ledger(p.company, accounts.EXCHANGE_DIFFERENCE),
                p.exchange_difference,
                f"{cur} paid{rate} against the bills' own rates",
            )
        )
    if p.total:
        how = " ".join(x for x in [MODE_LABELS.get(p.mode, ""), p.reference] if x)
        gl.append(GLLine(p.paid_from, credit=p.total, remarks=f"{how} to {p.supplier.name}"))
    return gl


def _line_bill_no(ln: PaymentLine) -> str:
    if ln.invoice_id:
        return ln.invoice.bill_no or ln.invoice.number
    return ln.opening_bill.ref


def _submit(p: Payment, user) -> None:
    attachments.require_file(p, KIND)
    # The bank pays from the bank upload file, which needs the supplier's account.
    if foreign(p) and (p.fc_total or p.fc_on_account) and not p.exchange_rate:
        raise ValidationError(
            {"exchange_rate": [f"Type the bank's rate: rupees per {p.currency}, from its advice."]}
        )
    if foreign(p) and p.mode == "cash":
        raise ValidationError({"mode": [f"A {p.currency} payment goes through the bank."]})
    if p.mode in ("neft", "rtgs", "imps") and p.bank_account_id is None and not set_off_only(p):
        raise ValidationError(
            {"bank_account": ["Pick the supplier's bank account to pay to before Submit."]}
        )
    # The balances again, as they stand now: another payment may have paid a bill.
    wanted = [{"key": bill_key(ln), "amount": line_input(ln)} for ln in p.lines.all()]
    lines = _lines(p, wanted)
    p.lines.all().delete()
    PaymentLine.objects.bulk_create(lines)
    # And what is left of each advance used: another voucher may have used it.
    Payment.objects.select_for_update().filter(
        pk__in=[u.advance_id for u in p.advances_used.all()]
    ).exists()
    uses = _uses(
        p,
        [
            {"advance": u.advance_id, "amount": u.fc_amount if foreign(p) else u.amount}
            for u in p.advances_used.all()
        ],
    )
    if [u.amount for u in uses] != [u.amount for u in p.advances_used.all()]:
        raise ValidationError(
            {"advances": ["An advance changed since this was saved: Save again."]}
        )
    p.number = numbering.next_document_number(p.company, KIND, p.pay_date, p.branch, doc=p)
    p.save()
    if gl := _plan(p):
        voucher = Voucher(p.company, p.branch, p.pay_date, KIND, p.pk, p.number, user)
        service.post(voucher, gl=gl)
    p.status = Payment.SUBMITTED
    p.submitted_at = timezone.now()
    p.submitted_by = user
    p.save()


def _cancel(p: Payment, user, reason: str) -> None:
    using = (
        PaymentAdvanceUse.objects.filter(advance=p)
        .exclude(payment__status=Payment.CANCELLED)
        .select_related("payment")
    )
    if using:
        names = ", ".join(sorted({u.payment.number or "a draft payment" for u in using}))
        raise ValidationError({"detail": f"Its advance is used on {names}; cancel that first."})
    order_advances.payment_guard(p)
    if p.status == Payment.SUBMITTED and _plan(p):
        service.cancel(KIND, p.pk, user)
    p.status = Payment.CANCELLED
    p.cancel_reason = reason[:200]
    p.save()


# Out -------------------------------------------------------------------------


def _payments(company: Company):
    return Payment.objects.filter(company=company).select_related(
        "supplier__party",
        "paid_from",
        "branch",
        "bank_account",
        "created_by",
        "submitted_by",
        "bank_file_by",
        "company",
    )


def _account_out(a: PartyBankAccount | None) -> dict | None:
    if a is None:
        return None
    return {
        "id": a.pk,
        "holder_name": a.holder_name,
        "account_number": a.account_number,
        "ifsc": a.ifsc,
        "bank_name": a.bank_name,
        "branch": a.branch,
        "is_main": a.is_main,
        "verified": a.verified_at is not None,
        "label": f"{a.bank_name or a.ifsc} …{a.account_number[-4:]}"
        + (" (Main)" if a.is_main else ""),
    }


def _out(p: Payment, lines: bool = True) -> dict:
    data = {
        "id": p.pk,
        "company": p.company_id,
        "number": p.number,
        "status": p.status,
        "status_label": p.get_status_display(),
        "supplier": p.supplier_id,
        "supplier_name": p.supplier.name,
        "vendor_number": p.supplier.party.vendor_number if p.supplier.party_id else "",
        "paid_from": p.paid_from_id,
        "paid_from_name": p.paid_from.name,
        "branch_name": p.branch.name,
        "pay_date": p.pay_date,
        "mode": p.mode,
        "mode_label": p.get_mode_display(),
        "reference": p.reference,
        "cheque_date": p.cheque_date,
        "bank_account": p.bank_account_id,
        "bank_account_detail": _account_out(p.bank_account),
        "narration": p.narration,
        "on_account": p.on_account,
        # The part of the advance for no particular order, as typed: in the
        # currency for a foreign supplier.
        "untagged": payables.money(
            (p.fc_on_account if foreign(p) else p.on_account)
            - order_advances.typed(list(p.orders.all()), foreign(p))
        ),
        "advance_used": p.advance_used,
        "set_off_only": set_off_only(p),
        "advances": [
            {
                "advance": u.advance_id,
                "number": u.advance.number,
                "date": u.advance.pay_date,
                "paid": payables.money(u.advance.on_account),
                "amount": payables.money(u.amount),
                "fc_amount": payables.money(u.fc_amount) if u.fc_amount is not None else None,
            }
            for u in p.advances_used.select_related("advance")
        ],
        "orders": order_advances.tags_out(p),
        "total": p.total,
        "currency": p.currency,
        "exchange_rate": p.exchange_rate,
        "fc_on_account": p.fc_on_account,
        "fc_total": p.fc_total,
        "bank_charges": p.bank_charges,
        "exchange_difference": p.exchange_difference,
        "cancel_reason": p.cancel_reason,
        "created_by_name": p.created_by.display_name if p.created_by else "",
        "created_at": p.created_at,
        "submitted_at": p.submitted_at,
        "submitted_by_name": p.submitted_by.display_name if p.submitted_by else "",
        "bank_file_at": timezone.localtime(p.bank_file_at) if p.bank_file_at else None,
        "bank_file_by_name": p.bank_file_by.display_name if p.bank_file_by else "",
    }
    if lines:
        data["lines"] = lines_out(p)
    return _text(data)


def lines_out(p: Payment) -> list[dict]:
    """Each bill paid, with what the bill was and what made its balance: the
    Payment Advice prints these. On a draft the figures are today's; on a
    submitted payment "Paid Earlier" leaves out this payment and later ones."""
    rows = list(p.lines.select_related("invoice", "opening_bill"))
    if not rows:
        return []
    every = payables.every_bill(p.company, _as_on(p.pay_date), supplier=p.supplier_id)
    by_key = {b.key: b for b in every}
    out = []
    for ln in rows:
        b = by_key.get(bill_key(ln))
        own = ln.amount if p.status == Payment.SUBMITTED else ZERO
        paid = (b.paid - own) if b else ZERO
        later = _paid_after(ln, p) if p.status == Payment.SUBMITTED else ZERO
        paid -= later
        row = {
            "key": bill_key(ln),
            "invoice": ln.invoice_id,
            "opening_bill": ln.opening_bill_id,
            "bill_no": _line_bill_no(ln),
            "our_no": ln.invoice.number if ln.invoice_id else "Opening bill",
            "bill_date": (ln.invoice.bill_date or ln.invoice.posting_date)
            if ln.invoice_id
            else ln.opening_bill.bill_date,
            "due_date": b.due_date if b else None,
            "amount": payables.money(b.amount) if b else "0.00",
            "tds": payables.money(b.tds) if b else "0.00",
            "tds_note": ", ".join(b.tds_notes) if b else "",
            "dn": payables.money(b.dn) if b else "0.00",
            "dn_note": ", ".join(b.dn_notes) if b else "",
            "paid_earlier": payables.money(paid),
            "paid_note": ", ".join(n for n in (b.paid_notes if b else []) if n and n != p.number),
            "pay_now": payables.money(ln.amount),
            # A foreign currency bill: Pay Now in it, at the bill's booked rate.
            "fc_pay_now": payables.money(ln.fc_amount) if ln.fc_amount is not None else None,
            "rate": ln.rate,
        }
        if b:
            left = b.amount - b.tds - b.dn - paid - ln.amount
            row["still_due"] = payables.money(left)
            row["balance"] = payables.money(left + ln.amount)
        else:
            row["still_due"] = row["balance"] = "0.00"
        out.append(row)
    return out


def _paid_after(ln: PaymentLine, p: Payment) -> Decimal:
    """What later submitted payments paid on the same bill (not "earlier")."""
    rows = PaymentLine.objects.filter(
        payment__status=Payment.SUBMITTED, payment__pay_date__lte=_as_on(p.pay_date)
    ).filter(
        Q(payment__pay_date__gt=p.pay_date) | Q(payment__pay_date=p.pay_date, payment_id__gt=p.pk)
    )
    if ln.invoice_id:
        rows = rows.filter(invoice_id=ln.invoice_id)
    else:
        rows = rows.filter(opening_bill_id=ln.opening_bill_id)
    return sum(rows.values_list("amount", flat=True), ZERO)


def _fresh(p: Payment) -> dict:
    return _out(_payments(p.company).get(pk=p.pk))


def _payment(request, pk: int, lock: bool = False) -> Payment:
    rows = Payment.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    p = rows.select_related("company", "supplier", "paid_from__group").first()
    if p is None:
        raise NotFound("No such payment.")
    return p


def _apply(request, p: Payment):
    serializer = PaymentSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = dict(serializer.validated_data)
    _save(p, data)
    if data.get("submit"):
        _owner(request, "submit")
        if refused := attachments.refuse_submit(p, KIND):
            return refused
        _submit(p, request.user)
    return None


# Lists -----------------------------------------------------------------------

SEARCHES = {
    "number": ["number", paging.draft_number],
    "date": [paging.date_search("pay_date")],
    "supplier": ["supplier__name", "supplier__party__vendor_number"],
    "paid_from": ["paid_from__name"],
    "mode": [paging.choice_search("mode", Payment.MODES)],
    "reference": ["reference"],
    "bank": [paging.date_search("bank_file_at__date")],
    "total": [paging.amount_search("total")],
    "status": [paging.choice_search("status", Payment.STATUSES)],
}
SORTS = {
    "number": "number",
    "date": "pay_date",
    "supplier": "supplier__name",
    "paid_from": "paid_from__name",
    "mode": "mode",
    "reference": "reference",
    "bank": "bank_file_at",
    "total": "total",
    "status": "status",
}


class PaymentListView(APIView):
    """GET ?view=submitted|draft|cancelled|no_utr|all (paged with ?page=).
    POST makes a draft (with "submit": true, the Owner also submits it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = _payments(company)
        view = request.query_params.get("view", "submitted")
        if view in (Payment.DRAFT, Payment.SUBMITTED, Payment.CANCELLED):
            rows = rows.filter(status=view)
        elif view == "no_utr":
            rows = rows.filter(status=Payment.SUBMITTED, reference="", total__gt=0).exclude(
                mode="cash"
            )
        if supplier := request.query_params.get("supplier"):
            rows = rows.filter(supplier_id=int(supplier) if supplier.isdigit() else 0)
        if "page" in request.query_params:
            return Response(
                paging.entry_page(
                    rows,
                    request.query_params,
                    lambda shown: [_out(x, lines=False) for x in shown],
                    searches=SEARCHES,
                    sorts=SORTS,
                    then=("-pay_date", "-pk"),
                    totals={"total": "total"},
                )
            )
        return Response([_out(x, lines=False) for x in rows[:1000]])

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        p = Payment(company=company, created_by=request.user)
        if refused := _apply(request, p):
            return refused
        return Response(_fresh(p), status=status.HTTP_201_CREATED)


class PaymentDetailView(APIView):
    """GET one payment; PATCH a draft (with "submit": true, the Owner submits it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(_fresh(_payment(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        p = _payment(request, pk, lock=True)
        if p.status != Payment.DRAFT:
            raise ValidationError(
                {"detail": "A submitted payment cannot be changed. Cancel it instead."}
            )
        if refused := _apply(request, p):
            return refused
        return Response(_fresh(p))


class PaymentCancelView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, VIEW)
        p = _payment(request, pk, lock=True)
        if p.status == Payment.DRAFT:
            _check(request, CREATE)  # a draft is dropped by whoever may make one
        else:
            _owner(request, "cancel")
        if p.status == Payment.CANCELLED:
            raise ValidationError({"detail": "This payment is already cancelled."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        _cancel(p, request.user, reason)
        return Response(_fresh(p))


class PaymentReferenceView(APIView):
    """POST {reference, cheque_date}: the UTR or cheque number, filled in once
    the bank has paid; also on a submitted payment (it posts nothing)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        p = _payment(request, pk, lock=True)
        if p.status == Payment.CANCELLED:
            raise ValidationError({"detail": "This payment is cancelled."})
        reference = str(request.data.get("reference", "")).strip()[:40]
        if not reference:
            raise ValidationError({"reference": ["Type the UTR or cheque number."]})
        p.reference = reference
        if p.mode == "cheque" and request.data.get("cheque_date"):
            p.cheque_date = serializers.DateField().to_internal_value(request.data["cheque_date"])
        p.save()
        return Response(_fresh(p))


class PaymentOrdersView(APIView):
    """POST {orders: [{order, amount}]}: "Tag to Order" on a submitted payment
    (Owner; it posts nothing): which purchase orders its advance is against,
    each at least what bills adjusted of it."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, VIEW)
        p = _payment(request, pk, lock=True)
        _owner(request, "tag")
        if p.status != Payment.SUBMITTED:
            raise ValidationError({"detail": "Tag a submitted payment; a draft is saved as usual."})
        if not p.on_account:
            raise ValidationError({"detail": "This payment has no advance On Account."})
        s = order_advances.TagSerializer(data=request.data.get("orders") or [], many=True)
        s.is_valid(raise_exception=True)
        order_advances.retag(p, list(s.validated_data))
        return Response(_fresh(p))


class PaymentPostingView(APIView):
    """GET: the "Ledger Posting" section."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        p = _payment(request, pk)
        if p.status != Payment.DRAFT:
            return Response(posting_api.posted(KIND, p.pk))
        rows = [posting_api.ledger_row(g.ledger, g.debit, g.credit) for g in _plan(p)]
        return Response(posting_api.preview(rows))


class PaymentSetupView(APIView):
    """GET: the pickers. Suppliers come as the person types (?search=1&q=&ids=,
    core.parties.picked_ledgers), each with its bank accounts; the bank and
    cash ledgers with their balances today."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        suppliers = (
            picked_ledgers(
                Ledger.objects.filter(company=company, party_side="supplier"),
                request.query_params,
            )
            .select_related("party", "currency")
            .prefetch_related("party__bank_accounts")
            .order_by("name")
        )
        out = {
            "suppliers": [
                {
                    "id": s.pk,
                    "name": s.name,
                    "is_active": s.is_active,
                    "vendor_number": s.party.vendor_number if s.party_id else "",
                    "pan": s.party.pan if s.party_id else "",
                    "currency": currency_of(s),
                    "bank_accounts": [
                        _account_out(a) for a in (s.party.bank_accounts.all() if s.party_id else [])
                    ],
                }
                for s in suppliers
            ]
        }
        if request.query_params.get("q") is None:
            today = timezone.localdate()
            out["paid_from"] = [
                {
                    "id": x.pk,
                    "name": x.name,
                    "cash": _is_cash(x),
                    "balance": payables.money(gl_balance(x, today)),
                }
                for x in cash_ledgers(company)
                .filter(is_active=True)
                .select_related("group")
                .order_by("name")
            ]
            out["modes"] = [{"value": v, "label": label} for v, label in Payment.MODES]
        return Response(_text(out))


class PaymentBillsView(APIView):
    """GET ?supplier=ID&date=YYYY-MM-DD&payment=ID: the supplier's open bills for
    the form, with its totals (Total Due, Overdue, Advance On Account)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        q = request.query_params
        supplier = _supplier(company, int(q.get("supplier") or 0))
        try:
            day = datetime.date.fromisoformat(q.get("date", "")) if q.get("date") else None
        except ValueError:
            raise ValidationError({"date": ["Give the date as YYYY-MM-DD."]}) from None
        payment_id = int(q.get("payment") or 0) or None
        all_bills = payables.open_bills(company, _as_on(day), supplier=supplier.pk)
        bills = supplier_bills(company, supplier, day)
        due = sum((b.balance for b in all_bills), ZERO)
        advance = -sum((b.balance for b in all_bills if b.balance < 0), ZERO)
        overdue = sum((b.overdue for b in bills), ZERO)
        party = supplier.party
        return Response(
            _text(
                {
                    "bills": [_bill_out(b, payment_id) for b in bills],
                    "advances": open_advances(
                        company,
                        supplier,
                        day,
                        Payment.objects.filter(pk=payment_id).first() if payment_id else None,
                    ),
                    "orders": order_advances.open_orders(
                        company,
                        supplier,
                        Payment.objects.filter(pk=payment_id).first() if payment_id else None,
                    ),
                    "total_due": payables.money(due),
                    "overdue": payables.money(overdue),
                    "advance": payables.money(advance),
                    "credit_term": party.credit_term.name if party and party.credit_term_id else "",
                    "pan": party.pan if party else "",
                }
            )
        )


# Make Payment from Accounts Payable --------------------------------------------


class MakeSerializer(serializers.Serializer):
    pay_date = serializers.DateField()
    paid_from = serializers.IntegerField()
    mode = serializers.ChoiceField(choices=[m for m, _ in Payment.MODES])
    bills = serializers.ListField(child=serializers.RegexField(r"^(pi|ob)-\d+$"), allow_empty=False)
    preview = serializers.BooleanField(required=False, default=False)


class MakePaymentsView(APIView):
    """POST {pay_date, paid_from, mode, bills: ["pi-12", "ob-3", …], preview}:
    ONE draft payment PER SUPPLIER for the ticked bills (Sidharth, 2026-11-28),
    each bill paid in full. A supplier with a saved draft payment gets the bills
    added to it instead (Open Saved Draft). With "preview": true, only what
    would be made."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        s = MakeSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data
        paid_from = _paid_from(company, data["paid_from"])
        as_on = _as_on(data["pay_date"])
        wanted = set(data["bills"])
        found: OrderedDict[int, list[payables.Bill]] = OrderedDict()
        for b in payables.open_bills(company, as_on):
            if b.key in wanted and b.balance > 0:
                found.setdefault(b.supplier.pk, []).append(b)
        missing = len(wanted) - sum(len(v) for v in found.values())
        if missing:
            raise ValidationError(
                {
                    "bills": [
                        f"{missing} of the ticked bills are no longer open. Load the list again."
                    ]
                }
            )
        out = []
        for supplier_id, bills in found.items():
            supplier = bills[0].supplier
            party = supplier.party
            accounts = list(party.bank_accounts.all()) if party else []
            main = next((a for a in accounts if a.is_main), accounts[0] if accounts else None)
            draft = (
                Payment.objects.filter(
                    company=company, supplier_id=supplier_id, status=Payment.DRAFT
                )
                .order_by("-created_at")
                .first()
            )
            amount = sum((b.balance for b in bills), ZERO)
            row = {
                "supplier": supplier_id,
                "supplier_name": supplier.name,
                "vendor_number": party.vendor_number if party else "",
                "bills": len(bills),
                "amount": payables.money(amount),
                "bank_account": _account_out(main) if data["mode"] != "cash" else None,
                "saved_draft": draft.pk if draft else None,
                "saved_draft_date": _dmy(timezone.localtime(draft.created_at).date())
                if draft
                else "",
            }
            if not data["preview"]:
                row["id"] = _make_one(
                    request.user, company, supplier, paid_from, data, bills, main, draft
                )
            out.append(row)
        return Response(_text({"payments": out}))


def _make_one(user, company, supplier, paid_from, data, bills, account, draft) -> int:
    if draft is not None:
        have = {bill_key(ln): line_input(ln) for ln in draft.lines.all()}
        lines = [{"key": k, "amount": a} for k, a in have.items()]
        lines += [{"key": b.key, "amount": pay_amount(b)} for b in bills if b.key not in have]
        _save(
            draft,
            {
                "supplier": supplier.pk,
                "paid_from": draft.paid_from_id,
                "pay_date": draft.pay_date,
                "mode": draft.mode,
                "bank_account": draft.bank_account_id,
                "reference": draft.reference,
                "cheque_date": draft.cheque_date,
                "narration": draft.narration,
                # The untagged part; the order tags go back as they were.
                "on_account": (draft.fc_on_account if foreign(draft) else draft.on_account)
                - order_advances.typed(list(draft.orders.all()), foreign(draft)),
                "orders": [
                    {"order": t.order_id, "amount": t.fc_amount if foreign(draft) else t.amount}
                    for t in draft.orders.all()
                ],
                "lines": lines,
                "advances": [
                    {"advance": u.advance_id, "amount": u.fc_amount if foreign(draft) else u.amount}
                    for u in draft.advances_used.all()
                ],
                "exchange_rate": draft.exchange_rate,
                "bank_charges": draft.bank_charges,
            },
        )
        return draft.pk
    p = Payment(company=company, created_by=user)
    _save(
        p,
        {
            "supplier": supplier.pk,
            "paid_from": paid_from.pk,
            "pay_date": data["pay_date"],
            "mode": data["mode"],
            "bank_account": account.pk if account and data["mode"] != "cash" else None,
            "lines": [{"key": b.key, "amount": pay_amount(b)} for b in bills],
        },
    )
    return p.pk


def covering(inv: PurchaseInvoice) -> str:
    """Submitted payments against the bill: it cannot be cancelled before them."""
    rows = Payment.objects.filter(lines__invoice=inv, status=Payment.SUBMITTED).values_list(
        "number", flat=True
    )
    return ", ".join(sorted(set(rows)))


class PaymentPdfView(APIView):
    """GET (&layout=voucher for our office copy, &download=1): the Payment
    Advice (buying/payment_pdf.py)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from buying.payment_pdf import payment_pdf
        from buying.purchase_prints import _respond

        _check(request, VIEW)
        p = _payment(request, pk)
        office = request.query_params.get("layout") == "voucher"
        stem = "draft-payment-voucher" if office else "draft-payment-advice"
        return _respond(payment_pdf(p, office), p.number, stem, request)


# Email Supplier --------------------------------------------------------------


def _contacts(p: Payment):
    """The supplier's contacts with an email, accounts people first."""
    if not p.supplier.party_id:
        return []
    people = list(p.supplier.party.contacts.exclude(email="").order_by("-is_primary", "name"))
    return sorted(people, key=lambda c: "accounts" not in (c.kinds or []))


def _advice_file(p: Payment) -> tuple[str, bytes, str]:
    from buying.payment_pdf import payment_pdf

    name = f"payment-advice-{(p.number or 'draft').replace('/', '-')}.pdf"
    return name, payment_pdf(p), "application/pdf"


def _rupees(v) -> str:
    from core.printout import indian

    return "₹" + indian(f"{Decimal(v or 0):.2f}")


def mail_subject(p: Payment) -> str:
    utr = f" - UTR {p.reference}" if p.reference else ""
    return f"Payment {p.number} of {_rupees(p.total)}{utr}"


def mail_message(p: Payment) -> str:
    a = p.bank_account
    how = MODE_LABELS.get(p.mode, "")
    ref = "Cheque No" if p.mode == "cheque" else "UTR"
    text = f"We have paid {_rupees(p.total)} on {_dmy(p.pay_date)} by {how}"
    if p.reference:
        text += f", {ref} {p.reference}"
    if a is not None:
        text += f", to your account {a.bank_name or a.ifsc} ending {a.account_number[-4:]}"
    bills = [_line_bill_no(ln) for ln in p.lines.select_related("invoice", "opening_bill")]
    if bills:
        text += f", against your bill{'s' if len(bills) > 1 else ''} {', '.join(bills)}"
    if p.on_account:
        text += f" ({_rupees(p.on_account)} on account)"
    return (
        text + ".\n\nThe payment advice attached shows each bill with the TDS deducted, "
        "debit notes and what is still due. Kindly confirm receipt."
    )


class PaymentMailView(APIView):
    """ "Email Supplier": GET the draft (to, cc, subject, message); POST {to, cc,
    subject, message} sends it from the company's mailbox with the Payment
    Advice attached, and writes a copy to the payment's activity."""

    permission_classes = [Signed]

    def _submitted(self, request, pk: int) -> Payment:
        p = _payment(request, pk)
        if p.status != Payment.SUBMITTED:
            raise ValidationError({"detail": "Only a submitted payment is mailed to the supplier."})
        return p

    def get(self, request, pk: int):
        from core import mail

        _check(request, CREATE)
        p = self._submitted(request, pk)
        contacts = _contacts(p)
        acct = mail.account_of(p.company)
        return Response(
            {
                "supplier_name": p.supplier.name,
                "mail_ready": bool(acct and acct.password),
                "from": acct.address if acct else "",
                "to": [{"name": c.name, "email": c.email} for c in contacts[:1]],
                "to_options": [
                    {"name": c.name, "email": c.email, "of": "Supplier"} for c in contacts
                ],
                "cc": [{"name": request.user.display_name, "email": request.user.email}]
                if request.user.email
                else [],
                "cc_options": [
                    {"name": c.name, "email": c.email, "of": "Supplier"} for c in contacts
                ],
                "subject": mail_subject(p),
                "message": mail_message(p),
                "signature": f"{request.user.display_name}\n{p.company.name}",
                "attachment": _advice_file(p)[0],
            }
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        import html

        from audit.models import AuditEntry
        from buying.supplier_mail import _emails
        from core import mail

        _check(request, CREATE)
        p = self._submitted(request, pk)
        data = request.data
        to = _emails(data.get("to"), "to")
        if not to:
            raise ValidationError({"to": ["Give at least one address to send to."]})
        cc = [e for e in _emails(data.get("cc"), "cc") if e not in to]
        subject = str(data.get("subject") or "").strip()[:200]
        if not subject:
            raise ValidationError({"subject": ["Give the subject."]})
        message = str(data.get("message") or "").strip()
        names = {c.email.lower(): c.name for c in _contacts(p)}
        greeting = names.get(to[0].lower(), "Sir/Madam")
        signature = f"{request.user.display_name}\n{p.company.name}"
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
                p.company,
                to=to,
                cc=cc,
                subject=subject,
                text=text,
                html=body,
                reply_to=[request.user.email] if request.user.email else [],
                files=[_advice_file(p)],
            )
        except mail.NotSetUp as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        record = f'Payment advice mailed: "{subject}" to {", ".join(to)}' + (
            f", copy to {', '.join(cc)}" if cc else ""
        )
        AuditEntry.objects.create(
            user=request.user,
            user_name=request.user.display_name[:150],
            company=p.company,
            record_type=KIND,
            record_id=p.pk,
            record_name=str(p)[:200],
            action=AuditEntry.UPDATE,
            changes=[{"field": "payment_mail", "label": "Mail", "old": None, "new": record}],
        )
        return Response({"sent_to": to, "cc": cc})
