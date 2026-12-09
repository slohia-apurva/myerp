# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""The Owner's home page (Sidharth, 2026-12-09, preview mockups/role-dashboards/3)."""

import pytest

from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_invoices import body, sales_ledger, sent_note
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def home(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/owner-dashboard/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_owner_sees_the_whole_business(owner, seller, books):
    w = books
    note = sent_note(seller, w)
    d = home(owner, w)
    assert d["departments"]["sales"]["to_bill"] == 1
    assert d["figures"]["stock"] != "0.00"  # the goods received for the order
    inv = call(seller, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    sales_ledger(w)
    assert call(seller, "patch", f"sales-invoices/{inv['id']}/", body(inv)).status_code == 200
    done = call(seller, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    d = home(owner, w)
    f = d["figures"]
    assert f["sold"] == "22800.00" and f["owed_in"] == "23940.00"
    assert d["months"][-1]["sold"] == "22800.00" and d["months"][-1]["part"]
    assert d["groups"][0]["share"] == 100 and d["margin"] is not None
    assert d["customers"][0]["value"] == "22800.00"
    assert d["people"][0]["name"] == "Seller" and d["people"][0]["value"] == "22800.00"
    assert d["ages"]["labels"][0] == "Not Due"
    # All group companies: the same, with one company.
    g = home(owner, w, scope="group")
    assert g["scope"] in ("group", "company") and g["figures"]["sold"] == "22800.00"


def test_only_an_owner(seller, world):
    base = f"companies/{world['company']}/owner-dashboard/"
    assert call(seller, "get", base).status_code == 403
