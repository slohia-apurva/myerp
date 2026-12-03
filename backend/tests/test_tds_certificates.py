# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Lower TDS certificates (Sidharth, 2026-12-02, previews mockups/lower-tds): kept
on the supplier for one company, a bill in its dates and section deducts at its
rate until its limit is used, the line where it runs out is split, debit notes
give the limit back, the TDS Check and the TDS Register follow it."""

import datetime
from decimal import Decimal as D

import pytest

from core.models import Company, Item, Ledger, Party, fiscal_year_start
from posting.service import gl_balance
from tenancy.context import use_tenant
from tests.test_direct_bills import _url, office  # noqa: F401
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import _inv_url, g_company, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401
from tests.test_purchase_returns import _bill, _dn_url
from tests.test_tds import _amc, _entries, _sections
from tests.test_tds_check import _check, _row, accounts  # noqa: F401
from tests.test_tds_register import report

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _cert(o, alpha, **more):
    """The supplier's party and a certificate for this financial year."""
    with use_tenant(alpha):
        company = Company.objects.get(pk=o["company"])
        start = fiscal_year_start(TODAY, company.fiscal_year_start_month)
        party = Ledger.objects.get(pk=o["local"]).party_id
    end = start.replace(year=start.year + 1) - datetime.timedelta(days=1)
    body = {
        "company": o["company"],
        "number": "lk8q2r5xma",
        "section": "194C",
        "rate": "0.5",
        "valid_from": start.isoformat(),
        "valid_to": end.isoformat(),
        "limit": "50000",
        "notes": "",
    } | more
    return party, body


def _submit(buyer, o, rate="40000", bill_no="SOS/0418"):
    bill = call(buyer, "post", _url(o), _amc(o, rate) | {"bill_no": bill_no}).json()
    body = {**_amc(o, rate), "bill_no": bill_no, "bill_total": bill["total"], "submit": True}
    done = call(buyer, "patch", f"direct-bills/{bill['id']}/", body)
    assert done.status_code == 200, done.json()
    return done.json()


def test_only_an_owner_adds_a_certificate_and_its_checks(owner, buyer, office, alpha):
    party, body = _cert(office, alpha)
    link = f"parties/{party}/tds-certificates/"
    assert call(buyer, "post", link, body).status_code == 403
    # The rate must be below the section's normal rate (2% for a firm under 194C).
    bad = call(owner, "post", link, body | {"rate": "2"})
    assert bad.status_code == 400 and "normal rate (2%)" in str(bad.json())
    year_start = body["valid_from"]
    next_year = str(int(year_start[:4]) + 1) + year_start[4:]
    bad = call(owner, "post", link, body | {"valid_to": next_year})
    assert bad.status_code == 400 and "one financial year" in str(bad.json())
    made = call(owner, "post", link, body)
    assert made.status_code == 201, made.json()
    cert = made.json()
    assert (cert["number"], cert["rate"], cert["left"], cert["status"]) == (
        "LK8Q2R5XMA",
        "0.5",
        "50000.00",
        "Valid",
    )
    # One number once per company; one certificate per PAN, section and dates.
    again = call(owner, "post", link, body)
    assert again.status_code == 400 and "already has LK8Q2R5XMA" in str(again.json())
    again = call(owner, "post", link, body | {"number": "OTHER12345"})
    assert again.status_code == 400 and "already covers 194C" in str(again.json())
    listed = call(buyer, "get", link).json()
    assert [r["number"] for r in listed["rows"]] == ["LK8Q2R5XMA"] and not listed["can_edit"]


