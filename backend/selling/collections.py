"""Entry › Accounts › Collections (Sidharth, 2026-12-19, previews
collection-agent/1-2): the Collection Agent's work list. One line per customer
with money overdue (or a promise, a dispute or a pause), in tabs:

* Call Today: a promise not kept, the final reminder gone some days ago with no
  payment, over the credit limit, a slow payer with a big amount overdue, or a
  reminder mail that could not go (each as ticked on the Collection Schedule).
  A call logged in the last 7 days takes a customer off, unless a promise made
  since breaks.
* Promised: an open promise to pay; the agent's mails wait for its date.
* Being Reminded: the rest with money overdue; the agent mails them.
* Disputed: a bill in dispute; reminders leave that bill out.
* Paused: reminders paused here, or the customer left out on its ledger.

People act on a customer from its panel: "Log Call" (with a promise in parts),
"Mark Disputed", "Pause Reminders" / "Resume", and "Email Now". A salesman sees
only their own customers; Accounts and the Owner see all."""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.auto_reminders import ordinal
from buying.payables import ZERO, _page, _search, _sort, dmy
from core.api import Signed
from core.companies import visible_companies
from core.models import Ledger, SalesPerson
from selling import collection_agent as agent
from selling import collection_hold
from selling.cash_inflow import SLOW_BY, _credit_days, paying_days
from selling.models import (
    BillDispute,
    CollectionCall,
    CollectionMail,
    CollectionPause,
    HoldSuggestion,
    PaymentPromise,
    Receipt,
)
from tenancy.context import tenant_atomic

RECENT_CALL = 7  # days a logged call keeps a customer off "Call Today"
TABS = ["call", "promised", "reminded", "disputed", "paused", "all"]
REASONS = {
    "broken": "Promise Broken",
    "final": "Past Final Reminder",
    "limit": "Over Credit Limit",
    "slow": "Slow Payer, Big Amount",
    "mail": "Mail Not Sent",
}


def _check(request, act: bool = False) -> None:
    u = request.user
    codes = ("sales.create", "accounts.create") if act else ("sales.view", "accounts.view")
    if not any(u.can(c) for c in codes):
        raise PermissionDenied("Your role does not allow this.")


def _company(request, pk: int):
    company = visible_companies(request.user).filter(pk=pk).first()
    if company is None:
        raise NotFound("No such company.")
    if "sales" not in company.modules:
        raise NotFound("This company does not use the Sales module.")
    return company


def own_people(user) -> list[int] | None:
    """A salesman sees only their own customers (the people they sign in as). None =
    everyone (Owner, Accounts, or a user who is no salesman)."""
    if user.is_owner or user.can("accounts.view"):
        return None
    people = list(SalesPerson.objects.filter(user=user).values_list("pk", flat=True))
    return people or None


def _customer(request, company, ledger: int) -> Ledger:
    c = (
        Ledger.objects.filter(company=company, party_side="customer", pk=ledger)
        .select_related("party__credit_term", "salesman__user")
        .first()
    )
    if c is None:
        raise NotFound("No such customer in this company.")
    people = own_people(request.user)
    if people is not None and c.salesman_id not in people:
        raise PermissionDenied("This customer has another salesman.")
    return c


def _rs(v: Decimal) -> str:
    return str((v or ZERO).quantize(Decimal("0.01")))


# --- the list -------------------------------------------------------------------


