"""The Collection Agent's automatic mails to customers with money due (Sidharth,
2026-12-19, previews collection-agent/1-3).

The group's CollectionSchedule lists steps counted from the due date of each
customer's oldest unpaid bill ("3 days before", "10 days after", …), then a mail
every `repeat_days`, up to `repeat_max` more. Once a day, from `send_hour`, the
hourly scheduler (tenancy run_scheduled) looks at every company's Accounts
Receivable (selling/receivables.py) and sends each customer the latest step that
has fallen due and has not gone yet for that oldest bill. A customer gets at
most one mail a day, listing all its bills due by then (never one mail per
bill), less any advance it has with us. When the oldest bill is paid the steps
count again from the next one.

Left out: customers owing less than `min_due` after advances, customers whose
ledger is ticked "No Automatic Collection Mails", customers paused on the
Collections screen, customers with a promise to pay not yet due, and bills in
dispute (selling/collections.py). The mail uses the step's mail
template (else the default "Payment Reminder to Customer" one), goes from the
company's mailbox to the customer's accounts contacts, with a copy to its
salesman, and attaches the Outstanding Bills PDF when the template says so.
When it cannot go (no mailbox, no address) the salesman (else Accounts) is told
once by a bell notice, and it is tried again the next day."""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from django.utils import timezone

from buying.auto_reminders import plan
from buying.payables import ZERO, Bill, dmy
from buying.payables import money as _plain_money
from core import mail, payment
from core.mail_templates import fill, templates_for
from core.models import Company, Ledger, MailTemplate
from core.notifications import notify, people_with_roles
from core.printout import indian
from selling import receivables
from selling.models import (
    BillDispute,
    CollectionMail,
    CollectionPause,
    CollectionSchedule,
    CollectionStep,
    CreditNote,
    PaymentPromise,
    Receipt,
)

# The steps a new schedule starts with (preview collection-agent/3): days, before
# the due date?, template name.
DEFAULT_STEPS = [
    (3, True, "Payment Due Soon"),
    (3, False, "Payment Reminder"),
    (10, False, "Payment Reminder 2nd"),
    (20, False, "Payment Reminder 3rd"),
    (30, False, "Payment Reminder Final"),
]
DEFAULT_REPEAT = "Payment Reminder Final"


def money(v: Decimal) -> str:
    """1,23,456.00, as amounts are written in India."""
    return indian(_plain_money(v))


def current() -> CollectionSchedule:
    """The group's schedule; made with the standard steps the first time."""
    s = CollectionSchedule.objects.order_by("pk").first()
    if s is not None:
        return s
    names = {t.name: t for t in MailTemplate.objects.filter(used_for=MailTemplate.PAYMENT_REMINDER)}
    s = CollectionSchedule.objects.create(repeat_template=names.get(DEFAULT_REPEAT))
    for n, (days, before, name) in enumerate(DEFAULT_STEPS, 1):
        CollectionStep.objects.create(
            schedule=s, position=n, days=days, before=before, template=names.get(name)
        )
    return s


def due(schedule: CollectionSchedule, now=None) -> bool:
    now = timezone.localtime(now)
    if not schedule.is_on or now.hour < schedule.send_hour:
        return False
    return schedule.last_run_on != now.date()


# --- what each customer owes ---------------------------------------------------


@dataclass
class Owed:
    """One customer's position on a day, as the agent sees it."""

    customer: Ledger
    bills: list[Bill] = field(default_factory=list)
    advance: Decimal = ZERO  # On Account money and overpaid bills (minus)
    anchor: date | None = None  # due date of the oldest unpaid part

    def lines(self, upto: date) -> list[dict]:
        """The bills with something due by `upto`, oldest first."""
        out = []
        for b in sorted(self.bills, key=lambda b: (b.due_date or b.bill_date, b.bill_no)):
            if b.balance <= 0:
                continue
            amount = sum((a for d, a in b.open_parts if d <= upto), ZERO)
            if amount <= 0:
                continue
            out.append(
                {
                    "no": b.bill_no,
                    "date": dmy(b.bill_date),
                    "due": dmy(b.due_date),
                    "late": b.late,
                    "amount": str(amount),
                    "currency": b.currency,
                    "fc": str(b.fc_balance) if b.fc_balance is not None else "",
                }
            )
        return out

    def due_by(self, upto: date) -> Decimal:
        return sum((Decimal(x["amount"]) for x in self.lines(upto)), ZERO)


