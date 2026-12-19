"""Entry › Accounts › Collections (Sidharth, 2026-12-19, previews collection-agent/1-2):
calls, promises, disputes and pauses, and who is on "Call Today"."""

from decimal import Decimal as D

import pytest
from django.core import mail as outbox

from core.models import Ledger, LedgerOpeningBill, Notification, SalesPerson
from selling import collection_agent
from selling.models import CollectionMail, PaymentPromise
from tenancy.context import use_tenant
from tests.test_collection_agent import DAY, _at, _bill, _mailbox, chase  # noqa: F401
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401
from tests.test_supplier_mail import _secrets_key  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _list(client, w, tab="all"):
    got = call(client, "get", f"companies/{w['company']}/collections/?tab={tab}")
    assert got.status_code == 200, got.json()
    return got.json()


def _url(w, rest=""):
    return f"companies/{w['company']}/collections/{w['ledger']}/{rest}"


def _bill_key(client, w, no):
    panel = call(client, "get", _url(w)).json()
    return next(b["key"] for b in panel["bills"] if b["no"] == no)


def test_a_promise_holds_the_mails_then_is_kept_or_broken(seller, chase):  # noqa: F811
    w = chase
    _mailbox(w)
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        _bill(ledger, "OLD/1", TODAY - 12 * DAY, "80000")
        ravi = SalesPerson.objects.get(pk=w["ravi"])
        from accounts.models import User

        ravi.user = User.objects.get(email="seller@x.in")
        ravi.save(update_fields=["user"])

    got = _list(seller, w, "reminded")
    [row] = got["results"]
    assert row["overdue"] == "80000.00" and row["late"] == 12 and row["status"] == "reminded"
    assert got["tiles"]["customers"] == 1 and got["tiles"]["counts"]["reminded"] == 1

    # A promise in two parts: no mails till the last date.
    body = {
        "called_on": TODAY.isoformat(), "spoke_to": "Mr. Bose", "outcome": "promised",
        "notes": "Cheque after their collection.",
        "promises": [
            {"pay_by": (TODAY + 2 * DAY).isoformat(), "amount": "50000", "bills": ["OLD/1"]},
            {"pay_by": (TODAY + 9 * DAY).isoformat(), "amount": "30000"},
        ],
    }  # fmt: skip
    bad = call(seller, "post", _url(w, "calls/"), {**body, "promises": []})
    assert bad.status_code == 400 and "promises" in bad.json()
    done = call(seller, "post", _url(w, "calls/"), body)
    assert done.status_code == 201, done.json()
    panel = done.json()
    assert [p["amount"] for p in panel["promises"]] == ["50000.00", "30000.00"]
    assert panel["activity"][0]["title"] in ("Promise made", "Call logged")
    row = _list(seller, w, "promised")["results"][0]
    assert row["promise"] == {"pay_by": (TODAY + 2 * DAY).strftime("%d-%m-%Y"),
                              "amount": "80000.00", "parts": 2}  # fmt: skip
    with use_tenant(w["tenant"]):
        assert collection_agent.preview(ledger.company, TODAY) == []
        assert collection_agent.run(_at(TODAY)) == (0, 0)

        # The first date passes with nothing in: broken, the salesman is told.
        assert collection_agent.daily_check(_at(TODAY + 3 * DAY)) == (0, 1)
        first = PaymentPromise.objects.get(amount=D("50000"))
        assert first.status == PaymentPromise.BROKEN and first.received == 0
        told = Notification.objects.get(title=f"Promise broken: {ledger.name}")
        assert told.user.email == "seller@x.in"
    # Broken shows on Call Today; the second part still holds the mails.
    row = _list(seller, w, "all")["results"][0]
    assert row["status"] == "promised"  # the open part comes first
    assert [x["kind"] for x in row["reasons"]] == ["broken"]


def test_kept_when_enough_came_in(seller, chase):  # noqa: F811
    w = chase
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        _bill(ledger, "OLD/2", TODAY - 5 * DAY, "40000")
        p = PaymentPromise.objects.create(
            company=ledger.company, customer=ledger, made_on=TODAY - 3 * DAY,
            pay_by=TODAY - DAY, amount=D("40000"),
        )  # fmt: skip
        from unittest import mock

        with mock.patch.object(collection_agent, "received_since", return_value=D("40000")):
            assert collection_agent.check_promises(TODAY) == (1, 0)
        p.refresh_from_db()
        assert p.status == PaymentPromise.KEPT and p.received == D("40000")


def test_call_today_reasons_and_a_recent_call(owner, chase):  # noqa: F811
    w = chase
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        _bill(ledger, "OLD/3", TODAY - 40 * DAY, "300000")
        ledger.credit_limit = D("100000")
        ledger.save(update_fields=["credit_limit"])
        s = collection_agent.current()
        steps = s.steps.count()
        # The final step went 6 days ago for this oldest bill.
        m = CollectionMail.objects.create(
            company=ledger.company, customer=ledger, automatic=True, step=steps,
            anchor=TODAY - 40 * DAY, amount=D("300000"),
        )  # fmt: skip
        CollectionMail.objects.filter(pk=m.pk).update(sent_at=_at(TODAY - 6 * DAY))
    row = _list(owner, w, "call")["results"][0]
    kinds = [x["kind"] for x in row["reasons"]]
    assert kinds == ["final", "limit"] and row["status"] == "call"
    assert row["why"] == "Past Final Reminder; Over Credit Limit"

    # Untick "over the credit limit" on the schedule: only the final reminder is left.
    sched = call(owner, "get", "collection-schedule/").json()
    assert sched["call_over_limit"] is True and sched["call_after_final_days"] == 5
    put = call(owner, "put", "collection-schedule/", {**sched, "call_over_limit": False})
    assert put.status_code == 200, put.json()
    row = _list(owner, w, "call")["results"][0]
    assert [x["kind"] for x in row["reasons"]] == ["final"]

    # A call logged today takes it off for a week.
    done = call(owner, "post", _url(w, "calls/"), {
        "called_on": TODAY.isoformat(), "outcome": "will_pay", "notes": "Next week",
    })  # fmt: skip
    assert done.status_code == 201, done.json()
    got = _list(owner, w, "call")
    assert got["results"] == [] and got["tiles"]["counts"]["reminded"] == 1


