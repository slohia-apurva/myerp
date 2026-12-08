# ruff: noqa: F811  (the purchase order fixtures are imported and used as arguments)
"""Fixed Assets register (Sidharth, 2026-12-07, preview
mockups/fixed-assets/1-fixed-asset-register-preview): the basic master."""

from decimal import Decimal as D

import pytest

from tests.test_purchase_orders import (  # noqa: F401  (fixtures)
    buyer,
    call,
    owner,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def add_ledger(client, company, name, group_name):
    detail = call(client, "get", f"companies/{company}/").json()
    group = next(g["id"] for g in detail["ledger_groups"] if g["name"] == group_name)
    made = call(client, "post", f"companies/{company}/ledgers/", {"name": name, "group": group})
    assert made.status_code == 201, made.json()
    return made.json()["id"]


@pytest.fixture
def plant(owner, world):
    return add_ledger(owner, world["company"], "Plant & Machinery", "Fixed Assets")


def asset(world, plant, **more):
    return {
        "name": "Tea Bag Machine PT 221B #1",
        "group": plant,
        "branch": world["branch"],
        "place": "Line 3",
        "make_model": "IMA · PT 221B",
        "serial_no": "PT221B-2026-0417",
        "supplier": world["far"],
        "bought_on": "2026-09-20",
        "status": "being_installed",
        **more,
    }


def add(client, world, plant, **more):
    return call(
        client, "post", f"companies/{world['company']}/fixed-assets/", asset(world, plant, **more)
    )


def test_an_asset_gets_its_number_and_shows_in_the_list(owner, world, plant):
    made = add(owner, world, plant)
    assert made.status_code == 201, made.json()
    a = made.json()
    assert a["number"] == "FA-00001"
    assert (a["group_name"], a["status_label"]) == ("Plant & Machinery", "Being Installed")
    second = add(owner, world, plant, name="Forklift 2 T", serial_no="")
    assert second.json()["number"] == "FA-00002"
    page = call(owner, "get", f"companies/{world['company']}/fixed-assets/?page=1&name=forklift")
    assert [r["number"] for r in page.json()["results"]] == ["FA-00002"]
    setup = call(owner, "get", f"companies/{world['company']}/fixed-assets/setup/").json()
    assert [g["name"] for g in setup["groups"]] == ["Plant & Machinery"]
    found = call(owner, "get", f"companies/{world['company']}/fixed-assets/suppliers/?q=assam")
    assert [s["id"] for s in found.json()] == [world["far"]]


def test_names_and_serial_numbers_are_unique_in_a_company(owner, world, plant):
    add(owner, world, plant)
    again = add(owner, world, plant, name=" tea bag machine  PT 221B #1", serial_no="")
    assert again.status_code == 400
    assert "already has an asset named" in again.json()["name"][0]
    assert again.json()["existing"]["kind"] == "fixed_asset"
    same_serial = add(owner, world, plant, name="Another machine", serial_no="pt221b-2026-0417")
    assert "is already on another asset" in same_serial.json()["serial_no"][0]


def test_the_group_must_be_an_asset_ledger_and_dates_are_checked(owner, world, plant):
    rent = add_ledger(owner, world["company"], "Rent", "Indirect Expenses")
    bad = add(owner, world, rent)
    assert "under Fixed Assets" in bad.json()["group"][0]
    bad = add(owner, world, plant, supplier=world["shop"])
    assert "suppliers" in bad.json()["supplier"][0]
    bad = add(owner, world, plant, status="in_use")
    assert "put to use" in bad.json()["put_to_use_on"][0]
    bad = add(owner, world, plant, status="in_use", put_to_use_on="2026-09-01")
    assert "before it was bought" in bad.json()["put_to_use_on"][0]
    bad = add(owner, world, plant, opening_cost="-1")
    assert bad.status_code == 400


def test_only_an_owner_adds_or_changes_an_asset(owner, buyer, world, plant):
    refused = add(buyer, world, plant)
    assert refused.status_code == 403
    a = add(owner, world, plant).json()
    changed = call(
        owner,
        "patch",
        f"fixed-assets/{a['id']}/",
        {"status": "in_use", "put_to_use_on": "2026-11-02", "is_active": True},
    )
    assert changed.status_code == 200, changed.json()
    assert changed.json()["status_label"] == "In Use"
    assert call(buyer, "patch", f"fixed-assets/{a['id']}/", {"place": "Line 4"}).status_code == 403


# Buying an asset on a purchase bill (Sidharth, 2026-12-07, mockups/fixed-assets/2).


def asset_line(asset_id, rate, hsn="84272000", what="Forklift", gst="18"):
    return {"asset": asset_id, "description": what, "hsn": hsn, "qty": "1", "rate": rate,
            "gst_rate": gst}  # fmt: skip


def bill(world, lines, bill_no="GB/1101", total=None, submit=False):
    body = {"supplier": world["local"], "branch": world["branch"], "bill_no": bill_no,
            "bill_date": "2026-09-22", "lines": lines, "submit": submit}  # fmt: skip
    if total is not None:
        body["bill_total"] = total
    return body


def test_a_bill_line_buys_an_asset_into_its_own_ledger(owner, buyer, world, plant, alpha):
    from core.models import Ledger
    from posting.service import gl_balance
    from tenancy.context import use_tenant

    a = add(owner, world, plant, name="Forklift 2 T", serial_no="FL-1").json()
    setup = call(buyer, "get", f"companies/{world['company']}/direct-bills/setup/").json()
    assert setup["assets"] == [
        {"id": a["id"], "name": "FA-00001 Forklift 2 T", "booked_to_name": "Plant & Machinery"}
    ]
    url = f"companies/{world['company']}/direct-bills/"
    made = call(buyer, "post", url, bill(world, [asset_line(a["id"], "980000")], total="1156400",
                                         submit=True))  # fmt: skip
    assert made.status_code == 201, made.json()
    b = made.json()
    line = b["expense_lines"][0]
    assert (line["what"], line["name"], line["booked_to_name"]) == (
        "Fixed asset",
        "FA-00001 Forklift 2 T",
        "Plant & Machinery",
    )
    # Freight to the factory adds to the same asset.
    freight = call(buyer, "post", url, bill(world, [asset_line(a["id"], "35000", hsn="996511",
        what="Freight")], bill_no="TR/77", total="41300", submit=True))  # fmt: skip
    assert freight.status_code == 201, freight.json()
    with use_tenant(alpha):
        assert gl_balance(Ledger.objects.get(pk=plant)) == D("1015000")
    got = call(owner, "get", f"fixed-assets/{a['id']}/").json()
    assert (got["cost"], got["bills_cost"]) == ("1015000.00", "1015000.00")
    assert [x["added"] for x in got["cost_lines"]] == ["980000.00", "35000.00"]
    # The asset's group is locked once a bill names it.
    vehicles = add_ledger(owner, world["company"], "Vehicles", "Fixed Assets")
    moved = call(owner, "patch", f"fixed-assets/{a['id']}/", {"group": vehicles})
    assert moved.status_code == 400
    # Cancelling the freight bill takes it off the cost.
    gone = call(owner, "post", f"purchase-invoices/{freight.json()['id']}/cancel/",
                {"reason": "Wrong"})  # fmt: skip
    assert gone.status_code == 200, gone.json()
    listed = call(owner, "get", f"companies/{world['company']}/fixed-assets/?page=1").json()
    assert listed["results"][0]["cost"] == "980000.00"


def test_a_disabled_or_other_companys_asset_is_refused(owner, buyer, world, plant):
    a = add(owner, world, plant).json()
    call(owner, "patch", f"fixed-assets/{a['id']}/", {"is_active": False})
    url = f"companies/{world['company']}/direct-bills/"
    res = call(buyer, "post", url, bill(world, [asset_line(a["id"], "100")]))
    assert res.status_code == 400 and "fixed asset of this company" in str(res.json())


# An imported machine (Sidharth, 2026-12-07, mockups/fixed-assets/2): an import
# bill in the supplier's currency, then a bill of entry made from that bill.


def usd_supplier(owner, world, alpha):
    from core.models import Currency, Ledger
    from tenancy.context import use_tenant

    detail = call(owner, "get", f"companies/{world['company']}/").json()
    group = next(g["id"] for g in detail["ledger_groups"] if g["name"] == "Sundry Creditors")
    party = {"gst_type": "overseas", "country": "Italy", "state_code": ""}
    made = call(owner, "post", f"companies/{world['company']}/ledgers/",
                {"name": "IMA S.p.A.", "group": group, "party": party})  # fmt: skip
    assert made.status_code == 201, made.json()
    with use_tenant(alpha):
        usd = Currency.objects.get_or_create(code="USD", defaults={"name": "US Dollar"})[0]
        Ledger.objects.filter(pk=made.json()["id"]).update(currency=usd)
    return made.json()["id"]


def test_an_imported_machine_and_its_bill_of_entry(owner, buyer, world, plant, alpha):
    from core.models import Ledger
    from posting import accounts
    from posting.service import gl_balance
    from tenancy.context import use_tenant

    ima = usd_supplier(owner, world, alpha)
    a = add(owner, world, plant, supplier=ima).json()
    url = f"companies/{world['company']}/direct-bills/"
    body = {"supplier": ima, "branch": world["branch"], "bill_no": "IMA/2026/88",
            "bill_date": "2026-09-12", "exchange_rate": "88.5", "bill_total": "275000",
            "lines": [asset_line(a["id"], "275000", hsn="84223000", what="PT 221B")]}  # fmt: skip
    # A bill in dollars takes fixed assets only.
    other = call(buyer, "post", url, {**body, "lines": [{**asset_line(None, "5"), "ledger": 1}]})
    assert other.status_code == 400 and "fixed assets only" in str(other.json())
    made = call(buyer, "post", url, {**body, "submit": True})
    assert made.status_code == 201, made.json()
    b = made.json()
    assert (b["currency"], b["fc_total"], b["total"], b["igst_total"]) == (
        "USD", "275000.00", "24337500.00", "0.00",
    )  # fmt: skip
    line = b["expense_lines"][0]
    assert (line["fc_rate"], line["taxable"], line["gst_rate"]) == ("275000", "24337500.00", "0")

    # The bill of entry is made from the bill: no goods receipt.
    base = f"companies/{world['company']}/bills-of-entry/"
    draft = call(buyer, "get", f"{base}draft-from/?bill={b['id']}")
    assert draft.status_code == 200, draft.json()
    draft = draft.json()
    row = draft["lines"][0]
    assert (row["item_name"], row["qty"], row["fc_value"]) == (
        "FA-00001 Tea Bag Machine PT 221B #1", "1", "275000.00",
    )  # fmt: skip
    entry = {"supplier": ima, "branch": world["branch"], "boe_no": "7712045",
             "boe_date": "2026-09-20", "port_code": "INCCU1", "customs_rate": "88",
             "paid_by": "us", "submit": True,
             "lines": [{"bill_line": row["bill_line"], "qty": "1", "bcd_rate": "7.5",
                        "other_duty": "0", "igst_rate": "18"}]}  # fmt: skip
    done = call(buyer, "post", base, entry)
    assert done.status_code == 201, done.json()
    e = done.json()
    # 2,75,000 x 88 = 2,42,00,000; BCD 7.5% 18,15,000; SWS 1,81,500; IGST 18% of the three.
    assert (e["duty_total"], e["igst_total"], e["total"]) == (
        "1996500.00", "4715370.00", "6711870.00",
    )  # fmt: skip
    assert e["lines"][0]["asset_cost"] == "1996500.00"
    assert e["bills"] == [{"id": b["id"], "number": b["number"]}]
    with use_tenant(alpha):
        assert gl_balance(Ledger.objects.get(pk=plant)) == D("24337500") + D("1996500")
        company = Ledger.objects.get(pk=plant).company
        assert gl_balance(accounts.system_ledger(company, accounts.INPUT_IGST)) == D("4715370")
    got = call(owner, "get", f"fixed-assets/{a['id']}/").json()
    assert got["cost"] == "26334000.00"
    assert [(x["kind"], x["added"]) for x in got["cost_lines"]] == [
        ("purchase_invoice", "24337500.00"), ("bill_of_entry", "1996500.00"),
    ]  # fmt: skip
    listed = call(owner, "get", f"companies/{world['company']}/fixed-assets/?page=1").json()
    assert listed["results"][0]["cost"] == "26334000.00"

    # Nothing is left to clear; the bill cannot be cancelled while its bill of entry stands.
    more = call(buyer, "get", f"{base}draft-from/?bill={b['id']}")
    assert more.status_code == 400 and "already on a bill of entry" in str(more.json())
    links = call(buyer, "get", f"companies/{world['company']}/connections/purchase_invoice/"
                 f"{b['id']}/")  # fmt: skip
    assert e["number"] in str(links.json())
    gone = call(owner, "post", f"purchase-invoices/{b['id']}/cancel/", {"reason": "x"})
    assert gone.status_code == 400 and e["number"] in str(gone.json())
    back = call(owner, "post", f"bills-of-entry/{e['id']}/cancel/", {"reason": "Wrong rate"})
    assert back.status_code == 200, back.json()
    got = call(owner, "get", f"fixed-assets/{a['id']}/").json()
    assert got["cost"] == "24337500.00"
