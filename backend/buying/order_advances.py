"""Supplier advances against purchase orders (Sidharth, 2026-12-26, preview
mockups/order-advances/1, approved "build it").

A payment's "On Account" advance can be paid against one or more of the
supplier's purchase orders (PaymentOrder). The purchase invoice that bills
goods of such an order adjusts the advance on Submit (PurchaseInvoiceAdvance):
all that is left of it, up to what the bill leaves to pay after TDS, or less
when the person lowers it (Sidharth chose "all that is left" for orders billed
in parts). Nothing more posts in rupees: the advance was debited to the
supplier when it was paid; the bill is only settled bill-wise, so Accounts
Payable, Payment Due and Cash Outflow show what is still to pay. A foreign
currency advance is adjusted in its currency; its rate against the bill's
booked rate is exchange gain or loss, posted with the bill.

What an order's tag holds is kept for that order: a later payment cannot set
it off against other bills. When the order is closed or cancelled, what is
left of its tag is a plain On Account advance again. The Owner may change a
submitted payment's tags ("Tag to Order") until they are used.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Q
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from buying.models import (
    Payment,
    PaymentAdvanceUse,
    PaymentOrder,
    PurchaseInvoice,
    PurchaseInvoiceAdvance,
    PurchaseOrder,
)
from posting.service import GLLine

ZERO = Decimal("0")
PAISE = Decimal("0.01")
# Orders whose tag no longer holds the advance: what is left is free again.
RELEASED = (PurchaseOrder.CLOSED, PurchaseOrder.CANCELLED)
# Orders an advance can be paid against.
TAGGABLE = (PurchaseOrder.ORDERED, PurchaseOrder.PART_RECEIVED, PurchaseOrder.RECEIVED)


def money(v) -> Decimal:
    return Decimal(v).quantize(PAISE, rounding=ROUND_HALF_UP)


def percent(share: Decimal) -> str | None:
    """A percent as people write it: "100", "50", "12.5" (never "1E+2")."""
    return format(share.normalize(), "f") if share else None


def fully_billed(total: Decimal, billed: Decimal) -> bool:
    """An order whose bills already cover its whole value: money for it now
    goes against those bills, not as an advance on the order."""
    return total > 0 and billed >= total


def _fc(p: Payment) -> bool:
    return p.currency != "INR"


# What is adjusted ------------------------------------------------------------


def _uses(**where):
    """Adjustments on submitted bills."""
    return PurchaseInvoiceAdvance.objects.filter(
        invoice__status=PurchaseInvoice.SUBMITTED, amount__gt=0, **where
    )


def adjusted(payment: Payment, order_id: int, fc: bool = False, but=None) -> Decimal:
    """What submitted bills (other than `but`) adjusted of one tag."""
    rows = _uses(advance=payment, order_id=order_id)
    if but is not None and but.pk:
        rows = rows.exclude(invoice=but)
    field = "fc_amount" if fc else "advance_amount"
    return sum((v or ZERO for v in rows.values_list(field, flat=True)), ZERO)


def held(payment: Payment, fc: bool = False) -> Decimal:
    """What the payment's order tags keep away from other bills: each tag in
    full while its order is open, else only what bills adjusted of it."""
    out = ZERO
    for t in payment.orders.select_related("order"):
        used = adjusted(payment, t.order_id, fc)
        if t.order.status in RELEASED:
            out += used
        else:
            out += max((t.fc_amount or ZERO) if fc else t.amount, used)
    return out


# Tags on a payment -----------------------------------------------------------


class TagSerializer(serializers.Serializer):
    order = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=18, decimal_places=2)


def tags(p: Payment, wanted: list[dict], rate: Decimal | None) -> list[PaymentOrder]:
    """The orders ticked with the advance against each (in the supplier's
    currency for a foreign supplier, its rupees at the payment's `rate`)."""
    fc = _fc(p)
    out, seen = [], set()
    for n, w in enumerate(wanted, start=1):
        o = (
            PurchaseOrder.objects.filter(pk=w["order"], company=p.company, supplier=p.supplier)
            .only("pk", "number", "status", "total")
            .first()
        )
        if o is None or o.status not in TAGGABLE:
            raise ValidationError(
                {
                    "orders": [
                        f"Line {n}: pick a submitted, open purchase order of {p.supplier.name}."
                    ]
                }
            )
        if fully_billed(o.total, _billed([o.pk])[o.pk]):
            raise ValidationError(
                {
                    "orders": [
                        f"{o.number} is fully billed: take the money against its bills instead."
                    ]
                }
            )
        if o.pk in seen:
            raise ValidationError({"orders": [f"{o.number} is there twice."]})
        seen.add(o.pk)
        amount = w["amount"]
        if amount <= 0:
            raise ValidationError({"orders": [f"{o.number}: the advance must be more than 0."]})
        inr = (money(amount * rate) if rate else PAISE) if fc else amount
        out.append(
            PaymentOrder(
                payment=p, position=n, order=o, amount=inr, fc_amount=amount if fc else None
            )
        )
    return out


def typed(rows: list[PaymentOrder], fc: bool) -> Decimal:
    return sum((((r.fc_amount or ZERO) if fc else r.amount) for r in rows), ZERO)


def save_tags(p: Payment, rows: list[PaymentOrder]) -> None:
    p.orders.all().delete()
    for r in rows:
        r.payment = p
    PaymentOrder.objects.bulk_create(rows)


def retag(p: Payment, wanted: list[dict]) -> None:
    """ "Tag to Order" on a submitted payment: each tag at least what bills
    adjusted of it, all together within what later payments left of the
    advance."""
    fc = _fc(p)
    rows = tags(p, wanted, p.exchange_rate)
    new = {r.order_id: r for r in rows}
    for t in p.orders.select_related("order"):
        used = adjusted(p, t.order_id, fc)
        mine = new.get(t.order_id)
        have = typed([mine], fc) if mine else ZERO
        if used > have:
            raise ValidationError(
                {
                    "orders": [
                        f"{t.order.number}: bills adjusted {money(used)} of it already; "
                        "it cannot be less."
                    ]
                }
            )
    total = p.fc_on_account if fc else p.on_account
    set_off = PaymentAdvanceUse.objects.filter(advance=p).exclude(payment__status=Payment.CANCELLED)
    off = sum(
        (v or ZERO for v in set_off.values_list("fc_amount" if fc else "amount", flat=True)), ZERO
    )
    if typed(rows, fc) > total - off:
        raise ValidationError(
            {
                "orders": [
                    f"The orders take {money(typed(rows, fc))}, more than the "
                    f"{money(total - off)} left of this advance."
                ]
            }
        )
    save_tags(p, rows)


def tags_out(p: Payment) -> list[dict]:
    fc = _fc(p)
    out = []
    for t in p.orders.select_related("order"):
        used = adjusted(p, t.order_id, fc) if p.status == Payment.SUBMITTED else ZERO
        have = (t.fc_amount or ZERO) if fc else t.amount
        released = t.order.status in RELEASED
        out.append(
            {
                "order": t.order_id,
                "number": t.order.number,
                "date": t.order.order_date,
                "amount": str(money(have)),
                "inr": str(money(t.amount)),
                "adjusted": str(money(used)),
                "left": str(money(ZERO if released else have - used)),
                "released": released,
            }
        )
    return out


def payment_guard(p: Payment) -> None:
    """A payment cannot be cancelled while a submitted bill adjusts it."""
    used = sorted(set(_uses(advance=p).values_list("invoice__number", flat=True)))
    if used:
        raise ValidationError(
            {"detail": f"Its advance is adjusted on bill {', '.join(used)}; cancel that first."}
        )


def advance_share(o: PurchaseOrder) -> Decimal:
    """The order's credit term's "With the order (advance)" percent."""
    if not o.credit_term_id:
        return ZERO
    from core.models import CreditTermPart

    return sum(
        (p.percent for p in o.credit_term.parts.all() if p.event == CreditTermPart.ORDER), ZERO
    )


def _billed(order_ids: list[int]) -> dict[int, Decimal]:
    """Bill totals so far per order: each submitted bill's lines of that order."""
    from buying.models import PurchaseInvoiceExpenseLine, PurchaseInvoiceLine

    out: dict[int, Decimal] = defaultdict(lambda: ZERO)
    if not order_ids:
        return out
    for oid, amount in PurchaseInvoiceLine.objects.filter(
        receipt_line__order_line__order_id__in=order_ids,
        invoice__status=PurchaseInvoice.SUBMITTED,
    ).values_list("receipt_line__order_line__order_id", "amount"):
        out[oid] += amount
    for oid, amount in PurchaseInvoiceExpenseLine.objects.filter(
        order_line__order_id__in=order_ids, invoice__status=PurchaseInvoice.SUBMITTED
    ).values_list("order_line__order_id", "amount"):
        out[oid] += amount
    return out


def open_orders(company, supplier, payment: Payment | None = None) -> list[dict]:
    """For the payment form: the supplier's orders an advance can go against,
    with what earlier submitted payments paid against each."""
    rows = list(
        PurchaseOrder.objects.filter(company=company, supplier=supplier, status__in=TAGGABLE)
        .select_related("credit_term")
        .prefetch_related("credit_term__parts")
        .order_by("-order_date", "-pk")[:200]
    )
    ids = [o.pk for o in rows]
    earlier: dict[int, Decimal] = defaultdict(lambda: ZERO)
    done = PaymentOrder.objects.filter(order_id__in=ids, payment__status=Payment.SUBMITTED)
    if payment is not None and payment.pk:
        done = done.exclude(payment=payment)
    for oid, inr, fc in done.values_list("order_id", "amount", "fc_amount"):
        earlier[oid] += fc if fc is not None else inr
    billed = _billed(ids)
    mine: set[int] = set()
    if payment is not None and payment.pk:
        mine = set(payment.orders.values_list("order_id", flat=True))
    out = []
    for o in rows:
        if fully_billed(o.total, billed[o.pk]) and o.pk not in mine:
            continue
        share = advance_share(o)
        out.append(
            {
                "order": o.pk,
                "number": o.number,
                "date": o.order_date,
                "currency": o.currency,
                "total": str(money(o.total)),
                "billed": str(money(billed[o.pk])),
                "advance_earlier": str(money(earlier[o.pk])),
                "advance_percent": percent(share),
                "advance_due": str(money(o.total * share / 100)) if share else None,
                "term": o.credit_term.name if o.credit_term_id else "",
            }
        )
    return out


# The order's box -------------------------------------------------------------


def order_box(o: PurchaseOrder) -> dict:
    """The "Advances" box on a purchase order: each payment against it."""
    rows = []
    paid = left_total = ZERO
    for t in (
        PaymentOrder.objects.filter(order=o)
        .exclude(payment__status=Payment.CANCELLED)
        .select_related("payment")
        .order_by("payment__pay_date", "payment_id")
    ):
        p = t.payment
        fc = _fc(p)
        have = (t.fc_amount or ZERO) if fc else t.amount
        submitted = p.status == Payment.SUBMITTED
        used = adjusted(p, o.pk, fc) if submitted else ZERO
        bills = (
            sorted(set(_uses(advance=p, order=o).values_list("invoice__number", flat=True)))
            if submitted
            else []
        )
        left = ZERO if (o.status in RELEASED or not submitted) else have - used
        if submitted:
            paid += have
            left_total += left
        rows.append(
            {
                "payment": p.pk,
                "number": p.number,
                "draft": not submitted,
                "date": p.pay_date,
                "currency": p.currency,
                "paid": str(money(have)),
                "adjusted": str(money(used)),
                "bills": bills,
                "left": str(money(left)),
            }
        )
    share = advance_share(o)
    due = money(o.total * share / 100) if share else None
    return {
        "rows": rows,
        "paid": str(money(paid)),
        "left": str(money(left_total)),
        "advance_percent": percent(share),
        "advance_due": str(due) if due is not None else None,
        "advance_paid": bool(due is not None and paid >= due),
        "released": o.status in RELEASED,
    }


# On the bill -----------------------------------------------------------------


def orders_of(inv: PurchaseInvoice):
    """The purchase orders behind a bill: its goods receipts' orders, and
    order lines billed straight from the order."""
    if not inv.pk:
        return PurchaseOrder.objects.none()
    return PurchaseOrder.objects.filter(
        Q(lines__receipt_lines__invoice_lines__invoice=inv)
        | Q(receipts__invoices=inv)
        | Q(lines__bill_lines__invoice=inv)
        | Q(asset_lines__bill_lines__invoice=inv)
    ).distinct()


def _day(inv: PurchaseInvoice) -> datetime.date | None:
    return inv.posting_date or inv.bill_date


def _bill_rate(inv: PurchaseInvoice) -> Decimal | None:
    return inv.exchange_rate if inv.currency != "INR" else None


def bill_left(inv: PurchaseInvoice) -> Decimal:
    """What the bill leaves to pay after TDS, in its currency."""
    net = inv.total - inv.tds_total
    rate = _bill_rate(inv)
    return money(net / rate) if rate else net


def candidates(inv: PurchaseInvoice) -> list[PaymentOrder]:
    """The submitted advances tagged to the bill's orders, paid by its date."""
    if not inv.pk or inv.kind == PurchaseInvoice.SUPPLEMENTARY:
        return []
    rows = (
        PaymentOrder.objects.filter(
            order__in=orders_of(inv),
            payment__status=Payment.SUBMITTED,
            payment__company=inv.company,
            payment__supplier=inv.supplier,
            payment__currency=inv.currency,
        )
        .select_related("payment", "order")
        .order_by("payment__pay_date", "payment_id", "position")
    )
    day = _day(inv)
    if day is not None:
        rows = rows.filter(payment__pay_date__lte=day)
    return list(rows)


def plan(inv: PurchaseInvoice, strict: bool = False) -> list[dict]:
    """Each tag of the bill's orders with what is left of it and what the bill
    adjusts: the person's choice where saved, else all that is left, up to
    what the bill leaves to pay. `strict` refuses a choice above what is left
    now (Submit)."""
    choices = {
        (r.advance_id, r.order_id): (r.fc_amount if r.fc_amount is not None else r.amount)
        for r in inv.order_advances.all()
    }
    room = max(bill_left(inv), ZERO)
    rate = _bill_rate(inv)
    out = []
    for t in candidates(inv):
        p = t.payment
        fc = _fc(p)
        have = (t.fc_amount or ZERO) if fc else t.amount
        used = adjusted(p, t.order_id, fc, but=inv)
        left = ZERO if t.order.status in RELEASED else max(have - used, ZERO)
        key = (p.pk, t.order_id)
        if key in choices:
            amount = choices[key]
            if amount > left:
                if strict:
                    raise ValidationError(
                        {
                            "advances": [
                                f"{p.number}: only {money(left)} is left of it for "
                                f"{t.order.number}; lower Adjust Now."
                            ]
                        }
                    )
                amount = left
        else:
            amount = min(left, room)
        amount = max(min(amount, room), ZERO)
        room -= amount
        if fc:
            bill_inr = money(amount * rate) if rate else ZERO
            whole = t.amount - adjusted(p, t.order_id, False, but=inv)
            adv_inr = whole if amount == left else money(amount * (p.exchange_rate or ZERO))
        else:
            bill_inr = adv_inr = amount
        out.append(
            {
                "advance": p.pk,
                "number": p.number,
                "date": p.pay_date,
                "mode": p.get_mode_display(),
                "order": t.order_id,
                "order_number": t.order.number,
                "currency": p.currency,
                "left": money(left),
                "amount": money(amount),
                "bill_inr": bill_inr,
                "advance_inr": adv_inr,
                "chosen": key in choices,
            }
        )
    return out


class ChoiceSerializer(serializers.Serializer):
    advance = serializers.IntegerField()
    order = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0"))


def take_choices(inv: PurchaseInvoice, data) -> None:
    """A draft bill's "Adjust Now" figures, from the form ("advances" in the
    request). Left out: nothing changes (tags without a figure fill in full)."""
    if not hasattr(data, "get") or "advances" not in data:
        return
    s = ChoiceSerializer(data=data.get("advances") or [], many=True)
    s.is_valid(raise_exception=True)
    wanted = {(w["advance"], w["order"]): w["amount"] for w in s.validated_data}
    known = {(t.payment_id, t.order_id): t for t in candidates(inv)}
    rows = []
    for n, (key, amount) in enumerate(wanted.items(), start=1):
        t = known.get(key)
        if t is None:
            continue  # no longer one of this bill's advances
        fc = _fc(t.payment)
        rows.append(
            PurchaseInvoiceAdvance(
                invoice=inv,
                position=n,
                advance_id=key[0],
                order_id=key[1],
                amount=ZERO if fc else amount,
                fc_amount=amount if fc else None,
            )
        )
    inv.order_advances.all().delete()
    PurchaseInvoiceAdvance.objects.bulk_create(rows)
    asked = sum((amount for key, amount in wanted.items() if key in known), ZERO)
    if asked > max(bill_left(inv), ZERO):
        raise ValidationError(
            {
                "advances": [
                    f"Adjust Now adds up to {money(asked)}, more than the "
                    f"{money(bill_left(inv))} this bill leaves to pay."
                ]
            }
        )


def fix(inv: PurchaseInvoice) -> None:
    """At Submit (after TDS is worked out): lock the advances, check what is
    left of each again and keep what the bill adjusts. Rows of 0 stay: they
    are the person's "not now"."""
    rows = candidates(inv)
    if not rows:
        inv.order_advances.all().delete()
        return
    list(Payment.objects.select_for_update().filter(pk__in=[t.payment_id for t in rows]))
    final = plan(inv, strict=True)
    inv.order_advances.all().delete()
    PurchaseInvoiceAdvance.objects.bulk_create(
        [
            PurchaseInvoiceAdvance(
                invoice=inv,
                position=n,
                advance_id=r["advance"],
                order_id=r["order"],
                amount=r["bill_inr"],
                advance_amount=r["advance_inr"],
                fc_amount=r["amount"] if r["currency"] != "INR" else None,
            )
            for n, r in enumerate(final, start=1)
        ]
    )


def _fixed(inv: PurchaseInvoice) -> bool:
    """Rows hold the final figures: after Submit, or once `fix` ran on it."""
    return inv.status == PurchaseInvoice.SUBMITTED or any(
        r.advance_amount for r in inv.order_advances.all()
    )


def _final(inv: PurchaseInvoice) -> list[tuple]:
    """(advance number, rupees on the bill, rupees of the advance)."""
    if _fixed(inv):
        return [
            (r.advance.number, r.amount, r.advance_amount)
            for r in inv.order_advances.select_related("advance")
            if r.amount
        ]
    return [(r["number"], r["bill_inr"], r["advance_inr"]) for r in plan(inv) if r["amount"]]


def gl_lines(inv: PurchaseInvoice, preview: bool = False) -> list[GLLine]:
    """A foreign currency advance: its rate against the bill's is exchange
    gain or loss. Dr the supplier / Cr the gain, or the other way."""
    if inv.currency == "INR":
        return []
    from posting import accounts

    out = []
    for number, bill_inr, adv_inr in _final(inv):
        d = bill_inr - adv_inr
        if not d:
            continue
        code = accounts.EXCHANGE_DIFFERENCE
        if preview:
            from core.models import Ledger
            from posting.accounts import SYSTEM_LEDGERS

            exch = Ledger.objects.filter(company=inv.company, system_code=code).first() or Ledger(
                company=inv.company, name=SYSTEM_LEDGERS[code][0]
            )
        else:
            exch = accounts.system_ledger(inv.company, code)
        why = f"Advance {number} adjusted at its own rate against the bill's"
        if d > 0:
            out.append(GLLine(inv.supplier, debit=d, remarks=why))
            out.append(GLLine(exch, credit=d, remarks=why))
        else:
            out.append(GLLine(exch, debit=-d, remarks=why))
            out.append(GLLine(inv.supplier, credit=-d, remarks=why))
    return out


def invoice_box(inv: PurchaseInvoice) -> dict | None:
    """The bill's "Advance Against Order" box (None when there is nothing)."""
    if inv.status == PurchaseInvoice.SUBMITTED:
        rows = [
            {
                "advance": r.advance_id,
                "number": r.advance.number,
                "date": r.advance.pay_date,
                "mode": r.advance.get_mode_display(),
                "order": r.order_id,
                "order_number": r.order.number,
                "currency": r.advance.currency,
                "left": None,
                "amount": str(r.fc_amount if r.fc_amount is not None else r.amount),
                "chosen": True,
            }
            for r in inv.order_advances.select_related("advance", "order")
            if r.amount
        ]
    elif inv.status == PurchaseInvoice.DRAFT:
        rows = [
            {
                "advance": r["advance"],
                "number": r["number"],
                "date": r["date"],
                "mode": r["mode"],
                "order": r["order"],
                "order_number": r["order_number"],
                "currency": r["currency"],
                "left": str(r["left"]),
                "amount": str(r["amount"]),
                "chosen": r["chosen"],
            }
            for r in plan(inv)
        ]
    else:
        rows = []
    untagged = _untagged(inv)
    if not rows and not untagged:
        return None
    total = sum((Decimal(r["amount"]) for r in rows), ZERO)
    net = bill_left(inv)
    return {
        "rows": rows,
        "currency": inv.currency,
        "net": str(money(net)),
        "adjusted": str(money(total)),
        "still_to_pay": str(money(net - total)),
        "untagged": str(money(untagged)) if untagged else None,
    }


def _untagged(inv: PurchaseInvoice) -> Decimal:
    """What the supplier has On Account apart from order tags (the box's note)."""
    from buying.payments import open_advances

    if inv.status != PurchaseInvoice.DRAFT or not inv.supplier_id:
        return ZERO
    return sum(
        (
            Decimal(a["left"])
            for a in open_advances(inv.company, inv.supplier, _day(inv))
            if a["currency"] == inv.currency
        ),
        ZERO,
    )


def cancel_adjustment(inv: PurchaseInvoice, advance_id: int, order_id: int) -> None:
    """The Owner's "Cancel adjustment" on a submitted bill (preview order-advances/1):
    the advance is free again on its order and the bill is due again by that
    much. Nothing was posted for it in rupees, so nothing is reversed; a
    foreign currency adjustment that posted an exchange difference with the
    bill is undone only by cancelling the bill."""
    if inv.status != PurchaseInvoice.SUBMITTED:
        raise ValidationError({"detail": "Only a submitted bill's adjustment can be cancelled."})
    row = (
        inv.order_advances.select_for_update()
        .filter(advance_id=advance_id, order_id=order_id, amount__gt=0)
        .select_related("advance")
        .first()
    )
    if row is None:
        raise ValidationError({"detail": "This bill does not adjust that advance."})
    if row.amount != row.advance_amount:
        raise ValidationError(
            {
                "detail": f"Adjusting {row.advance.number} posted an exchange difference with "
                "the bill; cancel the bill instead."
            }
        )
    from buying.models import PaymentLine

    paid = PaymentLine.objects.filter(invoice=inv, payment__status=Payment.SUBMITTED)
    owed = bill_left(inv) - sum((v for v in paid.values_list("amount", flat=True)), ZERO)
    others = sum((r.amount for r in inv.order_advances.all() if r.pk != row.pk and r.amount), ZERO)
    if owed - others < 0:  # payments already cover the bill without the advance
        raise ValidationError(
            {"detail": "Payments already settle this bill; cancel the payment that pays it first."}
        )
    row.amount = row.advance_amount = ZERO
    row.save(update_fields=["amount", "advance_amount"])


def adjustments(invoice_ids: list[int], as_on: datetime.date) -> list[tuple]:
    """(invoice id, advance id, advance number, invoice number, rupees on the
    bill, rupees of the advance), for Accounts Payable."""
    return list(
        _uses(invoice_id__in=invoice_ids, invoice__posting_date__lte=as_on).values_list(
            "invoice_id",
            "advance_id",
            "advance__number",
            "invoice__number",
            "amount",
            "advance_amount",
        )
    )


def used_on_bills(advance_ids: list[int], as_on: datetime.date) -> list[tuple]:
    """(advance id, invoice number, rupees of the advance) by `as_on`."""
    return list(
        _uses(advance_id__in=advance_ids, invoice__posting_date__lte=as_on).values_list(
            "advance_id", "invoice__number", "advance_amount"
        )
    )


def bill_text(inv: PurchaseInvoice) -> list[tuple[str, Decimal]]:
    """For the bill's print: ("Less advance PV/…", rupees on the bill)."""
    if inv.status != PurchaseInvoice.SUBMITTED:
        return []
    return [
        (f"Less advance {r.advance.number}", r.amount)
        for r in inv.order_advances.select_related("advance")
        if r.amount
    ]


def left_on_orders(company, as_on: datetime.date) -> list[tuple]:
    """(advance id, advance number, order id, rupees left) for each tag on an
    open order by `as_on`: what the order's bills have still to adjust. Payment
    Due and Cash Outflow takes it off that order (2026-12-30)."""
    tags = list(
        PaymentOrder.objects.filter(
            payment__company=company,
            payment__status=Payment.SUBMITTED,
            payment__pay_date__lte=as_on,
        )
        .exclude(order__status__in=RELEASED)
        .values_list("payment_id", "payment__number", "order_id", "amount")
    )
    used: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    for adv, oid, amount in _uses(
        advance_id__in={t[0] for t in tags}, invoice__posting_date__lte=as_on
    ).values_list("advance_id", "order_id", "advance_amount"):
        used[(adv, oid)] += amount or ZERO
    return [
        (adv, number, oid, amount - used[(adv, oid)])
        for adv, number, oid, amount in tags
        if amount - used[(adv, oid)] > 0
    ]


def order_numbers(payment_ids: list[int]) -> dict[int, list[str]]:
    """The orders each advance is against (Accounts Payable's note)."""
    out: dict[int, list[str]] = defaultdict(list)
    for pid, number in PaymentOrder.objects.filter(payment_id__in=payment_ids).values_list(
        "payment_id", "order__number"
    ):
        out[pid].append(number)
    return out