def test_a_bill_takes_the_lower_rate_until_the_limit_then_splits_the_line(
    owner, buyer, accounts, office, alpha
):
    o = office
    _sections(alpha, o)
    party, body = _cert(o, alpha)
    cert = call(owner, "post", f"parties/{party}/tds-certificates/", body).json()

    # AMC 40,000 and courier 1,500 under 194C: all within the 50,000 limit at 0.5%.
    first = _submit(buyer, o)
    rows = first["tds"]["rows"]
    assert [(r["base"], r["rate"], r["amount"]) for r in rows if r["section"]] == [
        ("40000.00", "2", "200.00"),
        ("1500.00", "2", "8.00"),
    ]
    assert "Lower rate under certificate LK8Q2R5XMA" in rows[0]["note"]
    assert first["tds_total"] == "208.00"

    # The next bill has 8,500 left: the AMC line is split, the courier is at 2%.
    second = _submit(buyer, o, bill_no="SOS/0419")
    amc, courier = [r for r in second["tds"]["rows"] if r["section"]]
    assert [(p["base"], p["rate"], p["amount"], p["certificate"]) for p in amc["parts"]] == [
        ("8500.00", "0.5", "43.00", "LK8Q2R5XMA"),
        ("31500.00", "2", "630.00", ""),
    ]
    assert amc["amount"] == "673.00" and "limit is used up" in amc["note"]
    assert courier["amount"] == "30.00" and "is used up: normal rate" in courier["note"]
    assert second["tds_total"] == "703.00"
    posted = [e for e in second["entries"] if e["ledger"] == "TDS Payable 194C"][0]
    assert "0.5% on ₹8,500 (certificate LK8Q2R5XMA)" in posted["why"]
    with use_tenant(alpha):
        tds = Ledger.objects.get(company_id=o["company"], system_code="tds_194c")
        assert gl_balance(tds) == -D("911")

    now = call(owner, "get", f"tds-certificates/{cert['id']}/").json()
    assert (now["used"], now["left"], now["bills"], now["status"]) == (
        "50000.00",
        "0.00",
        2,
        "Used Up",
    )
    # Used: the key fields stay, it cannot be removed; notes can change.
    link = f"tds-certificates/{cert['id']}/"
    assert call(owner, "put", link, body | {"limit": "90000"}).status_code == 400
    assert call(owner, "delete", link).status_code == 400
    assert call(owner, "put", link, body | {"notes": "Checked on TRACES"}).status_code == 200

    # The TDS Check works the year out the same way: nothing short.
    assert _row(_check(accounts, o), o)["result"] == "matches"

    # The register: reason "A" with the certificate for its part, one line per rate.
    got = report(buyer, o)
    lines = sorted(
        (r["number"], r["base"], r["rate"], r["tds"], r["reason_label"]) for r in got["results"]
    )
    a = "A: lower or nil rate, certificate LK8Q2R5XMA"
    assert lines == [
        (first["number"], "41500.00", "0.5", "208.00", a),
        (second["number"], "33000.00", "2", "660.00", ""),
        (second["number"], "8500.00", "0.5", "43.00", a),
    ]


def test_a_bill_after_the_certificate_ends_takes_the_normal_rate(owner, buyer, office, alpha):
    o = office
    _sections(alpha, o)
    party, body = _cert(o, alpha)
    yesterday = TODAY - datetime.timedelta(days=1)
    if yesterday < datetime.date.fromisoformat(body["valid_from"]):
        pytest.skip("today is the first day of the financial year")
    made = call(owner, "post", f"parties/{party}/tds-certificates/",
                body | {"valid_to": yesterday.isoformat()})  # fmt: skip
    assert made.status_code == 201, made.json()
    assert made.json()["status"] == "Expired"
    bill = _submit(buyer, o)
    assert bill["tds_total"] == "830.00"


