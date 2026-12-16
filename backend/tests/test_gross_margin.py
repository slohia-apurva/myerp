"""Reports › Sales › Item-wise › Gross Margin (Sidharth, 2026-12-16, previews
mockups/gross-margin/1-3): sales less the cost each invoice line carries from its
delivery note, By Item / By Invoice / By Customer, with the lines under each."""

from decimal import Decimal

import pytest

from core.models import Company
from tenancy.context import use_tenant
from tests.test_credit_notes import body as note_body
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401  (fixtures)
from tests.test_sales_register import billed

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/gross-margin/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_gross_margin_three_views(seller, owner, books):  # noqa: F811
    w = books
    inv = billed(seller, w, salesman=w["ravi"])  # 10 ctn at 2,280
    shown = call(seller, "get", f"sales-invoices/{inv['id']}/").json()
    cost = Decimal(shown["lines"][0]["cost"])
    assert cost > 0
    note = call(seller, "post", f"sales-invoices/{inv['id']}/credit-note/", {"kind": "goods_kept"})
    note = note.json()
    kept = note_body(
        note, reason="destroyed", lines=[{"id": note["lines"][0]["id"], "qty": "1"}], submit=True
    )
    assert call(seller, "patch", f"credit-notes/{note['id']}/", kept).status_code == 200

    # Goods not coming back: sales down by one carton, the cost stays sold.
    got = report(owner, w)
    [row] = got["results"]
    margin = Decimal("20520.00") - cost
    assert (row["qty"], row["sales"], Decimal(row["cost"])) == ("9", "20520.00", cost)
    assert Decimal(row["margin"]) == margin
    assert got["totals"]["margin"] == f"{margin:.2f}"
    s = got["summary"]
    assert Decimal(s["margin"]) == margin and s["months"]
    assert any(x["kind"] == "notes" for x in s["watch"])
    # Without credit notes the whole invoice counts.
    assert report(owner, w, notes="0")["results"][0]["sales"] == "22800.00"
    # The lines under an item: the invoice line and the credit note line.
    lines = report(owner, w, lines=row["key"])["results"]
    assert {(x["kind"], x["sales"]) for x in lines} == {
        ("invoice", "22800.00"),
        ("note", "-2280.00"),
    }

    by_invoice = report(owner, w, view="invoice")["results"]
    assert {x["kind"] for x in by_invoice} == {"invoice", "note"}
    one = next(x for x in by_invoice if x["kind"] == "invoice")
    assert one["salesman"]
    [item_line] = report(owner, w, view="invoice", lines=one["key"])["results"]
    assert item_line["code"] and item_line["sales"] == "22800.00"

    [customer] = report(owner, w, view="customer")["results"]
    assert customer["customer"] == "Organic Harvest Foods" and customer["invoices"] == 1
    under = report(owner, w, view="customer", lines=customer["key"])["results"]
    assert len(under) == 2

    assert report(owner, w, name="nothing-like-it")["count"] == 0
    assert report(owner, w, salesman="999999")["count"] == 0
    bad = call(owner, "get", f"companies/{w['company']}/gross-margin/?view=x")
    assert bad.status_code == 400

    pdf = call(owner, "get", f"companies/{w['company']}/gross-margin/pdf/?view=customer")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    from accounts.models import User
    from core import report_kinds

    with use_tenant(w["tenant"]):
        run = report_kinds.Run(
            User.objects.get(email="owner@x.in"),
            Company.objects.get(pk=w["company"]),
            {},
            None,
            TODAY,
        )
        built = report_kinds.get("gross-margin").build(run)
    assert built.rows == 1 and built.pdf


def test_only_owner_and_accounts_see_gross_margin(alpha, seller, world):  # noqa: F811
    from tests.test_sales_orders import client_for

    url = f"companies/{world['company']}/gross-margin/"
    assert call(seller, "get", url).status_code == 403
    accountant = client_for(alpha, "accounts@x.in", "accountant")
    assert call(accountant, "get", url).status_code == 200
