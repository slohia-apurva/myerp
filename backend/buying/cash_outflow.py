"""Reports › Purchase › Payment Due and Cash Outflow (Sidharth, 2026-12-06,
preview mockups/payment-due-cash-outflow/1-2).

What the company must pay suppliers and the government, week by week from a day
("From") for a number of weeks ahead, in four kinds:

* Bills: submitted purchase bills and bills from the old books still owed after
  TDS, debit notes and payments, on the dates of their credit term's parts (the
  same figures as Accounts Payable, buying/payables.py).
* Received, not billed: goods receipt lines accepted but not yet billed (nor sent
  back), valued at the order rate with GST, due by the order's credit term counted
  from the receipt date, as a bill would be.
* On order: goods still to come on open purchase orders, valued the same way, due
  by the order's credit term: an advance part from the order date, the rest from
  the expected delivery date.
* TDS: deducted and not yet deposited (TDS Register), due by the 7th of the next
  month (30 April for March).

An MSME supplier (an active "MSME / Udyam registration" in its documents) must be
paid within 45 days of the goods, so its dates never fall later than that.

Advances already paid come off (2026-12-30, take_advances): one against a
purchase order off that order's unbilled receipts, then its open lines; a plain
On Account one off the supplier's bills, then receipts, then orders.

Bills and TDS whose date has passed are "Overdue"; an estimate whose date has
passed falls in the first week. Lines due after the weeks asked for are "Later".
Cash and Bank is the balance of the company's cash and bank ledgers on the day;
money coming in is not counted. Orders in a foreign currency are left out of the
estimates (they carry no exchange rate).

Two tabs: every payment line (25 a page, searches, sorts, ?all=1 for Print, PDF
and Excel) and one row per supplier against the weeks.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import F
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying import payables
from buying import tds_register as tr
from buying.api import VIEW, _check, _company, _letterhead
from buying.models import (
    GoodsReceipt,
    GoodsReceiptLine,
    PurchaseInvoice,
    PurchaseOrder,
    PurchaseOrderLine,
)
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import CreditTermPart, Ledger, LedgerGroup, PartyDocument
from posting.service import gl_balance

ZERO = Decimal("0")
PAISE = Decimal("0.01")
ALL_LIMIT = 5000
TABS = {"payments", "suppliers"}
WEEKS = {"4": 4, "8": 8, "13": 13, "26": 26}
MSME_DAYS = 45
SUPPLIER_WEEKS = 6  # weeks shown one by one on the By Supplier tab
CASH_CODES = ("cash_in_hand", "bank_accounts")
BILL, UNBILLED, ORDER, TDS = "bill", "unbilled", "order", "tds"
KINDS = (BILL, UNBILLED, ORDER, TDS)
KIND_TICKS = {BILL: "bills", UNBILLED: "unbilled", ORDER: "on_order", TDS: "tds"}
_money = ia._money
_dmy = ia._dmy


def _n(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _round(v: Decimal) -> Decimal:
    return v.quantize(PAISE, rounding=ROUND_HALF_UP)


def _lakh(v: Decimal) -> str:
    return f"{(v / 100000).quantize(Decimal('0.1'))} L"


def _choice(params, name: str, allowed, default: str) -> str:
    v = params.get(name, default) or default
    if v not in allowed:
        raise ValidationError({name: [f"Pick one of {', '.join(sorted(allowed))}."]})
    return v


def _int(params, name: str) -> int | None:
    raw = params.get(name, "")
    if not raw:
        return None
    if not str(raw).isdigit():
        raise ValidationError({name: ["Pick one from the list."]})
    return int(raw)


# Weeks ---------------------------------------------------------------------------------


def band_of(due: datetime.date, start: datetime.date, weeks: int) -> int:
    """-1 overdue, 0 .. weeks-1 the week from `start`, `weeks` later."""
    if due < start:
        return -1
    return min((due - start).days // 7, weeks)


def band_label(band: int, start: datetime.date, weeks: int) -> str:
    if band < 0:
        return "Overdue"
    if band >= weeks:
        return f"Later: after {start + datetime.timedelta(days=7 * weeks - 1):%d-%m-%Y}"
    lo = start + datetime.timedelta(days=7 * band)
    hi = lo + datetime.timedelta(days=6)
    name = "This week" if band == 0 else "Next week" if band == 1 else "Week"
    return f"{name}: {lo:%d-%m} to {hi:%d-%m}"


def week_head(band: int, start: datetime.date, weeks: int) -> str:
    if band < 0:
        return "Overdue"
    if band >= weeks:
        return "Later"
    return f"{start + datetime.timedelta(days=7 * band):%d-%m}"


# MSME and credit terms ---------------------------------------------------------------------


def msme_parties() -> set[int]:
    return set(
        PartyDocument.objects.filter(kind="udyam", is_active=True).values_list(
            "party_id", flat=True
        )
    )


def _parts(term) -> list[CreditTermPart]:
    parts = list(term.parts.all()) if term else []
    return parts or [CreditTermPart(percent=Decimal("100"), event=CreditTermPart.BILL, days=0)]


def _split(total: Decimal, parts) -> list[Decimal]:
    """The total shared by the parts' percents; the last part takes what is left."""
    out, left = [], total
    for n, p in enumerate(parts):
        amount = left if n == len(parts) - 1 else _round(total * p.percent / 100)
        left -= amount
        out.append(amount)
    return out


