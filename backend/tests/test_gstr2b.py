# ruff: noqa: F811  (the fixtures imported below are used by name)
"""Reports › Purchase › GSTR-2B Reconciliation (Sidharth, 2026-12-01, preview
mockups/gstr-2b/3)."""

import datetime
import json
from decimal import Decimal as D

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from buying.gstr2b import number_key
from buying.models import DebitNote, Gstr2bLine
from core.models import Company
from tenancy.context import use_tenant
from tests.test_purchase_orders import (  # noqa: F401  (fixtures)
    TODAY,
    buyer,
    call,
    client_for,
    gstin,
    owner,
    world,
)
from tests.test_purchase_register import DAY, bill

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

OURS = gstin("27", "AAPFU0939F")
PERIOD = DAY.strftime("%Y-%m")
PREV = (DAY - datetime.timedelta(days=1)).replace(day=1)


@pytest.fixture
def ours(world, alpha):
    with use_tenant(alpha):
        Company.objects.filter(pk=world["company"]).update(gstin=OURS)
    return world


def party_gstin(w, who="local"):
    """The suppliers' GSTINs, as add_supplier made them."""
    return gstin("27", "AAPFD1234F") if who == "local" else gstin("18", "AAPFA1234F")


def two_b(w, invoices, notes=(), period=DAY, gst=OURS):
    """A GSTR-2B JSON: invoices as (supplier, number, date, taxable, tax, itc)."""
    by = {}
    for who, number, day, taxable, tax, *more in invoices:
        ctin = party_gstin(w, who)
        by.setdefault(ctin, []).append(
            {
                "inum": number, "dt": day.strftime("%d-%m-%Y"), "val": taxable + tax,
                "txval": taxable, "cgst": tax / 2, "sgst": tax / 2, "igst": 0, "cess": 0,
                "itcavl": more[0] if more else "Y", "rsn": "", "rev": "N", "typ": "R",
            }
        )  # fmt: skip
    cdnr = {}
    for who, number, day, taxable, tax in notes:
        ctin = party_gstin(w, who)
        cdnr.setdefault(ctin, []).append(
            {
                "ntnum": number, "typ": "C", "dt": day.strftime("%d-%m-%Y"), "txval": taxable,
                "cgst": tax / 2, "sgst": tax / 2, "igst": 0, "cess": 0, "itcavl": "Y",
            }
        )  # fmt: skip
    data = {
        "data": {
            "gstin": gst,
            "rtnprd": period.strftime("%m%Y"),
            "gendt": "14-" + (period + datetime.timedelta(days=32)).strftime("%m-%Y"),
            "docdata": {
                "b2b": [{"ctin": c, "trdnm": "X", "inv": v} for c, v in by.items()],
                "cdnr": [{"ctin": c, "trdnm": "X", "nt": v} for c, v in cdnr.items()],
            },
        }
    }
    return json.dumps(data).encode()


def upload(client, w, raw, name="2b.json"):
    f = SimpleUploadedFile(name, raw, content_type="application/json")
    return client.post(
        f"/api/v1/companies/{w['company']}/gstr-2b/upload/",
        {"file": f},
        HTTP_HOST="alpha.localhost",
    )


def recon(client, w, **params):
    params.setdefault("period", PERIOD)
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/gstr-2b/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def act(client, w, rows, action, **more):
    body = {"rows": rows, "action": action, "period": PERIOD, **more}
    return call(client, "post", f"companies/{w['company']}/gstr-2b/act/", body)


def by_bill(data):
    return {r["bill_no"]: r for r in data["results"]}


def test_number_key_ignores_case_signs_and_leading_zeros():
    assert number_key("DT/0011 ") == number_key("dt-11") == "DT11"
    assert number_key("SC/2026/001183") == "SC20261183"


