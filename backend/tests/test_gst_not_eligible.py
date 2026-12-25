# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Items not eligible for GST input (Sidharth, 2026-12-24, previews
mockups/gst-not-eligible/1-2): the bill's GST on such an item is added to its
cost instead of Input GST; each line follows its own item."""

from decimal import Decimal as D

import pytest

from core.models import Item, ItemGstRate
from posting import accounts
from posting.service import gl_balance, stock_value
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import _body, _inv_url, g_company, received  # noqa: F401
from tests.test_purchase_orders import TODAY, add_supplier, buyer, call, owner, world  # noqa: F401
from tests.test_reverse_charge import _bill, _url, rcm  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _tick(alpha, pk, on=True):
    with use_tenant(alpha):
        Item.objects.filter(pk=pk).update(gst_not_eligible=on)


def _rows(entries):
    out = {}
    for e in entries:
        row = out.setdefault(e["ledger"], {"debit": D("0"), "credit": D("0"), "why": []})
        row["debit"] += D(e["debit"] or "0")
        row["credit"] += D(e["credit"] or "0")
        row["why"].append(e["why"])
    return out


def test_an_expense_bill_adds_the_gst_to_the_expense(buyer, rcm, alpha):
    _tick(alpha, rcm["amc"])
    body = {**_bill(rcm, "local", "amc", rate="10000", gst="18"), "bill_total": "11800",
            "submit": True}  # fmt: skip
    done = call(buyer, "post", _url(rcm), body)
    assert done.status_code == 201, done.json()
    bill = done.json()
    assert bill["reverse_charge"] is False and bill["total"] == "11800.00"
    assert bill["expense_lines"][0]["gst_not_eligible"] is True
    rows = _rows(bill["entries"])
    assert rows["Freight Inward"]["debit"] == D("11800")
    assert "GST not eligible" in rows["Freight Inward"]["why"][0]
    assert not any(name.startswith("Input ") for name in rows)
    with use_tenant(alpha):
        from core.models import Ledger

        assert gl_balance(Ledger.objects.get(pk=rcm["freight"])) == D("11800")


def test_each_line_of_a_mixed_bill_follows_its_own_item(buyer, rcm, alpha):
    with use_tenant(alpha):
        amc = Item.objects.get(pk=rcm["amc"])
        canteen = Item.objects.create(item_number="SRV-5", name="Staff Canteen", hsn="996331",
                                      item_group=amc.item_group, stock_unit=amc.stock_unit,
                                      maintain_stock=False, item_type=Item.SERVICE,
                                      gst_not_eligible=True)  # fmt: skip
        ItemGstRate.objects.create(item=canteen, valid_from=TODAY.replace(day=1), rate="5")
    body = _bill(rcm, "local", "amc", rate="10000", gst="18")
    body["lines"].append({"item": canteen.pk, "qty": "1", "rate": "4000", "gst_rate": "5"})
    body.update(bill_total="16000", submit=True)
    done = call(buyer, "post", _url(rcm), body)
    assert done.status_code == 201, done.json()
    rows = _rows(done.json()["entries"])
    # AMC: 10,000 + 1,800 input credit; canteen: 4,000 + 200 into the cost.
    assert rows["Freight Inward"]["debit"] == D("14200")
    assert rows["Input CGST"]["debit"] == D("900")
    assert rows["Input SGST"]["debit"] == D("900")


def test_reverse_charge_on_an_item_not_eligible_is_still_paid_but_not_claimed(buyer, rcm, alpha):
    body = {**_bill(rcm, "local", "guard", rate="10000", gst="18"), "bill_total": "10000",
            "submit": True}  # fmt: skip
    bill = call(buyer, "post", _url(rcm), body).json()
    assert bill["reverse_charge"] is True and bill["rcm_input_credit"] is False
    rows = _rows(bill["entries"])
    assert rows["Freight Inward"]["debit"] == D("11800")
    assert rows["Output CGST (Reverse Charge)"]["credit"] == D("900")
    assert not any(name.startswith("Input ") for name in rows)


def test_a_goods_bill_puts_the_gst_into_the_goods_cost(buyer, received, alpha):
    g = received
    _tick(alpha, g["tea"])
    draft = call(buyer, "get", f"{_inv_url(g)}draft-from/?receipt={g['receipt']}").json()
    assert [ln["gst_not_eligible"] for ln in draft["lines"]] == [True, False]
    with use_tenant(alpha):
        before = stock_value(g_company(g))
    made = call(buyer, "post", _inv_url(g), _body(g, draft))
    assert made.status_code == 201, made.json()
    inv = made.json()
    link = f"purchase-invoices/{inv['id']}/"
    done = call(buyer, "patch", link, _body(g, draft, bill_total=inv["total"], submit=True))
    assert done.status_code == 200, done.json()
    inv = done.json()
    tea, box = inv["lines"]
    tea_gst = D(tea["cgst"]) + D(tea["sgst"]) + D(tea["igst"])
    assert tea_gst > 0
    moved = {
        n: D(ln["stock_difference"]) + D(ln["price_difference"])
        for n, ln in (("tea", tea), ("box", box))
    }
    # At the receipt's rates only the tea's GST is new cost (the freight's share
    # just moves between the two lines, as on any bill).
    assert abs(moved["tea"] + moved["box"] - tea_gst) < D("0.05")
    # 450 of the 600 Kg are still in store: three quarters goes to stock.
    assert abs(D(tea["stock_difference"]) - moved["tea"] * 3 / 4) < D("0.05")
    rows = _rows(inv["entries"])
    claimed = sum(
        (rows[n]["debit"] for n in ("Input CGST", "Input SGST", "Input IGST") if n in rows), D("0")
    )
    assert claimed == D(inv["cgst_total"]) + D(inv["sgst_total"]) + D(inv["igst_total"]) - tea_gst
    with use_tenant(alpha):
        company = g_company(g)
        assert gl_balance(accounts.system_ledger(company, accounts.GRNI)) == 0
        assert abs(stock_value(company) - before - D(tea["stock_difference"]) -
                   D(box["stock_difference"])) < D("0.05")  # fmt: skip


def test_the_tick_saves_on_the_item_form(owner, rcm, alpha):
    item = call(owner, "get", f"items/{rcm['guard']}/").json()
    assert item["gst_not_eligible"] is True  # the old "cannot be claimed" setting
    item = call(owner, "get", f"items/{rcm['amc']}/").json()
    assert item["gst_not_eligible"] is False


def test_an_asset_not_eligible_takes_its_gst_into_its_cost(owner, buyer, world, alpha):
    from core.models import Ledger
    from tests.test_fixed_assets import add, add_ledger, asset_line, bill

    vehicles = add_ledger(owner, world["company"], "Vehicles", "Fixed Assets")
    made = add(owner, world, vehicles, name="Staff Car", serial_no="CAR-1", gst_not_eligible=True)
    assert made.status_code == 201, made.json()
    car = made.json()
    assert car["gst_not_eligible"] is True
    url = f"companies/{world['company']}/direct-bills/"
    body = bill(world, [asset_line(car["id"], "800000", hsn="87032291", what="Car", gst="18")],
                total="944000", submit=True)  # fmt: skip
    done = call(buyer, "post", url, body)
    assert done.status_code == 201, done.json()
    rows = _rows(done.json()["entries"])
    assert rows["Vehicles"]["debit"] == D("944000")
    assert not any(name.startswith("Input ") for name in rows)
    got = call(owner, "get", f"fixed-assets/{car['id']}/").json()
    assert got["cost"] == "944000.00"
    with use_tenant(alpha):
        assert gl_balance(Ledger.objects.get(pk=vehicles)) == D("944000")
    # Fixed once a bill is booked to it, so the cost and the books agree.
    changed = call(owner, "patch", f"fixed-assets/{car['id']}/", {"gst_not_eligible": False})
    assert changed.status_code == 400