def rows(company, today: datetime.date, people: list[int] | None = None) -> list[dict]:
    """One row per customer worth a line on the screen."""
    schedule = agent.current()
    steps = list(schedule.steps.select_related("template"))
    last_step = len(steps)
    disputed = {
        d.bill_key: d for d in BillDispute.objects.filter(company=company, cleared_at__isnull=True)
    }
    by: dict[int, dict] = {}

    def row(c: Ledger) -> dict:
        r = by.get(c.pk)
        if r is None:
            r = by[c.pk] = {
                "ledger": c, "id": c.pk, "name": c.name,
                "salesman": c.salesman.name if c.salesman_id else "",
                "overdue": ZERO, "not_due": ZERO, "advance": ZERO, "disputed": ZERO,
                "bills": 0, "late": 0, "anchor": None,
            }  # fmt: skip
        return r

    for o in agent.owed(company, today, keep_disputed=True):
        if people is not None and o.customer.salesman_id not in people:
            continue
        r = row(o.customer)
        r["advance"] = o.advance
        for b in o.bills:
            if b.balance <= 0:
                continue
            if b.key in disputed:
                r["disputed"] += b.balance
                continue
            over = b.overdue
            r["overdue"] += over
            r["not_due"] += b.balance - over
            if over > 0:
                r["bills"] += 1
                r["late"] = max(r["late"], b.late)
            for d, amt in b.open_parts:
                if amt > 0 and (r["anchor"] is None or d < r["anchor"]):
                    r["anchor"] = d
    # Customers with a promise, a pause or a dispute but nothing overdue still show.
    extra = (
        set(
            PaymentPromise.objects.filter(company=company, status=PaymentPromise.OPEN).values_list(
                "customer_id", flat=True
            )
        )
        | {d.customer_id for d in disputed.values()}
    ) - set(by)
    for c in Ledger.objects.filter(pk__in=extra).select_related("salesman"):
        if people is None or c.salesman_id in people:
            row(c)
    if not by:
        return []
    ids = list(by)

    calls: dict[int, datetime.date] = {}
    for cid, day in CollectionCall.objects.filter(customer_id__in=ids).values_list(
        "customer_id", "called_on"
    ):
        calls[cid] = max(day, calls.get(cid, day))
    promises: dict[int, list[PaymentPromise]] = {}
    broken: dict[int, PaymentPromise] = {}
    for p in PaymentPromise.objects.filter(customer_id__in=ids).exclude(
        status__in=[PaymentPromise.KEPT, PaymentPromise.REPLACED]
    ):
        if p.status == PaymentPromise.OPEN:
            promises.setdefault(p.customer_id, []).append(p)
        elif p.status == PaymentPromise.BROKEN:
            old = broken.get(p.customer_id)
            if old is None or (p.settled_on or p.pay_by) > (old.settled_on or old.pay_by):
                broken[p.customer_id] = p
    paused: dict[int, CollectionPause] = {
        p.customer_id: p
        for p in CollectionPause.objects.filter(customer_id__in=ids, ended_at__isnull=True).filter(
            Q(until__isnull=True) | Q(until__gte=today)
        )
    }
    mails: dict[int, CollectionMail] = {}
    good: dict[int, CollectionMail] = {}
    for m in CollectionMail.objects.filter(customer_id__in=ids).order_by("sent_at", "id"):
        mails[m.customer_id] = m
        if not m.failed:
            good[m.customer_id] = m
    pays = paying_days(company, ids, today) if schedule.call_slow_payer else {}
    ledgers = {
        led.pk: led
        for led in Ledger.objects.filter(pk__in=ids).prefetch_related("party__credit_term__parts")
    }

    out = []
    for cid, r in by.items():
        c = ledgers.get(cid, r["ledger"])
        term = c.party.credit_term if c.party_id else None
        last_call = calls.get(cid)
        recent = last_call is not None and (today - last_call).days < RECENT_CALL
        reasons = []
        b = broken.get(cid)
        if (
            schedule.call_broken_promise
            and b is not None
            and (last_call is None or last_call < (b.settled_on or b.pay_by))
        ):
            reasons.append(
                {
                    "kind": "broken",
                    "note": f"Rs. {agent.money(b.amount)} by {dmy(b.pay_by)} not paid",
                }
            )
        if r["overdue"] > 0 and not recent:
            m = good.get(cid)
            if (
                schedule.call_after_final
                and m is not None
                and m.automatic
                and m.anchor == r["anchor"]
                and (m.step or 0) >= last_step
                and (today - timezone.localtime(m.sent_at).date()).days
                >= schedule.call_after_final_days
                and (last_call is None or last_call < timezone.localtime(m.sent_at).date())
            ):
                reasons.append(
                    {
                        "kind": "final",
                        "note": f"last mail {dmy(timezone.localtime(m.sent_at).date())}",
                    }
                )
            limit = c.credit_limit or ZERO
            due = r["overdue"] + r["not_due"] + r["disputed"] + r["advance"]
            if schedule.call_over_limit and limit > 0 and due > limit:
                reasons.append(
                    {"kind": "limit", "note": f"{agent.money(due)} due vs {agent.money(limit)}"}
                )
            days_in = pays.get(cid, (None, ZERO))[0]
            credit = _credit_days(term)
            if (
                schedule.call_slow_payer
                and days_in is not None
                and days_in >= credit + SLOW_BY
                and r["overdue"] >= schedule.slow_payer_above
            ):
                reasons.append({"kind": "slow", "note": f"pays in {days_in} days on avg"})
        last = mails.get(cid)
        if schedule.call_mail_failed and last is not None and last.failed and not recent:
            reasons.append({"kind": "mail", "note": last.failed})
        for x in reasons:
            x["label"] = REASONS[x["kind"]]

        open_p = sorted(promises.get(cid, []), key=lambda p: p.pay_by)
        pause = paused.get(cid)
        if pause is not None or c.no_auto_reminders:
            status = "paused"
        elif open_p:
            status = "promised"
        elif reasons:
            status = "call"
        elif r["overdue"] > 0:
            status = "reminded"
        else:
            status = ""
        if not status and not r["disputed"]:
            continue
        step = ""
        if last is not None:
            when = dmy(timezone.localtime(last.sent_at).date())
            what = f"{ordinal(last.step)} mail" if last.automatic and last.step else "Mail by hand"
            step = f"{what} · {when}" + (" · not sent" if last.failed else "")
        if last_call and (last is None or last_call >= timezone.localtime(last.sent_at).date()):
            step = f"Call · {dmy(last_call)}"
        out.append(
            {
                "id": cid,
                "name": r["name"],
                "salesman": r["salesman"],
                "term": term.name if term else "",
                "limit": _rs(c.credit_limit or ZERO),
                "overdue": _rs(r["overdue"]),
                "not_due": _rs(r["not_due"]),
                "disputed": _rs(r["disputed"]),
                "advance": _rs(r["advance"]),
                "bills": r["bills"],
                "late": r["late"],
                "status": status,
                "reasons": reasons,
                "promise": (
                    {
                        "pay_by": dmy(open_p[0].pay_by),
                        "amount": _rs(sum((p.amount for p in open_p), ZERO)),
                        "parts": len(open_p),
                    }
                    if open_p
                    else None
                ),
                "paused_until": (
                    ("On ledger" if c.no_auto_reminders else dmy(pause.until) or "Resumed by hand")
                    if status == "paused"
                    else ""
                ),
                "last_step": step,
                "why": "; ".join(x["label"] for x in reasons),
            }
        )
    return out