def disputed_keys(company: Company) -> set[str]:
    return set(
        BillDispute.objects.filter(company=company, cleared_at__isnull=True).values_list(
            "bill_key", flat=True
        )
    )


def owed(
    company: Company, today: date, customer: int | None = None, keep_disputed: bool = False
) -> list[Owed]:
    """Every customer of the company with a bill still to be paid. Bills in
    dispute are left out unless `keep_disputed`."""
    a = receivables.Asked(
        as_on=today,
        by_bill=False,
        branch=None,
        salesman=None,
        customer=customer,
        overdue=False,
        over_limit=False,
    )
    by: dict[int, Owed] = {}
    skip = set() if keep_disputed else disputed_keys(company)
    for b in receivables.open_bills(company, a):
        if b.key in skip:
            continue
        o = by.get(b.supplier.pk)
        if o is None:
            o = by[b.supplier.pk] = Owed(customer=b.supplier)
        o.bills.append(b)
        if b.balance < 0:
            o.advance += b.balance
            continue
        for d, amt in b.open_parts:
            if amt > 0 and (o.anchor is None or d < o.anchor):
                o.anchor = d
    return [o for o in by.values() if o.anchor is not None]


def next_step(o: Owed, today: date, schedule, steps) -> dict | None:
    """The step that has fallen due for this customer and not gone yet, or None.
    Only the latest one: when the schedule is switched on late, or a step was
    missed, the customer gets one mail, not a pile of them."""
    fallen = [x for x in plan(o.anchor, schedule, steps) if x["on"] <= today]
    if not fallen:
        return None
    step = fallen[-1]
    gone = CollectionMail.objects.filter(
        customer=o.customer, automatic=True, anchor=o.anchor, step=step["step"], failed=""
    ).exists()
    return None if gone else step


# --- the mail -----------------------------------------------------------------


def contacts(ledger: Ledger) -> list:
    """The customer's people with an email, accounts people first: a reminder
    is for whoever pays the bills."""
    if not ledger.party_id:
        return []
    people = list(ledger.party.contacts.exclude(email="").order_by("-is_primary", "name"))
    return sorted(people, key=lambda c: "accounts" not in (c.kinds or []))


def recipients(ledger: Ledger) -> tuple[list[str], str]:
    """(to, greeting): every accounts contact, else the first contact."""
    people = contacts(ledger)
    accounts = [c for c in people if "accounts" in (c.kinds or [])]
    chosen = accounts or people[:1]
    to: list[str] = []
    for c in chosen:
        if c.email.lower() not in {e.lower() for e in to}:
            to.append(c.email)
    return to, (chosen[0].name if chosen else "") or "Sir/Madam"


def salesman_email(ledger: Ledger) -> str:
    p = ledger.salesman if ledger.salesman_id else None
    if p is None:
        return ""
    return p.email or (p.user.email if p.user_id else "")


def template_for(t: MailTemplate | None) -> MailTemplate | None:
    if t is not None and t.is_active and t.used_for == MailTemplate.PAYMENT_REMINDER:
        return t
    found = templates_for(MailTemplate.PAYMENT_REMINDER)
    return found[0] if found else None


def values(company: Company, o: Owed, lines: list[dict], greeting: str, today: date) -> dict:
    total = sum((Decimal(x["amount"]) for x in lines), ZERO)
    late = max((x["late"] for x in lines), default=0)
    c = o.customer
    return {
        "Customer": c.name,
        "Customer No": c.party.customer_number if c.party_id else "",
        "Contact Name": greeting,
        "Amount Due": money(total),
        "Oldest Due Date": lines[0]["due"] if lines else dmy(o.anchor),
        "Days Late": str(late),
        "Our Company": company.name,
        "Salesman": c.salesman.name if c.salesman_id else "",
    }