# The lines -------------------------------------------------------------------------------


def _line(**kw) -> dict:
    kw.setdefault("estimate", False)
    kw.setdefault("tick", False)
    kw.setdefault("msme", False)
    kw.setdefault("against_id", None)
    kw.setdefault("bill_no", "")
    kw.setdefault("note", "")
    return kw


def take_advances(
    lines: list[dict], tagged: list[tuple], free: dict, bill_kind: str, party_key: str
) -> list[dict]:
    """Money already paid in advance comes off what is still to pay (Sidharth,
    2026-12-30: an order whose advance came in still showed in full).

    `tagged`: (advance id, number, order id, rupees left) of advances against
    orders (order_advances.left_on_orders); each comes off its own order's
    lines: goods in but not billed first, then still on order, earliest first.
    `free`: {party ledger id: [(number, rupees)]} of plain On Account advances;
    they come off that party's lines: bills first, then not billed, then
    orders, earliest first. Lines brought to nothing are left out."""

    def off(pool: list[dict], number: str, amount: Decimal) -> None:
        for x in pool:
            if amount <= 0:
                return
            take = min(x["amount"], amount)
            if take <= 0:
                continue
            x["amount"] -= take
            amount -= take
            x["how"] += f" · less advance {number} {printout.indian(_money(take))}"

    rank = {bill_kind: 0, UNBILLED: 1, ORDER: 2}

    def first(x: dict):
        return (rank[x["kind"]], x["due"], x["id"])

    for _adv, number, oid, left in tagged:
        pool = [x for x in lines if x.get("order_id") == oid and x["kind"] in (UNBILLED, ORDER)]
        off(sorted(pool, key=first), number, left)
    for party, advances in free.items():
        pool = sorted((x for x in lines if x[party_key] == party and x["kind"] in rank), key=first)
        for number, amount in advances:
            off(pool, number, amount)
    return [x for x in lines if x["kind"] not in rank or x["amount"] > 0]


def free_advances(bills, tagged: list[tuple], prefix: str) -> dict:
    """{party ledger id: [(number, rupees)]}: each On Account advance among
    `bills` (keys `prefix`-<id>) less what its order tags still hold."""
    held: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for adv, _number, _oid, left in tagged:
        held[adv] += left
    out: dict[int, list] = defaultdict(list)
    for b in bills:
        if not b.key.startswith(prefix) or b.balance >= 0:
            continue
        left = -b.balance - held[int(b.key[len(prefix) :])]
        if left > 0:
            out[b.supplier.pk].append((b.bill_no, left))
    return out


def _bill_lines(company, start, branch, supplier, group, msme, seen=None) -> list[dict]:
    bills = payables.open_bills(company, start, branch=branch, supplier=supplier, group=group)
    if seen is not None:
        seen.extend(bills)
    terms = {
        pk: name
        for pk, name in PurchaseInvoice.objects.filter(
            pk__in=[b.invoice_id for b in bills if b.invoice_id]
        ).values_list("pk", "credit_term__name")
    }
    out = []
    for b in bills:
        s = b.supplier
        is_msme = bool(s.party_id and s.party_id in msme)
        cap = b.bill_date + datetime.timedelta(days=MSME_DAYS)
        parts = [(d, a) for d, a in b.open_parts if a > 0]
        for n, (d, a) in enumerate(parts):
            due, capped = d, False
            if is_msme and cap < d:
                due, capped = cap, True
            how = []
            if b.invoice_id:
                term = terms.get(b.invoice_id)
                how.append(f"{term} from bill" if term else "due on the bill date")
            else:
                how.append("due date from the old books")
            if len(parts) > 1:
                how.append(f"part {n + 1} of {len(parts)}")
            if b.dn_notes:
                how.append(f"after debit note {', '.join(b.dn_notes)}")
            if is_msme:
                days = (start - b.bill_date).days
                if days > MSME_DAYS:
                    how.append(f"MSME: {days} days since the bill")
                elif capped:
                    how.append(f"MSME: 45 days, {_dmy(cap)}")
            out.append(
                _line(
                    id=f"{b.key}-{n}",
                    kind=BILL,
                    opening=not b.invoice_id,
                    due=due,
                    supplier_id=s.pk,
                    pay_to=s.name,
                    msme=is_msme,
                    msme_late=is_msme and (start - b.bill_date).days > MSME_DAYS,
                    against=b.our_no if b.invoice_id else "",
                    against_kind="invoice" if b.invoice_id else "opening",
                    against_id=b.invoice_id,
                    bill_no=b.bill_no,
                    date=b.bill_date,
                    date_note="" if b.invoice_id else "from opening balance",
                    amount=a,
                    how=" · ".join(how),
                    tick=bool(b.invoice_id),
                )
            )
    return out


def _gross(ol: PurchaseOrderLine) -> Decimal:
    """The order line's value a unit, with GST."""
    total = ol.taxable + ol.cgst + ol.sgst + ol.igst
    return total / ol.qty if ol.qty else ZERO


def _scope(q, prefix: str, branch, supplier, within):
    if branch:
        q = q.filter(**{f"{prefix}branch_id": branch})
    if supplier:
        q = q.filter(**{f"{prefix}supplier_id": supplier})
    if within is not None:
        q = q.filter(**{f"{prefix}supplier__group_id__in": within})
    return q


