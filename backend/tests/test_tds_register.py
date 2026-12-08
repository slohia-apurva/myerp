# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Purchase › TDS Register (Sidharth, 2026-12-01, preview
mockups/tds-register/2 v2)."""

import datetime
from decimal import Decimal as D

import pytest

from buying.models import PurchaseInvoice, TdsAdjustment, TdsAdjustmentLine, TdsReturnFiled
from buying.tds_register import deposit_by, months_late, return_due
from core.models import Party
from tenancy.context import use_tenant
from tests.test_direct_bills import _body, _url, office  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401
from tests.test_tds import _amc, _sections

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def submitted(buyer, o, rate="40000"):
    bill = call(buyer, "post", _url(o), _amc(o, rate)).json()
    body = {**_amc(o, rate), "bill_total": bill["total"], "submit": True}
    done = call(buyer, "patch", f"direct-bills/{bill['id']}/", body)
    assert done.status_code == 200, done.json()
    return done.json()


def report(client, o, **params):
    params.setdefault("from", "2020-04-01")
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{o['company']}/tds-register/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_dates_the_act_gives():
    assert deposit_by(datetime.date(2026, 11, 3)) == datetime.date(2026, 12, 7)
    assert deposit_by(datetime.date(2026, 12, 31)) == datetime.date(2027, 1, 7)
    assert deposit_by(datetime.date(2027, 3, 15)) == datetime.date(2027, 4, 30)
    assert return_due(datetime.date(2026, 10, 1)) == datetime.date(2027, 1, 31)
    assert return_due(datetime.date(2027, 1, 1)) == datetime.date(2027, 5, 31)
    assert months_late(datetime.date(2026, 9, 10), datetime.date(2026, 11, 9)) == 2
    assert months_late(datetime.date(2026, 9, 10), datetime.date(2026, 11, 10)) == 3


def test_one_line_per_section_with_the_deductee_and_when_to_pay(buyer, office, alpha):
    _sections(alpha, office)
    bill = submitted(buyer, office)
    got = report(buyer, office)
    assert got["count"] == 1
    row = got["results"][0]
    assert (row["kind"], row["number"], row["section"]) == ("Bill", bill["number"], "194C")
    assert (row["supplier"], row["pan"], row["deductee_type"]) == (
        "Darjeeling Tea Traders",
        "AAPFD1234F",
        "Firm",
    )
    # AMC 40,000 and courier 1,500 at 2%: one line for the section.
    assert (row["base"], row["rate"], row["tds"], row["reason"]) == ("41500.00", "2", "830.00", "")
    assert row["deposit_by"] == deposit_by(TODAY).isoformat()
    assert row["status"] == "to_deposit"
    s = got["summary"]
    assert (s["tds"], s["deductees"], s["no_pan"], s["to_deposit"]) == ("830.00", 1, 0, "830.00")
    assert s["by_section"][0]["section"] == "194C"
    assert s["deposit"][0]["by_section"] == [{"section": "194C", "tds": "830.00"}]
    # Views by section and by deductee.
    assert report(buyer, office, view="sections")["results"][0]["entries"] == 1
    assert report(buyer, office, view="deductees")["results"][0]["tds"] == "830.00"
    assert report(buyer, office, supplier="darjeel")["count"] == 1
    assert report(buyer, office, section="194J(b)")["count"] == 0
    # The Section column search is text, apart from the Section filter.
    assert report(buyer, office, section_text="nothing-like-this")["count"] == 0


def test_past_due_interest_return_filed_and_no_pan(buyer, office, alpha):
    _sections(alpha, office)
    bill = submitted(buyer, office)
    old = datetime.date(2026, 7, 10)
    with use_tenant(alpha):
        PurchaseInvoice.objects.filter(pk=bill["id"]).update(posting_date=old)
    row = report(buyer, office)["results"][0]
    assert row["status"] == "overdue"
    months = months_late(old, TODAY)
    assert row["interest"] == str((D("830") * D("1.5") / 100 * months).quantize(D("0.01")))
    assert report(buyer, office, show="overdue")["count"] == 1
    # A quarter whose return is filed counts as paid.
    with use_tenant(alpha):
        TdsReturnFiled.objects.create(
            company_id=office["company"], quarter_start=datetime.date(2026, 7, 1), filed_on=TODAY
        )
    got = report(buyer, office)
    assert got["results"][0]["status"] == "deposited"
    assert got["summary"]["last_filed"]["quarter"] == "Jul-Sep 2026"
    assert report(buyer, office, show="not_deposited")["count"] == 0
    # No PAN: reason C.
    with use_tenant(alpha):
        Party.objects.filter(ledgers__pk=office["local"]).update(pan="", gstin="")
    got = report(buyer, office, show="no_pan")
    assert got["results"][0]["reason"] == "C"
    assert got["summary"]["no_pan"] == 1
    assert (
        call(buyer, "get", f"companies/{office['company']}/tds-register/?show=x").status_code == 400
    )


def test_below_limit_bills_and_adjustments(buyer, office, alpha):
    _sections(alpha, office)
    small = submitted(buyer, office, rate="100")  # 194C below both limits: no TDS
    assert report(buyer, office)["count"] == 0
    got = report(buyer, office, below=1)
    assert [(r["number"], r["tds"], r["reason"], r["status"]) for r in got["results"]] == [
        (small["number"], "0.00", "Y", "no_tds")
    ]
    with use_tenant(alpha):
        adj = TdsAdjustment.objects.create(
            company_id=office["company"], supplier_id=office["local"],
            branch_id=office["branch"], number="TDSA-1", adj_date=TODAY, section="194C",
            status=TdsAdjustment.SUBMITTED, total=D("32"),
        )  # fmt: skip
        TdsAdjustmentLine.objects.create(
            adjustment=adj, position=1, invoice_id=small["id"], base=D("1600"), rate=D("2"),
            due=D("32"), amount=D("32"),
        )  # fmt: skip
    got = report(buyer, office)
    assert [(r["kind"], r["tds"]) for r in got["results"]] == [("TDS Adjustment", "32.00")]


def test_the_print_and_who_may_see_it(buyer, office, alpha):
    _sections(alpha, office)
    submitted(buyer, office)
    for extra in ("", "&show=not_deposited&below=1"):
        got = call(buyer, "get", f"companies/{office['company']}/tds-register/pdf/?x=1{extra}")
        assert got.status_code == 200
        assert got.content.startswith(b"%PDF")
    sales = client_for(alpha, "sales@x.in", "sales")
    assert call(sales, "get", f"companies/{office['company']}/tds-register/").status_code == 403
