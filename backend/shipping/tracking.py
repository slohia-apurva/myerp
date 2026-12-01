"""Shipments on sales invoices, and their daily tracking (Sidharth, 2026-12-01,
previews mockups/shipment-tracking/1-2).

The separate Shipments screen is gone: despatch types the docket (LR / Docket
No), the transporter, the dispatch date and the freight on the Sales Invoice
("Transport and Shipment", "Update Shipment" after Submit). `sync` keeps one
`Shipment` per docket behind it, linked to the invoices that went on it, so the
tracking (statuses, events, alerts) has one home.

Once a day from 7 am (tenancy run_scheduled) and on "Refresh Tracking Now",
`refresh` asks each transporter that is connected for its open shipments: its
central carrier has an API (`Carrier.integration`), a connector is registered
here for it and the company has saved its login on the transporter. No
transporter is connected yet (Sidharth, 2026-12-01: "We shall connect later");
a connector is one function added with `@connector("<carrier name>")`, which
gets the account and its open shipments and returns their events. Without one,
a person types the status ("Add Status").
"""

from __future__ import annotations

import datetime
import logging
import re
from collections import defaultdict
from collections.abc import Callable
from decimal import Decimal

from django.utils import timezone

from shipping.models import (
    CLOSED,
    CourierAccount,
    Shipment,
    Status,
    TrackingEvent,
    TrackingRun,
)
from tenancy.models import Carrier

log = logging.getLogger(__name__)

# The daily round starts with the first scheduler hour from 7 am, India time.
DAILY_HOUR = 7

# A connector: (account, its open shipments) -> events, each a dict with
# "shipment" and TrackingEvent fields ("at", "status", "place", "carrier_code",
# "carrier_text", "received_by", "raw"), plus optional "expected_on" and
# "freight_amount" (the transporter's charge, where its API gives it).
Connector = Callable[[CourierAccount, list[Shipment]], list[dict]]
CONNECTORS: dict[str, Connector] = {}


def connector(carrier_name: str):
    """Register the tracking connector of a central carrier, by its name."""

    def add(fn: Connector) -> Connector:
        CONNECTORS[carrier_name.strip().lower()] = fn
        return fn

    return add


def carriers() -> dict[int, Carrier]:
    return {c.pk: c for c in Carrier.objects.all()}


def connector_of(account: CourierAccount, known: dict[int, Carrier]) -> Connector | None:
    """The connector that tracks this transporter's dockets, or None: its carrier
    has an API, MyERP has a connector for it and every login field is saved."""
    carrier = known.get(account.carrier_id)
    if carrier is None or carrier.integration == Carrier.NO_API:
        return None
    fn = CONNECTORS.get(carrier.name.strip().lower())
    if fn is None:
        return None
    saved = account.credentials or {}
    if any(not saved.get(f["key"]) for f in carrier.credential_fields or []):
        return None
    return fn


def tracking_link(s: Shipment, known: dict[int, Carrier]) -> str:
    carrier = known.get(s.carrier_id)
    if carrier and carrier.tracking_url and "{awb}" in carrier.tracking_url:
        return carrier.tracking_url.replace("{awb}", s.awb)
    return ""


# The shipment behind an invoice ---------------------------------------------------


def docket(lr_no: str) -> str:
    """The LR / docket number as a shipment keeps it: capitals, letters, digits
    and hyphens only."""
    return re.sub(r"[^A-Z0-9-]", "", (lr_no or "").upper())[:30]


def shipment_of(inv) -> Shipment | None:
    """The invoice's live shipment (prefetch `shipments` for a list)."""
    live = [s for s in inv.shipments.all() if not s.cancelled]
    return max(live, key=lambda s: s.pk) if live else None


def _booked_at(day: datetime.date) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time(0, 0)))


def _take_off(s: Shipment, inv) -> None:
    s.invoices.remove(inv)
    if not s.invoices.exists():
        s.cancelled = True
        s.cancel_reason = f"Docket taken off invoice {inv.number or 'draft'}"[:200]
        s.save(update_fields=["cancelled", "cancel_reason"])


def sync(inv, user=None) -> Shipment | None:
    """Make the invoice's shipment match its transporter and docket: a new
    docket gets a shipment ("Booked" on the dispatch date), a docket already on
    another live shipment of the same transporter joins it, and a docket
    changed or taken off leaves the old one (cancelled once no invoice is on
    it). A cancelled invoice keeps no shipment."""
    from selling.models import SalesInvoice

    current = shipment_of(inv)
    awb = docket(inv.lr_no)
    wanted = inv.status != SalesInvoice.CANCELLED and inv.transporter_id and awb
    if current and wanted and current.account_id == inv.transporter_id and current.awb == awb:
        _fill(current, inv)
        return current
    if current:
        _take_off(current, inv)
    if not wanted:
        return None
    account = inv.transporter
    same = {"carrier_id": account.carrier_id} if account.carrier_id else {"account": account}
    s = Shipment.objects.filter(**same, awb=awb, cancelled=False, company=inv.company).first()
    if s is None:
        s = Shipment(
            company=inv.company,
            account=account,
            carrier_id=account.carrier_id,
            awb=awb,
            created_by=user,
            booked_on=inv.dispatched_on or inv.lr_date or inv.invoice_date,
        )
        _fill(s, inv)
        s.invoices.add(inv)
        TrackingEvent.objects.create(
            shipment=s, at=_booked_at(s.booked_on), status=Status.BOOKED, by=user
        )
        s.refresh_status()
        return s
    s.invoices.add(inv)
    return s