def _unbilled_lines(company, start, branch, supplier, within, msme) -> tuple[list[dict], int]:
    rows = (
        _scope(
            GoodsReceiptLine.objects.filter(
                receipt__company=company,
                receipt__status=GoodsReceipt.SUBMITTED,
                receipt__receipt_date__lte=start,
                accepted_qty__gt=F("billed_qty") + F("returned_qty"),
            ),
            "receipt__",
            branch,
            supplier,
            within,
        )
        .select_related(
            "receipt__supplier__party__credit_term",
            "order_line__order__credit_term",
        )
        .prefetch_related(
            "order_line__order__credit_term__parts", "receipt__supplier__party__credit_term__parts"
        )
        .order_by("receipt__receipt_date", "receipt_id", "position")
    )
    by: dict[int, dict] = {}
    foreign = 0
    for rl in rows:
        r, o = rl.receipt, rl.order_line.order
        rate = _gross(rl.order_line)
        if o.currency != "INR":
            if not r.exchange_rate:
                foreign += 1
                continue
            rate *= r.exchange_rate
        open_qty = rl.accepted_qty - rl.billed_qty - rl.returned_qty
        g = by.setdefault(
            r.pk,
            {"receipt": r, "order": o, "value": ZERO},
        )
        g["value"] += open_qty * rate
    out = []
    for g in by.values():
        r, o = g["receipt"], g["order"]
        s = r.supplier
        term = o.credit_term or (s.party.credit_term if s.party_id else None)
        parts = _parts(term)
        is_msme = bool(s.party_id and s.party_id in msme)
        cap = r.receipt_date + datetime.timedelta(days=MSME_DAYS)
        amounts = _split(_round(g["value"]), parts)
        for n, (p, a) in enumerate(zip(parts, amounts, strict=True)):
            if a <= 0:
                continue
            due = r.receipt_date + datetime.timedelta(days=p.days)
            when = f"{term.name} from receipt" if term else "due on receipt"
            how = [f"est. at order rate · {when}"]
            if len(parts) > 1:
                how.append(f"part {n + 1} of {len(parts)}")
            if is_msme and cap < due:
                due = cap
                how.append(f"MSME: 45 days, {_dmy(cap)}")
            out.append(
                _line(
                    id=f"grn-{r.pk}-{n}",
                    kind=UNBILLED,
                    due=due,
                    supplier_id=s.pk,
                    pay_to=s.name,
                    msme=is_msme,
                    msme_late=False,
                    against=r.number,
                    against_kind="receipt",
                    against_id=r.pk,
                    order_id=o.pk,
                    bill_no="",
                    note="no bill yet",
                    date=r.receipt_date,
                    date_note="received",
                    amount=a,
                    how=" · ".join(how),
                    estimate=True,
                    received_days=(start - r.receipt_date).days,
                )
            )
    return out, foreign


def _order_lines(company, start, branch, supplier, within, msme) -> tuple[list[dict], int]:
    lines = _scope(
        PurchaseOrderLine.objects.filter(
            order__company=company,
            order__status__in=PurchaseOrder.OPEN,
            order__order_date__lte=start,
            closed_at__isnull=True,
            qty__gt=F("received_qty"),
        ),
        "order__",
        branch,
        supplier,
        within,
    ).select_related("order__supplier__party__credit_term", "order__credit_term")
    by: dict[int, dict] = {}
    foreign: set[int] = set()
    for ol in lines.prefetch_related(
        "order__credit_term__parts", "order__supplier__party__credit_term__parts"
    ):
        o = ol.order
        if o.currency != "INR":
            foreign.add(o.pk)
            continue
        g = by.setdefault(o.pk, {"order": o, "value": ZERO})
        g["value"] += (ol.qty - ol.received_qty) * _gross(ol)
    out = []
    for g in by.values():
        o = g["order"]
        s = o.supplier
        term = o.credit_term or (s.party.credit_term if s.party_id else None)
        parts = _parts(term)
        is_msme = bool(s.party_id and s.party_id in msme)
        arrive = o.expected_date or start
        cap = arrive + datetime.timedelta(days=MSME_DAYS)
        amounts = _split(_round(g["value"]), parts)
        for n, (p, a) in enumerate(zip(parts, amounts, strict=True)):
            if a <= 0:
                continue
            advance = p.event == CreditTermPart.ORDER
            base = o.order_date if advance else arrive
            due = base + datetime.timedelta(days=p.days)
            share = f"{format(p.percent.normalize(), 'f')}% "
            if advance:
                when = f"advance, {p.days} days from order" if p.days else "advance with order"
            elif p.event == CreditTermPart.BILL:
                when = f"{p.days} days from delivery" if p.days else "on delivery"
            elif p.event == CreditTermPart.DISPATCH:
                when = f"before dispatch + {p.days} days" if p.days else "before dispatch"
            else:
                when = f"on delivery + {p.days} days" if p.days else "on delivery"
            how = [f"est. · {share if len(parts) > 1 else ''}{when}"]
            if not o.expected_date and not advance:
                how.append("no expected date")
            if is_msme and not advance and cap < due:
                due = cap
                how.append(f"MSME: 45 days, {_dmy(cap)}")
            out.append(
                _line(
                    id=f"po-{o.pk}-{n}",
                    kind=ORDER,
                    advance=advance,
                    due=due,
                    supplier_id=s.pk,
                    pay_to=s.name,
                    msme=is_msme,
                    msme_late=False,
                    against=o.number,
                    against_kind="order",
                    against_id=o.pk,
                    order_id=o.pk,
                    bill_no="",
                    note=f"due {_dmy(o.expected_date)}" if o.expected_date else "",
                    date=o.order_date if advance else o.expected_date,
                    date_note="order" if advance else "expected",
                    amount=a,
                    how=" · ".join(how),
                    estimate=True,
                )
            )
    return out, len(foreign)