def test_upload_matches_and_accepts_exact_bills(buyer, ours, alpha):
    w = ours
    with use_tenant(alpha):
        bill(w, number="PI-1", bill_no="DT/11")  # 1000 + 50 tax
        bill(w, number="PI-2", bill_no="DT/12")
        bill(w, number="PI-3", bill_no="DT/13")
        bill(w, number="PI-4", bill_no="DT/14", day=DAY + datetime.timedelta(days=1))
        bill(w, number="PI-5", bill_no="DT/15")
    raw = two_b(
        w,
        [
            ("local", "dt-0011", DAY, 1000, 50),  # matched, number written with a 0
            ("local", "DT/12", DAY, 1000, 40),  # tax differs
            ("local", "DT/13", DAY + datetime.timedelta(days=2), 1000, 50),  # date differs
            ("local", "DT/99", DAY + datetime.timedelta(days=1), 1000, 50),  # probable: PI-4
            ("local", "DT/50", DAY, 500, 25),  # not in books
            ("far", "AS/1", DAY, 300, 15, "N"),  # not in books, no ITC
        ],
    )
    got = upload(buyer, w, raw)
    assert got.status_code == 201, got.json()
    assert (got.json()["bills"], got.json()["period"]) == (6, PERIOD)
    data = recon(buyer, w)
    rows = by_bill(data)
    assert rows["DT/11"]["match"] == "matched"
    assert (rows["DT/11"]["action"], rows["DT/11"]["action_by"]) == ("accepted", "Auto, on upload")
    assert rows["DT/11"]["claim"] == "50.00"
    assert rows["DT/12"]["match"] == "amount"
    assert rows["DT/12"]["why"] == "Tax ₹10.00 less in 2B"
    assert (rows["DT/12"]["diff"], rows["DT/12"]["action"]) == ("10.00", "")
    assert rows["DT/13"]["match"] == "date"
    assert rows["DT/14"]["match"] == "probable"
    assert rows["DT/14"]["bill_no_2b"] == "DT/99"
    assert rows["DT/15"]["match"] == "not_in_2b"
    assert rows["DT/50"]["match"] == "not_in_books"
    assert rows["AS/1"]["itc"] == "No"
    s = data["summary"]
    assert (s["accepted"], s["to_settle"], s["to_claim"]) == (1, 6, "50.00")
    assert s["at_risk"] == "50.00"  # DT/15's tax
    assert data["upload"]["bills"] == 6
    # The tabs and the "Match" pick.
    assert recon(buyer, w, tab="settle")["count"] == 6
    assert recon(buyer, w, tab="accepted")["count"] == 1
    assert recon(buyer, w, match="differs")["count"] == 2
    assert recon(buyer, w, supplier="assam")["count"] == 1
    # The Match column search is text, apart from the Match filter (a code).
    assert recon(buyer, w, match_text="nothing-like-this")["count"] == 0
    sup = recon(buyer, w, view="suppliers")["results"]
    assert {s["supplier"] for s in sup} == {"Darjeeling Tea Traders", "Assam Leaf Estates"}


def test_actions_accept_pending_reject_match_and_undo(buyer, ours, alpha):
    w = ours
    with use_tenant(alpha):
        bill(w, number="PI-2", bill_no="DT/12")
        bill(w, number="PI-4", bill_no="DT/14")
        bill(w, number="PI-5", bill_no="DT/15", day=DAY + datetime.timedelta(days=3))
    upload(
        buyer,
        w,
        two_b(
            w,
            [
                ("local", "DT/12", DAY, 1000, 40),
                ("local", "DT/99", DAY, 1000, 50),
                ("local", "DT/50", DAY, 500, 25),
            ],
        ),
    )
    rows = by_bill(recon(buyer, w))
    differs, probable = rows["DT/12"]["id"], rows["DT/14"]["id"]
    missing, extra = rows["DT/15"]["id"], rows["DT/50"]["id"]
    # More than the supplier's tax cannot be claimed; our 50 is more than their 40.
    assert act(buyer, w, [differs], "accept", claim="ours").status_code == 400
    assert act(buyer, w, [differs], "accept", claim="30", note="Part").status_code == 200
    # A bill not in 2B cannot be accepted, only kept pending (with a reason).
    assert act(buyer, w, [missing], "accept").status_code == 400
    assert act(buyer, w, [missing], "pending").status_code == 400
    assert act(buyer, w, [missing], "pending", reason="Supplier to file").status_code == 200
    assert act(buyer, w, [extra], "reject", reason="Not our purchase").status_code == 200
    assert act(buyer, w, [probable], "match").status_code == 200
    rows = by_bill(recon(buyer, w))
    assert (rows["DT/12"]["action"], rows["DT/12"]["claim"], rows["DT/12"]["note"]) == (
        "accepted",
        "30.00",
        "Part",
    )
    assert rows["DT/14"]["match"] == "matched"  # linked by hand now
    assert rows["DT/15"]["reason"] == "Supplier to file"
    assert rows["DT/50"]["action"] == "rejected"
    data = recon(buyer, w)
    assert data["summary"]["to_claim"] == "30.00"
    assert data["summary"]["rejected_itc"] == "25.00"
    assert act(buyer, w, [rows["DT/12"]["id"]], "undo").status_code == 200
    assert by_bill(recon(buyer, w))["DT/12"]["action"] == ""
    # "Not the Same" keeps a probable pair apart.
    with use_tenant(alpha):
        Gstr2bLine.objects.filter(number="DT/99").update(invoice=None, by_hand=False)
    rows = by_bill(recon(buyer, w))
    assert rows["DT/14"]["match"] == "probable"
    assert act(buyer, w, [rows["DT/14"]["id"]], "not_same").status_code == 200
    rows = by_bill(recon(buyer, w))
    assert (rows["DT/14"]["match"], rows["DT/99"]["match"]) == ("not_in_2b", "not_in_books")