def _amount(x: dict) -> str:
    if x["currency"] != "INR" and x["fc"]:
        return f"{money(Decimal(x['amount']))} ({x['currency']} {x['fc']})"
    return money(Decimal(x["amount"]))


def bodies(company: Company, greeting: str, w: dict, lines: list[dict], advance: Decimal):
    """The mail as plain text and as HTML, with the bills in a grid, what is
    due in all, and where to pay."""
    total = sum((Decimal(x["amount"]) for x in lines), ZERO)
    pay = payment.details(company)
    pay_rows = [(k, v) for k, v in (pay or {}).get("rows", []) if v] if pay else []
    signature = f"Accounts Department\n{company.name}"

    rows = [f"  {'Invoice':<20}  {'Date':<10}  {'Due':<10}  {'Days Late':>9}  {'Due Now':>16}"]
    for x in lines:
        late = str(x["late"]) if x["late"] else "-"
        rows.append(
            f"  {x['no']:<20}  {x['date']:<10}  {x['due']:<10}  {late:>9}  {_amount(x):>16}"
        )
    rows.append(f"  {'Total':<56}  {money(total):>16}")
    if advance:
        rows.append(f"  {'Less your advance with us':<56}  {money(advance):>16}")
        rows.append(f"  {'To pay':<56}  {money(total + advance):>16}")
    pay_text = ""
    if pay_rows:
        pay_text = "\n\nPlease pay to:\n" + "\n".join(f"  {k}: {v}" for k, v in pay_rows)
    text = (
        f"Dear {greeting},\n\n{w['opening']}\n\n"
        + "\n".join(rows)
        + pay_text
        + "\nPlease quote the invoice numbers, and send Form 16A for any TDS deducted."
        + (f"\n\n{w['closing']}" if w["closing"] else "")
        + f"\n\nRegards,\n{signature}\n"
    )

    e = html.escape
    th = 'style="background:#155c39;color:#fff;text-align:left;padding:6px 10px;font-size:13px"'
    thr = th.replace("text-align:left", "text-align:right")
    td = 'style="padding:6px 10px;border-bottom:1px solid #dfe7e2;font-size:13px"'
    tdr = td.replace('style="', 'style="text-align:right;white-space:nowrap;')
    red = 'style="color:#b42318"'

    def late(x: dict) -> str:
        return f"<b {red}>{x['late']}</b>" if x["late"] else ""

    grid = (
        '<table cellspacing="0" style="border-collapse:collapse;'
        'border:1px solid #cbd2d9;margin:8px 0 14px">'
        f"<tr><th {th}>Invoice</th><th {th}>Date</th><th {th}>Due</th>"
        f"<th {thr}>Days Late</th><th {thr}>Due Now</th></tr>"
        + "".join(
            f"<tr><td {td}>{e(x['no'])}</td><td {td}>{e(x['date'])}</td><td {td}>{e(x['due'])}</td>"
            f"<td {tdr}>{late(x)}</td><td {tdr}>{e(_amount(x))}</td></tr>"
            for x in lines
        )
        + f"<tr><td {td} colspan=4><b>Total</b></td><td {tdr}><b>{money(total)}</b></td></tr>"
        + (
            f"<tr><td {td} colspan=4>Less your advance with us</td>"
            f"<td {tdr}>{money(advance)}</td></tr>"
            f"<tr><td {td} colspan=4><b>To pay</b></td>"
            f"<td {tdr}><b>{money(total + advance)}</b></td></tr>"
            if advance
            else ""
        )
        + "</table>"
    )
    para = '<p style="margin:0 0 10px">{}</p>'

    def paras(t: str) -> str:
        return "".join(
            para.format(e(p).replace("\n", "<br>")) for p in t.split("\n\n") if p.strip()
        )

    pay_html = ""
    if pay_rows:
        pay_html = para.format(
            "Please pay to: "
            + " · ".join(f"{e(k)} <b>{e(v)}</b>" for k, v in pay_rows)
            + ". Please quote the invoice numbers, and send Form 16A for any TDS deducted."
        )
    else:
        pay_html = para.format(
            "Please quote the invoice numbers, and send Form 16A for any TDS deducted."
        )
    body = (
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#1f2933">'
        + para.format(f"Dear {e(greeting)},")
        + paras(w["opening"])
        + grid
        + pay_html
        + paras(w["closing"])
        + para.format(f"Regards,<br>{e(signature).replace(chr(10), '<br>')}")
        + "</div>"
    )
    return text, body