def _tds_lines(company, start, branch, supplier, within) -> list[dict]:
    params = {"show": "not_deposited"}
    if branch:
        params["branch"] = str(branch)
    _every, rows = tr.lines_for(company, params)
    allowed = None
    if supplier or within is not None:
        q = Ledger.objects.filter(company=company, party_side="supplier")
        if supplier:
            q = q.filter(pk=supplier)
        if within is not None:
            q = q.filter(group_id__in=within)
        allowed = set(q.values_list("pk", flat=True))
    by: dict[datetime.date, dict] = {}
    for x in rows:
        if x["date"] > start or (allowed is not None and x["supplier_id"] not in allowed):
            continue
        g = by.setdefault(
            x["deposit_by"],
            {"month": x["date"].replace(day=1), "tds": ZERO, "docs": set(), "sections": set()},
        )
        g["tds"] += x["tds"]
        g["docs"].add((x["kind"], x["id"]))
        if x["section"]:
            g["sections"].add(x["section"])
    out = []
    for due, g in sorted(by.items()):
        if g["tds"] <= 0:
            continue
        march = g["month"].month == 3
        out.append(
            _line(
                id=f"tds-{due:%Y%m%d}",
                kind=TDS,
                due=due,
                supplier_id=None,
                pay_to="Income Tax Department",
                msme_late=False,
                against=f"TDS deducted in {g['month']:%B %Y}",
                against_kind="tds",
                date=g["month"],
                date_note=f"{_n(len(g['docs']), 'entry')} · {', '.join(sorted(g['sections']))}",
                amount=g["tds"],
                how="by 30 April" if march else "by the 7th of the next month",
            )
        )
    return out


def kind_label(x: dict, start: datetime.date) -> str:
    if x["kind"] == BILL:
        if x["opening"]:
            return "Old books bill"
        return "Bill overdue" if x["due"] < start else "Bill"
    if x["kind"] == UNBILLED:
        return "Received, not billed"
    if x["kind"] == ORDER:
        return "Advance on order" if x["advance"] else "On order"
    return "TDS overdue" if x["due"] < start else "TDS deposit"


def all_lines(company, start, weeks, params) -> tuple[list[dict], dict]:
    branch = _int(params, "branch")
    supplier = _int(params, "supplier")
    group = _int(params, "group")
    within = payables.group_ids(company, "sundry_creditors", group)
    msme = msme_parties()
    shown = {k for k, tick in KIND_TICKS.items() if params.get(tick, "1") != "0"}
    lines: list[dict] = []
    foreign = {"receipts": 0, "orders": 0}
    bills: list = []
    if BILL in shown:
        lines += _bill_lines(company, start, branch, supplier, group, msme, bills)
    if UNBILLED in shown:
        got, foreign["receipts"] = _unbilled_lines(company, start, branch, supplier, within, msme)
        lines += got
    if ORDER in shown:
        got, foreign["orders"] = _order_lines(company, start, branch, supplier, within, msme)
        lines += got
    from buying import order_advances

    tagged = order_advances.left_on_orders(company, start)
    free = free_advances(bills, tagged, "pv-")
    lines = take_advances(lines, tagged, free, BILL, "supplier_id")
    if TDS in shown:
        lines += _tds_lines(company, start, branch, supplier, within)
    order = {k: n for n, k in enumerate(KINDS)}
    for x in lines:
        x["late"] = 0
        if x["due"] < start and x["kind"] in (BILL, TDS):
            x["late"] = (start - x["due"]).days
            x["band"] = -1
        else:
            x["band"] = max(0, band_of(x["due"], start, weeks))
            if x["due"] < start:
                x["how"] += " · date passed"
        x["band_label"] = band_label(x["band"], start, weeks)
        x["kind_label"] = kind_label(x, start)
        x["kind_order"] = order[x["kind"]]
        x["against_text"] = f"{x['against']} {x['bill_no']} {x['note']}"
    lines.sort(key=lambda x: (x["band"], x["due"], x["kind_order"], x["pay_to"].lower(), x["id"]))
    return lines, {"shown": shown, "foreign": foreign}


# Cash ------------------------------------------------------------------------------------


def cash_and_bank(company, day: datetime.date) -> tuple[Decimal, list[dict]]:
    groups = list(LedgerGroup.objects.filter(company=company).select_related("parent"))
    cash_groups = {g.pk for g in groups if g.is_under(CASH_CODES)}
    out, total = [], ZERO
    for ledger in Ledger.objects.filter(
        company=company, group_id__in=cash_groups, is_active=True
    ).order_by("name"):
        v = gl_balance(ledger, day)
        if v:
            out.append({"id": ledger.pk, "name": ledger.name, "balance": _money(v)})
        total += v
    return total, out


