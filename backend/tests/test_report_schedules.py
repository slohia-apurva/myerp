# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Report Schedules (Sidharth, 2026-12-05/06, mockups/report-schedules): any
report mailed on a schedule with its filters, a moving period, how often, who
gets it and from which mailbox; any number of schedules per report and customer;
made with the maker's rights each time."""

import datetime

import pytest
from django.core import mail as outbox
from django.utils import timezone

from core import report_schedules as rs
from core.models import Notification, PartyContact, ReportMail, ReportSchedule
from tenancy.context import use_tenant
from tests.test_customer_item_reports import tagged  # noqa: F401
from tests.test_goods_receipts import grn, store  # noqa: F401
from tests.test_purchase_invoices import received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401
from tests.test_supplier_mail import _mailbox, _secrets_key  # noqa: F401  (autouse: a secrets key)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

TZ = timezone.get_current_timezone()


def at(day: datetime.date, hour: int) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time(hour)), TZ)


def body(g, **more):
    return {
        "name": "Chai Bliss daily stock",
        "report": "customer-item-stock",
        "params": {"customer": str(g["party"])},
        "period": "today",
        "frequency": "daily",
        "hour": 9,
        "send_to": [{"kind": "contact", "id": g["contact"]}],
        "send_from": g["company"],
        "attach": "both",
        **more,
    }


@pytest.fixture
def ready(tagged, alpha):
    _mailbox(alpha, tagged["company"])
    with use_tenant(alpha):
        contact = PartyContact.objects.create(
            party_id=tagged["party"], name="Rohit Mehta", email="rohit@chaibliss.in"
        )
    return {**tagged, "contact": contact.pk}


def test_periods_and_how_often():
    s = ReportSchedule(frequency="weekly", weekday=0, hour=9, period="last_week")
    report = rs.report_kinds.get("customer-item-summary")
    # Sent on Monday 7 Dec 2026: the week Monday 30 Nov to Sunday 6 Dec.
    monday = datetime.date(2026, 12, 7)
    assert rs.dates(s, report, monday) == (datetime.date(2026, 11, 30), datetime.date(2026, 12, 6))
    s.period = "last_month"
    assert rs.dates(s, report, monday) == (datetime.date(2026, 11, 1), datetime.date(2026, 11, 30))
    s.period = "last_quarter"
    assert rs.dates(s, report, monday) == (datetime.date(2026, 7, 1), datetime.date(2026, 9, 30))
    s.period = "year_to_date"
    assert rs.dates(s, report, monday) == (datetime.date(2026, 4, 1), monday)
    stock = rs.report_kinds.get("customer-item-stock")
    s.period = "month_end"
    assert rs.dates(s, stock, monday) == (None, datetime.date(2026, 11, 30))
    # Saturday 5 Dec 2026, 10 am: the next Monday 9 am.
    assert rs.next_due(s, at(datetime.date(2026, 12, 5), 10)) == at(monday, 9)
    s.frequency, s.month_day = "monthly", 0  # the last day
    assert rs.next_due(s, at(datetime.date(2027, 2, 1), 10)) == at(datetime.date(2027, 2, 28), 9)
    s.frequency, s.month_day = "quarterly", 5
    assert rs.next_due(s, at(monday, 10)) == at(datetime.date(2027, 1, 5), 9)
    assert rs.how_often(s) == "Quarterly, 5th of Jan/Apr/Jul/Oct 9:00 AM"


def test_two_customers_two_schedules_mailed_when_due(owner, ready, alpha):
    g = ready
    setup = call(
        owner, "get", f"report-schedules/setup/?report=customer-item-stock&customer={g['party']}"
    )
    assert setup.status_code == 200, setup.json()
    first = setup.json()["recipients"][0]
    assert first["kind"] == "contact" and first["email"] == "rohit@chaibliss.in"
    assert setup.json()["senders"][0]["id"] == g["company"]
    daily = call(owner, "post", "report-schedules/", body(g))
    assert daily.status_code == 201, daily.json()
    weekly = call(
        owner,
        "post",
        "report-schedules/",
        body(
            g,
            name="Weekly copy",
            frequency="weekly",
            weekday=0,
            send_to=[{"kind": "email", "email": "boss@x.in"}],
        ),
    )
    assert weekly.status_code == 201, weekly.json()
    listed = call(owner, "get", "report-schedules/").json()
    assert listed["count"] == 2
    with use_tenant(alpha):
        s = ReportSchedule.objects.get(pk=daily.json()["id"])
        # Make it due now, the weekly one not.
        s.next_due_at = timezone.now() - datetime.timedelta(minutes=5)
        s.save()
        ReportSchedule.objects.filter(pk=weekly.json()["id"]).update(
            next_due_at=timezone.now() + datetime.timedelta(days=3)
        )
        outbox.outbox.clear()
        assert rs.run_due(timezone.now()) == (1, 0)
        (m,) = outbox.outbox
        assert m.to == ["rohit@chaibliss.in"]
        assert m.subject.startswith("Customer Item Stock Report – ")
        names = [a[0] for a in m.attachments]
        assert names[0].endswith(".pdf") and names[1].endswith(".xlsx")
        s.refresh_from_db()
        assert s.last_status == "sent" and s.next_due_at > timezone.now()
        # Not again in the same hour.
        assert rs.run_due(timezone.now()) == (0, 0)
    got = call(owner, "get", f"report-schedules/{daily.json()['id']}/").json()
    assert got["mails"][0]["status"] == "sent" and got["mails"][0]["rows"] == 1