def in_tab(r: dict, tab: str) -> bool:
    if tab == "all":
        return True
    if tab == "disputed":
        return Decimal(r["disputed"]) > 0
    return r["status"] == tab


def tiles(company, today: datetime.date, all_rows: list[dict]) -> dict:
    ids = [r["id"] for r in all_rows]
    counts = {t: sum(1 for r in all_rows if in_tab(r, t)) for t in TABS}
    kinds: dict[str, int] = {}
    for r in all_rows:
        if r["status"] == "call":
            for x in r["reasons"]:
                kinds[x["label"]] = kinds.get(x["label"], 0) + 1
    week = PaymentPromise.objects.filter(
        customer_id__in=ids,
        status=PaymentPromise.OPEN,
        pay_by__gte=today,
        pay_by__lte=today + datetime.timedelta(days=6),
    )
    mailed = CollectionMail.objects.filter(customer_id__in=ids, sent_at__date=today)
    start = today.replace(day=1)
    got = ZERO
    for total, tds, used in Receipt.objects.filter(
        company=company,
        status=Receipt.SUBMITTED,
        receipt_date__gte=start,
        receipt_date__lte=today,
    ).values_list("total", "tds_total", "advance_used"):
        got += total + tds + used
    return {
        "overdue": _rs(sum((Decimal(r["overdue"]) for r in all_rows), ZERO)),
        "customers": sum(1 for r in all_rows if Decimal(r["overdue"]) > 0),
        "bills": sum(r["bills"] for r in all_rows),
        "counts": counts,
        "call_kinds": [{"label": k, "count": v} for k, v in kinds.items()],
        "promised_week": _rs(sum((p.amount for p in week), ZERO)),
        "promised_count": week.count(),
        "promised_today": _rs(sum((p.amount for p in week if p.pay_by == today), ZERO)),
        "mailed_today": mailed.filter(failed="").count(),
        "failed_today": mailed.exclude(failed="").count(),
        "collected_month": _rs(got),
    }