# Searches and sorts ------------------------------------------------------------------------

SEARCHES = {
    "kind": ("kind_label",),
    "pay_to": ("pay_to",),
    "against": ("against_text",),
}
SORTS = {
    "due": "due",
    "kind": "kind_label",
    "pay_to": "pay_to",
    "against": "against",
    "date": "date",
    "amount": "amount",
}
SUPPLIER_SEARCHES = {"supplier": ("name",)}
SUPPLIER_SORTS = {"supplier": "name", "overdue": "overdue", "total": "total"}


def _search(rows: list[dict], params, searches: dict) -> list[dict]:
    for name, keys in searches.items():
        for word in paging.words(params.get(f"{name}_text", "")):
            w = word.lower()
            rows = [x for x in rows if any(w in str(x.get(k) or "").lower() for k in keys)]
    return rows


def _sort(rows: list[dict], params, sorts: dict) -> list[dict]:
    key = params.get("sort", "")
    field = sorts.get(key.removeprefix("-"))
    if not field:
        return rows

    def value(x):
        v = x[field]
        return v.lower() if isinstance(v, str) else v

    have = [x for x in rows if x[field] not in (None, "")]
    empty = [x for x in rows if x[field] in (None, "")]
    have.sort(key=value, reverse=key.startswith("-"))
    return have + empty


# By supplier -------------------------------------------------------------------------------


def supplier_rows(lines: list[dict], weeks: int) -> list[dict]:
    """One row per supplier (and one for TDS): overdue, the first weeks one by one,
    the rest of the weeks, later, total."""
    shown = min(weeks, SUPPLIER_WEEKS)
    by: dict = {}
    for x in lines:
        key = x["supplier_id"] or 0
        r = by.get(key)
        if r is None:
            r = by[key] = {
                "id": key,
                "name": x["pay_to"] if key else "TDS to deposit",
                "msme": x["msme"],
                "lines": 0,
                "overdue": ZERO,
                "weeks": [ZERO] * shown,
                "rest": ZERO,
                "later": ZERO,
                "total": ZERO,
            }
        r["lines"] += 1
        r["total"] += x["amount"]
        b = x["band"]
        if b < 0:
            r["overdue"] += x["amount"]
        elif b < shown:
            r["weeks"][b] += x["amount"]
        elif b < weeks:
            r["rest"] += x["amount"]
        else:
            r["later"] += x["amount"]
    return sorted(by.values(), key=lambda r: (-r["total"], r["name"].lower()))


# The whole report --------------------------------------------------------------------------


def report_data(company, params) -> dict:
    tab = _choice(params, "tab", TABS, "payments")
    weeks = WEEKS[_choice(params, "weeks", WEEKS, "13")]
    start = ia._day(params, "from") or timezone.localdate()
    lines, info = all_lines(company, start, weeks, params)
    suppliers = supplier_rows(lines, weeks)
    if tab == "payments":
        rows = _sort(_search(lines, params, SEARCHES), params, SORTS)
    else:
        rows = _sort(_search(suppliers, params, SUPPLIER_SEARCHES), params, SUPPLIER_SORTS)
    cash, cash_ledgers = cash_and_bank(company, start)
    return {
        "tab": tab,
        "weeks": weeks,
        "start": start,
        "lines": lines,
        "suppliers": suppliers,
        "rows": rows,
        "cash": cash,
        "cash_ledgers": cash_ledgers,
        **info,
    }


