# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Stock › Customer Item Stock Report and Customer Item Summary
(Sidharth, 2026-12-05, mockups/customer-stock-report): the stock of every item
marked with a customer, in all group companies, grouped by Item Group."""

import datetime
from decimal import Decimal as D

import pytest

from core import customer_item_stock as cis_stock
from core import customer_item_summary as cis
from core.models import Branch, Company, Item, Party, PartyItemName, WarehouseLocation
from posting.service import StockLine, Voucher, post
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def tagged(received, alpha):
    """The received tea is a white-label pack for Chai Bliss, who call it CB-ACTC."""
    g = received
    with use_tenant(alpha):
        party = Party.objects.create(name="Chai Bliss Foods", customer_number="CUST-0901")
        tea = Item.objects.get(pk=g["tea"])
        tea.stock_report_customer = party
        tea.save()
        PartyItemName.objects.create(item=tea, party=party, code="CB-ACTC")
    return {**g, "party": party.pk}


def test_the_stock_report_lists_items_by_group_and_batch(owner, tagged, alpha):
    g = tagged
    got = call(owner, "get", f"customer-item-stock/?customer={g['party']}&on={TODAY}")
    assert got.status_code == 200, got.json()
    (group,) = got.json()["groups"]
    with use_tenant(alpha):
        tea = Item.objects.select_related("item_group").get(pk=g["tea"])
    assert group["group"] == tea.item_group.name
    (line,) = group["lines"]
    keys = ("item_number", "customer_code", "batch", "qty", "unit")
    assert [line[k] for k in keys] == [tea.item_number, "CB-ACTC", "DTT-26-118", "450", "kg"]
    # Nothing before the goods came.
    before = TODAY - datetime.timedelta(days=1)
    assert (
        call(owner, "get", f"customer-item-stock/?customer={g['party']}&on={before}").json()[
            "groups"
        ]
        == []
    )
    # The server builds the same tables for print and, later, the report scheduler.
    with use_tenant(alpha):
        (sheet,) = cis_stock.sheets(Party.objects.get(pk=g["party"]), TODAY)
    assert sheet["columns"] == cis_stock.COLUMNS
    assert sheet["rows"][0][4:] == ["DTT-26-118", "450", "kg"]
    # Only customers; a customer is required.
    with use_tenant(alpha):
        seller = Party.objects.create(name="Estate", vendor_number="VEND-0901").pk
    assert call(owner, "get", f"customer-item-stock/?customer={seller}").status_code == 400
    assert call(owner, "get", "customer-item-stock/").status_code == 400


def test_the_item_summary_leaves_out_moves_inside_the_group(owner, tagged, alpha):
    """Opening, inwards, outwards, closing for a period; an entry whose moves add
    up to nothing (a transfer, a move between bins) counts in neither."""
    g = tagged
    got = call(
        owner, "get", f"customer-item-summary/?customer={g['party']}&from={TODAY}&to={TODAY}"
    ).json()
    (line,) = got["groups"][0]["lines"]
    # Received 600 and issued 150 in the period.
    assert (line["opening"], line["inwards"], line["outwards"], line["closing"]) == (
        "0", "600", "150", "450",
    )  # fmt: skip
    assert line["customer_code"] == "CB-ACTC"
    with use_tenant(alpha):
        company = Company.objects.get(pk=g["company"])
        branch = Branch.objects.get(pk=g["branch"])
        tea = Item.objects.get(pk=g["tea"])
        bin1 = WarehouseLocation.objects.get(pk=g["bin1"])
        batch = tea.batches.get(number="DTT-26-118")
        later = TODAY + datetime.timedelta(days=1)
        post(
            Voucher(company, branch, later, "stock_transfer", 99, "ST-99"),
            stock=[
                StockLine(tea, bin1, D("-50"), D("0"), batch=batch),
                StockLine(tea, bin1, D("50"), D("0"), batch=batch),
            ],
        )
        (g1,) = cis.summary(Party.objects.get(pk=g["party"]), later, later)
        (line,) = g1["lines"]
        assert (line["opening"], line["inwards"], line["outwards"], line["closing"]) == (
            D("450"), 0, 0, D("450"),
        )  # fmt: skip
    wrong = call(
        owner, "get", f"customer-item-summary/?customer={g['party']}&from={later}&to={TODAY}"
    )
    assert wrong.status_code == 400