def _fill(s: Shipment, inv) -> None:
    """What the shipment copies from its invoice."""
    ship = inv.ship_address or {}
    notes = list(inv.delivery_notes.all())
    s.branch_id = inv.branch_id
    s.party = inv.customer.party
    s.reference = (inv.number or "")[:60]
    s.ship_to_city = str(ship.get("city", ""))[:60]
    pin = str(ship.get("pincode", ""))
    s.ship_to_pincode = pin if pin.isdigit() and len(pin) == 6 else ""
    s.packages = sum((n.packages or 0) for n in notes) or 1
    weight = sum((n.gross_weight or Decimal("0") for n in notes), Decimal("0"))
    s.weight_kg = weight or None
    s.payment = Shipment.TO_PAY if inv.freight_terms == inv.TO_PAY else Shipment.PREPAID
    # The booking day follows the invoice's dispatch date until the transporter
    # has reported (its own "Booked" event, never edited, stays as it was).
    if not s.pk or not s.events.exclude(source=TrackingEvent.TYPED).exists():
        s.booked_on = inv.dispatched_on or inv.lr_date or inv.invoice_date
    s.save()


def out(
    s: Shipment | None, known: dict[int, Carrier] | None = None, events=False, inv=None
) -> dict | None:
    """What an invoice shows of its shipment."""
    if s is None:
        return None
    data = {
        "id": s.pk,
        "awb": s.awb,
        "status": s.status,
        "status_label": s.get_status_display(),
        "last_place": s.last_place,
        "last_event_at": s.last_event_at.isoformat() if s.last_event_at else None,
        "expected_on": s.expected_on,
        "delivered_at": s.delivered_at.isoformat() if s.delivered_at else None,
        "received_by": s.received_by,
        "checked_at": s.checked_at.isoformat() if s.checked_at else None,
        "alerts": s.alerts(),
    }
    if known is not None:
        data["tracking_link"] = tracking_link(s, known)
        data["connected"] = connector_of(s.account, known) is not None
        data["other_invoices"] = [
            i.number or "Draft" for i in s.invoices.all() if inv is None or i.pk != inv.pk
        ]
    if events:
        data["events"] = [
            {
                "id": e.pk,
                "at": e.at.isoformat(),
                "status": e.status,
                "status_label": e.get_status_display(),
                "place": e.place,
                "carrier_text": e.carrier_text,
                "received_by": e.received_by,
                "source": e.get_source_display(),
                "by": e.by.display_name if e.by else "",
            }
            for e in s.events.select_related("by").order_by("-at", "-id")
        ]
    return data


# The daily round ---------------------------------------------------------------------


def due(company, now=None) -> bool:
    """The day's round is due from 7 am, once a day, for a company with Sales."""
    if "sales" not in (company.modules or []):
        return False
    local = timezone.localtime(now or timezone.now())
    if local.hour < DAILY_HOUR:
        return False
    return not TrackingRun.objects.filter(
        company=company, scheduled=True, at__date=local.date()
    ).exists()


def refresh(company, now=None, user=None, scheduled=True) -> TrackingRun:
    """Ask every connected transporter about the company's open shipments that
    are on an invoice, record the new events and move each shipment's status."""
    now = now or timezone.now()
    known = carriers()
    rows = (
        Shipment.objects.filter(company=company, cancelled=False, invoices__isnull=False)
        .exclude(status__in=CLOSED)
        .select_related("account")
        .distinct()
    )
    by_account: dict[int, list[Shipment]] = defaultdict(list)
    for s in rows:
        by_account[s.account_id].append(s)
    run = TrackingRun(company=company, at=now, scheduled=scheduled, by=user)
    failed = []
    for shipments in by_account.values():
        account = shipments[0].account
        fn = connector_of(account, known)
        if fn is None:
            continue
        try:
            found = fn(account, shipments)
        except Exception:
            log.exception("Tracking failed: %s", account)
            failed.append(account.name)
            continue
        run.checked += len(shipments)
        run.added += _record(shipments, found, now)
    run.failed = ", ".join(failed)[:300]
    run.save()
    return run


EVENT_FIELDS = ("at", "status", "place", "carrier_code", "carrier_text", "received_by", "raw")


def _record(shipments: list[Shipment], found: list[dict], now) -> int:
    mine = {s.pk: s for s in shipments}
    added = 0
    touched: dict[int, Shipment] = {}
    for e in found:
        s = mine.get(getattr(e.get("shipment"), "pk", e.get("shipment")))
        if s is None:
            continue
        touched[s.pk] = s
        if e.get("expected_on"):
            s.expected_on = e["expected_on"]
        if e.get("freight_amount") is not None:
            for inv in s.invoices.filter(freight_amount__isnull=True):
                inv.freight_amount = e["freight_amount"]
                inv.save(update_fields=["freight_amount"])
        if not e.get("at") or not e.get("status"):
            continue
        fields = {k: e[k] for k in EVENT_FIELDS if k in e and e[k] is not None}
        status = fields["status"] if fields["status"] in Status.values else Status.UNKNOWN
        fields["status"] = status
        if s.events.filter(
            at=fields["at"], status=status, carrier_code=fields.get("carrier_code", "")
        ).exists():
            continue
        TrackingEvent.objects.create(shipment=s, source=TrackingEvent.PULLED, **fields)
        added += 1
    for s in shipments:
        s.checked_at = now
        s.save(update_fields=["checked_at", "expected_on"])
        if s.pk in touched:
            s.refresh_status()
    return added


def last_run(company) -> TrackingRun | None:
    return TrackingRun.objects.filter(company=company).first()
