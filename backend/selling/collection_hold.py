"""Suggest Hold (Sidharth, 2026-12-19, preview collection-agent/3): when a
customer's bill is `hold_after_days` past due, the Owner gets a bell "Put <name>
on hold?" that opens the customer on the Collections screen, with "Hold" and
"Not Now". The agent only suggests; a person decides.

"Hold" uses the same On Hold as Party Verification (core/holds.py): new sales
orders, delivery notes and invoices for the party can be saved as drafts but
not submitted; receipts go on. It is marked held "for payment", so the entry
screens say why, and "Lift Hold" (Owner) puts the party back where its
verification stood. "Not Now" asks again after NOT_NOW_DAYS if still unpaid.
An open suggestion ends by itself once no bill is that late."""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.utils import timezone

from core.models import Company, Ledger, PartyVerification
from core.notifications import notify, people_with_roles
from core.party_verification import note, row_for
from selling.models import CollectionSchedule, HoldSuggestion

PV = PartyVerification
NOT_NOW_DAYS = 30  # after "Not Now", ask again this many days later if still unpaid
FOR_PAYMENT = "payment"


def _rs(v: Decimal) -> str:
    from selling.collection_agent import money

    return money(v)


def is_held(c: Ledger) -> PV | None:
    if not c.party_id:
        return None
    return PV.objects.filter(party_id=c.party_id, status=PV.ON_HOLD).first()


def suggest(company: Company, today: datetime.date, schedule: CollectionSchedule) -> int:
    """Make the day's suggestions for one company and end those no longer needed;
    the number of new ones."""
    from selling.collections import rows

    late = {r["id"]: r for r in rows(company, today) if r["late"] >= schedule.hold_after_days}
    open_ = {
        s.customer_id: s for s in HoldSuggestion.objects.filter(company=company, status="open")
    }
    for cid, s in open_.items():
        if cid not in late or not schedule.suggest_hold:
            s.status, s.decided_at = HoldSuggestion.CLEARED, timezone.now()
            s.save(update_fields=["status", "decided_at"])
    if not schedule.suggest_hold:
        return 0
    recent = set(
        HoldSuggestion.objects.filter(
            company=company,
            status=HoldSuggestion.NOT_NOW,
            made_on__gt=today - datetime.timedelta(days=NOT_NOW_DAYS),
        ).values_list("customer_id", flat=True)
    )
    ledgers = Ledger.objects.filter(pk__in=list(late)).select_related("party")
    held = set(
        PV.objects.filter(
            party_id__in=[c.party_id for c in ledgers if c.party_id], status=PV.ON_HOLD
        ).values_list("party_id", flat=True)
    )
    owners = None
    made = 0
    for c in ledgers:
        if c.pk in open_ or c.pk in recent or c.party_id in held or not c.party_id:
            continue
        r = late[c.pk]
        overdue = Decimal(r["overdue"])
        HoldSuggestion.objects.create(
            company=company, customer=c, made_on=today, late=r["late"], overdue=overdue
        )
        if owners is None:
            owners = people_with_roles(company, "owner")
        notify(
            owners,
            company,
            f"Put {c.name} on hold?",
            f"A bill of {c.name} is {r['late']} days past due; Rs. {_rs(overdue)} is overdue."
            "\nOn Hold stops new sales orders and invoices for it. Open it to choose "
            '"Hold" or "Not Now".',
            f"#/companies/{company.pk}/collections?open={c.pk}",
        )
        made += 1
    return made


def run(today: datetime.date, schedule: CollectionSchedule) -> int:
    made = 0
    for company in Company.objects.order_by("id"):
        if "sales" in company.modules:
            made += suggest(company, today, schedule)
    return made


def state(c: Ledger) -> dict:
    """For the customer's panel: an open suggestion, and any hold."""
    s = HoldSuggestion.objects.filter(customer=c, status=HoldSuggestion.OPEN).first()
    v = is_held(c)
    return {
        "suggestion": (
            {"id": s.id, "late": s.late, "overdue": str(s.overdue), "made_on": s.made_on}
            if s
            else None
        ),
        "on_hold": (
            {
                "for_payment": v.held_for == FOR_PAYMENT,
                "since": timezone.localtime(v.held_at).strftime("%d-%m-%Y") if v.held_at else "",
            }
            if v
            else None
        ),
    }


def hold(c: Ledger, user) -> None:
    v = row_for(c.party, lock=True)
    if v.status != PV.ON_HOLD:
        v.status_before_hold = v.status
        v.status, v.held_at, v.held_for = PV.ON_HOLD, timezone.now(), FOR_PAYMENT
        v.save(update_fields=["status", "status_before_hold", "held_at", "held_for"])
        note(c.party, user, f"On Hold for overdue payments ({c.company.name}).")
    HoldSuggestion.objects.filter(customer=c, status=HoldSuggestion.OPEN).update(
        status=HoldSuggestion.HELD, decided_by=user, decided_at=timezone.now()
    )


def not_now(c: Ledger, user) -> None:
    HoldSuggestion.objects.filter(customer=c, status=HoldSuggestion.OPEN).update(
        status=HoldSuggestion.NOT_NOW, decided_by=user, decided_at=timezone.now()
    )


def lift(c: Ledger, user) -> bool:
    """Lift a hold made for payment; False when the party is held for its details
    (that one is lifted in Party Verification)."""
    v = row_for(c.party, lock=True)
    if v.status != PV.ON_HOLD or v.held_for != FOR_PAYMENT:
        return False
    v.status = v.status_before_hold or PV.NOT_SENT
    if v.status == PV.ON_HOLD:
        v.status = PV.TO_CALL
    v.held_for = v.status_before_hold = ""
    v.held_at = None
    v.save(update_fields=["status", "held_for", "status_before_hold", "held_at"])
    note(c.party, user, f"Hold for overdue payments lifted ({c.company.name}).")
    return True
