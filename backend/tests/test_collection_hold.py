"""Collection Agent PR 3 (Sidharth, 2026-12-19, preview collection-agent/3): the
Owner's "Put <name> on hold?" suggestion, and the salesman's morning list."""

from decimal import Decimal as D

import pytest
from django.core import mail as outbox

from core import holds
from core.models import Ledger, Notification, PartyVerification
from selling import collection_agent, collection_hold, collection_morning
from selling.models import HoldSuggestion
from tenancy.context import use_tenant
from tests.test_collection_agent import DAY, _at, _bill, _mailbox, chase  # noqa: F401
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401
from tests.test_supplier_mail import _secrets_key  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]
PV = PartyVerification


def _url(w, rest=""):
    return f"companies/{w['company']}/collections/{w['ledger']}/{rest}"


def test_hold_is_suggested_then_held_and_lifted(owner, seller, chase):  # noqa: F811
    w = chase
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        _bill(ledger, "OLD/60", TODAY - 64 * DAY, "90000")
        s = collection_agent.current()
        assert collection_hold.run(TODAY, s) == 1
        assert collection_hold.run(TODAY, s) == 0  # asked once
        bell = Notification.objects.get(title=f"Put {ledger.name} on hold?")
        assert "64 days past due" in bell.body
        assert bell.link.endswith(f"collections?open={ledger.pk}")

    panel = call(owner, "get", _url(w)).json()
    assert panel["suggestion"]["late"] == 64 and panel["on_hold"] is None
    assert call(seller, "post", _url(w, "hold/"), {"action": "hold"}).status_code == 403

    got = call(owner, "post", _url(w, "hold/"), {"action": "hold"})
    assert got.status_code == 200, got.json()
    panel = got.json()
    assert panel["suggestion"] is None and panel["on_hold"]["for_payment"] is True
    assert panel["activity"][0]["title"] == "Put On Hold"
    with use_tenant(w["tenant"]):
        v = PV.objects.get(party=ledger.party)
        assert v.status == PV.ON_HOLD and v.held_for == "payment"
        assert v.status_before_hold == PV.NOT_SENT
        hold = holds.hold_of(ledger)
        assert hold["for_payment"] and "overdue payments" in hold["why"]
        # Already held: no new suggestion.
        assert collection_hold.run(TODAY + DAY, s) == 0

    got = call(owner, "post", _url(w, "hold/"), {"action": "lift"})
    assert got.status_code == 200 and got.json()["on_hold"] is None
    with use_tenant(w["tenant"]):
        v.refresh_from_db()
        assert v.status == PV.NOT_SENT and v.held_for == ""
        assert holds.hold_of(ledger) is None
    # Lifting again: nothing held for payments.
    assert call(owner, "post", _url(w, "hold/"), {"action": "lift"}).status_code == 400


def test_not_now_waits_and_paid_clears(owner, chase):  # noqa: F811
    w = chase
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        _bill(ledger, "OLD/61", TODAY - 61 * DAY, "50000")
        s = collection_agent.current()
        assert collection_hold.run(TODAY, s) == 1
    assert call(owner, "post", _url(w, "hold/"), {"action": "not_now"}).status_code == 200
    with use_tenant(w["tenant"]):
        assert HoldSuggestion.objects.get().status == HoldSuggestion.NOT_NOW
        assert collection_hold.run(TODAY + 10 * DAY, s) == 0
        assert collection_hold.run(TODAY + 31 * DAY, s) == 1  # still unpaid a month on
        # Seen on a day when no bill is that late: the open one ends by itself.
        assert collection_hold.run(TODAY - 5 * DAY, s) == 0
        assert HoldSuggestion.objects.filter(status=HoldSuggestion.OPEN).count() == 0
        assert HoldSuggestion.objects.filter(status=HoldSuggestion.CLEARED).count() == 1
        # Switched off: nothing suggested.
        s.suggest_hold = False
        s.save(update_fields=["suggest_hold"])
        assert collection_hold.run(TODAY + 40 * DAY, s) == 0


def test_payment_hold_does_not_stop_buying(chase):  # noqa: F811
    w = chase
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        collection_hold.hold(ledger, None)
        supplier = Ledger(company=ledger.company, party=ledger.party, party_side="supplier")
        assert holds.hold_of(supplier) is None
        assert holds.hold_of(ledger)["for_payment"]


def test_salesman_morning_list(chase):  # noqa: F811
    w = chase
    _mailbox(w)
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        _bill(ledger, "OLD/9", TODAY - 20 * DAY, "250000")
        ledger.credit_limit = D("100000")
        ledger.save(update_fields=["credit_limit"])
        s = collection_agent.current()
        assert collection_morning.due(s, _at(TODAY, 8)) is False  # before 9 am
        assert collection_morning.due(s, _at(TODAY, 9)) is True
        outbox.outbox.clear()
        assert collection_morning.run(_at(TODAY, 9)) == (1, 0)
        [m] = outbox.outbox
        assert m.to == ["ravi@x.in"]
        assert m.subject == "Collections today: 1 call"
        assert ledger.name in m.body and "Over Credit Limit" in m.body
        s.refresh_from_db()
        assert collection_morning.due(s, _at(TODAY, 15)) is False  # once a day
        s.morning_list = False
        assert collection_morning.due(s, _at(TODAY + DAY, 10)) is False


def test_schedule_keeps_the_new_settings(owner, chase):  # noqa: F811
    got = call(owner, "get", "collection-schedule/").json()
    assert got["suggest_hold"] is True and got["hold_after_days"] == 60
    assert got["morning_list"] is True and got["morning_hour"] == 9
    body = {**got, "hold_after_days": 45, "morning_hour": 10, "morning_list": False}
    put = call(owner, "put", "collection-schedule/", body)
    assert put.status_code == 200, put.json()
    out = put.json()
    assert out["hold_after_days"] == 45 and out["morning_hour"] == 10 and not out["morning_list"]