def _statement(company: Company, ledger: Ledger, today: date):
    from selling.receivables_pdf import customer_file

    return customer_file(company, ledger, {"as_on": today.isoformat()})


def send_one(
    company: Company, o: Owed, step: dict, schedule: CollectionSchedule, today: date, by=None
) -> CollectionMail | None:
    """Mail the customer its bills for `step`; a row says what happened. None
    when there is nothing worth asking for."""
    upto = max(today, o.anchor)
    lines = o.lines(upto)
    due_now = sum((Decimal(x["amount"]) for x in lines), ZERO)
    if not lines or due_now + o.advance < max(schedule.min_due, Decimal("0.01")):
        return None
    to, greeting = recipients(o.customer)
    t = template_for(step["template"])
    cc = []
    boss = salesman_email(o.customer)
    if schedule.copy_salesman and boss and boss.lower() not in {x.lower() for x in to}:
        cc.append(boss)
    row = CollectionMail(
        company=company, customer=o.customer, automatic=by is None, step=step["step"], by=by,
        anchor=o.anchor, template_name=t.name if t else "", sent_to=to, copy_to=cc,
        bills=lines, amount=due_now + o.advance,
    )  # fmt: skip
    failed = ""
    if not to:
        failed = "the customer has no contact with an email address"
    elif t is None:
        failed = "there is no active payment reminder mail template"
    else:
        w = {
            k: fill(getattr(t, k), values(company, o, lines, greeting, today))
            for k in ("subject", "opening", "closing")
        }
        row.subject = w["subject"][:200]
        text, body = bodies(company, greeting, w, lines, o.advance)
        try:
            mail.send(
                company, to=to, cc=cc, subject=w["subject"], text=text, html=body,
                reply_to=[boss] if boss else [],
                files=[_statement(company, o.customer, today)] if t.attach else [],
            )  # fmt: skip
        except mail.NotSetUp:
            failed = "the company's mail account is not set up"
        except Exception as exc:  # the mail server refused: say why, try tomorrow
            failed = f"the mail server refused it ({exc})"
    if failed:
        row.failed = failed[:200]
        told = (
            CollectionMail.objects.filter(
                customer=o.customer, automatic=True, anchor=o.anchor, step=step["step"]
            )
            .exclude(failed="")
            .exists()
        )
        row.save()
        if not told and by is None:
            p = o.customer.salesman if o.customer.salesman_id else None
            users = [p.user] if p is not None and p.user_id else []
            users = users or people_with_roles(company, "accountant", "owner")
            notify(
                users,
                company,
                f"Payment reminder not sent: {o.customer.name}",
                f"The {step['label']} to {o.customer.name} for {money(due_now)} due could "
                f"not go: {failed}.\nIt will be tried again tomorrow.",
                f"#/companies/{company.pk}/collections?open={o.customer.pk}",
            )
        return row
    row.save()
    return row


