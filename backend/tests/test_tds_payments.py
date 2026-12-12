"""TDS Payment voucher (preview mockups/tds-payments/1, Sidharth 2026-12-12)."""

# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)

import datetime
from decimal import Decimal as D

import pytest
from django.utils import timezone

from buying import tds_payments
from core.models import Item, Ledger, LedgerGroup, Notification
from posting.service import gl_balance
from tenancy.context import use_tenant
from tests.test_direct_bills import _body, _url, office  # noqa: F401
from tests.test_purchase_orders import (  # noqa: F401
    TODAY,
    buyer,
    call,
    client_for,
    owner,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]
MONTH = TODAY.replace(day=1)


@pytest.fixture
def accounts(alpha):
    return client_for(alpha, "accounts@x.in", "accountant")


@pytest.fixture
def deducted(buyer, office, alpha):
    """A submitted AMC bill with 194C deducted, and a bank ledger."""
    o = office
    with use_tenant(alpha):
        Item.objects.filter(pk=o["amc"]).update(tds_section="194C")
        group = LedgerGroup.objects.get(company_id=o["company"], code="bank_accounts")
        bank = Ledger.objects.create(company_id=o["company"], group=group, name="HDFC CA 5020")
    body = _body(o)
    body["lines"][0]["rate"] = "40000"
    bill = call(buyer, "post", _url(o), body).json()
    done = call(buyer, "patch", f"direct-bills/{bill['id']}/",
                {**body, "bill_total": bill["total"], "submit": True})  # fmt: skip
    assert done.status_code == 200, done.json()
    return {**o, "bank": bank.pk}


def _due(client, o, **more):
    q = "&".join(f"{k}={v}" for k, v in {"month": MONTH.isoformat(), **more}.items())
    res = call(client, "get", f"companies/{o['company']}/tds-payments/due/?{q}")
    assert res.status_code == 200, res.json()
    return res.json()


def _pay(client, o, amount, submit=False, **more):
    body = {"month": MONTH.isoformat(), "pay_date": TODAY.isoformat(), "paid_from": o["bank"],
            "lines": [{"section": "194C", "amount": amount}], "submit": submit, **more}  # fmt: skip
    return call(client, "post", f"companies/{o['company']}/tds-payments/", body)


def _payable(alpha, o) -> D:
    with use_tenant(alpha):
        return -gl_balance(Ledger.objects.get(company_id=o["company"], system_code="tds_194c"))


def test_due_dates():
    assert tds_payments.due_date(datetime.date(2026, 11, 1)) == datetime.date(2026, 12, 7)
    assert tds_payments.due_date(datetime.date(2026, 12, 1)) == datetime.date(2027, 1, 7)
    assert tds_payments.due_date(datetime.date(2027, 3, 1)) == datetime.date(2027, 4, 30)


def test_the_months_tds_is_paid_in_parts_and_posts_to_the_bank(deducted, accounts, owner, alpha):
    o = deducted
    due = _due(accounts, o)
    (row,) = due["sections"]
    assert row["section"] == "194C" and D(row["deducted"]) > 0 and row["paid"] == "0.00"
    total = D(row["deducted"])
    assert _payable(alpha, o) == total
    assert due["minor_head"].startswith("200") and due["banks"] == [
        {"id": o["bank"], "name": "HDFC CA 5020"}
    ]

    # More than is left is refused; the accountant drafts, only the Owner submits.
    assert _pay(accounts, o, str(total + 1)).status_code == 400
    part = (total / 2).quantize(D("0.01"))
    draft = _pay(accounts, o, str(part)).json()
    assert draft["status"] == "draft" and draft["total"] == str(part)
    body = {"month": MONTH.isoformat(), "pay_date": TODAY.isoformat(), "paid_from": o["bank"],
            "lines": [{"section": "194C", "amount": str(part)}],
            "interest": "15", "submit": True}  # fmt: skip
    refused = call(accounts, "patch", f"tds-payments/{draft['id']}/", body)
    assert refused.status_code == 403
    done = call(owner, "patch", f"tds-payments/{draft['id']}/", body)
    assert done.status_code == 200, done.json()
    p = done.json()
    assert p["status"] == "submitted" and p["number"] and p["total"] == str(part + 15)
    assert not p["challan_in"]
    assert _payable(alpha, o) == total - part
    with use_tenant(alpha):
        assert gl_balance(Ledger.objects.get(pk=o["bank"])) == -(part + 15)
        interest = Ledger.objects.get(company_id=o["company"], name="Interest on Late TDS")
        assert gl_balance(interest) == 15

    # The payment does not count as deducted; what was paid is shown, the rest is left.
    (row,) = _due(accounts, o)["sections"]
    assert (row["deducted"], row["paid"]) == (str(total), str(part))
    assert D(row["left"]) == total - part
    assert _pay(accounts, o, str(total - part + D("0.01"))).status_code == 400

    # The challan comes later and posts nothing.
    line = p["lines"][0]["id"]
    bad = call(accounts, "post", f"tds-payments/{p['id']}/challan/",
               {"lines": [{"id": line, "bsr_code": "12345", "challan_serial": "1"}]})  # fmt: skip
    assert bad.status_code == 400
    got = call(accounts, "post", f"tds-payments/{p['id']}/challan/",
               {"lines": [{"id": line, "bsr_code": "0510308", "challan_date": TODAY.isoformat(),
                           "challan_serial": "42"}]})  # fmt: skip
    assert got.status_code == 200, got.json()
    assert got.json()["challan_in"] and got.json()["lines"][0]["challan_serial"] == "00042"
    listed = call(accounts, "get", f"companies/{o['company']}/tds-payments/?view=no_challan")
    assert listed.json() == []

    # Cancel is the Owner's and gives the TDS back to pay.
    reason = {"reason": "Wrong bank"}
    assert call(accounts, "post", f"tds-payments/{p['id']}/cancel/", reason).status_code == 403
    assert call(owner, "post", f"tds-payments/{p['id']}/cancel/", reason).status_code == 200
    assert _payable(alpha, o) == total
    (row,) = _due(accounts, o)["sections"]
    assert row["paid"] == "0.00"


def _at(day):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time(10)))


def test_the_bell_tells_of_last_months_tds_once(deducted, alpha):
    nxt = (MONTH + datetime.timedelta(days=32)).replace(day=1)
    with use_tenant(alpha):
        on_2nd = timezone.make_aware(
            datetime.datetime.combine(nxt.replace(day=2), datetime.time(10))
        )
        assert tds_payments.remind(on_2nd) == 0
        on_3rd = timezone.make_aware(
            datetime.datetime.combine(nxt.replace(day=3), datetime.time(10))
        )
        assert tds_payments.remind(on_3rd) == 1
        assert tds_payments.remind(on_3rd) == 0
        note = Notification.objects.filter(title__startswith="TDS of").first()
        assert "194C" in note.body
