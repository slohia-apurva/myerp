"""Reports › Sales › MIS › Sales MIS (Sidharth, 2026-12-16, preview mockups/sales-mis/1)."""

from decimal import Decimal

import pytest

from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401  (fixtures)
from tests.test_sales_register import billed

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def mis(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/sales-mis/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()["summary"]


def test_sales_mis_figures(owner, seller, books):  # noqa: F811
    w = books
    billed(seller, w, salesman=w["ravi"])  # 10 ctn at 2,280 = 22,800 before GST
    s = mis(owner, w, **{"from": TODAY.replace(day=1).isoformat(), "to": TODAY.isoformat()})
    assert (s["net"], s["sales"], s["invoices"], s["buyers"], s["new"]) == (
        "22800.00",
        "22800.00",
        1,
        1,
        1,
    )
    assert s["was"] == "0.00" and s["change"] is None
    assert s["show_margin"] is True and s["margin"] is not None
    assert Decimal(s["owed"]) > 0 and s["days_of_sales"] is not None
    assert [c["name"] for c in s["top_customers"]] and s["top_customers"][0]["new"] is True
    assert s["by_group"][0]["share"] == "100.0"
    assert s["salesmen"][0]["name"] == "Ravi" and s["salesmen"][0]["net"] == "22800.00"
    assert s["months"][-1]["value"] == "22800.00"
    assert s["gst"] == "1140.00" and s["irn_missing"] == 1  # B2B invoice without an IRN
    assert any(x["kind"] == "irn" for x in s["watch"])

    # A seller without Accounts sees no gross margin.
    plain = mis(seller, w, compare="none")
    assert plain["show_margin"] is False and plain["margin"] is None and plain["was"] is None

    assert call(owner, "get", f"companies/{w['company']}/sales-mis/?compare=x").status_code == 400
    pdf = call(owner, "get", f"companies/{w['company']}/sales-mis/pdf/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    group = mis(owner, w, group_companies="1")
    assert w["company_name"] in group["companies"] if "company_name" in w else group["companies"]


def test_sales_mis_over_years(owner, seller, books):  # noqa: F811
    w = books
    billed(seller, w)
    got = call(owner, "get", f"companies/{w['company']}/sales-mis/?compare=years_3")
    assert got.status_code == 200, got.json()
    body = got.json()
    assert body["summary"] is None
    y = body["years"]
    assert y["count"] == 3 and len(y["years"]) == 3
    assert y["years"][-1]["net"] == "22800.00" and y["years"][-1]["bills"] == 1
    assert y["years"][0]["has"] is False  # before the books start
    assert y["top_suppliers"][0]["values"][-1] == "22800.00"
    pdf = call(owner, "get", f"companies/{w['company']}/sales-mis/pdf/?compare=years_3")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
