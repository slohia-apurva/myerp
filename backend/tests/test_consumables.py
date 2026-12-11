# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Consumables (Sidharth, 2026-12-10/11, mockups/consumables 1-4): stock is kept
at nil value; the Goods Receipt books what they cost to the item's Expense
Account; issues move quantity only; bill differences, returns and debit notes
go back to that same Expense Account. The item alone decides."""

from decimal import Decimal as D

import pytest

from core.models import Branch, Company, Item, Ledger, WarehouseLocation
from posting import accounts
from posting.models import GLEntry, StockMove
from posting.service import StockLine, Voucher, gl_balance, on_hand, post, stock_value
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import _body, _inv_url  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401
from tests.test_purchase_returns import _dn_url, _ret_url

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def consumable(grn, alpha):
    """The Tea Box of the receipt fixture made a consumable (packing material)."""
    with use_tenant(alpha):
        Item.objects.filter(pk=grn["box"]).update(consumable=True)
        cogs = Ledger.objects.get(company_id=grn["company"], name="Cost of Tea")
    return {**grn, "cogs": cogs.pk}


def _entries(kind, pk):
    rows = GLEntry.objects.filter(voucher_type=kind, voucher_id=pk, is_reversal=False)
    out = {}
    for e in rows.select_related("ledger"):
        dr, cr = out.get(e.ledger.name, (D(0), D(0)))
        out[e.ledger.name] = (dr + e.debit, cr + e.credit)
    return out


def test_a_receipt_books_a_consumable_as_used_and_keeps_its_quantity(store, consumable, alpha):
    g = consumable
    done = call(store, "post", url(g), receipt(g, [tea_line(g), box_line(g)], submit=True))
    assert done.status_code == 201, done.json()
    body = done.json()
    tea, box = body["lines"]
    # The box line still carries what it cost (900 with its freight): that went to GRNI.
    assert (tea["value"], box["value"]) == ("156000.00", "900.00")
    assert body["stock_value"] == "156000.00"  # the consumable adds nothing to stock
    with use_tenant(alpha):
        got = _entries("goods_receipt", body["id"])
        assert got["Stock"] == (D("156000.00"), 0)
        assert got["Cost of Tea"] == (D("900.00"), 0)
        assert got["Goods Received but Bills not Received"] == (0, D("156900.00"))
        move = StockMove.objects.get(voucher_type="goods_receipt", item_id=g["box"])
        assert (move.qty, move.value, move.valued) == (D("30"), 0, False)
        box_item = Item.objects.get(pk=g["box"])
        area = WarehouseLocation.objects.get(pk=g["area"])
        assert on_hand(box_item, area, None) == 30
        company = Company.objects.get(pk=g["company"])
        before = stock_value(company)
        # Any issue of it moves quantity only, whatever the document asks.
        voucher = Voucher(company, Branch.objects.get(pk=g["branch"]), TODAY, "test_issue", 1,
                          "ISSUE-1")  # fmt: skip
        out = post(voucher, stock=[StockLine(box_item, area, D("-4"))])
        assert out.stock_values == [0] and out.gl == []
        assert on_hand(box_item, area, None) == 26 and stock_value(company) == before
        # Never more than there is.
        with pytest.raises(Exception, match="Only 26"):
            post(
                Voucher(company, voucher.branch, TODAY, "test_issue", 2, "ISSUE-2"),
                stock=[StockLine(box_item, area, D("-27"))],
            )


def test_bill_return_and_debit_note_go_back_to_the_expense_account(store, buyer, consumable, alpha):
    g = consumable
    done = call(store, "post", url(g), receipt(g, [tea_line(g), box_line(g)], submit=True))
    g = {**g, "receipt": done.json()["id"]}
    # A dearer bill: Rs 25 a box against 20 (150 more); the bill spreads the
    # freight by value where the receipt spread it by quantity (264 less on the
    # boxes). The box line's difference, -113.86, goes to "Cost of Tea".
    draft = call(buyer, "get", f"{_inv_url(g)}draft-from/?receipt={g['receipt']}").json()
    draft["lines"][1]["rate"] = "25"
    inv = call(buyer, "post", _inv_url(g), _body(g, draft)).json()
    inv = call(buyer, "patch", f"purchase-invoices/{inv['id']}/",
               _body(g, draft, bill_total=inv["total"], submit=True))  # fmt: skip
    assert inv.status_code == 200, inv.json()
    inv = inv.json()
    with use_tenant(alpha):
        got = _entries("purchase_invoice", inv["id"])
        assert got["Cost of Tea"] == (0, D("113.86"))
        assert "Purchase Price Difference" not in got

    # 3 boxes go back: their receipt value (90 with freight) comes off "Cost of Tea".
    lines = call(store, "get", f"{_ret_url(g)}draft-from/?receipt={g['receipt']}").json()["lines"]
    body = {"receipt": g["receipt"], "return_date": TODAY.isoformat(), "reason": "damaged",
            "submit": True,
            "lines": [{"receipt_line": ln["receipt_line"], "location": ln["location"],
                       "batch": ln["batch"], "qty": "3" if ln["item_name"] == "Tea Box" else "0"}
                      for ln in lines]}  # fmt: skip
    ret = call(store, "post", _ret_url(g), body)
    assert ret.status_code == 201, ret.json()
    ret = ret.json()
    entries = {e["ledger"]: (e["debit"], e["credit"]) for e in ret["entries"]}
    assert entries == {
        "Goods Received but Bills not Received": ("90.00", "0.00"),
        "Cost of Tea": ("0.00", "90.00"),
    }

    # The debit note at the bill's rate (3 x 25 = 75) clears GRNI's 90; the 15
    # between them goes to "Cost of Tea", never "Purchase Price Difference".
    made = call(buyer, "get", f"{_dn_url(g)}draft-from/?return={ret['id']}").json()
    body = {"invoice": inv["id"], "note_date": TODAY.isoformat(), "submit": True,
            "lines": [{k: ln[k] for k in ("invoice_line", "return_line", "qty")}
                      for ln in made["lines"]]}  # fmt: skip
    note = call(buyer, "post", _dn_url(g), body)
    assert note.status_code == 201, note.json()
    entries = {e["ledger"]: (e["debit"], e["credit"]) for e in note.json()["entries"]}
    assert entries["Cost of Tea"] == ("15.00", "0.00")
    assert "Purchase Price Difference" not in entries
    with use_tenant(alpha):
        assert gl_balance(accounts.system_ledger(Company.objects.get(pk=g["company"]),
                                                 accounts.GRNI)) == 0  # fmt: skip
        # 900 on receipt, -113.86 on the bill, -90 + 15 for the 3 sent back: the
        # bill's 786.14 for 30 boxes less the 75 debited for 3.
        assert gl_balance(Ledger.objects.get(pk=g["cogs"])) == D("711.14")


def test_stock_value_choice_rules_and_lock(owner, consumable, store, alpha):
    g = consumable
    item_url = f"items/{g['tea']}/"
    one = call(owner, "get", item_url).json()
    assert one["consumable"] is False
    # Goods without stock cannot be a consumable.
    with use_tenant(alpha):
        base = Item.objects.get(pk=g["tea"])
        loose = Item.objects.create(
            item_number="ITEM-91", name="Die Set", stock_unit=base.stock_unit,
            item_group=base.item_group, brand=base.brand, hsn=base.hsn, maintain_stock=False,
        )  # fmt: skip
    refused = call(owner, "patch", f"items/{loose.pk}/", {"consumable": True})
    assert refused.status_code == 400 and "consumable" in refused.json()
    # Once the item has stock entries the choice is locked.
    call(store, "post", url(g), receipt(g, [tea_line(g), box_line(g)], submit=True))
    refused = call(owner, "patch", item_url, {"consumable": True})
    assert refused.status_code == 400 and "stock entries" in str(refused.json())
    box = call(owner, "get", f"items/{g['box']}/").json()
    assert "consumable" in box["lock"]["locked"]


def test_goods_kept_out_of_stock_may_become_consumables(owner, consumable, alpha):
    g = consumable
    with use_tenant(alpha):
        base = Item.objects.get(pk=g["tea"])
        paper = Item.objects.create(
            item_number="ITEM-90", name="Copier Paper A4", stock_unit=base.stock_unit,
            item_group=base.item_group, brand=base.brand, hsn=base.hsn, maintain_stock=False,
        )  # fmt: skip
        from core import locks

        locks.register("item", lambda i: "1 purchase invoice" if i.pk == paper.pk else "")
        try:
            # In use: "Maintain Stock" alone stays locked...
            refused = call(owner, "patch", f"items/{paper.pk}/", {"maintain_stock": True})
            assert refused.status_code == 400
            # ...but it may turn into a consumable.
            done = call(owner, "patch", f"items/{paper.pk}/",
                        {"maintain_stock": True, "consumable": True})  # fmt: skip
            assert done.status_code == 200, done.json()
            assert done.json()["consumable"] is True
        finally:
            locks._USES["item"].pop()


# Month-End Consumables (preview mockups/consumables/5) -------------------------------


def _month_url(g):
    return f"companies/{g['company']}/month-end-consumables/"


def test_month_end_count_makes_a_quantity_only_own_use(store, consumable, alpha):
    g = consumable
    call(store, "post", url(g), receipt(g, [tea_line(g), box_line(g)], submit=True))
    month = f"{TODAY:%Y-%m}"
    got = call(store, "get", f"{_month_url(g)}?branch={g['branch']}&month={month}").json()
    assert [(r["item_name"], r["opening"], r["received"], r["issued"], r["books"])
            for r in got["rows"]] == [("Tea Box", "0", "30", "0", "30")]  # fmt: skip
    assert got["draft"] is None
    box = got["rows"][0]["item"]
    body = {"branch": g["branch"], "month": month, "counts": [{"item": box, "counted": "31"}]}
    over = call(store, "post", _month_url(g), body)
    assert over.status_code == 400 and "Stock Adjustment" in str(over.json())
    body["counts"][0]["counted"] = "22"
    made = call(store, "post", _month_url(g), body)
    assert made.status_code == 201, made.json()
    e = made.json()
    assert e["status"] == "draft" and e["reason"] == f"Month-end consumption, {TODAY:%B %Y}"
    assert [(ln["item_name"], ln["qty"]) for ln in e["lines"]] == [("Tea Box", "8")]
    # The same month again opens the saved draft, never a second one.
    again = call(store, "post", _month_url(g), body).json()
    assert again["id"] == e["id"] and again["existing"] is True
    got = call(store, "get", f"{_month_url(g)}?branch={g['branch']}&month={month}").json()
    assert got["draft"] == {"id": e["id"]}
    done = call(store, "post", f"own-use/{e['id']}/submit/")
    assert done.status_code == 200, done.json()
    with use_tenant(alpha):
        assert not GLEntry.objects.filter(voucher_type="own_use", voucher_id=e["id"]).exists()
        area = WarehouseLocation.objects.get(pk=g["area"])
        assert on_hand(Item.objects.get(pk=g["box"]), area, None) == 22
    got = call(store, "get", f"{_month_url(g)}?branch={g['branch']}&month={month}").json()
    assert got["rows"][0]["issued"] == "8" and got["rows"][0]["books"] == "22"
    assert got["submitted"]["id"] == e["id"]


def test_the_bell_on_the_first_asks_stores_to_count(store, consumable, alpha):
    from datetime import datetime, timedelta

    from django.utils import timezone

    from core.models import Notification
    from stock import month_end

    g = consumable
    call(store, "post", url(g), receipt(g, [tea_line(g), box_line(g)], submit=True))
    first = (TODAY.replace(day=28) + timedelta(days=5)).replace(day=1)
    morning = timezone.make_aware(datetime(first.year, first.month, 1, 9))
    with use_tenant(alpha):
        assert month_end.remind(morning - timedelta(hours=3)) == 0  # not before 8 am
        assert month_end.remind(morning) == 1
        assert month_end.remind(morning + timedelta(hours=1)) == 0  # once a month
        note = Notification.objects.get(title__startswith="Count the consumables")
        assert f"{TODAY:%B %Y}" in note.title and "month-end-consumables" in note.link
