# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Purchase › MIS › Purchase MIS (Sidharth, 2026-12-06, preview
mockups/purchase-mis/1)."""

import datetime

import pytest

from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_item_purchase_analysis import billed
from tests.test_purchase_invoices import received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, g, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{g['company']}/purchase-mis/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_figures_months_tops_ages_and_watch(buyer, received):
    g = received
    billed(buyer, g)
    s = report(buyer, g)["summary"]
    # From 1 April to today, against the same days last year.
    fy = TODAY.year if TODAY.month >= 4 else TODAY.year - 1
    assert (s["start"], s["end"]) == (f"{fy}-04-01", TODAY.isoformat())
    assert s["compare"] == "last_year"
    # The bill's taxable value, charges included; 600 Kg tea and 30 boxes as goods.
    assert (s["net"], s["was"], s["change"], s["bills"], s["suppliers"]) == (
        "156900.00",
        "0.00",
        None,
        1,
        1,
    )
    assert s["months"][-1]["value"] == "156900.00" and s["months"][-1]["bills"] == 1
    assert sum(1 for m in s["months"] if m["value"] != "0.00") == 1
    assert s["top_suppliers"][0] == {
        "name": "Darjeeling Tea Traders",
        "value": "156900.00",
        "share": "100.0",
    }
    assert [(x["name"], x["value"]) for x in s["top_items"]] == [
        ("CTC Tea", "150000.00"),
        ("Tea Box", "600.00"),
    ]
    assert s["by_group"] == [{"name": "General", "value": "150600.00", "share": "100.0"}]
    # The whole bill is owed and not yet due; this month's GSTR-2B is not out yet.
    assert (s["owed"], s["overdue"]) == ("165642.00", "0.00")
    assert s["ages"][0] == {"label": "Not Due", "value": "165642.00"}
    assert (s["gst"], s["gst_awaited"], s["gst_in_pct"]) == ("8742.00", "8742.00", None)
    assert not [w for w in s["watch"] if w["kind"] == "gstr2b"]
    # Seen two months on, the GSTR-2B is out and the bill is not in it.
    later = (TODAY + datetime.timedelta(days=62)).isoformat()
    s = report(buyer, g, to=later)["summary"]
    assert (s["gst_missing"], s["gst_in_pct"]) == ("8742.00", "0.0")
    (w,) = [w for w in s["watch"] if w["kind"] == "gstr2b"]
    assert w["report"] == "gstr-2b" and w["text"].startswith("1 bill, ₹8,742.00 GST input")


def test_compare_choices_branches_and_group_companies(buyer, received):
    g = received
    billed(buyer, g)
    this_month = TODAY.replace(day=1).isoformat()
    s = report(buyer, g, **{"from": this_month, "compare": "previous"})["summary"]
    assert s["net"] == "156900.00" and s["was"] == "0.00"
    assert len(s["months"]) == 1
    s = report(buyer, g, compare="none")["summary"]
    assert s["was"] is None and s["span_label"] == ""
    assert all(m["was"] is None for m in s["months"])
    # The bill's branch has it; another branch has nothing.
    data = report(buyer, g, compare="none")
    others = [b["id"] for b in data["branches"] if b["id"] != g["branch"]]
    if others:
        assert report(buyer, g, branch=others[0])["summary"]["net"] == "0.00"
    assert report(buyer, g, branch=g["branch"])["summary"]["net"] == "156900.00"
    # Every company of the group the person may see.
    s = report(buyer, g, group_companies="1")["summary"]
    assert s["net"] == "156900.00" and len(s["companies"]) >= 1


def test_the_print_and_who_may_see_it(buyer, received, alpha):
    g = received
    billed(buyer, g)
    base = f"companies/{g['company']}/purchase-mis"
    got = call(buyer, "get", f"{base}/pdf/?compare=previous")
    assert got.status_code == 200 and got.content.startswith(b"%PDF")
    assert call(buyer, "get", f"{base}/?compare=never").status_code == 400
    assert call(buyer, "get", f"{base}/?branch=999999").status_code == 400
    assert call(buyer, "get", f"{base}/?from=2026-05-01&to=2026-04-01").status_code == 400
    sales = client_for(alpha, "sales@x.in", "sales")
    assert call(sales, "get", f"{base}/").status_code == 403


def test_last_years_side_by_side(buyer, received, alpha):
    from buying.models import PurchaseInvoice
    from buying.purchase_mis import _back
    from tenancy.context import use_tenant

    g = received
    billed(buyer, g)
    with use_tenant(alpha):  # the bill moved to the same day last year
        PurchaseInvoice.objects.filter(company_id=g["company"]).update(posting_date=_back(TODAY))
    data = report(buyer, g, compare="years_3")
    assert data["summary"] is None
    y = data["years"]
    fy = TODAY.year if TODAY.month >= 4 else TODAY.year - 1
    assert y["labels"] == [f"{fy - k}-{(fy - k + 1) % 100:02d}" for k in (2, 1, 0)]
    before, last, now = y["years"]
    assert before["net"] is None and before["has"] is False  # before the books
    assert (last["net"], last["bills"], last["suppliers"], last["items"]) == (
        "156900.00",
        1,
        1,
        2,
    )
    assert last["gst"] == "8742.00" and last["avg_bill"] == "156900.00"
    assert now["net"] is None and now["growth"] is None
    # The month of the bill, a year back, lines up with this month.
    assert y["months"][-1]["values"] == [None, "156900.00", None]
    assert y["growth"]["net"] is None  # nothing this year to grow to
    assert y["top_suppliers"] == []  # none billed this year
    got = call(buyer, "get", f"companies/{g['company']}/purchase-mis/pdf/?compare=years_5")
    assert got.status_code == 200 and got.content.startswith(b"%PDF")
