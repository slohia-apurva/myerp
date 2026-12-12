# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Freight and CHA bills added to the goods' cost (Sidharth, 2026-12-12,
preview mockups/freight-into-cost/1): a charge item's "Add to Stock Cost"
decides; the cost follows the goods named in "Expense Against"."""

from decimal import Decimal as D

import pytest

from core.models import Item, Ledger
from posting import accounts
from posting.service import gl_balance, stock_value
from selling.models import SalesInvoice
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import _body, _inv_url, g_company, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _goods_bill(buyer, g):
    draft = call(buyer, "get", f"{_inv_url(g)}draft-from/?receipt={g['receipt']}").json()
    inv = call(buyer, "post", _inv_url(g), _body(g, draft)).json()
    done = call(buyer, "patch", f"purchase-invoices/{inv['id']}/",
                _body(g, draft, bill_total=inv["total"], submit=True))  # fmt: skip
    assert done.status_code == 200, done.json()
    return done.json()


def _freight_bill(g, freight, against, submit=True, rate="6300"):
    return {
        "supplier": g["local"],
        "branch": g["branch"],
        "bill_no": "SR/1182",
        "bill_date": TODAY.isoformat(),
        "lines": [{"item": freight.pk, "qty": "1", "rate": rate, "gst_rate": "18"}],
        "against": against,
        "bill_total": str(D(rate) * D("1.18")),
        "submit": submit,
    }


def test_a_freight_bill_goes_into_the_goods_cost_and_follows_them(buyer, owner, received, alpha):
    g = received
    goods = _goods_bill(buyer, g)
    with use_tenant(alpha):
        freight = Item.objects.get(item_number="ITEM-81")  # Add to Stock Cost: By Quantity
        company = g_company(g)
        ppd = accounts.system_ledger(company, accounts.PRICE_DIFFERENCE)
        before, ppd_before = stock_value(company), gl_balance(ppd)

    setup = call(buyer, "get", f"companies/{g['company']}/direct-bills/setup/").json()
    assert next(i for i in setup["items"] if i["id"] == freight.pk)["stock_cost"] == "By Quantity"

    # Submit needs the goods it was spent for.
    bills = f"companies/{g['company']}/direct-bills/"
    refused = call(buyer, "post", bills, _freight_bill(g, freight, []))
    assert refused.status_code == 400 and "Goods This Cost Is For" in str(refused.json())

    one = [{"kind": "purchase_invoice", "bill": goods["id"]}]
    made = call(buyer, "post", bills, _freight_bill(g, freight, one))
    assert made.status_code == 201, made.json()
    bill = made.json()
    assert bill["stock_cost"] == "6300.00"
    assert bill["expense_lines"][0]["what"] == "Stock cost · By Quantity"
    assert bill["against"][0]["amount"] == "6300.00"
    # By quantity over 600 Kg of tea and 30 packets: tea 6,000, packets 300. Of the tea,
    # 150 Kg were used (a test issue, booked to Purchase Price Difference): 1,500.
    with use_tenant(alpha):
        assert stock_value(company) == before + D("4800.00")
        assert gl_balance(ppd) == ppd_before + D("1500.00")
        supplier = Ledger.objects.get(pk=g["local"])
        assert gl_balance(supplier) == -(D(goods["total"]) + D("7434.00"))
    went = call(buyer, "get", f"companies/{g['company']}/cost-follow/?kind=purchase_invoice"
                f"&id={bill['id']}").json()["rows"]  # fmt: skip
    assert sum(D(r["value"]) for r in went) == D("6300.00")

    # The tags are locked now, and the goods bill cannot go while the freight is on it.
    put = call(buyer, "put", f"purchase-invoices/{bill['id']}/expense-against/", {"against": []})
    assert put.status_code == 400 and "cancel the bill" in str(put.json())
    gone = call(owner, "post", f"purchase-invoices/{goods['id']}/cancel/", {"reason": "x"})
    assert gone.status_code == 400 and bill["number"] in str(gone.json())

    # Cancelling the freight bill takes it all back.
    back = call(owner, "post", f"purchase-invoices/{bill['id']}/cancel/", {"reason": "Wrong"})
    assert back.status_code == 200, back.json()
    with use_tenant(alpha):
        assert stock_value(company) == before
        assert gl_balance(ppd) == ppd_before


def test_stock_cost_names_goods_bills_only_and_adds_up(buyer, received, alpha):
    g = received
    goods = _goods_bill(buyer, g)
    with use_tenant(alpha):
        freight = Item.objects.get(item_number="ITEM-81")
        sale = SalesInvoice.objects.create(
            company_id=g["company"],
            customer=Ledger.objects.get(pk=g["local"]),
            branch_id=g["branch"],
            invoice_date=TODAY,
            number="AOL/SI/0099",
            status="submitted",
            taxable_total=D("50000"),
            total=D("56000"),
        )
    bills = f"companies/{g['company']}/direct-bills/"
    to_sale = [{"kind": "sales_invoice", "bill": sale.pk}]
    refused = call(buyer, "post", bills, _freight_bill(g, freight, to_sale, submit=False))
    assert refused.status_code == 400 and "purchase bill of the goods" in str(refused.json())

    split = [
        {"kind": "purchase_invoice", "bill": goods["id"], "amount": "3000"},
        {"kind": "purchase_invoice", "bill": goods["id"], "amount": "1000"},
    ]
    refused = call(buyer, "post", bills, _freight_bill(g, freight, split))
    assert refused.status_code == 400  # the same bill twice

    with use_tenant(alpha):
        freight.add_to_stock = Item.NO_STOCK_COST  # now an expense, as before
        freight.save()
        company = g_company(g)
        before = stock_value(company)
    made = call(buyer, "post", bills, _freight_bill(g, freight, to_sale))
    assert made.status_code == 201, made.json()
    assert made.json()["stock_cost"] == "0.00"
    with use_tenant(alpha):
        assert stock_value(company) == before