def test_a_nil_certificate_and_a_debit_note_giving_the_limit_back(owner, buyer, received, alpha):
    g = received
    with use_tenant(alpha):
        Item.objects.filter(pk=g["tea"]).update(tds_section="194C")
        party = Ledger.objects.get(pk=g["local"]).party
        if not party.pan:
            Party.objects.filter(pk=party.pk).update(pan="AAPFD1234F")
    _, body = _cert(g, alpha, rate="0", limit="10000000")
    made = call(owner, "post", f"parties/{party.pk}/tds-certificates/", body)
    assert made.status_code == 201, made.json()
    cert = made.json()
    inv = _bill(buyer, g)
    tea = next(r for r in inv["tds"]["rows"] if r["section"] == "194C")
    assert tea["amount"] == "0.00" and "Nil under certificate" in tea["note"]
    used = D(call(owner, "get", f"tds-certificates/{cert['id']}/").json()["used"])
    assert used == D(tea["base"])
    # A rate debit note of 6,000 takes no TDS back but gives 6,000 of the limit back.
    made = call(buyer, "get", f"{_dn_url(g)}draft-from/?invoice={inv['id']}&reason=rate").json()
    line = next(ln for ln in made["lines"] if ln["item_name"] != "Tea Box")
    note = {"invoice": inv["id"], "note_date": TODAY.isoformat(), "reason": "rate",
            "lines": [{"invoice_line": line["invoice_line"], "qty": line["qty"],
                       "new_rate": str(D(line["rate"]) - 10)}]}  # fmt: skip
    made = call(buyer, "post", _dn_url(g), note).json()
    assert "TDS Payable 194C" not in _entries(made)
    done = call(buyer, "patch", f"debit-notes/{made['id']}/", {**note, "submit": True})
    assert done.status_code == 200, done.json()
    after = D(call(owner, "get", f"tds-certificates/{cert['id']}/").json()["used"])
    assert after == used - 6000
    # The register still shows the bill under reason "A".
    got = report(buyer, g)
    assert any(r["reason"] == "A" and r["tds"] == "0.00" for r in got["results"])


def test_the_report_and_the_bell_when_nearly_used_up_or_ending(owner, buyer, office, alpha):
    from django.utils import timezone

    from buying import tds_certificates
    from core.models import Notification

    o = office
    _sections(alpha, o)
    party, body = _cert(o, alpha, limit="42000")
    made = call(owner, "post", f"parties/{party}/tds-certificates/", body).json()
    _submit(buyer, o)  # 41,500 of 42,000 used: under 10% left

    got = call(buyer, "get", f"companies/{o['company']}/tds-certificates/").json()
    assert got["count"] == 1
    row = got["results"][0]
    assert (row["supplier"], row["number"], row["used"], row["left"], row["status"]) == (
        "Darjeeling Tea Traders",
        "LK8Q2R5XMA",
        "41500.00",
        "500.00",
        "Valid",
    )
    assert got["totals"]["left"] == "500.00"
    assert (
        call(buyer, "get", f"companies/{o['company']}/tds-certificates/?q=zzz").json()["count"] == 0
    )
    assert (
        call(buyer, "get", f"companies/{o['company']}/tds-certificates/?show=expired").json()[
            "count"
        ]
        == 0
    )
    assert (
        call(buyer, "get", f"companies/{o['company']}/tds-certificates/?show=x").status_code == 400
    )

    now = timezone.now()
    with use_tenant(alpha):
        assert tds_certificates.remind(now) >= 1
        bells = Notification.objects.filter(title__contains="LK8Q2R5XMA")
        assert any("nearly used up" in n.title for n in bells)
        before = bells.count()
        # Once only.
        tds_certificates.remind(now)
        assert Notification.objects.filter(title__contains="LK8Q2R5XMA").count() == before
    assert made["id"]


def test_a_transporter_with_the_declaration_has_no_194c_tds(owner, buyer, accounts, office, alpha):
    o = office
    _sections(alpha, o)
    with use_tenant(alpha):
        party = Ledger.objects.get(pk=o["local"]).party
        Party.objects.filter(pk=party.pk).update(transporter_declaration=True)
    bill = _submit(buyer, o)
    rows = [r for r in bill["tds"]["rows"] if r["section"]]
    assert [(r["base"], r["amount"]) for r in rows] == [("40000.00", "0.00"), ("1500.00", "0.00")]
    assert "Transporter's declaration" in rows[0]["note"] and bill["tds_total"] == "0.00"
    assert _row(_check(accounts, o), o)["gap"] == "0.00"
    got = report(buyer, o)
    assert [(r["base"], r["tds"], r["reason"]) for r in got["results"]] == [
        ("41500.00", "0.00", "T")
    ]
    # Without a PAN the declaration does not count, and the form refuses it.
    with use_tenant(alpha):
        Party.objects.filter(pk=party.pk).update(pan="", gstin="")
    again = _submit(buyer, o, bill_no="SOS/0420")
    assert again["tds_total"] != "0.00"
