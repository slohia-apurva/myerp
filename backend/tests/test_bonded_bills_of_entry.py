"""Bonded warehouse bills of entry (Sidharth, 2026-12-04, previews
mockups/bonded-warehouse/1-3): goods received into "In Customs Bond", an
into-bond bill with no duty, then ex-bond bills that clear part of them."""

from datetime import timedelta
from decimal import Decimal as D

import pytest

from core.models import Batch, Currency, Item, Ledger, WarehouseLocation
from posting import accounts
from posting.service import gl_balance, on_hand, stock_value
from tenancy.context import use_tenant
from tests.test_goods_receipts import grn, store, url  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, order, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def bonded(grn, store, buyer, owner, alpha):  # noqa: F811
    """1,000 Kg of tea from Sri Lanka at USD 2.55, received at 94.20 into bond."""
    g = grn
    detail = call(owner, "get", f"companies/{g['company']}/").json()
    group = next(x["id"] for x in detail["ledger_groups"] if x["name"] == "Sundry Creditors")
    party = {"gst_type": "overseas", "country": "Sri Lanka", "state_code": ""}
    made = call(owner, "post", f"companies/{g['company']}/ledgers/",
                {"name": "Ceylon Spice Exports", "group": group, "party": party})  # fmt: skip
    assert made.status_code == 201, made.json()
    ceylon = made.json()["id"]
    with use_tenant(alpha):
        usd = Currency.objects.get_or_create(code="USD", defaults={"name": "US Dollar"})[0]
        Ledger.objects.filter(pk=ceylon).update(currency=usd)
    w = {**g, "ceylon": ceylon}
    lines = [{"item": g["tea"], "unit": g["kg"], "qty": "1000", "rate": "2.55"}]
    po = call(buyer, "post", f"companies/{g['company']}/purchase-orders/",
              order(w, supplier="ceylon", lines=lines, submit=True)).json()  # fmt: skip
    setup = call(store, "get", f"companies/{g['company']}/goods-receipts/setup/").json()
    bond = setup["bond_places"][str(g["branch"])]["id"]
    # The In Customs Bond place is not offered as an ordinary bin.
    assert bond not in [p["id"] for p in setup["locations"]]
    body = {
        "supplier": ceylon,
        "branch": g["branch"],
        "receipt_date": TODAY.isoformat(),
        "orders": [po["id"]],
        "challan_no": "CSE/89",
        "exchange_rate": "94.20",
        "lines": [
            {"order_line": po["lines"][0]["id"], "received_qty": "1000",
             "putaways": [{"location": bond, "batch_number": "CSE-26-02", "qty": "1000"}]},
        ],
        "submit": True,
    }  # fmt: skip
    done = call(store, "post", url(g), body)
    assert done.status_code == 201, done.json()
    return {**w, "receipt": done.json()["id"], "bond": bond}


def _into(draft, **more):
    return {
        "boe_type": "into_bond",
        "supplier": draft["supplier"],
        "branch": draft["branch"],
        "boe_no": "4821937",
        "boe_date": TODAY.isoformat(),
        "port_code": "INCCU1",
        "customs_rate": "94.35",
        "bonded_warehouse": "CCU-WH-017 Balmer Lawrie CFS",
        "lines": [{"receipt_line": ln["receipt_line"], "qty": ln["qty"]} for ln in draft["lines"]],
        **more,
    }


def _ex(draft, qty, boe_no, **more):
    return {
        "boe_type": "ex_bond",
        "into_bond": draft["into_bond"],
        "supplier": draft["supplier"],
        "branch": draft["branch"],
        "boe_no": boe_no,
        "boe_date": TODAY.isoformat(),
        "port_code": "INCCU1",
        "paid_by": "us",
        "lines": [
            {"source": ln["source"], "qty": qty, "move_to": more.pop("move_to", ln["move_to"]),
             "bcd_rate": "10", "other_duty": "0", "igst_rate": "5"}
            for ln in draft["lines"]
        ],
        **more,
    }  # fmt: skip


