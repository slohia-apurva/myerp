"""The salesman's morning list (Sidharth, 2026-12-19, preview collection-agent/3):
each working day from the schedule's `morning_hour`, every salesman with
customers to call or promises due today gets one mail per company (from that
company's mailbox) and a bell: "Please call" (the Call Today customers, with
contact, overdue and why), "Promised today", and what the agent mailed
yesterday. Customers with no salesman go to Accounts in the same way. Sent
whether or not the automatic customer mails are switched on, since the call
list stands on its own."""

from __future__ import annotations

import datetime
import html
from decimal import Decimal

from django.utils import timezone

from buying.payables import ZERO
from core import mail
from core.models import Company, Ledger, SalesPerson
from core.notifications import notify, people_with_roles
from selling.collection_agent import contacts, money
from selling.models import CollectionMail, CollectionSchedule, PaymentPromise


def due(schedule: CollectionSchedule, now=None) -> bool:
    now = timezone.localtime(now)
    if not schedule.morning_list or now.hour < schedule.morning_hour:
        return False
    if schedule.skip_sundays and now.weekday() == 6:
        return False
    return schedule.last_morning_on != now.date()


def _contact(c: Ledger) -> str:
    people = contacts(c)
    if not people:
        return "no contact with an email"
    p = people[0]
    return " · ".join(x for x in (p.name, p.phone) if x)


def lists(company: Company, today: datetime.date) -> dict[int | None, dict]:
    """Per salesman (None = customers with none): calls, promises due today and
    yesterday's agent mails."""
    from selling.collections import rows

    out: dict[int | None, dict] = {}

    def of(sid):
        return out.setdefault(sid, {"calls": [], "promised": [], "mailed": 0, "mailed_due": ZERO})

    all_rows = rows(company, today)
    ledgers = {
        c.pk: c
        for c in Ledger.objects.filter(pk__in=[r["id"] for r in all_rows]).prefetch_related(
            "party__contacts"
        )
    }
    for r in all_rows:
        if r["status"] != "call":
            continue
        c = ledgers[r["id"]]
        of(c.salesman_id)["calls"].append(
            {
                "name": r["name"],
                "contact": _contact(c),
                "overdue": Decimal(r["overdue"]),
                "why": "; ".join(f"{x['label']} ({x['note']})" for x in r["reasons"]),
            }
        )
    promised: dict[int, list] = {}
    for p in PaymentPromise.objects.filter(
        company=company, status=PaymentPromise.OPEN, pay_by=today
    ).select_related("customer"):
        promised.setdefault(p.customer_id, []).append(p)
    for ps in promised.values():
        c = ps[0].customer
        of(c.salesman_id)["promised"].append(
            {"name": c.name, "amount": sum((p.amount for p in ps), ZERO)}
        )
    yesterday = today - datetime.timedelta(days=1)
    for m in CollectionMail.objects.filter(
        company=company, automatic=True, failed="", sent_at__date=yesterday
    ).select_related("customer"):
        x = of(m.customer.salesman_id)
        x["mailed"] += 1
        x["mailed_due"] += m.amount
    return {k: v for k, v in out.items() if v["calls"] or v["promised"]}


def subject(x: dict) -> str:
    calls = len(x["calls"])
    promised = sum((p["amount"] for p in x["promised"]), ZERO)
    parts = [f"{calls} call{'s' if calls != 1 else ''}"]
    if x["promised"]:
        parts.append(f"Rs. {money(promised)} promised today")
    return "Collections today: " + ", ".join(parts)


def bodies(company: Company, name: str, x: dict) -> tuple[str, str]:
    link = f"#/companies/{company.pk}/collections"
    text = [f"Dear {name},", ""]
    rows = []
    if x["calls"]:
        text.append("Please call:")
        for c in x["calls"]:
            text.append(
                f"- {c['name']} ({c['contact']}): Rs. {money(c['overdue'])} overdue. {c['why']}"
            )
            rows.append(
                f"<tr><td>{html.escape(c['name'])}<br><span style='color:#666;font-size:12px'>"
                f"{html.escape(c['contact'])}</span></td><td style='text-align:right'>"
                f"{money(c['overdue'])}</td><td>{html.escape(c['why'])}</td></tr>"
            )
        text.append("")
    prom = []
    if x["promised"]:
        text.append("Promised today:")
        for p in x["promised"]:
            text.append(f"- {p['name']}: Rs. {money(p['amount'])}")
            prom.append(
                f"<tr><td>{html.escape(p['name'])}</td>"
                f"<td style='text-align:right'>{money(p['amount'])}</td></tr>"
            )
        text.append("")
    if x["mailed"]:
        text.append(
            f"Mailed by the agent yesterday: {x['mailed']} customer(s), "
            f"Rs. {money(x['mailed_due'])} overdue."
        )
    text.append(f"Open Collections in MyERP: {link}")
    text.append(f"\n{company.name}")
    th = "style='text-align:left;border-bottom:1px solid #ccc;padding:3px 8px'"
    td = "style='padding:3px 8px'"
    parts = [f"<p>Dear {html.escape(name)},</p>"]
    if rows:
        parts.append(
            f"<p><b>Please call</b></p><table style='border-collapse:collapse;font-size:13px'>"
            f"<tr><th {th}>Customer</th><th {th}>Overdue Rs.</th><th {th}>Why</th></tr>"
            + "".join(rows).replace("<td", f"<td {td}")
            + "</table>"
        )
    if prom:
        parts.append(
            "<p><b>Promised today</b></p><table style='border-collapse:collapse;font-size:13px'>"
            + "".join(prom).replace("<td", f"<td {td}")
            + "</table>"
        )
    if x["mailed"]:
        parts.append(
            f"<p><b>Mailed by the agent yesterday:</b> {x['mailed']} customer(s), "
            f"Rs. {money(x['mailed_due'])} overdue.</p>"
        )
    parts.append(f"<p>Open Collections in MyERP ({html.escape(link)}).</p>")
    return "\n".join(text), "".join(parts)


def run(now=None) -> tuple[int, int]:
    """Send the day's lists; (mails sent, lists not mailed)."""
    today = timezone.localtime(now).date()
    schedule = CollectionSchedule.objects.order_by("id").first()
    if schedule is not None:
        CollectionSchedule.objects.filter(pk=schedule.pk).update(last_morning_on=today)
    sent = missed = 0
    for company in Company.objects.order_by("id"):
        if "sales" not in company.modules:
            continue
        found = lists(company, today)
        people = {p.pk: p for p in SalesPerson.objects.filter(pk__in=[k for k in found if k])}
        for sid, x in found.items():
            p = people.get(sid) if sid else None
            if p is not None:
                users = [p.user] if p.user_id else []
                to = [p.email or (p.user.email if p.user_id else "")]
                name = p.name
            else:
                users = people_with_roles(company, "accountant")
                to = [u.email for u in users]
                name = "Accounts"
            to = [e for e in to if e]
            title = subject(x)
            lines = [f"Call {c['name']}: {c['why']}" for c in x["calls"][:5]]
            if len(x["calls"]) > 5:
                lines.append(f"and {len(x['calls']) - 5} more")
            lines += [
                f"Promised today: {q['name']}, Rs. {money(q['amount'])}" for q in x["promised"]
            ]
            notify(users, company, title, "\n".join(lines), f"#/companies/{company.pk}/collections")
            if not to:
                missed += 1
                continue
            text, body = bodies(company, name, x)
            try:
                mail.send(company, to=to, subject=title, text=text, html=body)
            except Exception:  # no mailbox, or refused: the bell still went
                missed += 1
            else:
                sent += 1
    return sent, missed
