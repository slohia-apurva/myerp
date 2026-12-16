"""Reports › Sales › GST and E-invoice › E-invoice and E-way Bill Status (Sidharth,
2026-12-16, preview mockups/einvoice-eway-status/1): every invoice and credit note
with its IRN and e-way bill, and what needs action."""

import datetime

import pytest
from django.utils import timezone

from selling.models import SalesInvoice
from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401  (fixtures)
from tests.test_sales_register import billed

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/einvoice-eway-status/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_missing_irn_then_eway_states(seller, books):  # noqa: F811
    w = books
    inv = billed(seller, w)  # 10 ctn, ₹23,940 with GST, to a registered customer
    got = report(seller, w)
    [row] = got["results"]
    assert (row["number"], row["type"], row["einv"], row["eway"]) == (
        inv["number"],
        "B2B",
        "missing",
        "under",
    )
    assert row["eway_label"] == "Under ₹50,000" and row["action"] == "Download JSON"
    s = got["summary"]
    assert (s["documents"], s["irn_missing"], s["eway_limit"]) == (1, 1, "50000.00")
    assert s["counts"] == {"action": 1, "all": 1, "cancelled": 0}

    # The IRN and an e-way bill typed in, no vehicle yet: Part B is missing.
    with use_tenant(w["tenant"]):
        SalesInvoice.objects.filter(pk=inv["id"]).update(
            irn="a" * 64,
            ack_date=timezone.now(),
            eway_bill_no="123456789012",
            eway_valid_until=timezone.now() + datetime.timedelta(hours=10),
            vehicle_no="",
        )
    [row] = report(seller, w)["results"]
    assert (row["einv_label"], row["eway"], row["action"]) == ("IRN ✓", "part_b", "Add Vehicle")
    # With a vehicle and ten hours left it is expiring.
    with use_tenant(w["tenant"]):
        SalesInvoice.objects.filter(pk=inv["id"]).update(vehicle_no="MH12AB1234")
    got = report(seller, w)
    [row] = got["results"]
    assert (row["eway"], row["action"]) == ("expiring", "Extend")
    assert any(x["kind"] == "window" for x in got["summary"]["watch"])
    # Two days left: all done, gone from "Needs action".
    with use_tenant(w["tenant"]):
        SalesInvoice.objects.filter(pk=inv["id"]).update(
            eway_valid_until=timezone.now() + datetime.timedelta(days=2)
        )
    assert report(seller, w)["count"] == 0
    [row] = report(seller, w, tab="all")["results"]
    assert row["eway_label"] == "Valid"
    assert report(seller, w, tab="all", doc="notes")["count"] == 0
    assert report(seller, w, tab="all", customer_text="nothing-like-it")["count"] == 0

    bad = call(seller, "get", f"companies/{w['company']}/einvoice-eway-status/?tab=x")
    assert bad.status_code == 400
    pdf = call(seller, "get", f"companies/{w['company']}/einvoice-eway-status/pdf/?tab=all")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"


def test_a_buyer_cannot_see_einvoice_status(alpha, world):  # noqa: F811
    from tests.test_sales_orders import client_for

    buyer = client_for(alpha, "buyer-only@x.in", "purchase")
    got = call(buyer, "get", f"companies/{world['company']}/einvoice-eway-status/")
    assert got.status_code == 403