def test_goods_go_into_bond_and_come_out_in_parts(buyer, owner, bonded, alpha):  # noqa: F811
    g = bonded
    base = f"companies/{g['company']}/bills-of-entry/"
    with use_tenant(alpha):
        from core.models import Branch, Company
        from selling.stock import places

        company = Company.objects.get(pk=g["company"])
        tea = Item.objects.get(pk=g["tea"])
        batch = Batch.objects.get(item=tea, number="CSE-26-02")
        bond = WarehouseLocation.objects.get(pk=g["bond"])
        bin2 = WarehouseLocation.objects.get(pk=g["bin2"])
        assert on_hand(tea, bond, batch) == 1000
        # Goods in bond cannot be sold or used.
        assert bond not in places(Branch.objects.get(pk=g["branch"]))
        before = stock_value(company)

    # The receipt went into bond: its bill of entry is an into-bond one.
    draft = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}").json()
    assert (draft["boe_type"], draft["lines"][0]["qty"]) == ("into_bond", "1000")
    home = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}&type=home")
    assert home.status_code == 400
    # The duty customs assess in advance is kept for reference (Sidharth, 2026-12-07).
    body = _into(draft, submit=True)
    body["lines"][0].update(bcd_rate="10", igst_rate="5")
    into = call(buyer, "post", base, body)
    assert into.status_code == 201, into.json()
    into = into.json()
    assert (into["status"], into["total"], into["still_in_bond"]) == ("submitted", "0.00", "1000")
    ref = into["lines"][0]
    assert (ref["bcd"], ref["sws"], ref["igst"]) == ("24059.30", "2405.90", "13352.90")
    assert into["reference_duty"] == "39818.10"
    listed = call(buyer, "get", f"{base}?view=all").json()
    assert {r["id"]: r.get("reference_duty") for r in listed["results"]}[into["id"]] == "39818.10"
    assert into["bond_ends"] == (TODAY.replace(year=TODAY.year + 1) - timedelta(days=1)).isoformat()
    assert into["lines"][0]["assessable"] == "240592.50"  # 2,550 x 94.35
    with use_tenant(alpha):
        assert stock_value(company) == before  # nothing posted

    ex = call(buyer, "get", f"{base}draft-from/?into_bond={into['id']}").json()
    assert (ex["customs_rate"], ex["lines"][0]["in_bond"]) == ("94.35", "1000")
    assert (ex["lines"][0]["bcd_rate"], ex["lines"][0]["igst_rate"]) == ("", "")  # typed
    no_bin = call(buyer, "post", base, _ex(ex, "400", "4903311", move_to=None, submit=True))
    assert no_bin.status_code == 400 and "bin" in str(no_bin.json())
    first = call(buyer, "post", base, _ex(ex, "400", "4903312", move_to=g["bin2"], submit=True))
    assert first.status_code == 201, first.json()
    first = first.json()
    ln = first["lines"][0]
    # 40% of the assessable value; duty at its own rates.
    assert (ln["assessable"], ln["bcd"], ln["sws"], ln["igst"]) == (
        "96237.00", "9623.70", "962.40", "5341.20",
    )  # fmt: skip
    assert (ln["moved_value"], ln["stock_difference"]) == ("96084.00", "10585.80")
    with use_tenant(alpha):
        assert (on_hand(tea, bond, batch), on_hand(tea, bin2, batch)) == (600, 400)
        assert stock_value(company) == before + D("10585.80")
        payable = accounts.system_ledger(company, accounts.CUSTOMS_DUTY_PAYABLE)
        assert gl_balance(payable) == -D("15927.00")
        assert gl_balance(accounts.system_ledger(company, accounts.INPUT_IGST)) == D("5341.20")

    shown = call(buyer, "get", f"bills-of-entry/{into['id']}/").json()
    assert shown["still_in_bond"] == "600"
    assert [x["number"] for x in shown["ex_bonds"]] == [first["number"]]
    over = call(buyer, "post", base, _ex(ex, "700", "4903313", move_to=g["bin2"]))
    assert over.status_code == 400 and "600" in str(over.json())
    # The last ex-bond bill takes what is left of the value, so the paise add up.
    rest = call(buyer, "get", f"{base}draft-from/?into_bond={into['id']}").json()
    assert (rest["lines"][0]["qty"], rest["lines"][0]["assessable"]) == ("600", "144355.50")
    stuck = call(owner, "post", f"bills-of-entry/{into['id']}/cancel/", {"reason": "Wrong"})
    assert stuck.status_code == 400 and first["number"] in str(stuck.json())

    # The bell rings once, 30 days before the period ends, while goods are in bond.
    from datetime import datetime, time

    from django.utils import timezone

    from buying.bills_of_entry import remind_bond_ending

    with use_tenant(alpha):
        early = timezone.make_aware(datetime.combine(TODAY, time(10)))
        assert remind_bond_ending(early) == 0
        late = early + timedelta(days=340)
        assert remind_bond_ending(late) == 1
        assert remind_bond_ending(late) == 0

    gone = call(owner, "post", f"bills-of-entry/{first['id']}/cancel/", {"reason": "Wrong bin"})
    assert gone.status_code == 200, gone.json()
    with use_tenant(alpha):
        assert (on_hand(tea, bond, batch), on_hand(tea, bin2, batch)) == (1000, 0)
        assert stock_value(company) == before
    again = call(buyer, "get", f"bills-of-entry/{into['id']}/").json()
    assert again["still_in_bond"] == "1000"
