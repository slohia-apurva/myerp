"""Reports › Sales › GST and E-invoice › GSTR-1 Return (Sidharth, 2026-12-15, preview
mockups/gstr-1/1): one GSTIN's month sorted into the portal's tables, the checks to
make before filing, the JSON to upload and "Mark as Filed…"."""

import json
from decimal import Decimal as D

import pytest

from core.models import Company, Item, Ledger
from selling.models import SalesInvoice, SalesInvoiceCharge
from tenancy.context import use_tenant
from tests.test_credit_notes import body as note_body
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_orders import (  # noqa: F401  (fixtures)
    TODAY,
    add_party,
    call,
    owner,
    seller,
    world,
)
from tests.test_sales_register import billed

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]
PERIOD = TODAY.strftime("%Y-%m")


def ret(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in {"period": PERIOD, **params}.items())
    got = call(client, "get", f"companies/{w['company']}/gstr-1/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def registered(w):
    """The test company gets its GSTIN (the fixture's has none)."""
    from tests.test_sales_orders import gstin

    with use_tenant(w["tenant"]):
        Company.objects.filter(pk=w["company"]).update(
            gstin=gstin("27", "AAPFA9999F"), pan="AAPFA9999F"
        )
    return gstin("27", "AAPFA9999F")


def made(w, customer, number, parts, interstate=True, **more):
    """A submitted invoice of charges (freight, SAC 9965) only, one per (rate, taxable)."""
    with use_tenant(w["tenant"]):
        inv = SalesInvoice.objects.create(
            company=Company.objects.get(pk=w["company"]),
            customer=Ledger.objects.get(pk=customer),
            branch_id=w["branch"],
            number=number,
            invoice_date=TODAY,
            place_of_supply=more.pop("pos", "19"),
            interstate=interstate,
            status=more.pop("status", SalesInvoice.SUBMITTED),
            **more,
        )
        t = c = i = D(0)
        for n, (rate, taxable) in enumerate(parts, 1):
            amount = D(taxable)
            gst = (amount * D(rate) / 100).quantize(D("0.01"))
            SalesInvoiceCharge.objects.create(
                invoice=inv, position=n, item=Item.objects.get(pk=w["freight"]), rate=amount,
                amount=amount, gst_rate=D(rate), igst=gst if interstate else 0,
                cgst=0 if interstate else gst / 2, sgst=0 if interstate else gst / 2,
            )  # fmt: skip
            t += amount
            c += 0 if interstate else gst
            i += gst if interstate else 0
        SalesInvoice.objects.filter(pk=inv.pk).update(
            taxable_total=t, cgst_total=c / 2, sgst_total=c / 2, igst_total=i, total=t + c + i
        )
        return inv.pk


def test_tables_checks_json_and_filing(seller, owner, books):  # noqa: F811
    w = books
    own = registered(w)
    inv = billed(seller, w)  # B2B, same state: 22,800 + 5%
    # A goods-kept credit note for 1 carton (2,280 + 5%).
    note = call(
        seller, "post", f"sales-invoices/{inv['id']}/credit-note/", {"kind": "goods_kept"}
    ).json()
    kept = note_body(
        note, reason="destroyed", lines=[{"id": note["lines"][0]["id"], "qty": "1"}], submit=True
    )
    assert call(seller, "patch", f"credit-notes/{note['id']}/", kept).status_code == 200
    walk_in = add_party(owner, w["company"], "Walk In", gst_type="unregistered", state="19")
    made(w, walk_in, "SI/9001", [("18", "200000.00")])  # interstate, over ₹1 lakh
    made(w, walk_in, "SI/9002", [("18", "1000.00")])  # interstate, small
    made(w, w["abroad"], "SI/9003", [("0", "3000.00")], pos="")
    made(w, walk_in, "SI/9004", [("18", "10.00")], status=SalesInvoice.CANCELLED)

    got = ret(seller, w)
    assert got["gstin"] == own and got["gstins"][0]["state"] == "Maharashtra"
    rows = {s["key"]: s for s in got["summary"]}
    assert rows["b2b"]["docs"] == 1 and rows["b2b"]["taxable"] == "22800.00"
    assert rows["b2b"]["cgst"] == "570.00"
    assert rows["b2cl"]["docs"] == 1 and rows["b2cl"]["igst"] == "36000.00"
    assert rows["b2cs"]["docs"] == 1 and rows["b2cs"]["taxable"] == "1000.00"
    assert rows["exp"]["docs"] == 1 and rows["exp"]["taxable"] == "3000.00"
    assert rows["cdnr"]["docs"] == 1 and rows["cdnr"]["taxable"] == "-2280.00"
    t = got["totals"]
    assert (t["invoices"], t["credit_notes"]) == (4, 1)
    assert t["taxable"] == "224520.00"  # 22,800 + 2,00,000 + 1,000 + 3,000 − 2,280
    # B2B and the export have no IRN; the export no shipping bill.
    titles = [c["title"] for c in got["checks"]]
    assert "2 invoice(s) without IRN" in titles and "1 export(s) without shipping bill" in titles
    # The B2B invoice and its note were posted; the hand-made ones were not.
    assert any("differs from the Output GST" in x for x in titles)
    assert got["to_fix"] >= 3 and got["filed"] is None

    # Tabs: B2CS by state and rate; HSN in its two tabs; documents with the cancelled one.
    b2cs = ret(seller, w, tab="b2cs")["results"]
    assert b2cs == [
        {"type": "INTER", "pos": "19-West Bengal", "rate": "18", "taxable": "1000.00",
         "igst": "180.00", "cgst": "0.00", "sgst": "0.00"}
    ]  # fmt: skip
    hsn_b2b = ret(seller, w, tab="hsn_b2b")["results"]
    [tea] = [h for h in hsn_b2b if h["hsn"] == "0902"]
    assert (tea["taxable"], tea["qty"]) == ("20520.00", "9")  # 10 cartons less 1 back
    assert {h["hsn"] for h in ret(seller, w, tab="hsn_b2c")["results"]} == {"9965"}
    docs = ret(seller, w, tab="docs")["results"]
    plain = next(d for d in docs if d["series"] == "SI/")
    assert (plain["total"], plain["cancelled"], plain["net"]) == (4, 1, 3)
    assert ret(seller, w, tab="b2b", customer="nobody")["count"] == 0

    # The portal JSON.
    res = call(seller, "get", f"companies/{w['company']}/gstr-1/json/?period={PERIOD}")
    assert res.status_code == 200 and "GSTR1_" in res["Content-Disposition"]
    doc = json.loads(res.content)
    assert doc["fp"] == TODAY.strftime("%m%Y")
    [b2b] = doc["b2b"]
    assert b2b["inv"][0]["inum"] == inv["number"] and b2b["inv"][0]["inv_typ"] == "R"
    assert b2b["inv"][0]["itms"][0]["itm_det"] == {
        "rt": 5.0, "txval": 22800.0, "iamt": 0.0, "camt": 570.0, "samt": 570.0, "csamt": 0
    }  # fmt: skip
    assert doc["b2cl"][0]["pos"] == "19" and doc["b2cl"][0]["inv"][0]["inum"] == "SI/9001"
    assert doc["b2cs"][0]["sply_ty"] == "INTER" and doc["b2cs"][0]["iamt"] == 180.0
    assert doc["exp"][0]["exp_typ"] == "WOPAY"
    assert doc["cdnr"][0]["nt"][0]["val"] == 2394.0
    assert set(doc["hsn"]) == {"hsn_b2b", "hsn_b2c"}
    assert {d["doc_num"] for d in doc["doc_issue"]["doc_det"]} == {1, 5}

    # Mark as Filed…, then take it off.
    url = f"companies/{w['company']}/gstr-1/filed/"
    mark = {"period": PERIOD, "gstin": got["gstin"], "filed_on": TODAY.isoformat(), "arn": "aa1"}
    assert call(seller, "post", url, mark).status_code == 200
    assert ret(seller, w)["filed"]["arn"] == "AA1"
    bad = call(seller, "post", url, {**mark, "gstin": "27AAAAA0000A1Z5"})
    assert bad.status_code == 400
    off = call(seller, "delete", f"{url}?period={PERIOD}&gstin={got['gstin']}")
    assert off.status_code == 204 and ret(seller, w)["filed"] is None


def test_only_the_gstin_of_the_bill_from_branch(seller, owner, world):  # noqa: F811
    w = world
    made(w, w["far"], "SI-1", [("5", "1000.00")])
    # A company with no GSTIN yet still shows its month.
    assert ret(seller, w)["totals"]["invoices"] == 1
    own = registered(w)
    got = ret(seller, w)
    assert got["totals"]["invoices"] == 1 and got["gstin"] == own
    other = ret(seller, w, period="2001-01")
    assert other["totals"]["invoices"] == 0
    assert (
        call(seller, "get", f"companies/{w['company']}/gstr-1/?gstin=27AAAAA0000A1Z5").status_code
        == 400
    )
    wrong = call(seller, "get", f"companies/{w['company']}/gstr-1/?period=2026-13")
    assert wrong.status_code == 400