SEARCH = {"customer_text": "name", "salesman_text": "salesman", "why_text": "why"}
SORTS = {
    "customer": lambda r: r["name"].lower(),
    "salesman": lambda r: r["salesman"].lower(),
    "overdue": lambda r: Decimal(r["overdue"]),
    "late": lambda r: r["late"],
    "why": lambda r: r["why"],
}


class CollectionsView(APIView):
    """GET companies/<id>/collections/?tab=call|promised|reminded|disputed|paused|all
    with column searches, sort and page."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request)
        company = _company(request, pk)
        today = timezone.localdate()
        agent.clear_disputes(company, today)
        all_rows = rows(company, today, own_people(request.user))
        params = request.query_params
        tab = params.get("tab", "call")
        if tab not in TABS:
            raise ValidationError({"tab": ["Pick a tab."]})
        shown = [r for r in all_rows if in_tab(r, tab)]
        shown = _search(shown, params, SEARCH)
        shown = _sort(
            shown, params.get("sort", ""), SORTS, lambda r: (-r["late"], r["name"].lower())
        )
        schedule = agent.current()
        return Response(
            {
                **_page(shown, params),
                "company_name": company.name,
                "as_on": today.isoformat(),
                "tab": tab,
                "tiles": tiles(company, today, all_rows),
                "mails_on": schedule.is_on,
                "can_act": any(request.user.can(c) for c in ("sales.create", "accounts.create")),
                "is_owner": request.user.is_owner,
                "totals": {"overdue": _rs(sum((Decimal(r["overdue"]) for r in shown), ZERO))},
            }
        )


# --- one customer ---------------------------------------------------------------


def _who(u) -> str:
    return u.display_name if u else "the agent"


def activity(c: Ledger) -> list[dict]:
    """Everything sent and said to the customer, newest first."""
    items: list[tuple] = []

    def add(at, title, by, note=""):
        at = (
            at
            if isinstance(at, datetime.datetime)
            else timezone.make_aware(datetime.datetime.combine(at, datetime.time(12)))
        )
        items.append(
            (
                at,
                {"day": dmy(timezone.localtime(at).date()), "title": title, "by": by, "note": note},
            )
        )

    for m in CollectionMail.objects.filter(customer=c).select_related("by"):
        what = f"{ordinal(m.step)} reminder" if m.automatic and m.step else "Reminder"
        if m.failed:
            add(m.sent_at, f"{what} not sent", _who(m.by), m.failed)
        else:
            to = ", ".join(m.sent_to) + (f", copy {', '.join(m.copy_to)}" if m.copy_to else "")
            add(
                m.sent_at,
                f"{what} mailed" + ("" if m.automatic else " by hand"),
                _who(m.by),
                f"{m.template_name}: Rs. {agent.money(m.amount)}, {len(m.bills)} bill(s) to {to}",
            )
    for k in CollectionCall.objects.filter(customer=c).select_related("by"):
        note = f"{k.spoke_to + ': ' if k.spoke_to else ''}{k.get_outcome_display()}"
        if k.notes:
            note += f'. "{k.notes}"'
        add(k.at, "Call logged", _who(k.by), note)
    for p in PaymentPromise.objects.filter(customer=c).select_related("by"):
        bills = f" for {', '.join(p.bills)}" if p.bills else ""
        add(
            timezone.make_aware(datetime.datetime.combine(p.made_on, datetime.time(12, 1))),
            "Promise made",
            _who(p.by),
            f"Rs. {agent.money(p.amount)} by {dmy(p.pay_by)}{bills}",
        )
        if p.status in (PaymentPromise.KEPT, PaymentPromise.BROKEN) and p.settled_on:
            add(
                p.settled_on,
                f"Promise {p.get_status_display().lower()}",
                "the agent",
                f"Rs. {agent.money(p.amount)} due {dmy(p.pay_by)}; "
                f"Rs. {agent.money(p.received)} came in",
            )
    for d in BillDispute.objects.filter(customer=c).select_related("by", "cleared_by"):
        add(
            d.at,
            f"Bill {d.bill_no} disputed",
            _who(d.by),
            f"{d.reason}: Rs. {agent.money(d.amount)}",
        )
        if d.cleared_at:
            add(d.cleared_at, f"Dispute on {d.bill_no} cleared", _who(d.cleared_by), d.cleared_how)
    for p in CollectionPause.objects.filter(customer=c).select_related("by", "ended_by"):
        until = f" till {dmy(p.until)}" if p.until else ""
        add(p.at, f"Reminders paused{until}", _who(p.by), p.reason)
        if p.ended_at:
            add(p.ended_at, "Reminders resumed", _who(p.ended_by))
    for h in HoldSuggestion.objects.filter(customer=c).select_related("decided_by"):
        asked = timezone.make_aware(datetime.datetime.combine(h.made_on, datetime.time(12, 2)))
        if h.decided_at and h.decided_at <= asked:
            # Answered the same morning: the question still comes before the answer.
            asked = h.decided_at - datetime.timedelta(seconds=1)
        add(
            asked,
            "Hold suggested to the Owner",
            "the agent",
            f"a bill {h.late} days past due, Rs. {agent.money(h.overdue)} overdue",
        )
        if h.status in (HoldSuggestion.HELD, HoldSuggestion.NOT_NOW) and h.decided_at:
            what = "Put On Hold" if h.status == HoldSuggestion.HELD else "Hold: Not Now"
            add(h.decided_at, what, _who(h.decided_by))
    items.sort(key=lambda x: x[0], reverse=True)
    return [x for _, x in items]


def detail(company, c: Ledger, today: datetime.date) -> dict:
    found = agent.owed(company, today, customer=c.pk, keep_disputed=True)
    o = found[0] if found else None
    disputes = {
        d.bill_key: d for d in BillDispute.objects.filter(customer=c, cleared_at__isnull=True)
    }
    bills = []
    overdue = not_due = ZERO
    for b in sorted(o.bills if o else [], key=lambda b: (b.due_date or b.bill_date, b.bill_no)):
        if b.balance <= 0:
            continue
        d = disputes.get(b.key)
        if d is None:
            overdue += b.overdue
            not_due += b.balance - b.overdue
        bills.append(
            {
                "key": b.key,
                "no": b.bill_no,
                "date": dmy(b.bill_date),
                "due": dmy(b.due_date),
                "late": b.late,
                "balance": _rs(b.balance),
                "dispute": (
                    {"id": d.id, "reason": d.reason, "amount": _rs(d.amount)} if d else None
                ),
            }
        )
    people = agent.contacts(c)
    main = people[0] if people else None
    pays = paying_days(company, [c.pk], today).get(c.pk, (None, ZERO))[0]
    term = c.party.credit_term if c.party_id else None
    pause = (
        CollectionPause.objects.filter(customer=c, ended_at__isnull=True)
        .filter(Q(until__isnull=True) | Q(until__gte=today))
        .first()
    )
    return {
        "id": c.pk,
        "name": c.name,
        "salesman": c.salesman.name if c.salesman_id else "",
        "term": term.name if term else "",
        "overdue": _rs(overdue),
        "not_due": _rs(not_due),
        "advance": _rs(o.advance if o else ZERO),
        "pays_in": pays,
        "slow": pays is not None and pays >= _credit_days(term) + SLOW_BY,
        "contact": (
            {"name": main.name, "phone": main.phone, "email": main.email} if main else None
        ),
        "contacts": [c2.name for c2 in people],
        "left_out": c.no_auto_reminders,
        "paused": (
            {"id": pause.id, "until": dmy(pause.until), "reason": pause.reason} if pause else None
        ),
        "bills": bills,
        "promises": [
            {"id": p.id, "pay_by": dmy(p.pay_by), "amount": _rs(p.amount), "bills": p.bills}
            for p in PaymentPromise.objects.filter(customer=c, status=PaymentPromise.OPEN)
        ],
        "activity": activity(c),
        **collection_hold.state(c),
        "outcomes": [{"value": v, "label": label} for v, label in CollectionCall.OUTCOMES],
        "reasons": sorted(
            set(BillDispute.objects.values_list("reason", flat=True))
            | {"Short / Damaged Goods", "Rate Difference", "Quality Complaint", "Bill Not Received"}
        ),
    }


class CustomerView(APIView):
    """GET companies/<id>/collections/<ledger>/: the customer's panel."""

    permission_classes = [Signed]

    def get(self, request, pk: int, ledger: int):
        _check(request)
        company = _company(request, pk)
        c = _customer(request, company, ledger)
        return Response(detail(company, c, timezone.localdate()))