def preview(company: Company, today: date, schedule=None) -> list[dict]:
    """What the agent would send for this company today, without sending."""
    schedule = schedule or current()
    steps = list(schedule.steps.select_related("template"))
    sent_today = _sent_today(today) | waiting(today)
    out = []
    for o in owed(company, today):
        if o.customer.no_auto_reminders or o.customer.pk in sent_today:
            continue
        step = next_step(o, today, schedule, steps)
        if step is None:
            continue
        lines = o.lines(max(today, o.anchor))
        due_now = sum((Decimal(x["amount"]) for x in lines), ZERO)
        if not lines or due_now + o.advance < max(schedule.min_due, Decimal("0.01")):
            continue
        to, _ = recipients(o.customer)
        t = template_for(step["template"])
        out.append(
            {
                "customer": o.customer.pk,
                "name": o.customer.name,
                "step": step["label"],
                "template": t.name if t else "",
                "oldest_due": dmy(o.anchor),
                "late": max(0, (today - o.anchor).days),
                "bills": len(lines),
                "amount": str(due_now + o.advance),
                "to": to,
            }
        )
    out.sort(key=lambda x: (-x["late"], x["name"].lower()))
    return out


def waiting(today: date) -> set[int]:
    """Customers the agent does not mail today: paused, or with a promise to pay
    whose date has not passed."""
    from django.db.models import Q

    paused = CollectionPause.objects.filter(ended_at__isnull=True).filter(
        Q(until__isnull=True) | Q(until__gte=today)
    )
    promised = PaymentPromise.objects.filter(status=PaymentPromise.OPEN, pay_by__gte=today)
    return set(paused.values_list("customer_id", flat=True)) | set(
        promised.values_list("customer_id", flat=True)
    )


def _sent_today(today: date) -> set[int]:
    return set(
        CollectionMail.objects.filter(sent_at__date=today, failed="").values_list(
            "customer_id", flat=True
        )
    )


def run(now=None) -> tuple[int, int]:
    """Send today's collection mails for this tenant. (sent, failed)."""
    now = timezone.localtime(now)
    today = now.date()
    schedule = current()
    CollectionSchedule.objects.filter(pk=schedule.pk).update(last_run_on=today)
    if schedule.skip_sundays and today.weekday() == 6:
        return 0, 0
    steps = list(schedule.steps.select_related("template"))
    if not steps:
        return 0, 0
    sent = failed = 0
    sent_today = _sent_today(today) | waiting(today)
    for company in Company.objects.order_by("id"):
        if "sales" not in company.modules:
            continue
        for o in owed(company, today):
            if o.customer.no_auto_reminders or o.customer.pk in sent_today:
                continue
            step = next_step(o, today, schedule, steps)
            if step is None:
                continue
            row = send_one(company, o, step, schedule, today)
            if row is None:
                continue
            if row.failed:
                failed += 1
            else:
                sent += 1
                sent_today.add(o.customer.pk)
    return sent, failed


def example(schedule: CollectionSchedule, steps) -> dict:
    """The dates the steps give a bill due on 15-12-2026, for the screen."""
    d = date(2026, 12, 15)
    return {
        "due": dmy(d),
        "dates": [{"on": dmy(x["on"]), "label": x["label"]} for x in plan(d, schedule, steps)],
    }


# --- by hand ("Email Now") -----------------------------------------------------


def send_now(company: Company, customer: Ledger, user, today: date) -> CollectionMail:
    """Mail the customer its bills due today, now, with the template the
    schedule would use next (else the default). It does not use up a step."""
    from rest_framework.exceptions import ValidationError

    schedule = current()
    steps = list(schedule.steps.select_related("template"))
    found = owed(company, today, customer=customer.pk)
    if not found:
        raise ValidationError({"detail": "Nothing is due from this customer."})
    o = found[0]
    fallen = [x for x in plan(o.anchor, schedule, steps) if x["on"] <= today]
    step = {
        "step": None,
        "template": fallen[-1]["template"] if fallen else None,
        "label": "payment reminder",
    }
    row = send_one(company, o, step, schedule, today, by=user)
    if row is None:
        raise ValidationError({"detail": "Nothing is due from this customer yet."})
    if row.failed:
        raise ValidationError({"detail": f"The mail could not go: {row.failed}."})
    return row


# --- the daily look at promises and disputes ---------------------------------


def received_since(customer_id: int, start: date, end: date) -> Decimal:
    """What came in from the customer between the two days: money, the TDS it
    deducted and advances it set off."""
    total = ZERO
    for money_in, tds, used in Receipt.objects.filter(
        customer_id=customer_id,
        status=Receipt.SUBMITTED,
        receipt_date__gte=start,
        receipt_date__lte=end,
    ).values_list("total", "tds_total", "advance_used"):
        total += money_in + tds + used
    return total