def test_an_empty_report_is_skipped_and_a_failure_rings_the_bell(owner, ready, alpha):
    g = ready
    made = call(owner, "post", "report-schedules/", body(g, period="fixed", fixed_to="2020-01-01"))
    assert made.status_code == 201, made.json()
    with use_tenant(alpha):
        s = ReportSchedule.objects.get(pk=made.json()["id"])
        s.next_due_at = timezone.now() - datetime.timedelta(minutes=1)
        s.save()
        outbox.outbox.clear()
        assert rs.run_due(timezone.now()) == (1, 0)
        assert outbox.outbox == []
        assert ReportMail.objects.get(schedule=s).status == "skipped"
        # The maker loses the right to see stock: the next mail fails, with a bell.
        s.made_by.roles.clear()
        ReportSchedule.objects.filter(pk=s.pk).update(next_due_at=timezone.now())
        assert rs.run_due(timezone.now() + datetime.timedelta(seconds=1)) == (0, 1)
        note = Notification.objects.get(title__startswith="Scheduled report not sent")
        assert "no longer allows" in note.body


def test_rights_checks_and_send_now_to_me(owner, buyer, ready, alpha):
    g = ready
    # Someone whose role cannot see stock cannot schedule a stock report.
    with use_tenant(alpha):
        from accounts.models import Role

        Role.objects.create(code="no-stock", name="No Stock", permissions=[])
    viewer = client_for(alpha, "viewer@x.in", "no-stock")
    assert call(viewer, "post", "report-schedules/", body(g)).status_code == 403
    # A customer is required on a customer's report; dates come from the period.
    bad = body(g, params={})
    assert call(owner, "post", "report-schedules/", bad).status_code == 400
    outbox.outbox.clear()
    tried = call(owner, "post", "report-schedules/test/", body(g))
    assert tried.status_code == 200, tried.json()
    assert outbox.outbox[-1].to == ["owner@x.in"]
    assert outbox.outbox[-1].subject.startswith("Test: ")
    made = call(owner, "post", "report-schedules/", body(g)).json()
    # Others do not see it; Pause and Remove.
    assert call(buyer, "get", "report-schedules/").json()["count"] == 0
    assert call(buyer, "get", f"report-schedules/{made['id']}/").status_code == 404
    paused = call(owner, "put", f"report-schedules/{made['id']}/", {"paused": True}).json()
    assert paused["paused"] and paused["next_due_at"] is None
    assert call(owner, "get", "report-schedules/").json()["count"] == 0
    assert call(owner, "get", "report-schedules/?paused=1").json()["count"] == 1
    assert call(owner, "delete", f"report-schedules/{made['id']}/").status_code == 204


def test_company_reports_are_mailed_with_their_own_print(owner, ready, alpha):
    """Stock Summary, Purchase Register and Accounts Payable build on the server."""
    g = ready
    for report, period in (
        ("stock-summary", "today"),
        ("purchase-register", "month_to_date"),
        ("accounts-payable", "today"),
    ):
        outbox.outbox.clear()
        tried = call(
            owner,
            "post",
            "report-schedules/test/",
            body(
                g,
                report=report,
                company=g["company"],
                params={},
                period=period,
                send_to=[{"kind": "email", "email": "a@x.in"}],
            ),
        )
        assert tried.status_code == 200, (report, tried.json())
        files = outbox.outbox[-1].attachments
        assert [f[0].rsplit(".", 1)[1] for f in files] == ["pdf", "xlsx"], report
        assert files[0][1][:4] == b"%PDF"
