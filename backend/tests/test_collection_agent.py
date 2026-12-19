"""The Collection Agent (Sidharth, 2026-12-19, previews collection-agent/1-3):
the group's Collection Schedule mails customers with money due, by itself."""

import datetime
from decimal import Decimal as D

import pytest
from django.core import mail as outbox
from django.utils import timezone

from core import secrets
from core.models import (
    DR,
    Ledger,
    LedgerOpeningBill,
    MailAccount,
    MailTemplate,
    Notification,
    PartyContact,
    SalesPerson,
)
from selling import collection_agent
from selling.models import CollectionMail
from tenancy.context import use_tenant
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401
from tests.test_supplier_mail import _secrets_key  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]
DAY = datetime.timedelta(days=1)


def _at(d: datetime.date, hour=11):
    return timezone.make_aware(datetime.datetime(d.year, d.month, d.day, hour))


def _bill(ledger, ref, due, amount="50000", side=DR):
    return LedgerOpeningBill.objects.create(
        ledger=ledger, ref=ref, bill_date=due - 30 * DAY, due_date=due, amount=D(amount),
        side=side,
    )  # fmt: skip


@pytest.fixture
def chase(world):  # noqa: F811
    """A customer with an accounts contact, a salesman with a mail, and the
    standard schedule switched on (Sundays too, so the test runs any day)."""
    with use_tenant(world["tenant"]):
        ledger = Ledger.objects.get(pk=world["local"])
        ravi = SalesPerson.objects.get(pk=world["ravi"])
        ravi.email = "ravi@x.in"
        ravi.save(update_fields=["email"])
        ledger.salesman = ravi
        ledger.save(update_fields=["salesman"])
        PartyContact.objects.create(
            party=ledger.party, name="Mr. Bose", email="accounts@ohf.in", kinds=["accounts"]
        )
        PartyContact.objects.create(
            party=ledger.party, name="Owner", email="boss@ohf.in", is_primary=True
        )
        s = collection_agent.current()
        s.is_on, s.skip_sundays = True, False
        s.save()
    return {**world, "ledger": world["local"]}


def _mailbox(w):
    with use_tenant(w["tenant"]):
        MailAccount.objects.create(
            company_id=w["company"], address="accounts@x.in", from_name="Accounts",
            password=secrets.lock("app-password"),
        )  # fmt: skip


def test_the_standard_schedule_and_its_templates(owner, seller, world):  # noqa: F811
    got = call(owner, "get", "collection-schedule/").json()
    assert got["is_on"] is False
    assert [(s["days"], s["before"]) for s in got["steps"]] == [
        (3, True), (3, False), (10, False), (20, False), (30, False),
    ]  # fmt: skip
    names = {t["id"]: t["name"] for t in got["templates"]}
    assert [names[s["template"]] for s in got["steps"]] == [
        "Payment Due Soon", "Payment Reminder", "Payment Reminder 2nd", "Payment Reminder 3rd",
        "Payment Reminder Final",
    ]  # fmt: skip
    assert names[got["repeat_template"]] == "Payment Reminder Final"
    assert [d["on"] for d in got["example"]["dates"]][:3] == [
        "12-12-2026", "18-12-2026", "25-12-2026",
    ]  # fmt: skip
    with use_tenant(world["tenant"]):
        assert (
            MailTemplate.objects.get(used_for=MailTemplate.PAYMENT_REMINDER, is_default=True).name
            == "Payment Reminder"
        )

    body = {**got, "is_on": True, "min_due": "500"}
    assert call(seller, "put", "collection-schedule/", body).status_code == 403
    done = call(owner, "put", "collection-schedule/", body)
    assert done.status_code == 200, done.json()
    assert done.json()["is_on"] is True and done.json()["min_due"] == "500.00"
    log = call(owner, "get", f"audit/?type=collection_schedule&id={got['id']}").json()
    assert log["entries"], log


def test_only_the_owner_switches_it_on(owner, world, alpha):  # noqa: F811
    from tests.test_sales_orders import client_for

    accountant = client_for(alpha, "acc@x.in", "accountant")
    got = call(accountant, "get", "collection-schedule/").json()
    put = call(accountant, "put", "collection-schedule/", {**got, "is_on": True})
    assert put.status_code == 403
    # Steps and the rest may change.
    ok = call(accountant, "put", "collection-schedule/", {**got, "repeat_days": 5})
    assert ok.status_code == 200, ok.json()