def test_earlier_month_bills_come_back_until_settled(buyer, ours, alpha):
    w = ours
    with use_tenant(alpha):
        bill(w, number="PI-0", bill_no="DT/1", day=PREV)  # filed by the supplier a month late
        bill(w, number="PI-9", bill_no="DT/9", day=PREV)  # settled last month
    upload(buyer, w, two_b(w, [("local", "DT/9", PREV, 1000, 50)], period=PREV))
    upload(buyer, w, two_b(w, [("local", "DT/1", PREV, 1000, 50)]))
    rows = by_bill(recon(buyer, w))
    assert set(rows) == {"DT/1"}
    assert rows["DT/1"]["earlier"] == f"{datetime.date(PREV.year, PREV.month, 1):%b %Y} bill"
    assert rows["DT/1"]["action"] == "accepted"
    assert rows["DT/1"]["settled_in"] == DAY.isoformat()  # claimed in the month of its 2B
    # Last month it was "Not in 2B", and it said where it turned up.
    before = by_bill(recon(buyer, w, period=PREV.strftime("%Y-%m")))
    assert before["DT/1"]["match"] == "not_in_2b"
    assert before["DT/1"]["why"].startswith("In 2B of ")
    assert recon(buyer, w, earlier=0)["count"] == 1


def test_credit_notes_match_our_debit_notes(buyer, ours, alpha):
    w = ours
    with use_tenant(alpha):
        inv = bill(w, number="PI-1", bill_no="DT/11")
        DebitNote.objects.create(
            company_id=w["company"], supplier_id=w["local"], branch_id=w["branch"], invoice=inv,
            number="DN-1", note_date=DAY, supplier_note_no="CN/7", supplier_note_date=DAY,
            status=DebitNote.SUBMITTED, taxable_total=D("200"), cgst_total=D("5"),
            sgst_total=D("5"), total=D("210"),
        )  # fmt: skip
    upload(
        buyer,
        w,
        two_b(w, [("local", "DT/11", DAY, 1000, 50)], notes=[("local", "CN-7", DAY, 200, 10)]),
    )
    rows = by_bill(recon(buyer, w))
    assert rows["CN/7"]["match"] == "matched"
    assert (rows["CN/7"]["gst_books"], rows["CN/7"]["gst_2b"]) == ("-10.00", "-10.00")
    assert recon(buyer, w)["summary"]["to_claim"] == "40.00"


def test_wrong_files_are_refused_and_reupload_keeps_actions(buyer, ours, alpha):
    w = ours
    assert upload(buyer, w, b"not json").status_code == 400
    other = two_b(w, [], gst=gstin("29", "AAPFU0939F"))
    assert "not a GSTIN of this company" in str(upload(buyer, w, other).json())
    with use_tenant(alpha):
        bill(w, number="PI-1", bill_no="DT/11")
    upload(buyer, w, two_b(w, [("local", "DT/50", DAY, 500, 25)]))
    line = by_bill(recon(buyer, w))["DT/50"]["id"]
    act(buyer, w, [line], "pending", reason="Asked supplier")
    upload(
        buyer, w, two_b(w, [("local", "DT/50", DAY, 500, 25), ("local", "DT/11", DAY, 1000, 50)])
    )
    rows = by_bill(recon(buyer, w))
    assert (rows["DT/50"]["id"], rows["DT/50"]["action"]) == (line, "pending")
    assert rows["DT/11"]["match"] == "matched"


def test_the_print_and_who_may_act(buyer, ours, alpha):
    w = ours
    with use_tenant(alpha):
        bill(w, number="PI-1", bill_no="DT/11")
        bill(w, number="PI-2", bill_no="DT/12")
    upload(buyer, w, two_b(w, [("local", "DT/11", DAY, 1000, 50)]))
    for extra in ("", "&settled=0"):
        got = call(buyer, "get", f"companies/{w['company']}/gstr-2b/pdf/?period={PERIOD}{extra}")
        assert got.status_code == 200
        assert got.content.startswith(b"%PDF")
    store = client_for(alpha, "store@x.in", "storekeeper")
    assert recon(store, w)["can_act"] is False
    row = by_bill(recon(store, w))["DT/12"]["id"]
    assert act(store, w, [row], "pending", reason="x").status_code == 403
    sales = client_for(alpha, "sales@x.in", "sales")
    assert (
        call(sales, "get", f"companies/{w['company']}/gstr-2b/?period={PERIOD}").status_code == 403
    )
