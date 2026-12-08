"""Shipments on the Sales Invoice (Sidharth, 2026-12-01, previews
mockups/shipment-tracking/1-2): the docket, dispatch date and freight are
entered on the invoice ("Update Shipment"), a shipment behind it keeps the
tracking, the invoice list has despatch views and tracking columns, and the
daily round asks connected transporters for news (shipping/tracking.py)."""

import datetime
from decimal import Decimal

import pytest
from django.utils import timezone

from shipping import tracking
from shipping.models import CourierAccount, Shipment, Status, TrackingEvent, TrackingRun
from tenancy.context import use_tenant
from tenancy.models import Carrier
from tests.test_delivery_notes import books, picked_list  # noqa: F401
from tests.test_sales_invoices import sales_ledger, sent_note
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

GSTIN = "27AAACD1234A1Z5"


def transporter(w, name="Delhivery B2B", carrier="Delhivery", **more):
    with use_tenant(w["tenant"]):
        c = Carrier.objects.filter(name=carrier).first() if carrier else None
        return CourierAccount.objects.create(
            company_id=w["company"],
            name=name,
            carrier_id=c.pk if c else None,
            gstin=GSTIN,
            **more,
        ).pk


def submitted(client, w):
    with use_tenant(w["tenant"]):
        from core.models import Ledger

        if not Ledger.objects.filter(company_id=w["company"], name="Sales Tea").exists():
            sales_ledger(w)
    note = sent_note(client, w)
    inv = call(client, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    done = call(client, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    return done.json()


def update(client, inv, **more):
    data = {
        "transporter": inv["transporter"],
        "mode": "road",
        "vehicle_no": inv["vehicle_no"],
        "lr_no": inv["lr_no"],
        **more,
    }
    return call(client, "post", f"sales-invoices/{inv['id']}/transport/", data)


def test_shipment_details_go_on_the_invoice_and_make_its_shipment(seller, books):  # noqa: F811
    w = books
    inv = submitted(seller, w)
    assert inv["shipment"] is None and inv["freight_amount"] is None
    acct = transporter(w)
    today = timezone.localdate()
    res = update(
        seller,
        inv,
        transporter=acct,
        lr_no="88123 45670012",
        dispatched_on=str(today),
        freight_terms="to_pay",
        freight_amount="1450.50",
    )
    assert res.status_code == 200, res.json()
    got = res.json()
    assert got["dispatched_on"] == str(today)
    assert (got["freight_terms_label"], got["freight_amount"]) == ("To Pay", "1450.50")
    ship = got["shipment"]
    assert ship["awb"] == "8812345670012" and ship["status"] == "booked"
    assert ship["connected"] is False and ship["other_invoices"] == []
    assert [e["status"] for e in ship["events"]] == ["booked"]
    assert "8812345670012" in ship["tracking_link"] or ship["tracking_link"] == ""
    with use_tenant(w["tenant"]):
        s = Shipment.objects.get(pk=ship["id"])
        assert s.reference == inv["number"] and s.payment == Shipment.TO_PAY
        assert s.booked_on == today and s.party_id is not None
    # Saved again unchanged: still the one shipment.
    again = update(seller, got, transporter=acct, dispatched_on=str(today))
    assert again.json()["shipment"]["id"] == ship["id"]


def test_a_changed_or_removed_docket_leaves_its_old_shipment(seller, books):  # noqa: F811
    w = books
    inv = submitted(seller, w)
    acct = transporter(w)
    first = update(seller, inv, transporter=acct, lr_no="1111111111").json()
    second = update(seller, first, transporter=acct, lr_no="2222222222").json()
    assert second["shipment"]["awb"] == "2222222222"
    with use_tenant(w["tenant"]):
        old = Shipment.objects.get(pk=first["shipment"]["id"])
        assert old.cancelled and "taken off" in old.cancel_reason
    gone = update(seller, second, transporter=None, lr_no="").json()
    assert gone["shipment"] is None and gone["transporter_name"] == "By Customer"


def test_two_invoices_on_one_docket_share_the_tracking(seller, owner, books):  # noqa: F811
    w = books
    acct = transporter(w, name="Sharma Roadways", carrier=None)
    a = update(seller, submitted(seller, w), transporter=acct, lr_no="LR-55120").json()
    b = update(seller, submitted(seller, w), transporter=acct, lr_no="lr-55120 ").json()
    assert a["shipment"]["id"] == b["shipment"]["id"]
    assert b["shipment"]["other_invoices"] == [a["number"]]
    # Cancelling one invoice keeps the docket for the other.
    gone = call(owner, "post", f"sales-invoices/{a['id']}/cancel/", {"reason": "wrong rate"})
    assert gone.status_code == 200, gone.json()
    assert gone.json()["shipment"] is None
    with use_tenant(w["tenant"]):
        s = Shipment.objects.get(pk=a["shipment"]["id"])
        assert not s.cancelled and [i.number for i in s.invoices.all()] == [b["number"]]


def test_future_dispatch_date_and_bad_docket_are_refused(seller, books):  # noqa: F811
    w = books
    inv = submitted(seller, w)
    acct = transporter(w)
    later = timezone.localdate() + datetime.timedelta(days=2)
    res = update(seller, inv, transporter=acct, lr_no="123456", dispatched_on=str(later))
    assert res.status_code == 400 and "future" in str(res.json()["dispatched_on"])
    res = update(seller, inv, transporter=acct, lr_no="///")
    assert res.status_code == 400 and "lr_no" in res.json()
    res = update(seller, inv, transporter=acct, lr_no="123456", freight_amount="-5")
    assert res.status_code == 400 and "freight_amount" in res.json()


def test_typed_status_shows_on_the_invoice_and_in_the_list_views(seller, books):  # noqa: F811
    w = books
    acct = transporter(w)
    shipped = update(seller, submitted(seller, w), transporter=acct, lr_no="9988776655").json()
    waiting = submitted(seller, w)
    collected = update(seller, submitted(seller, w), dispatched_on=str(timezone.localdate()))
    assert collected.status_code == 200
    url = f"companies/{w['company']}/sales-invoices/?page=1&view="

    def numbers(view, extra=""):
        return {r["number"] for r in call(seller, "get", url + view + extra).json()["results"]}

    assert numbers("not_shipped") == {waiting["number"]}
    assert numbers("in_transit") == {shipped["number"]}
    assert numbers("attention") == set() and numbers("delivered") == set()
    sid = shipped["shipment"]["id"]
    at = timezone.now().isoformat()
    res = call(seller, "post", f"shipments/{sid}/events/", {"status": "held", "at": at})
    assert res.status_code == 201, res.json()
    shown = call(seller, "get", f"sales-invoices/{shipped['id']}/").json()["shipment"]
    assert shown["status_label"] == "Held" and "Held" in shown["alerts"]
    assert numbers("attention") == {shipped["number"]}
    assert numbers("all", "&tracking=held") == {shipped["number"]}
    assert numbers("all", "&docket=99887") == {shipped["number"]}
    later = (timezone.now() + datetime.timedelta(minutes=1)).isoformat()
    call(seller, "post", f"shipments/{sid}/events/", {"status": "delivered", "at": later})
    assert numbers("delivered") == {shipped["number"]} and numbers("in_transit") == set()
    row = call(seller, "get", url + "delivered").json()["results"][0]
    assert row["shipment"]["status"] == "delivered"
    sorted_rows = call(seller, "get", url + "all&sort=-tracking").json()["results"]
    assert len(sorted_rows) == 3


def test_daily_round_asks_only_connected_transporters(seller, books, monkeypatch):  # noqa: F811
    w = books
    linked = transporter(w, credentials={"api_token": "x"})
    unlinked = transporter(w, name="Blue Dart", carrier="Blue Dart")
    a = update(seller, submitted(seller, w), transporter=linked, lr_no="5555555555").json()
    b = update(seller, submitted(seller, w), transporter=unlinked, lr_no="66666666666").json()
    seen = []

    def fake(account, shipments):
        seen.append((account.name, [s.awb for s in shipments]))
        s = shipments[0]
        # Now, not an hour ago: in the first hour after midnight IST an hour ago is
        # before the start of the booking day, where the "Booked" event sits.
        at = timezone.now()
        event = {"shipment": s, "at": at, "status": "in_transit", "place": "Nagpur Hub"}
        return [
            event,
            dict(event),  # sent twice: kept once
            {"shipment": s, "expected_on": timezone.localdate(), "freight_amount": Decimal("900")},
        ]

    with use_tenant(w["tenant"]):
        Carrier.objects.filter(name="Delhivery").update(
            integration=Carrier.TRACKING,
            credential_fields=[{"key": "api_token", "label": "API token", "secret": True}],
        )
        monkeypatch.setitem(tracking.CONNECTORS, "delhivery", fake)
        from core.models import Company

        company = Company.objects.get(pk=w["company"])
        # Yesterday's round, so it is always before the "Refresh Tracking Now" below
        # (today's 7:05 is still to come when the suite runs before 7 am IST).
        yesterday = timezone.localtime() - datetime.timedelta(days=1)
        seven = yesterday.replace(hour=7, minute=5, second=0, microsecond=0)
        six = seven.replace(hour=6)
        assert not tracking.due(company, six) and tracking.due(company, seven)
        run = tracking.refresh(company, seven)
        assert (run.checked, run.added) == (1, 1)
        assert not tracking.due(company, seven.replace(hour=9))  # once a day
        assert seen == [("Delhivery B2B", ["5555555555"])]
        s = Shipment.objects.get(pk=a["shipment"]["id"])
        assert (s.status, s.last_place, s.checked_at) == (Status.IN_TRANSIT, "Nagpur Hub", seven)
        assert s.events.filter(source=TrackingEvent.PULLED).count() == 1
        assert Shipment.objects.get(pk=b["shipment"]["id"]).checked_at is None
    shown = call(seller, "get", f"sales-invoices/{a['id']}/").json()
    assert shown["freight_amount"] == "900.00" and shown["shipment"]["connected"] is True
    head = call(seller, "get", f"companies/{w['company']}/sales-invoices/tracking/").json()
    assert head["connected"] == ["Delhivery B2B"] and head["last_run"]["checked"] == 1
    now = call(seller, "post", f"companies/{w['company']}/sales-invoices/tracking/", {}).json()
    assert now["last_run"]["scheduled"] is False
    with use_tenant(w["tenant"]):
        assert TrackingRun.objects.filter(company_id=w["company"]).count() == 2


def test_a_failing_transporter_does_not_stop_the_round(seller, books, monkeypatch):  # noqa: F811
    w = books
    acct = transporter(w, credentials={"api_token": "x"})
    update(seller, submitted(seller, w), transporter=acct, lr_no="7777777777")

    def broken(account, shipments):
        raise RuntimeError("timeout")

    with use_tenant(w["tenant"]):
        Carrier.objects.filter(name="Delhivery").update(integration=Carrier.TRACKING)
        monkeypatch.setitem(tracking.CONNECTORS, "delhivery", broken)
        from core.models import Company

        run = tracking.refresh(Company.objects.get(pk=w["company"]))
        assert run.failed == "Delhivery B2B" and run.checked == 0
