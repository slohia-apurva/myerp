# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""The Customer Item Stock Report (Sidharth, 2026-12-05, mockups/customer-stock-report):
the stock of every item marked with a customer, grouped by Item Group, mailed
to them daily, weekly or monthly as set on the customer: one mail for the group."""

import datetime
import io
from zoneinfo import ZoneInfo

import pytest
from django.core import mail as outbox
from openpyxl import load_workbook

from core import customer_stock_report as csr
from core.models import CustomerStockReport, Item, Party, PartyContact, PartyItemName
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import received  # noqa: F401
from tests.test_purchase_orders import buyer, call, client_for, owner, world  # noqa: F401
from tests.test_supplier_mail import _mailbox, _secrets_key  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def tagged(received, alpha):
    """The received tea is a white-label pack for Chai Bliss, who call it CB-ACTC."""
    g = received
    with use_tenant(alpha):
        party = Party.objects.create(name="Chai Bliss Foods", customer_number="CUST-0901")
        PartyContact.objects.create(party=party, name="Rohit", email="rohit@chaibliss.in")
        PartyContact.objects.create(party=party, name="No mail")
        tea = Item.objects.get(pk=g["tea"])
        tea.stock_report_customer = party
        tea.save()
        PartyItemName.objects.create(item=tea, party=party, code="CB-ACTC")
    return {**g, "party": party.pk}


def settings_body(g, **over):
    body = {
        "enabled": True,
        "frequency": "daily",
        "weekday": 0,
        "month_day": 1,
        "hour": 9,
        "send_to": ["rohit@chaibliss.in"],
        "send_from": g["company"],
    }
    return {**body, **over}


def test_the_statement_lists_the_customers_items_by_group_and_batch(owner, tagged, alpha):
    g = tagged
    got = call(owner, "get", f"parties/{g['party']}/stock-report/").json()
    assert (got["enabled"], got["item_count"]) == (False, 1)
    assert got["contacts"] == [{"name": "Rohit", "email": "rohit@chaibliss.in"}]
    with use_tenant(alpha):
        (sheet,) = csr.sheets(Party.objects.get(pk=g["party"]))
        tea = Item.objects.select_related("item_group").get(pk=g["tea"])
    assert sheet["title"] == tea.item_group.name
    assert sheet["columns"] == csr.COLUMNS
    assert sheet["rows"] == [[tea.item_number, "CTC Tea", "CB-ACTC", "DTT-26-118", "450", "kg"]]
    # "Preview Report" as Excel: the same lines under the group heading.
    xlsx = call(owner, "get", f"parties/{g['party']}/stock-report/xlsx/")
    assert xlsx.status_code == 200
    rows = [
        [c for c in r if c is not None]
        for r in load_workbook(io.BytesIO(xlsx.content)).active.values
    ]
    assert [tea.item_group.name] in rows
    assert [tea.item_number, "CTC Tea", "CB-ACTC", "DTT-26-118", 450, "kg"] in rows
    assert call(owner, "get", f"parties/{g['party']}/stock-report/pdf/").status_code == 200
    # A supplier has no such report.
    with use_tenant(alpha):
        seller = Party.objects.create(name="Estate", vendor_number="VEND-0901").pk
    assert call(owner, "get", f"parties/{seller}/stock-report/").status_code == 400


def test_settings_are_checked_and_send_now_mails_the_group(owner, tagged, alpha, _secrets_key):
    g = tagged
    link = f"parties/{g['party']}/stock-report/"
    refused = call(owner, "put", link, settings_body(g, send_to=["someone@else.in"]))
    assert "not on any of this party's contacts" in str(refused.json()["send_to"])
    assert "send_to" in call(owner, "put", link, settings_body(g, send_to=[])).json()
    assert "send_from" in call(owner, "put", link, settings_body(g, send_from=None)).json()
    assert call(owner, "put", link, settings_body(g, frequency="hourly")).status_code == 400
    saved = call(owner, "put", link, settings_body(g, frequency="weekly", weekday=2, hour=18))
    assert saved.status_code == 200, saved.json()
    assert (saved.json()["frequency"], saved.json()["send_from"]) == ("weekly", g["company"])
    # No mailbox yet: the reason is kept and shown.
    bad = call(owner, "post", f"{link}send/")
    assert "mail account is not set up" in bad.json()["detail"]
    assert "mail account" in call(owner, "get", link).json()["last_error"]
    _mailbox(alpha, g["company"])
    sent = call(owner, "post", f"{link}send/")
    assert sent.status_code == 200, sent.json()
    assert (sent.json()["last_error"], bool(sent.json()["last_sent_at"])) == ("", True)
    m = outbox.outbox[-1]
    assert m.to == ["rohit@chaibliss.in"]
    assert m.subject.startswith("Stock statement – Chai Bliss Foods")
    assert [a[0].rsplit(".", 1)[1] for a in m.attachments] == ["pdf", "xlsx"]


def at(y, mo, d, h, mi=0):
    return datetime.datetime(y, mo, d, h, mi, tzinfo=IST)


def test_each_customer_has_its_own_schedule_and_each_mail_goes_once(tagged, alpha, _secrets_key):
    g = tagged
    _mailbox(alpha, g["company"])
    with use_tenant(alpha):
        r = CustomerStockReport.objects.create(
            party_id=g["party"], enabled=True, send_to=["rohit@chaibliss.in"],
            send_from_id=g["company"], hour=9, last_due_at=at(2026, 12, 6, 9),
        )  # fmt: skip
        # Daily at 9: not before 9; once at 9 or later; again the next day.
        assert csr.due(r, at(2026, 12, 7, 8, 59)) is None
        assert csr.due(r, at(2026, 12, 7, 10)) == at(2026, 12, 7, 9)
        count = len(outbox.outbox)
        assert csr.run(at(2026, 12, 7, 10)) == (1, 0)
        assert csr.run(at(2026, 12, 7, 11)) == (0, 0)
        assert len(outbox.outbox) == count + 1
        r.refresh_from_db()
        assert csr.due(r, at(2026, 12, 8, 9, 5)) == at(2026, 12, 8, 9)
        # Weekly on Wednesday (2026-12-09) at 6 pm.
        r.frequency, r.weekday, r.hour = "weekly", 2, 18
        assert csr.last_due(r, at(2026, 12, 8, 12)) == at(2026, 12, 2, 18)
        assert csr.due(r, at(2026, 12, 9, 18, 30)) == at(2026, 12, 9, 18)
        # Monthly on the 1st at 9; a mail days late is never sent.
        r.frequency, r.month_day, r.hour = "monthly", 1, 9
        assert csr.last_due(r, at(2027, 1, 15, 8)) == at(2027, 1, 1, 9)
        assert csr.last_due(r, at(2027, 1, 1, 8)) == at(2026, 12, 1, 9)
        assert csr.due(r, at(2027, 1, 15, 8)) is None
        # Switched off: nothing.
        r.enabled = False
        assert csr.due(r, at(2027, 1, 1, 9, 30)) is None