def test_one_mail_per_customer_by_the_steps(seller, chase):  # noqa: F811
    w = chase
    _mailbox(w)
    due = TODAY - 10 * DAY
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        _bill(ledger, "OLD/1", due, "120000")
        _bill(ledger, "OLD/2", TODAY - 4 * DAY, "30000")
        _bill(ledger, "OLD/3", TODAY + 20 * DAY, "9000")  # not due yet: not asked for
        s = collection_agent.current()
        assert not collection_agent.due(s, _at(TODAY, 9))
        assert collection_agent.due(s, _at(TODAY, 11))

        # 10 days after the oldest due date: the 2nd reminder (10 days after),
        # not the due-soon note or the 1st one that were missed.
        assert collection_agent.run(_at(TODAY)) == (1, 0)
        m = outbox.outbox[-1]
        assert m.subject == "Second reminder: Rs. 1,50,000.00 overdue to Apurvam Organics LLP"
        assert m.to == ["accounts@ohf.in"] and m.cc == ["ravi@x.in"]
        assert m.reply_to == ["ravi@x.in"]
        assert "Dear Mr. Bose," in m.body and "OLD/1" in m.body and "OLD/2" in m.body
        assert "OLD/3" not in m.body and "1,20,000.00" in m.body
        assert [a[0] for a in m.attachments][0].startswith("outstanding-bills-")
        row = CollectionMail.objects.get(customer=ledger)
        assert row.automatic and row.anchor == due and row.step == 3
        assert row.amount == D("150000") and [b["no"] for b in row.bills] == ["OLD/1", "OLD/2"]

        # Once a day; the same step never twice; the next step on its day.
        assert collection_agent.run(_at(TODAY)) == (0, 0)
        assert collection_agent.run(_at(TODAY + DAY)) == (0, 0)
        assert collection_agent.run(_at(TODAY + 10 * DAY)) == (1, 0)
        assert outbox.outbox[-1].subject.startswith("Third reminder")

        # The oldest bill paid: the steps count from the next one's due date.
        LedgerOpeningBill.objects.filter(ref="OLD/1").delete()
        assert collection_agent.run(_at(TODAY + 11 * DAY)) == (1, 0)
        last = CollectionMail.objects.filter(customer=ledger).last()
        assert last.anchor == TODAY - 4 * DAY and last.step == 3  # 15 days late: 2nd reminder
        assert [b["no"] for b in last.bills] == ["OLD/2"]


def test_due_soon_advances_threshold_and_leaving_out(seller, chase):  # noqa: F811
    w = chase
    _mailbox(w)
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        _bill(ledger, "NEW/1", TODAY + 3 * DAY, "40000")
        # Three days before it falls due: the gentle note.
        assert collection_agent.preview(ledger.company, TODAY)[0]["template"] == "Payment Due Soon"
        assert collection_agent.run(_at(TODAY)) == (1, 0)
        assert outbox.outbox[-1].subject.startswith("Payment due on")

        # An advance with us comes off; below the threshold nothing goes.
        _bill(ledger, "ADV/1", TODAY - 40 * DAY, "39500", side="cr")
        later = TODAY + 6 * DAY
        assert collection_agent.preview(ledger.company, later) == []
        assert collection_agent.run(_at(later)) == (0, 0)

        LedgerOpeningBill.objects.filter(ref="ADV/1").update(amount=D("10000"))
        found = collection_agent.preview(ledger.company, later)
        assert found[0]["amount"] == "30000.00"
        Ledger.objects.filter(pk=ledger.pk).update(no_auto_reminders=True)
        assert collection_agent.run(_at(later)) == (0, 0)
        Ledger.objects.filter(pk=ledger.pk).update(no_auto_reminders=False)
        assert collection_agent.run(_at(later)) == (1, 0)
        m = outbox.outbox[-1]
        assert "Less your advance with us" in m.body and "30,000.00" in m.body


def test_no_mailbox_or_address_tells_the_salesman_once(seller, chase):  # noqa: F811
    w = chase
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        _bill(ledger, "OLD/9", TODAY - 3 * DAY, "20000")
        ravi = SalesPerson.objects.get(pk=w["ravi"])
        from accounts.models import User

        ravi.user = User.objects.get(email="seller@x.in")
        ravi.save(update_fields=["user"])
        assert collection_agent.run(_at(TODAY)) == (0, 1)
        assert collection_agent.run(_at(TODAY + DAY)) == (0, 1)
        told = Notification.objects.filter(title__startswith="Payment reminder not sent")
        assert told.count() == 1 and told.get().user.email == "seller@x.in"
        assert "mail account is not set up" in told.get().body
    _mailbox(w)
    with use_tenant(w["tenant"]):
        PartyContact.objects.filter(party=ledger.party).update(email="")
        assert collection_agent.run(_at(TODAY + 2 * DAY)) == (0, 1)
        assert CollectionMail.objects.filter(failed__contains="no contact").exists()
        PartyContact.objects.filter(party=ledger.party, name="Owner").update(email="boss@ohf.in")
        # No accounts contact with an email: the main contact gets it.
        assert collection_agent.run(_at(TODAY + 3 * DAY)) == (1, 0)
        assert outbox.outbox[-1].to == ["boss@ohf.in"]


def test_preview_screen_lists_what_would_go(owner, chase):  # noqa: F811
    w = chase
    with use_tenant(w["tenant"]):
        ledger = Ledger.objects.get(pk=w["ledger"])
        _bill(ledger, "OLD/5", TODAY - 25 * DAY, "75000")
    got = call(owner, "get", f"companies/{w['company']}/collection-schedule/preview/").json()
    [row] = got["rows"]
    assert row["name"] == ledger.name and row["template"] == "Payment Reminder 3rd"
    assert row["late"] == 25 and row["to"] == ["accounts@ohf.in"] and row["amount"] == "75000.00"
    with use_tenant(w["tenant"]):
        assert not CollectionMail.objects.exists()  # nothing was sent