def check_promises(today: date) -> tuple[int, int]:
    """Mark promises whose date has passed Kept or Broken. A promise in parts
    counts what came in since it was made against the parts due so far. A
    broken one tells the salesman (else Accounts) by a bell. (kept, broken)."""
    kept = broken = 0
    due = (
        PaymentPromise.objects.filter(status=PaymentPromise.OPEN, pay_by__lt=today)
        .select_related("company", "customer__salesman__user")
        .order_by("pay_by", "id")
    )
    for p in due:
        siblings = PaymentPromise.objects.filter(
            customer=p.customer, made_on=p.made_on, call=p.call, pay_by__lte=p.pay_by
        ).exclude(status=PaymentPromise.REPLACED)
        need = sum((x.amount for x in siblings), ZERO)
        got = received_since(p.customer_id, p.made_on, p.pay_by)
        p.received = min(got, need)
        p.settled_on = today
        if got >= need:
            p.status = PaymentPromise.KEPT
            kept += 1
        else:
            p.status = PaymentPromise.BROKEN
            broken += 1
        p.save(update_fields=["status", "received", "settled_on"])
        if p.status == PaymentPromise.BROKEN:
            person = p.customer.salesman if p.customer.salesman_id else None
            users = [person.user] if person is not None and person.user_id else []
            users = users or people_with_roles(p.company, "accountant", "owner")
            notify(
                users,
                p.company,
                f"Promise broken: {p.customer.name}",
                f"{p.customer.name} promised Rs. {money(p.amount)} by {dmy(p.pay_by)}; "
                f"Rs. {money(got)} came in.\nPlease call them today.",
                f"#/companies/{p.company_id}/collections?open={p.customer_id}",
            )
    return kept, broken


def clear_disputes(company: Company, today: date) -> int:
    """End disputes the books have settled: a credit note against the bill, or
    nothing left owing on it."""
    disputes = list(BillDispute.objects.filter(company=company, cleared_at__isnull=True))
    if not disputes:
        return 0
    open_keys = {
        b.key for o in owed(company, today, keep_disputed=True) for b in o.bills if b.balance > 0
    }
    notes = {
        f"si-{inv}": (number, day)
        for inv, number, day in CreditNote.objects.filter(
            company=company,
            status=CreditNote.SUBMITTED,
            invoice_id__in=[int(d.bill_key[3:]) for d in disputes if d.bill_key.startswith("si-")],
        ).values_list("invoice_id", "number", "note_date")
    }
    ended = 0
    now = timezone.now()
    for d in disputes:
        how = ""
        note = notes.get(d.bill_key)
        if note and note[1] >= timezone.localtime(d.at).date():
            how = f"Credit Note {note[0]}"
        elif d.bill_key not in open_keys:
            how = "Bill settled"
        if how:
            d.cleared_at, d.cleared_how = now, how
            d.save(update_fields=["cleared_at", "cleared_how"])
            ended += 1
    return ended


def check_due(schedule: CollectionSchedule, now=None) -> bool:
    now = timezone.localtime(now)
    # Before the salesmen's morning lists too, so a promise broken yesterday is on them.
    hour = (
        min(schedule.send_hour, schedule.morning_hour)
        if schedule.morning_list
        else schedule.send_hour
    )
    return now.hour >= hour and schedule.last_check_on != now.date()


def daily_check(now=None) -> tuple[int, int]:
    """Once a day, whether the mails are on or not: promises, disputes and the
    Owner's hold suggestions."""
    today = timezone.localtime(now).date()
    schedule = current()
    CollectionSchedule.objects.filter(pk=schedule.pk).update(last_check_on=today)
    kept, broken = check_promises(today)
    for company in Company.objects.order_by("id"):
        if "sales" in company.modules:
            clear_disputes(company, today)
    from selling import collection_hold

    collection_hold.run(today, schedule)
    return kept, broken
