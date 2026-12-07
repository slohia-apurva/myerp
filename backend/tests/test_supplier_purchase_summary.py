# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Purchase › Supplier-wise Purchase Summary (Sidharth, 2026-12-02, preview
mockups/supplier-purchase-summary/1)."""

import datetime
from decimal import Decimal as D

import pytest

from buying.models import DebitNote, PurchaseInvoice
from core.models import Item, Party
from tenancy.context import use_tenant
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401
from tests.test_purchase_register import bill

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

START = TODAY.replace(day=1)
END = (START + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1)
BEFORE = (START - datetime.timedelta(days=1)).replace(day=1)


def report(client, w, **params):
    params.setdefault("from", START.isoformat())
    params.setdefault("to", END.isoformat())
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/supplier-purchase-summary/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


@pytest.fixture
def bought(world, alpha):
    w = world
    with use_tenant(alpha):
        first = bill(w, number="PI-1", bill_no="L-1", parts=[("5", "1000.00")])
        bill(w, number="PI-2", bill_no="L-2", parts=[("5", "2000.00")])
        bill(w, supplier="far", number="PI-3", bill_no="F-1", parts=[("5", "3000.00")])
        bill(w, number="PI-0", bill_no="L-0", day=BEFORE, parts=[("5", "2000.00")])
        bill(w, number="PI-9", bill_no="L-9", status="draft", parts=[("5", "9000.00")])
        DebitNote.objects.create(
            company=first.company, supplier=first.supplier, branch=first.branch, invoice=first,
            number="DN-1", note_date=TODAY, status=DebitNote.SUBMITTED, taxable_total=D("500"),
        )  # fmt: skip
    return w


def test_one_line_per_supplier_against_the_earlier_period(buyer, bought):
    w = bought
    data = report(buyer, w)
    rows = {r["name"]: r for r in data["results"]}
    assert [r["name"] for r in data["results"]] == ["Assam Leaf Estates", "Darjeeling Tea Traders"]
    local, far = rows["Darjeeling Tea Traders"], rows["Assam Leaf Estates"]
    # Two bills of 1,000 and 2,000 less a 500 debit note; the draft is left out.
    assert (local["bills"], local["taxable"], local["notes"], local["net"]) == (
        2,
        "3000.00",
        "-500.00",
        "2500.00",
    )
    assert (local["gst"], local["tds"]) == ("150.00", "3.00")
    assert (local["prev_net"], local["change"], local["new"]) == ("2000.00", "25.0", False)
    assert (far["new"], far["state"], far["share"]) == (True, "Assam", "54.5")
    assert local["gstin"] and float(local["owed"]) > 0
    s = data["summary"]
    assert (s["suppliers"], s["new"], s["net"], s["notes"]) == (2, 1, "5500.00", "500.00")
    assert s["change"] == "175.0"
    assert {x["state"] for x in s["by_state"]} == {"Assam", "Maharashtra"}
    assert any(x["kind"] == "big" for x in s["watch"])
    # Debit notes left out; no comparison.
    assert report(buyer, w, notes=0, compare="none")["results"][1]["net"] == "3000.00"
    # The items bought from a supplier.
    items = report(buyer, w, items=local["key"])["results"]
    assert [(x["name"], x["value"]) for x in items] == [("CTC Tea", "3000.00")]
    # Searches and sort on the server.
    assert [r["name"] for r in report(buyer, w, supplier="darj")["results"]] == [
        "Darjeeling Tea Traders"
    ]
    assert report(buyer, w, sort="net")["results"][0]["name"] == "Darjeeling Tea Traders"


def test_same_pan_joins_ledgers_and_an_item_group_narrows(buyer, bought, alpha):
    w = bought
    with use_tenant(alpha):
        Party.objects.filter(ledgers__pk=w["far"]).update(pan="AAPFD1234F")
        group = Item.objects.get(pk=w["tea"]).item_group_id
        PurchaseInvoice.objects.filter(number="PI-3").update(kind=PurchaseInvoice.DIRECT)
    joined = report(buyer, w, same_pan=1)["results"]
    assert len(joined) == 1
    assert (joined[0]["name"], joined[0]["net"]) == ("Assam Leaf Estates + 1 more", "5500.00")
    # Bills without a GRN left out.
    assert [r["name"] for r in report(buyer, w, direct=0)["results"]] == ["Darjeeling Tea Traders"]
    # An item group: figures from its lines; TDS is not shown.
    data = report(buyer, w, group=group)
    assert data["tds_shown"] is False
    assert {r["name"]: r["taxable"] for r in data["results"]} == {
        "Assam Leaf Estates": "3000.00",
        "Darjeeling Tea Traders": "3000.00",
    }


def test_the_print_and_who_may_see_it(buyer, bought, alpha):
    w = bought
    for extra in ("", "&compare=none&same_pan=1", "&compare=last_year&notes=0"):
        got = call(
            buyer, "get", f"companies/{w['company']}/supplier-purchase-summary/pdf/?x=1{extra}"
        )
        assert got.status_code == 200
        assert got.content.startswith(b"%PDF")
    bad = call(buyer, "get", f"companies/{w['company']}/supplier-purchase-summary/?compare=x")
    assert bad.status_code == 400
    sales = client_for(alpha, "sales@x.in", "sales")
    got = call(sales, "get", f"companies/{w['company']}/supplier-purchase-summary/")
    assert got.status_code == 403


def test_years_side_by_side(buyer, world, alpha):
    """ "Compare With" "Last 3 years": a column per year (Sidharth, 2026-12-07)."""
    from buying.purchase_mis import _back

    w = world
    with use_tenant(alpha):
        bill(w, number="PI-1", bill_no="L-1", day=TODAY, parts=[("5", "1210.00")])
        bill(w, number="PI-2", bill_no="L-2", day=_back(TODAY), parts=[("5", "1100.00")])
        bill(w, number="PI-3", bill_no="L-3", day=_back(_back(TODAY)), parts=[("5", "1000.00")])
        bill(
            w,
            supplier="far",
            number="PI-4",
            bill_no="F-1",
            day=_back(TODAY),
            parts=[("5", "900.00")],
        )
    day = TODAY.isoformat()
    data = report(buyer, w, compare="years_3", **{"from": day, "to": day})
    assert data["summary"] is None
    y = data["years"]
    assert y["values"] == ["1000.00", "2000.00", "1210.00"] and y["counts"] == [1, 2, 1]
    assert (y["new"], y["stopped"], y["stopped_value"]) == (0, 1, "900.00")
    assert any(x["kind"] == "stopped" for x in y["watch"])
    rows = {r["name"]: r for r in data["results"]}
    local, far = rows["Darjeeling Tea Traders"], rows["Assam Leaf Estates"]
    assert [c and c["net"] for c in local["years"]] == ["1000.00", "1100.00", "1210.00"]
    assert (local["growth"], local["share"], local["years"][-1]["bills"]) == ("10.0", "100.0", 1)
    assert local["since"] == y["labels"][0]  # its first bill is two years back
    assert far["years"][-1] is None and far["growth"] is None  # stopped: blank this year
    assert [r["name"] for r in data["results"]] == ["Darjeeling Tea Traders", "Assam Leaf Estates"]
    assert data["totals"]["values"] == ["1000.00", "2000.00", "1210.00"]
    assert report(buyer, w, compare="years_3", sort="-y1")["results"][0]["name"] == (
        "Darjeeling Tea Traders"
    )
    # Opening a line: score and main item per year (no orders here, so no score).
    detail = report(buyer, w, compare="years_3", detail=local["key"], **{"from": day, "to": day})
    assert [d and d["score"] for d in detail["results"]] == [None, None, None]
    got = call(
        buyer, "get", f"companies/{w['company']}/supplier-purchase-summary/pdf/?compare=years_5"
    )
    assert got.status_code == 200 and got.content.startswith(b"%PDF")