class _Part(serializers.Serializer):
    pay_by = serializers.DateField()
    amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0.01"))
    bills = serializers.ListField(child=serializers.CharField(max_length=60), required=False)


class _Call(serializers.Serializer):
    called_on = serializers.DateField()
    spoke_to = serializers.CharField(max_length=100, required=False, allow_blank=True)
    outcome = serializers.ChoiceField(choices=CollectionCall.OUTCOMES)
    notes = serializers.CharField(required=False, allow_blank=True)
    promises = _Part(many=True, required=False)


class CallView(APIView):
    """POST companies/<id>/collections/<ledger>/calls/: log a call, with the
    promise if one was made (it replaces any open promise)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int, ledger: int):
        _check(request, act=True)
        company = _company(request, pk)
        c = _customer(request, company, ledger)
        ser = _Call(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        today = timezone.localdate()
        if d["called_on"] > today:
            raise ValidationError({"called_on": ["A call cannot be logged for a later day."]})
        parts = d.get("promises") or []
        if d["outcome"] == CollectionCall.PROMISED and not parts:
            raise ValidationError({"promises": ["Give the date and amount promised."]})
        if parts and d["outcome"] != CollectionCall.PROMISED:
            raise ValidationError({"outcome": ['Pick "Promised to Pay" for a promise.']})
        for p in parts:
            if p["pay_by"] < today:
                raise ValidationError({"promises": ["A promise is for today or a later day."]})
        call = CollectionCall.objects.create(
            company=company, customer=c, called_on=d["called_on"],
            spoke_to=d.get("spoke_to", "").strip(), outcome=d["outcome"],
            notes=d.get("notes", "").strip(), by=request.user,
        )  # fmt: skip
        if parts:
            PaymentPromise.objects.filter(customer=c, status=PaymentPromise.OPEN).update(
                status=PaymentPromise.REPLACED, settled_on=today
            )
            for p in sorted(parts, key=lambda p: p["pay_by"]):
                PaymentPromise.objects.create(
                    company=company, customer=c, call=call, made_on=d["called_on"],
                    pay_by=p["pay_by"], amount=p["amount"],
                    bills=[b.strip() for b in p.get("bills", []) if b.strip()], by=request.user,
                )  # fmt: skip
        return Response(detail(company, c, today), status=201)


class DisputeView(APIView):
    """POST companies/<id>/collections/<ledger>/disputes/ {bill, reason, amount,
    notes}: the bill leaves the reminders until cleared."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int, ledger: int):
        _check(request, act=True)
        company = _company(request, pk)
        c = _customer(request, company, ledger)
        today = timezone.localdate()
        data = request.data
        key = str(data.get("bill") or "")
        found = agent.owed(company, today, customer=c.pk, keep_disputed=True)
        bill = next((b for o in found for b in o.bills if b.key == key and b.balance > 0), None)
        if bill is None:
            raise ValidationError({"bill": ["Pick an open bill of this customer."]})
        if BillDispute.objects.filter(bill_key=key, cleared_at__isnull=True).exists():
            raise ValidationError({"bill": ["This bill is already in dispute."]})
        reason = " ".join(str(data.get("reason") or "").split())[:80]
        if not reason:
            raise ValidationError({"reason": ["Give the reason."]})
        try:
            amount = Decimal(str(data.get("amount") or bill.balance))
        except Exception as exc:
            raise ValidationError({"amount": ["Give the amount in dispute."]}) from exc
        if amount <= 0 or amount > bill.balance:
            raise ValidationError(
                {"amount": ["Give an amount above 0 and not more than the bill's balance."]}
            )
        BillDispute.objects.create(
            company=company, customer=c, bill_key=key, bill_no=bill.bill_no, reason=reason,
            amount=amount, notes=str(data.get("notes") or "").strip(), by=request.user,
        )  # fmt: skip
        return Response(detail(company, c, today), status=201)


