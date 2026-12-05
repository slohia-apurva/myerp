# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Purchase › Supplier Performance (Sidharth, 2026-12-05, preview
mockups/supplier-performance/1)."""

import datetime
from decimal import Decimal as D

import pytest

from buying.models import GoodsReceiptLine, Gstr2bLine, Gstr2bReturn, PurchaseOrder
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_item_purchase_analysis import billed
from tests.test_purchase_invoices import _body, _inv_url, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

FROM = TODAY - datetime.timedelta(days=30)


def report(client, g, **params):
    params.setdefault("from", FROM.isoformat())
    params.setdefault("to", TODAY.isoformat())
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{g['company']}/supplier-performance/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_a_supplier_that_delivered_on_time_and_billed_right(buyer, received):
    g = received
    billed(buyer, g)
    data = report(buyer, g)
    assert data["count"] == 1
    s = data["results"][0]
    assert (s["orders"], s["lines"], s["on_time"], s["filled"], s["lead"]) == (
        1,
        2,
        "100.0",
        "100.0",
        "0.0",
    )
    assert (s["rejected"], s["matched"], s["gst"], s["above"]) == ("0.0", "100.0", None, "0.00")
    assert (s["score"], s["grade"], s["was"]) == (100, "A", None)
    sm = data["summary"]
    assert (sm["rated"], sm["on_time"], sm["grades"]["A"]) == (1, "100.0", 1)
    # Only suppliers with at least so many orders, and a supplier search.
    assert report(buyer, g, least=2)["count"] == 0
    assert report(buyer, g, supplier_text="nobody")["count"] == 0


def test_late_rejected_and_not_in_gstr_2b(buyer, received, alpha):
    g = received
    bill = billed(buyer, g)
    with use_tenant(alpha):
        order = PurchaseOrder.objects.get(receipts__pk=g["receipt"])
        PurchaseOrder.objects.filter(pk=order.pk).update(
            order_date=TODAY - datetime.timedelta(days=10),
            expected_date=TODAY - datetime.timedelta(days=5),
        )
        GoodsReceiptLine.objects.filter(receipt_id=g["receipt"], item__name="CTC Tea").update(
            rejected_qty=D("12")
        )
        # A GSTR-2B for this month without our bill in it.
        ret = Gstr2bReturn.objects.create(
            company_id=g["company"], gstin="19AAAAA0000A1Z5", period=TODAY.replace(day=1)
        )
        Gstr2bLine.objects.create(ret=ret, supplier_gstin="19BBBBB0000B1Z5", number="X", key="x")
    data = report(buyer, g)
    s = data["results"][0]
    assert (s["on_time"], s["avg_late"], s["late_orders"], s["lead"]) == ("0.0", "5.0", 1, "10.0")
    assert s["rejected"] == "1.9" and s["gst"] == "0.0"
    # 35 x 0 + 15 x 100 + 25 x 81 + 15 x 100 + 10 x 50, over 100.
    assert (s["score"], s["grade"]) == (55, "C")
    assert {w["kind"] for w in data["summary"]["watch"]} == {"late"}
    # Grace days: late after 5 days, so on time.
    assert report(buyer, g, late=5)["results"][0]["on_time"] == "100.0"
    detail = report(buyer, g, detail=s["id"])
    assert [x["days"] for x in detail["late"]] == [5, 5]
    assert detail["rejects"][0]["qty"] == "12"
    assert detail["missing_2b"][0]["id"] == bill["id"]
    # Compared with the same dates last year: nothing then.
    assert report(buyer, g, compare="year")["results"][0]["was"] is None


def test_the_print_and_who_may_see_it(buyer, received, alpha):
    g = received
    billed(buyer, g)
    base = f"companies/{g['company']}/supplier-performance"
    got = call(buyer, "get", f"{base}/pdf/?from={FROM.isoformat()}")
    assert got.status_code == 200 and got.content.startswith(b"%PDF")
    assert call(buyer, "get", f"{base}/?compare=never").status_code == 400
    sales = client_for(alpha, "sales@x.in", "sales")
    assert call(sales, "get", f"{base}/").status_code == 403