def summary(a: dict) -> dict:
    lines, start, weeks, cash = a["lines"], a["start"], a["weeks"], a["cash"]
    day30 = start + datetime.timedelta(days=29)
    over = [x for x in lines if x["band"] < 0]
    week = [x for x in lines if x["band"] == 0]
    near = [x for x in lines if x["band"] < 0 or x["due"] <= day30]
    near_ids = {x["id"] for x in near}
    ahead = [x for x in lines if x["band"] < weeks]
    msme_late = [x for x in lines if x.get("msme_late")]

    def total(xs) -> Decimal:
        return sum((x["amount"] for x in xs), ZERO)

    by_kind = defaultdict(lambda: ZERO)
    for x in ahead:
        by_kind[x["kind"]] += x["amount"]
    # The chart: one bar a week, stacked by kind, with the running total.
    bars, run, runout = [], ZERO, None
    for b in range(-1, weeks + 1):
        xs = [x for x in lines if x["band"] == b]
        if b < 0 and not xs:
            continue
        parts = {k: total(x for x in xs if x["kind"] == k) for k in KINDS}
        run += sum(parts.values(), ZERO)
        short = run > cash
        if short and runout is None and run:
            runout = b
        bars.append(
            {
                "band": b,
                "label": week_head(b, start, weeks),
                **{k: _money(v) for k, v in parts.items()},
                "total": _money(sum(parts.values(), ZERO)),
                "running": _money(run),
                "short": short,
            }
        )
    bands = []
    for b in sorted({x["band"] for x in lines}):
        xs = [x for x in lines if x["band"] == b]
        bands.append(
            {
                "band": b,
                "label": band_label(b, start, weeks),
                "lines": len(xs),
                "value": _money(total(xs)),
            }
        )
    kinds = [
        ("Bills overdue", [x for x in lines if x["kind"] == BILL and x["band"] < 0]),
        ("Bills due", [x for x in lines if x["kind"] == BILL and x["band"] >= 0]),
        ("Received, not billed", [x for x in lines if x["kind"] == UNBILLED]),
        ("On order", [x for x in lines if x["kind"] == ORDER]),
        ("TDS to deposit", [x for x in lines if x["kind"] == TDS]),
    ]
    by_kind_rows = [
        {
            "kind": name,
            "lines": len(xs),
            "near": _money(total(x for x in xs if x["id"] in near_ids)),
            "ahead": _money(total(x for x in xs if x["band"] < weeks)),
            "red": name == "Bills overdue",
        }
        for name, xs in kinds
    ]
    payees: dict = {}
    for x in near:
        if not x["supplier_id"]:
            continue
        p = payees.setdefault(
            x["supplier_id"],
            {
                "id": x["supplier_id"],
                "name": x["pay_to"],
                "msme": x["msme"],
                "overdue": ZERO,
                "near": ZERO,
            },
        )
        p["near"] += x["amount"]
        if x["band"] < 0:
            p["overdue"] += x["amount"]
    top = sorted(payees.values(), key=lambda p: (-p["near"], p["name"].lower()))[:5]
    watch = []
    seen = set()
    for x in sorted(msme_late, key=lambda x: x["date"]):
        if x["against_id"] in seen or len(seen) >= 3:
            continue
        seen.add(x["against_id"])
        watch.append(
            {
                "kind": "msme",
                "label": "MSME 45 days",
                "link": x["against_kind"] if x["against_id"] else "",
                "id": x["against_id"],
                "number": x["against"],
                "text": f"{x['pay_to']}: {(start - x['date']).days} days since the bill; "
                "pay now, the expense is not allowed in income tax until paid",
            }
        )
    if runout is not None:
        bar = next(b for b in bars if b["band"] == runout)
        when = "already overdue" if runout < 0 else f"up to the week of {bar['label']}"
        watch.append(
            {
                "kind": "short",
                "label": "Cash runs short",
                "text": f"Payments {when} add up to ₹{printout.indian(bar['running'])}; "
                f"cash and bank is ₹{printout.indian(_money(cash))}",
            }
        )
    soon = start + datetime.timedelta(days=13)
    for x in [x for x in lines if x["kind"] == ORDER and x.get("advance") and x["due"] <= soon][:2]:
        watch.append(
            {
                "kind": "advance",
                "label": "Advance",
                "link": "order",
                "id": x["against_id"],
                "number": x["against"],
                "text": f"{x['pay_to']}: advance ₹{printout.indian(_money(x['amount']))} "
                f"due {_dmy(x['due'])} before they dispatch",
            }
        )
    old = sorted(
        (x for x in lines if x["kind"] == UNBILLED and x.get("received_days", 0) > 15),
        key=lambda x: -x["received_days"],
    )
    seen = set()
    for x in old:
        if x["against_id"] in seen or len(seen) >= 2:
            continue
        seen.add(x["against_id"])
        watch.append(
            {
                "kind": "unbilled",
                "label": "Not billed",
                "link": "receipt",
                "id": x["against_id"],
                "number": x["against"],
                "text": f"{x['pay_to']}: received {x['received_days']} days ago, no bill yet",
            }
        )
    for x in [x for x in lines if x["kind"] == TDS and x["due"] <= soon][:2]:
        late = x["due"] < start
        watch.append(
            {
                "kind": "tds",
                "label": "TDS",
                "text": f"{x['against']}: ₹{printout.indian(_money(x['amount']))} "
                + (
                    f"was due {_dmy(x['due'])}; interest 1.5% a month"
                    if late
                    else f"to deposit by {_dmy(x['due'])} (interest 1.5% a month after)"
                ),
            }
        )
    f = a["foreign"]
    if f["orders"] or f["receipts"]:
        bits = []
        if f["orders"]:
            bits.append(_n(f["orders"], "order"))
        if f["receipts"]:
            bits.append(_n(f["receipts"], "receipt line"))
        watch.append(
            {
                "kind": "foreign",
                "label": "Not counted",
                "text": f"{' and '.join(bits)} in a foreign currency, with no exchange rate",
            }
        )
    week_bills = [x for x in week if not x["estimate"]]
    return {
        "start": start,
        "weeks": weeks,
        "overdue": _money(total(over)),
        "overdue_lines": len(over),
        "oldest": max((x["late"] for x in over), default=0),
        "week": _money(total(week)),
        "week_bills": len(week_bills),
        "week_estimates": len(week) - len(week_bills),
        "week_to": start + datetime.timedelta(days=6),
        "near": _money(total(near)),
        "near_estimated": _money(total(x for x in near if x["estimate"])),
        "ahead": _money(total(ahead)),
        "ahead_kinds": {k: _money(by_kind[k]) for k in KINDS},
        "later": _money(total(x for x in lines if x["band"] >= weeks)),
        "msme": _money(total(msme_late)),
        "msme_bills": len({x["against_id"] or x["id"] for x in msme_late}),
        "cash": _money(cash),
        "cash_ledgers": a["cash_ledgers"],
        "runout": None if runout is None else week_head(runout, start, weeks),
        "lines": len(lines),
        "suppliers": len([s for s in a["suppliers"] if s["id"]]),
        "bars": bars,
        "bands": bands,
        "by_kind": by_kind_rows,
        "payees": [{**p, "overdue": _money(p["overdue"]), "near": _money(p["near"])} for p in top],
        "watch": watch[:8],
        "overdue_ticks": [
            {"id": x["id"], "amount": _money(x["amount"])} for x in over if x["tick"]
        ][:1000],
        "shown": sorted(a["shown"]),
        "week_heads": [week_head(b, start, weeks) for b in range(min(weeks, SUPPLIER_WEEKS))],
        "rest_head": (
            f"{week_head(SUPPLIER_WEEKS, start, weeks)} to {week_head(weeks - 1, start, weeks)}"
            if weeks > SUPPLIER_WEEKS
            else ""
        ),
    }