def test_disputed_bill_leaves_the_mails_until_cleared(seller, chase):  # noqa: F811
    w = chase
    _mailbox(w)
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        _bill(ledger, "OLD/4", TODAY - 10 * DAY, "60000")
        _bill(ledger, "OLD/5", TODAY - 4 * DAY, "20000")
    key = _bill_key(seller, w, "OLD/4")
    bad = call(seller, "post", _url(w, "disputes/"), {"bill": key, "reason": "", "amount": "1"})
    assert bad.status_code == 400
    too_much = {"bill": key, "reason": "Short / Damaged Goods", "amount": "70000"}
    assert call(seller, "post", _url(w, "disputes/"), too_much).status_code == 400
    done = call(seller, "post", _url(w, "disputes/"), {**too_much, "amount": "12400"})
    assert done.status_code == 201, done.json()
    again = call(seller, "post", _url(w, "disputes/"), {**too_much, "amount": "12400"})
    assert again.status_code == 400
    bill = next(b for b in done.json()["bills"] if b["no"] == "OLD/4")
    assert bill["dispute"]["reason"] == "Short / Damaged Goods"

    row = _list(seller, w, "disputed")["results"][0]
    assert row["disputed"] == "60000.00" and row["overdue"] == "20000.00"
    with use_tenant(w["tenant"]):
        # The mail asks only for the bill not in dispute; its steps count from it.
        assert collection_agent.run(_at(TODAY)) == (1, 0)
        m = outbox.outbox[-1]
        assert "OLD/5" in m.body and "OLD/4" not in m.body
        assert CollectionMail.objects.get().anchor == TODAY - 4 * DAY

    cleared = call(seller, "post", _url(w, f"disputes/{bill['dispute']['id']}/clear/"), {})
    assert cleared.status_code == 200
    assert next(b for b in cleared.json()["bills"] if b["no"] == "OLD/4")["dispute"] is None
    titles = [a["title"] for a in cleared.json()["activity"]]
    assert "Dispute on OLD/4 cleared" in titles and "Bill OLD/4 disputed" in titles

    # A bill settled in full clears its dispute by itself.
    again = call(seller, "post", _url(w, "disputes/"), {**too_much, "amount": "100"})
    assert again.status_code == 201, again.json()
    with use_tenant(w["tenant"]):
        LedgerOpeningBill.objects.filter(ref="OLD/4").delete()
        assert collection_agent.clear_disputes(ledger.company, TODAY) == 1


def test_pause_resume_and_email_now(seller, chase):  # noqa: F811
    w = chase
    _mailbox(w)
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        _bill(ledger, "OLD/6", TODAY - 3 * DAY, "25000")
    until = (TODAY + 5 * DAY).isoformat()
    assert call(seller, "post", _url(w, "pause/"), {"until": until}).status_code == 400
    done = call(seller, "post", _url(w, "pause/"), {"until": until, "reason": "Owner abroad"})
    assert done.status_code == 201 and done.json()["paused"]["reason"] == "Owner abroad"
    assert _list(seller, w, "paused")["results"][0]["status"] == "paused"
    with use_tenant(w["tenant"]):
        assert collection_agent.run(_at(TODAY)) == (0, 0)
    resumed = call(seller, "delete", _url(w, "pause/"))
    assert resumed.status_code == 200 and resumed.json()["paused"] is None

    sent = call(seller, "post", _url(w, "email/"))
    assert sent.status_code == 200, sent.json()
    assert sent.json()["sent_to"] == ["accounts@ohf.in"]
    with use_tenant(w["tenant"]):
        m = CollectionMail.objects.get()
        assert not m.automatic and m.by.email == "seller@x.in"
        # By hand uses up no step, but the agent still waits for tomorrow.
        assert collection_agent.run(_at(TODAY)) == (0, 0)
    assert any(a["title"] == "Reminder mailed by hand" for a in sent.json()["activity"])


def test_a_salesman_sees_only_their_customers(seller, owner, chase):  # noqa: F811
    w = chase
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        _bill(ledger, "OLD/7", TODAY - 3 * DAY, "25000")
        far = Ledger.objects.get(pk=w["far"])
        _bill(far, "FAR/1", TODAY - 3 * DAY, "15000")
        from accounts.models import User

        SalesPerson.objects.filter(pk=w["ravi"]).update(user=User.objects.get(email="seller@x.in"))
    assert {r["name"] for r in _list(owner, w)["results"]} == {ledger.name, far.name}
    assert [r["name"] for r in _list(seller, w)["results"]] == [ledger.name]
    other = f"companies/{w['company']}/collections/{far.pk}/"
    assert call(seller, "get", other).status_code == 403
