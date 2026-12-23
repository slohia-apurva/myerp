"""A customer's Invoice Discount (Sidharth, 2026-12-22, preview
mockups/invoice-discount/1): a % on the customer, per company, taken off the items
before GST on the Sales Order and Sales Invoice. Items ticked "No Invoice Discount"
and charges keep their full value. Sales are booked net of it (no discount ledger),
the e-invoice carries each line's share, and a credit note gives back the
discounted value."""

import json
from decimal import Decimal

import pytest

from core.models import Item, Ledger
from tenancy.context import use_tenant
from tests.test_credit_notes import entries as note_entries
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_invoices import FREIGHT, entries, sales_ledger, sent_note
from tests.test_sales_orders import (  # noqa: F401  (fixtures)
    call,
    order,
    owner,
    seller,
    url,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def give(w, pct: str, customer="local"):
    with use_tenant(w["tenant"]):
        Ledger.objects.filter(pk=w[customer]).update(invoice_discount_pct=Decimal(pct))


def test_kept_per_company_on_customers_only(owner, world):  # noqa: F811
    link = f"ledgers/{world['local']}/"
    done = call(owner, "patch", link, {"party": {"invoice_discount_pct": "2.5"}})
    assert done.status_code == 200, done.json()
    assert done.json()["party"]["invoice_discount_pct"] == "2.50"
    cleared = call(owner, "patch", link, {"party": {"invoice_discount_pct": None}})
    assert cleared.json()["party"]["invoice_discount_pct"] == "0.00"
    too_much = call(owner, "patch", link, {"party": {"invoice_discount_pct": "101"}})
    assert too_much.status_code == 400
    supplier = f"ledgers/{world['maker']}/"
    refused = call(owner, "patch", supplier, {"party": {"invoice_discount_pct": "2"}})
    assert refused.status_code == 400 and "Only customers" in str(refused.json())


def test_order_takes_it_off_items_before_gst_but_not_excluded_items(seller, world):  # noqa: F811
    w = world
    give(w, "2")
    with use_tenant(w["tenant"]):
        Item.objects.filter(pk=w["loose"]).update(no_invoice_discount=True)
    made = call(seller, "post", url(w), order(w))
    assert made.status_code == 201, made.json()
    so = made.json()
    # Tea: 25 ctn × 2,280 = 57,000 less 2% = 55,860. Loose Leaf is ticked "No
    # Invoice Discount": 5,130 stays. Both at 5% GST on the value after discount.
    tea, loose = so["lines"]
    assert (tea["discount_pct"], tea["discount"], tea["taxable"]) == ("2", "1140.00", "55860.00")
    assert (loose["discount_pct"], loose["discount"], loose["taxable"]) == ("0", "0.00", "5130.00")
    assert (so["discount_pct"], so["discount_total"], so["discount_pcts"]) == (
        "2",
        "1140.00",
        ["2"],
    )
    assert so["taxable_total"] == "60990.00"
    assert so["cgst_total"] == so["sgst_total"] == "1524.75"  # 2,793 + 256.50, halved
    assert so["total"] == "64040.00"
    # The order keeps its discount; a change on the customer reaches new orders only.
    give(w, "5")
    again = call(seller, "patch", f"sales-orders/{so['id']}/", order(w))
    assert again.status_code == 200, again.json()
    assert again.json()["discount_total"] == "1140.00"
    fresh = call(seller, "post", url(w), order(w)).json()
    assert fresh["discount_pct"] == "5" and fresh["discount_total"] == "2850.00"


def test_the_minimum_counts_the_items_before_discount(seller, world):  # noqa: F811
    from selling.hold import below_minimum
    from selling.models import SalesOrder

    w = world
    give(w, "10")
    with use_tenant(w["tenant"]):
        Ledger.objects.filter(pk=w["local"]).update(min_order_value=Decimal("60000"))
    so = call(seller, "post", url(w), order(w)).json()  # 62,130 before, 56,430 after
    with use_tenant(w["tenant"]):
        assert not below_minimum(SalesOrder.objects.get(pk=so["id"]))


def test_invoice_posts_net_sales_einvoice_and_credit_note(seller, owner, books):  # noqa: F811
    w = books
    give(w, "2")
    charges = [{"item": w[FREIGHT], "basis": "fixed", "rate": "500"}]
    note = sent_note(seller, w, charges=charges)
    # The challan's value is after the discount too: 22,800 less 456.
    assert note["taxable_total"] == "22344.00"
    inv = call(seller, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    [line] = inv["lines"]
    assert (line["rate"], line["discount_pct"], line["discount"], line["taxable"]) == (
        "2280",
        "2",
        "456.00",
        "22344.00",
    )
    # Freight is not discounted: 500 at 18%.
    assert [c["amount"] for c in inv["charges"]] == ["500.00"]
    assert (inv["items_gross"], inv["discount_total"], inv["discount_pcts"]) == (
        "22800.00",
        "456.00",
        ["2"],
    )
    assert inv["taxable_total"] == "22844.00"
    assert inv["cgst_total"] == inv["sgst_total"] == "603.60"  # 558.60 + 45
    assert inv["total"] == "24051.00"
    sales_ledger(w)
    done = call(seller, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    billed = done.json()
    # Booked net: the Sales Ledger gets the value after discount, no discount ledger.
    posted = entries(w, billed["id"])
    assert ("Organic Harvest Foods", Decimal("24051.00"), Decimal("0.00")) in posted
    assert ("Sales Tea", Decimal("0.00"), Decimal("22844.00")) in posted
    assert ("Output CGST", Decimal("0.00"), Decimal("603.60")) in posted
    assert not [e for e in posted if "discount" in e[0].lower()]
    # The e-invoice gives the line's value, its discount and the value after it.
    got = seller.get(f"/api/v1/sales-invoices/{billed['id']}/json/", HTTP_HOST="alpha.localhost")
    item = json.loads(got.content)[0]["ItemList"][0]
    assert (item["TotAmt"], item["Discount"], item["AssAmt"]) == (22800.0, 456.0, 22344.0)
    # The print shows the discount in the totals.
    pdf = seller.get(f"/api/v1/sales-invoices/{billed['id']}/pdf/", HTTP_HOST="alpha.localhost")
    assert pdf.status_code == 200

    # 2 cartons back: credited at the discounted value, 4,560 less 91.20.
    made = call(
        seller, "post", f"sales-invoices/{billed['id']}/credit-note/", {"kind": "goods_back"}
    )
    assert made.status_code == 201, made.json()
    cn = made.json()
    [cl] = cn["lines"]
    saved = call(
        seller,
        "patch",
        f"credit-notes/{cn['id']}/",
        {
            "kind": cn["kind"],
            "reason": cn["reason"],
            "note_date": billed["invoice_date"],
            "lines": [{"id": cl["id"], "qty": "2"}],
        },
    )
    assert saved.status_code == 200, saved.json()
    got = saved.json()
    assert (got["lines"][0]["discount"], got["taxable_total"]) == ("91.20", "4468.80")
    assert got["cgst_total"] == got["sgst_total"] == "111.72"
    sub = call(seller, "post", f"credit-notes/{cn['id']}/submit/", {})
    assert sub.status_code == 200, sub.json()
    assert ("Sales Tea", Decimal("4468.80"), Decimal("0.00")) in note_entries(w, cn["id"])