def line_out(x: dict) -> dict:
    return {
        "id": x["id"],
        "kind": x["kind"],
        "kind_label": x["kind_label"],
        "due": x["due"],
        "late": x["late"],
        "band": x["band"],
        "band_label": x["band_label"],
        "supplier_id": x["supplier_id"],
        "pay_to": x["pay_to"],
        "msme": x["msme"],
        "against": x["against"],
        "against_kind": x["against_kind"],
        "against_id": x["against_id"],
        "bill_no": x["bill_no"],
        "note": x["note"],
        "date": x["date"],
        "date_note": x["date_note"],
        "amount": _money(x["amount"]),
        "how": x["how"],
        "estimate": x["estimate"],
        "tick": x["tick"],
    }


def supplier_out(r: dict) -> dict:
    return {
        "id": r["id"],
        "name": r["name"],
        "msme": r["msme"],
        "lines": r["lines"],
        "overdue": _money(r["overdue"]),
        "weeks": [_money(v) for v in r["weeks"]],
        "rest": _money(r["rest"]),
        "later": _money(r["later"]),
        "total": _money(r["total"]),
    }


def _totals(a: dict) -> dict:
    rows = a["rows"]
    if a["tab"] == "payments":
        return {"count": len(rows), "amount": _money(sum((x["amount"] for x in rows), ZERO))}
    shown = min(a["weeks"], SUPPLIER_WEEKS)
    return {
        "count": len([r for r in rows if r["id"]]),
        "overdue": _money(sum((r["overdue"] for r in rows), ZERO)),
        "weeks": [_money(sum((r["weeks"][k] for r in rows), ZERO)) for k in range(shown)],
        "rest": _money(sum((r["rest"] for r in rows), ZERO)),
        "later": _money(sum((r["later"] for r in rows), ZERO)),
        "total": _money(sum((r["total"] for r in rows), ZERO)),
    }


def _pickers(company) -> dict:
    return {
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
        "groups": payables.party_groups(company, "sundry_creditors"),
        "suppliers": [
            {"id": pk, "name": name}
            for pk, name in Ledger.objects.filter(company=company, party_side="supplier")
            .order_by("name")
            .values_list("pk", "name")
        ],
    }