class ClearDisputeView(APIView):
    """POST companies/<id>/collections/<ledger>/disputes/<id>/clear/"""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int, ledger: int, dispute: int):
        _check(request, act=True)
        company = _company(request, pk)
        c = _customer(request, company, ledger)
        d = BillDispute.objects.filter(customer=c, pk=dispute, cleared_at__isnull=True).first()
        if d is None:
            raise NotFound("No such open dispute.")
        d.cleared_at, d.cleared_by = timezone.now(), request.user
        d.cleared_how = (str(request.data.get("how") or "").strip() or "Cleared by hand")[:120]
        d.save(update_fields=["cleared_at", "cleared_by", "cleared_how"])
        return Response(detail(company, c, timezone.localdate()))


class PauseView(APIView):
    """POST companies/<id>/collections/<ledger>/pause/ {until, reason}: no
    reminders until the date (none: until resumed). DELETE: resume now."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int, ledger: int):
        _check(request, act=True)
        company = _company(request, pk)
        c = _customer(request, company, ledger)
        today = timezone.localdate()
        until = request.data.get("until") or None
        if until:
            try:
                until = datetime.date.fromisoformat(str(until))
            except ValueError as exc:
                raise ValidationError({"until": ["Give the date as YYYY-MM-DD."]}) from exc
            if until < today:
                raise ValidationError({"until": ["Pick today or a later day."]})
        reason = " ".join(str(request.data.get("reason") or "").split())[:200]
        if not reason:
            raise ValidationError({"reason": ["Give the reason."]})
        CollectionPause.objects.filter(customer=c, ended_at__isnull=True).update(
            ended_at=timezone.now(), ended_by=request.user
        )
        CollectionPause.objects.create(
            company=company, customer=c, until=until, reason=reason, by=request.user
        )
        return Response(detail(company, c, today), status=201)

    @tenant_atomic()
    def delete(self, request, pk: int, ledger: int):
        _check(request, act=True)
        company = _company(request, pk)
        c = _customer(request, company, ledger)
        CollectionPause.objects.filter(customer=c, ended_at__isnull=True).update(
            ended_at=timezone.now(), ended_by=request.user
        )
        return Response(detail(company, c, timezone.localdate()))


class EmailNowView(APIView):
    """POST companies/<id>/collections/<ledger>/email/: send the reminder now."""

    permission_classes = [Signed]

    def post(self, request, pk: int, ledger: int):
        _check(request, act=True)
        company = _company(request, pk)
        c = _customer(request, company, ledger)
        today = timezone.localdate()
        row = agent.send_now(company, c, request.user, today)
        out = detail(company, c, today)
        return Response({**out, "sent_to": row.sent_to})


class HoldView(APIView):
    """POST companies/<id>/collections/<ledger>/hold/ {action: hold | not_now | lift}:
    the Owner's answer to "Put <name> on hold?", or lifting a hold made here."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int, ledger: int):
        if not request.user.is_owner:
            raise PermissionDenied("Only the Owner puts a customer on hold or lifts it.")
        company = _company(request, pk)
        c = _customer(request, company, ledger)
        if not c.party_id:
            raise ValidationError({"detail": "This ledger has no party to hold."})
        action = request.data.get("action")
        if action == "hold":
            collection_hold.hold(c, request.user)
        elif action == "not_now":
            collection_hold.not_now(c, request.user)
        elif action == "lift":
            if not collection_hold.lift(c, request.user):
                raise ValidationError(
                    {
                        "detail": "This customer is not on hold for payments. A hold until its "
                        "details are verified is lifted in Party Verification."
                    }
                )
        else:
            raise ValidationError({"action": ["Give hold, not_now or lift."]})
        return Response(detail(company, c, timezone.localdate()))
