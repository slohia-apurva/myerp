"""Customer advances against sales orders (Sidharth, 2026-12-26, preview
mockups/order-advances/2, approved "build it"); the supplier side is
buying/order_advances.py and this follows it step by step.

A receipt's "On Account" advance can be taken against one or more of the
customer's sales orders (ReceiptOrder). The sales invoice that bills goods of
such an order (through its delivery notes) adjusts the advance on Submit
(SalesInvoiceAdvance): all that is left of it, up to the invoice, or less when
the person lowers it (Sidharth chose "all that is left" for orders billed in
parts). Nothing more posts in rupees: the advance was credited to the
customer when it came in; the invoice is only settled invoice-wise, so
Accounts Receivable and the receipt form show what is still to receive. A
foreign currency advance is adjusted in its currency; its rate against the
invoice's booked rate is exchange gain or loss, posted with the invoice.

What an order's tag holds is kept for that order: a later receipt cannot set
it off against other invoices. When the order is closed or cancelled, what is
left of its tag is a plain On Account advance again. The Owner may change a
submitted receipt's tags ("Tag to Order") until they are used.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from posting.service import GLLine
from selling.models import (
    Receipt,
    ReceiptAdvanceUse,
    ReceiptLine,
    ReceiptOrder,
    SalesInvoice,
    SalesInvoiceAdvance,
    SalesInvoiceLine,
    SalesOrder,
)

ZERO = Decimal("0")
PAISE = Decimal("0.01")
# Orders whose tag no longer holds the advance: what is left is free again.
RELEASED = (SalesOrder.CLOSED, SalesOrder.CANCELLED)
# Orders an advance can be taken against (a held order too: the advance may
# be what lets it go ahead).
TAGGABLE = (
    SalesOrder.ON_HOLD,
    SalesOrder.ORDERED,
    SalesOrder.PART_DELIVERED,
    SalesOrder.DELIVERED,
)


def money(v) -> Decimal:
    return Decimal(v).quantize(PAISE, rounding=ROUND_HALF_UP)


def percent(share: Decimal) -> str | None:
    """A percent as people write it: "100", "50", "12.5" (never "1E+2")."""
    return format(share.normalize(), "f") if share else None


def fully_billed(total: Decimal, billed: Decimal) -> bool:
    """An order whose bills already cover its whole value: money for it now
    goes against those bills, not as an advance on the order."""
    return total > 0 and billed >= total


def _fc(r: Receipt) -> bool:
    return r.currency != "INR"


# What is adjusted ------------------------------------------------------------


def _uses(**where):
    """Adjustments on submitted invoices."""
    return SalesInvoiceAdvance.objects.filter(
        invoice__status=SalesInvoice.SUBMITTED, amount__gt=0, **where
    )


def adjusted(receipt: Receipt, order_id: int, fc: bool = False, but=None) -> Decimal:
    """What submitted invoices (other than `but`) adjusted of one tag."""
    rows = _uses(advance=receipt, order_id=order_id)
    if but is not None and but.pk:
        rows = rows.exclude(invoice=but)
    field = "fc_amount" if fc else "advance_amount"
    return sum((v or ZERO for v in rows.values_list(field, flat=True)), ZERO)


def held(receipt: Receipt, fc: bool = False) -> Decimal:
    """What the receipt's order tags keep away from other invoices: each tag
    in full while its order is open, else only what invoices adjusted of it."""
    out = ZERO
    for t in receipt.orders.select_related("order"):
        used = adjusted(receipt, t.order_id, fc)
        if t.order.status in RELEASED:
            out += used
        else:
            out += max((t.fc_amount or ZERO) if fc else t.amount, used)
    return out


# Tags on a receipt -----------------------------------------------------------


class TagSerializer(serializers.Serializer):
    order = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=18, decimal_places=2)


def tags(r: Receipt, wanted: list[dict], rate: Decimal | None) -> list[ReceiptOrder]:
    """The orders ticked with the advance against each (in the customer's
    currency for a foreign customer, its rupees at the receipt's `rate`)."""
    fc = _fc(r)
    out, seen = [], set()
    for n, w in enumerate(wanted, start=1):
        o = (
            SalesOrder.objects.filter(pk=w["order"], company=r.company, customer=r.customer)
            .only("pk", "number", "status", "total")
            .first()
        )
        if o is None or o.status not in TAGGABLE:
            raise ValidationError(
                {"orders": [f"Line {n}: pick a submitted, open sales order of {r.customer.name}."]}
            )
        if fully_billed(o.total, _billed([o.pk])[o.pk]):
            raise ValidationError(
                {
                    "orders": [
                        f"{o.number} is fully invoiced: take the money against its "
                        f"invoices instead."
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
            ReceiptOrder(
                receipt=r, position=n, order=o, amount=inr, fc_amount=amount if fc else None
            )
        )
    return out


def typed(rows: list[ReceiptOrder], fc: bool) -> Decimal:
    return sum((((t.fc_amount or ZERO) if fc else t.amount) for t in rows), ZERO)


def save_tags(r: Receipt, rows: list[ReceiptOrder]) -> None:
    r.orders.all().delete()
    for t in rows:
        t.receipt = r
    ReceiptOrder.objects.bulk_create(rows)


def retag(r: Receipt, wanted: list[dict]) -> None:
    """ "Tag to Order" on a submitted receipt: each tag at least what invoices
    adjusted of it, all together within what later receipts left of the
    advance."""
    fc = _fc(r)
    rows = tags(r, wanted, r.exchange_rate)
    new = {t.order_id: t for t in rows}
    for t in r.orders.select_related("order"):
        used = adjusted(r, t.order_id, fc)
        mine = new.get(t.order_id)
        have = typed([mine], fc) if mine else ZERO
        if used > have:
            raise ValidationError(
                {
                    "orders": [
                        f"{t.order.number}: invoices adjusted {money(used)} of it already; "
                        "it cannot be less."
                    ]
                }
            )
    total = r.fc_on_account if fc else r.on_account
    set_off = ReceiptAdvanceUse.objects.filter(advance=r).exclude(receipt__status=Receipt.CANCELLED)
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
    save_tags(r, rows)


def tags_out(r: Receipt) -> list[dict]:
    fc = _fc(r)
    out = []
    for t in r.orders.select_related("order"):
        used = adjusted(r, t.order_id, fc) if r.status == Receipt.SUBMITTED else ZERO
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


def receipt_guard(r: Receipt) -> None:
    """A receipt cannot be cancelled while a submitted invoice adjusts it."""
    used = sorted(set(_uses(advance=r).values_list("invoice__number", flat=True)))
    if used:
        raise ValidationError(
            {"detail": f"Its advance is adjusted on invoice {', '.join(used)}; cancel that first."}
        )


def _order_total(o: SalesOrder) -> Decimal:
    """The order's value in its own currency."""
    return o.fc_total if o.currency != "INR" else o.total


def advance_share(o: SalesOrder) -> Decimal:
    """The advance the order asks for: the export terms' "Advance %" when set,
    else its credit term's "With the order (advance)" percent."""
    given = (o.export_details or {}).get("advance_percent")
    if given not in (None, ""):
        return Decimal(str(given))
    if not o.credit_term_id:
        return ZERO
    from core.models import CreditTermPart

    return sum(
        (p.percent for p in o.credit_term.parts.all() if p.event == CreditTermPart.ORDER), ZERO
    )


def _billed(order_ids: list[int]) -> dict[int, Decimal]:
    """Invoiced so far per order, in rupees: submitted invoices' lines of it."""
    out: dict[int, Decimal] = defaultdict(lambda: ZERO)
    if not order_ids:
        return out
    for oid, amount in SalesInvoiceLine.objects.filter(
        note_line__note__order_id__in=order_ids, invoice__status=SalesInvoice.SUBMITTED
    ).values_list("note_line__note__order_id", "amount"):
        out[oid] += amount
    return out


def open_orders(company, customer, receipt: Receipt | None = None) -> list[dict]:
    """For the receipt form: the customer's orders an advance can go against,
    with what earlier submitted receipts took against each."""
    rows = list(
        SalesOrder.objects.filter(company=company, customer=customer, status__in=TAGGABLE)
        .select_related("credit_term")
        .prefetch_related("credit_term__parts")
        .order_by("-order_date", "-pk")[:200]
    )
    ids = [o.pk for o in rows]
    earlier: dict[int, Decimal] = defaultdict(lambda: ZERO)
    done = ReceiptOrder.objects.filter(order_id__in=ids, receipt__status=Receipt.SUBMITTED)
    if receipt is not None and receipt.pk:
        done = done.exclude(receipt=receipt)
    for oid, inr, fc in done.values_list("order_id", "amount", "fc_amount"):
        earlier[oid] += fc if fc is not None else inr
    billed = _billed(ids)
    mine: set[int] = set()
    if receipt is not None and receipt.pk:
        mine = set(receipt.orders.values_list("order_id", flat=True))
    out = []
    for o in rows:
        if fully_billed(o.total, billed[o.pk]) and o.pk not in mine:
            continue
        share = advance_share(o)
        total = _order_total(o)
        out.append(
            {
                "order": o.pk,
                "number": o.number,
                "date": o.order_date,
                "currency": o.currency,
                "customer_po_no": o.customer_po_no,
                "total": str(money(total)),
                "billed": str(money(billed[o.pk])),
                "advance_earlier": str(money(earlier[o.pk])),
                "advance_percent": percent(share),
                "advance_due": str(money(total * share / 100)) if share else None,
                "term": o.credit_term.name if o.credit_term_id else "",
            }
        )
    return out


# The order's box -------------------------------------------------------------


def order_box(o: SalesOrder) -> dict:
    """The "Advances" box on a sales order: each receipt against it."""
    rows = []
    got = left_total = ZERO
    for t in (
        ReceiptOrder.objects.filter(order=o)
        .exclude(receipt__status=Receipt.CANCELLED)
        .select_related("receipt")
        .order_by("receipt__receipt_date", "receipt_id")
    ):
        r = t.receipt
        fc = _fc(r)
        have = (t.fc_amount or ZERO) if fc else t.amount
        submitted = r.status == Receipt.SUBMITTED
        used = adjusted(r, o.pk, fc) if submitted else ZERO
        invoices = (
            sorted(set(_uses(advance=r, order=o).values_list("invoice__number", flat=True)))
            if submitted
            else []
        )
        left = ZERO if (o.status in RELEASED or not submitted) else have - used
        if submitted:
            got += have
            left_total += left
        rows.append(
            {
                "receipt": r.pk,
                "number": r.number,
                "draft": not submitted,
                "date": r.receipt_date,
                "currency": r.currency,
                "received": str(money(have)),
                "adjusted": str(money(used)),
                "invoices": invoices,
                "left": str(money(left)),
            }
        )
    share = advance_share(o)
    due = money(_order_total(o) * share / 100) if share else None
    return {
        "rows": rows,
        "received": str(money(got)),
        "left": str(money(left_total)),
        "currency": o.currency,
        "advance_percent": percent(share),
        "advance_due": str(due) if due is not None else None,
        "advance_received": bool(due is not None and got >= due),
        "released": o.status in RELEASED,
    }


# On the invoice --------------------------------------------------------------


def orders_of(inv: SalesInvoice):
    """The sales orders behind an invoice: its delivery notes' orders."""
    if not inv.pk:
        return SalesOrder.objects.none()
    return SalesOrder.objects.filter(delivery_notes__invoices=inv).distinct()


def _currency(inv: SalesInvoice) -> str:
    return inv.export_currency or "INR"


def _bill_rate(inv: SalesInvoice) -> Decimal | None:
    return inv.export_rate if _currency(inv) != "INR" else None


def bill_left(inv: SalesInvoice) -> Decimal:
    """What the invoice leaves to receive, in its currency."""
    rate = _bill_rate(inv)
    return money(inv.total / rate) if rate else inv.total


def candidates(inv: SalesInvoice) -> list[ReceiptOrder]:
    """The submitted advances tagged to the invoice's orders, received by its date."""
    if not inv.pk or not inv.customer_id:
        return []
    rows = (
        ReceiptOrder.objects.filter(
            order__in=orders_of(inv),
            receipt__status=Receipt.SUBMITTED,
            receipt__company=inv.company,
            receipt__customer=inv.customer,
            receipt__currency=_currency(inv),
        )
        .select_related("receipt", "order")
        .order_by("receipt__receipt_date", "receipt_id", "position")
    )
    if inv.invoice_date is not None:
        rows = rows.filter(receipt__receipt_date__lte=inv.invoice_date)
    return list(rows)


def plan(inv: SalesInvoice, strict: bool = False) -> list[dict]:
    """Each tag of the invoice's orders with what is left of it and what the
    invoice adjusts: the person's choice where saved, else all that is left,
    up to the invoice. `strict` refuses a choice above what is left now
    (Submit)."""
    choices = {
        (c.advance_id, c.order_id): (c.fc_amount if c.fc_amount is not None else c.amount)
        for c in inv.order_advances.all()
    }
    room = max(bill_left(inv), ZERO)
    rate = _bill_rate(inv)
    out = []
    for t in candidates(inv):
        r = t.receipt
        fc = _fc(r)
        have = (t.fc_amount or ZERO) if fc else t.amount
        used = adjusted(r, t.order_id, fc, but=inv)
        left = ZERO if t.order.status in RELEASED else max(have - used, ZERO)
        key = (r.pk, t.order_id)
        if key in choices:
            amount = choices[key]
            if amount > left:
                if strict:
                    raise ValidationError(
                        {
                            "advances": [
                                f"{r.number}: only {money(left)} is left of it for "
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
            whole = t.amount - adjusted(r, t.order_id, False, but=inv)
            adv_inr = whole if amount == left else money(amount * (r.exchange_rate or ZERO))
        else:
            bill_inr = adv_inr = amount
        out.append(
            {
                "advance": r.pk,
                "number": r.number,
                "date": r.receipt_date,
                "mode": r.get_mode_display(),
                "order": t.order_id,
                "order_number": t.order.number,
                "currency": r.currency,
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


def take_choices(inv: SalesInvoice, data) -> None:
    """A draft invoice's "Adjust Now" figures, from the form ("advances" in
    the request). Left out: nothing changes (tags without a figure fill in
    full)."""
    if not hasattr(data, "get") or "advances" not in data:
        return
    s = ChoiceSerializer(data=data.get("advances") or [], many=True)
    s.is_valid(raise_exception=True)
    wanted = {(w["advance"], w["order"]): w["amount"] for w in s.validated_data}
    known = {(t.receipt_id, t.order_id): t for t in candidates(inv)}
    rows = []
    for n, (key, amount) in enumerate(wanted.items(), start=1):
        t = known.get(key)
        if t is None:
            continue  # no longer one of this invoice's advances
        fc = _fc(t.receipt)
        rows.append(
            SalesInvoiceAdvance(
                invoice=inv,
                position=n,
                advance_id=key[0],
                order_id=key[1],
                amount=ZERO if fc else amount,
                fc_amount=amount if fc else None,
            )
        )
    inv.order_advances.all().delete()
    SalesInvoiceAdvance.objects.bulk_create(rows)
    asked = sum((amount for key, amount in wanted.items() if key in known), ZERO)
    if asked > max(bill_left(inv), ZERO):
        raise ValidationError(
            {
                "advances": [
                    f"Adjust Now adds up to {money(asked)}, more than the "
                    f"{money(bill_left(inv))} of this invoice."
                ]
            }
        )


def fix(inv: SalesInvoice) -> None:
    """At Submit: lock the advances, check what is left of each again and keep
    what the invoice adjusts. Rows of 0 stay: they are the person's "not now"."""
    rows = candidates(inv)
    if not rows:
        inv.order_advances.all().delete()
        return
    list(Receipt.objects.select_for_update().filter(pk__in=[t.receipt_id for t in rows]))
    final = plan(inv, strict=True)
    inv.order_advances.all().delete()
    SalesInvoiceAdvance.objects.bulk_create(
        [
            SalesInvoiceAdvance(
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


def _fixed(inv: SalesInvoice) -> bool:
    """Rows hold the final figures: after Submit, or once `fix` ran on it."""
    return inv.status == SalesInvoice.SUBMITTED or any(
        c.advance_amount for c in inv.order_advances.all()
    )


def _final(inv: SalesInvoice) -> list[tuple]:
    """(advance number, rupees on the invoice, rupees of the advance)."""
    if _fixed(inv):
        return [
            (c.advance.number, c.amount, c.advance_amount)
            for c in inv.order_advances.select_related("advance")
            if c.amount
        ]
    return [(r["number"], r["bill_inr"], r["advance_inr"]) for r in plan(inv) if r["amount"]]


def gl_lines(inv: SalesInvoice, preview: bool = False) -> list[GLLine]:
    """A foreign currency advance: its rate against the invoice's is exchange
    gain or loss. The invoice debits the customer at its rate and the advance
    credited it at its own: Cr the customer / Dr the loss when the invoice's
    rupees are more, else Dr the customer / Cr the gain."""
    if _currency(inv) == "INR":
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
        why = f"Advance {number} adjusted at its own rate against the invoice's"
        if d > 0:
            out.append(GLLine(exch, debit=d, remarks=why))
            out.append(GLLine(inv.customer, credit=d, remarks=why))
        else:
            out.append(GLLine(inv.customer, debit=-d, remarks=why))
            out.append(GLLine(exch, credit=-d, remarks=why))
    return out


def invoice_box(inv: SalesInvoice) -> dict | None:
    """The invoice's "Advance Against Order" box (None when there is nothing)."""
    if inv.status == SalesInvoice.SUBMITTED:
        rows = [
            {
                "advance": c.advance_id,
                "number": c.advance.number,
                "date": c.advance.receipt_date,
                "mode": c.advance.get_mode_display(),
                "order": c.order_id,
                "order_number": c.order.number,
                "currency": c.advance.currency,
                "left": None,
                "amount": str(c.fc_amount if c.fc_amount is not None else c.amount),
                "chosen": True,
            }
            for c in inv.order_advances.select_related("advance", "order")
            if c.amount
        ]
    elif inv.status == SalesInvoice.DRAFT:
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
        "currency": _currency(inv),
        "net": str(money(net)),
        "adjusted": str(money(total)),
        "still_to_pay": str(money(net - total)),
        "untagged": str(money(untagged)) if untagged else None,
    }


def _untagged(inv: SalesInvoice) -> Decimal:
    """What the customer has On Account apart from order tags (the box's note)."""
    from selling.receipts import open_advances

    if inv.status != SalesInvoice.DRAFT or not inv.customer_id:
        return ZERO
    return sum(
        (
            Decimal(a["left"])
            for a in open_advances(inv.company, inv.customer, inv.invoice_date)
            if a["currency"] == _currency(inv)
        ),
        ZERO,
    )


def cancel_adjustment(inv: SalesInvoice, advance_id: int, order_id: int) -> None:
    """The Owner's "Cancel adjustment" on a submitted invoice (preview
    order-advances/2): the advance is free again on its order and the invoice
    is due again by that much. Nothing was posted for it in rupees, so nothing
    is reversed; a foreign currency adjustment that posted an exchange
    difference with the invoice is undone only by cancelling the invoice."""
    if inv.status != SalesInvoice.SUBMITTED:
        raise ValidationError({"detail": "Only a submitted invoice's adjustment can be cancelled."})
    row = (
        inv.order_advances.select_for_update()
        .filter(advance_id=advance_id, order_id=order_id, amount__gt=0)
        .select_related("advance")
        .first()
    )
    if row is None:
        raise ValidationError({"detail": "This invoice does not adjust that advance."})
    if row.amount != row.advance_amount:
        raise ValidationError(
            {
                "detail": f"Adjusting {row.advance.number} posted an exchange difference with "
                "the invoice; cancel the invoice instead."
            }
        )
    got = ReceiptLine.objects.filter(invoice=inv, receipt__status=Receipt.SUBMITTED)
    owed = inv.total - sum((a + t for a, t in got.values_list("amount", "tds")), ZERO)
    others = sum((c.amount for c in inv.order_advances.all() if c.pk != row.pk and c.amount), ZERO)
    if owed - others < 0:  # receipts already cover the invoice without the advance
        raise ValidationError(
            {"detail": "Receipts already settle this invoice; cancel the receipt against it first."}
        )
    row.amount = row.advance_amount = ZERO
    row.save(update_fields=["amount", "advance_amount"])


def adjustments(invoice_ids: list[int], as_on: datetime.date) -> list[tuple]:
    """(invoice id, advance id, advance number, invoice number, rupees on the
    invoice, rupees of the advance), for Accounts Receivable."""
    return list(
        _uses(invoice_id__in=invoice_ids, invoice__invoice_date__lte=as_on).values_list(
            "invoice_id",
            "advance_id",
            "advance__number",
            "invoice__number",
            "amount",
            "advance_amount",
        )
    )


def used_on_invoices(advance_ids: list[int], as_on: datetime.date) -> list[tuple]:
    """(advance id, invoice number, rupees of the advance) by `as_on`."""
    return list(
        _uses(advance_id__in=advance_ids, invoice__invoice_date__lte=as_on).values_list(
            "advance_id", "invoice__number", "advance_amount"
        )
    )


def invoice_text(inv: SalesInvoice) -> list[tuple[str, Decimal]]:
    """For the invoice's print: ("Less advance received RV/…", rupees)."""
    if inv.status != SalesInvoice.SUBMITTED:
        return []
    return [
        (f"Less advance received {c.advance.number}", c.amount)
        for c in inv.order_advances.select_related("advance")
        if c.amount
    ]


def left_on_orders(company, as_on: datetime.date) -> list[tuple]:
    """(advance id, advance number, order id, rupees left) for each tag on an
    open order by `as_on`: what the order's invoices have still to adjust. Payment
    Due and Cash Inflow takes it off that order (2026-12-30)."""
    tags = list(
        ReceiptOrder.objects.filter(
            receipt__company=company,
            receipt__status=Receipt.SUBMITTED,
            receipt__receipt_date__lte=as_on,
        )
        .exclude(order__status__in=RELEASED)
        .values_list("receipt_id", "receipt__number", "order_id", "amount")
    )
    used: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    for adv, oid, amount in _uses(
        advance_id__in={t[0] for t in tags}, invoice__invoice_date__lte=as_on
    ).values_list("advance_id", "order_id", "advance_amount"):
        used[(adv, oid)] += amount or ZERO
    return [
        (adv, number, oid, amount - used[(adv, oid)])
        for adv, number, oid, amount in tags
        if amount - used[(adv, oid)] > 0
    ]


def order_numbers(receipt_ids: list[int]) -> dict[int, list[str]]:
    """The orders each advance is against (Accounts Receivable's note)."""
    out: dict[int, list[str]] = defaultdict(list)
    for rid, number in ReceiptOrder.objects.filter(receipt_id__in=receipt_ids).values_list(
        "receipt_id", "order__number"
    ):
        out[rid].append(number)
    return out