class CashOutflowView(APIView):
    """GET companies/<id>/payment-due-cash-outflow/?tab=payments|suppliers&from=
    &weeks=4|8|13|26&branch=&group=&supplier=&bills=0|1&unbilled=0|1&on_order=0|1
    &tds=0|1&page=&sort= and the column searches (<name>_text). ?all=1: every row."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        a = report_data(company, params)
        rows = a["rows"]
        shape = line_out if a["tab"] == "payments" else supplier_out
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "tab": a["tab"],
            "summary": summary(a),
            "totals": _totals(a),
        }
        count = len(rows)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError({"detail": f"{count:,} rows is too many to print."})
            return Response({**head, "count": count, "results": [shape(x) for x in rows]})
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
                "results": [shape(x) for x in rows[(page - 1) * size : page * size]],
            }
        )


# The print -------------------------------------------------------------------------------

KIND_NAMES = {
    BILL: "Bills",
    UNBILLED: "Received, not billed",
    ORDER: "On order",
    TDS: "TDS",
}


def outflow_pdf(company, params) -> bytes:
    from reportlab.lib import colors
    from reportlab.platypus import Spacer, Table, TableStyle

    from buying.payables_pdf import (
        CARD,
        INK,
        LEAF,
        RED,
        SUB,
        _build,
        _grid,
        _heading,
        _Kit,
        _width,
    )

    amber = "#7A4B00"
    a = report_data(company, params)
    rows = a["rows"]
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} rows is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.6
    width = _width(True)
    day = f"From {_dmy(a['start'])} · {a['weeks']} weeks ahead"
    title = "PAYMENT DUE AND CASH OUTFLOW"
    story = [
        _heading(
            kit, _letterhead(company), title, [day, f"Printed {_dmy(datetime.date.today())}"], width
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}
    money = printout.indian

    def pairs_table(pairs):
        body = [
            [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
            for k, v in pairs
        ]
        t = Table(body, colWidths=[None, 100])
        t.setStyle(
            TableStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 1.2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2),
                ]
            )
        )
        return t

    shown_lines = [day, "Kinds: " + ", ".join(KIND_NAMES[k] for k in KINDS if k in a["shown"])]
    shown_lines.append(f"Cash and bank on {_dmy(a['start'])}: ₹{money(s['cash'])}")
    if s["runout"]:
        shown_lines.append(f"Used up by the week of {s['runout']}")
    shown = [kit.p("SHOWN", **cap)] + [kit.p(kit.t(x), size=S.BODY) for x in shown_lines]
    totals = [
        kit.p("TOTALS ₹", **cap),
        pairs_table(
            [
                ("Overdue", f"{_n(s['overdue_lines'], 'line')} · {money(s['overdue'])}"),
                ("Due this week", money(s["week"])),
                ("Next 30 days (with overdue)", money(s["near"])),
                (f"Next {a['weeks']} weeks (with overdue)", money(s["ahead"])),
                ("Later", money(s["later"])),
                ("MSME past 45 days", f"{_n(s['msme_bills'], 'bill')} · {money(s['msme'])}"),
            ]
        ),
    ]
    kinds = [kit.p("BY KIND, NEXT 30 DAYS ₹", **cap)]
    kinds.append(pairs_table([(k["kind"], money(k["near"])) for k in s["by_kind"]]))
    third = (width - 20) / 3
    boxes = Table([[shown, "", totals, "", kinds]], colWidths=[third, 10, third, 10, third])
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), S.BOX_PAD),
        ("BOTTOMPADDING", (0, 0), (-1, -1), S.BOX_PAD),
    ]
    for col in (0, 2, 4):
        style.append(("BACKGROUND", (col, 0), (col, 0), colors.HexColor(CARD)))
    for col in (1, 3):
        style += [("LEFTPADDING", (col, 0), (col, 0), 0), ("RIGHTPADDING", (col, 0), (col, 0), 0)]
    boxes.setStyle(TableStyle(style))
    story += [boxes, Spacer(1, S.GAP)]

    def cell(main, note="", right=False, ink=INK, bold=False):
        text = kit.t(main)
        if bold:
            text = f"<b>{text}</b>"
        if note:
            text += f'<br/><font size="{S.NOTE}" color="{SUB}">{kit.t(note)}</font>'
        return kit.p(
            text,
            size=kit.size,
            lead=kit.size * 1.25,
            colour=ink,
            align="right" if right else "left",
        )

    body = []
    if a["tab"] == "payments":
        heads = [("Due Date", False), ("Kind", False), ("Pay To", False), ("Against", False)]
        heads += [("Bill / Entry Date", False), ("Amount ₹", True)]
        heads += [("How the Date Is Worked Out", False)]
        for x in rows:
            ink = RED if x["band"] < 0 else amber if x["estimate"] else INK
            against = " · ".join(
                v for v in (x["against"], x["bill_no"] and f"bill {x['bill_no']}") if v
            )
            body.append(
                [
                    cell(_dmy(x["due"]), f"{x['late']} days late" if x["late"] else ""),
                    cell(x["kind_label"], ink=ink),
                    cell(x["pay_to"], "MSME" if x["msme"] else ""),
                    cell(against, x["note"]),
                    cell(_dmy(x["date"]), x["date_note"]),
                    cell(money(_money(x["amount"])), right=True),
                    cell(x["how"]),
                ]
            )
        t = _totals(a)
        total = [cell("Total", bold=True), cell(_n(t["count"], "line"))]
        total += [cell("") for _ in range(3)]
        total += [cell(money(t["amount"]), right=True, bold=True), cell("")]
        body.append(total)
        shares = [0.08, 0.1, 0.17, 0.17, 0.1, 0.1]
    else:
        heads = [("Supplier", False), ("Overdue", True)]
        heads += [(h, True) for h in s["week_heads"]]
        if s["rest_head"]:
            heads.append((s["rest_head"], True))
        heads += [("Later", True), ("Total", True)]
        for r in rows:
            line = [
                cell(r["name"], "MSME" if r["msme"] else ""),
                cell(_nz(r["overdue"]), right=True, ink=RED),
            ]
            line += [cell(_nz(v), right=True) for v in r["weeks"]]
            if s["rest_head"]:
                line.append(cell(_nz(r["rest"]), right=True))
            line += [
                cell(_nz(r["later"]), right=True),
                cell(money(_money(r["total"])), right=True, bold=True),
            ]
            body.append(line)
        t = _totals(a)
        total = [cell(f"Total: {_n(t['count'], 'supplier')}", bold=True)]
        total.append(cell(_nz(Decimal(t["overdue"])), right=True, bold=True))
        total += [cell(_nz(Decimal(v)), right=True, bold=True) for v in t["weeks"]]
        if s["rest_head"]:
            total.append(cell(_nz(Decimal(t["rest"])), right=True, bold=True))
        total += [
            cell(_nz(Decimal(t["later"])), right=True, bold=True),
            cell(money(t["total"]), right=True, bold=True),
        ]
        body.append(total)
        n = len(heads) - 1
        shares = [0.2] + [0.8 / n] * (n - 1)
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    name = "Payment Due and Cash Outflow"
    return _build(
        story,
        landscape=True,
        footer_text=f"{name} · {company.name} · {day}",
        mark=print_mark.mark(company),
        title=name,
    )


def _nz(v) -> str:
    return printout.indian(_money(v)) if v else ""


class CashOutflowPdfView(APIView):
    """GET companies/<id>/payment-due-cash-outflow/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = outflow_pdf(company, params)
        stem = printout._slug(f"payment-due-{params.get('from', '') or timezone.localdate()}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
