"""Items: the shared catalogue and each item's chain of units."""

from decimal import Decimal

import pytest
from django.test import Client

from accounts.models import Role, User
from core.companies import create_company
from tenancy.context import use_tenant

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

HOST = "alpha.localhost"


@pytest.fixture
def accountant(alpha):
    with use_tenant(alpha):
        user = User.objects.create_user("accounts@x.in", full_name="Asha")
        user.roles.set(Role.objects.filter(code="accountant"))
        client = Client()
        client.force_login(user)
    return client


@pytest.fixture
def viewer(alpha):
    with use_tenant(alpha):
        user = User.objects.create_user("view@x.in", full_name="Vee")
        user.roles.set(Role.objects.filter(code="viewer"))
        client = Client()
        client.force_login(user)
    return client


@pytest.fixture
def company(alpha):
    with use_tenant(alpha):
        return create_company(name="Apurvam Organics LLP", state_code="27").pk


def call(client, method, path, data=None):
    kwargs = {"HTTP_HOST": HOST}
    if data is not None:
        kwargs.update(data=data, content_type="application/json")
    return getattr(client, method)(f"/api/v1/{path}", **kwargs)


@pytest.fixture
def unit(accountant, company):
    ids = {u["name"]: u["id"] for u in call(accountant, "get", "units/").json()}
    return lambda name: ids[name]


def chain(unit):
    return [
        {
            "unit": unit("Packet"),
            "length_cm": "18",
            "breadth_cm": "12",
            "height_cm": "5",
            "net_kg": "0.5",
            "gross_kg": "0.52",
            "barcode": "8901234500011",
            "used_for": ["stock"],
        },
        {"unit": unit("Inner box"), "contains_qty": "6", "contains_unit": unit("Packet")},
        {
            "unit": unit("Carton"),
            "contains_qty": "4",
            "contains_unit": unit("Inner box"),
            "length_cm": "54",
            "breadth_cm": "40",
            "height_cm": "34",
            "used_for": ["purchase"],
        },
        {"unit": unit("Pallet"), "contains_qty": "40", "contains_unit": unit("Carton")},
    ]


def make(client, unit, **data):
    body = {
        "name": "Jaggery Powder 500 g",
        "stock_unit": unit("Packet"),
        "hsn": "0902",
        "units": chain(unit),
        **data,
    }
    return call(client, "post", "items/", body)


def test_item_with_a_chain_of_units(accountant, unit):
    made = make(accountant, unit, hsn="1701", batch_tracked=True)
    assert made.status_code == 201, made.json()
    item = made.json()
    assert item["item_number"] == "ITEM-00001"
    rows = {r["unit_name"]: r for r in item["units"]}
    assert Decimal(rows["Packet"]["factor"]) == 1
    assert Decimal(rows["Inner box"]["factor"]) == 6
    assert Decimal(rows["Carton"]["factor"]) == 24
    assert Decimal(rows["Pallet"]["factor"]) == 960
    assert rows["Carton"]["volume_m3"] == "0.07344"
    assert rows["Packet"]["volume_m3"] == "0.00108"
    assert rows["Pallet"]["volume_m3"] is None
    assert item["warnings"] == ["Size missing for: Inner box, Pallet."]
    # numbers keep counting
    second = make(accountant, unit, name="Turmeric", units=[])
    assert second.json()["item_number"] == "ITEM-00002"


def test_the_stock_unit_always_has_a_row(accountant, unit):
    made = call(
        accountant,
        "post",
        "items/",
        {"name": "Bag of rice", "stock_unit": unit("Kilogram"), "hsn": "0902"},
    )
    assert made.status_code == 201, made.json()
    assert [(r["unit_name"], r["factor"]) for r in made.json()["units"]] == [
        ("Kilogram", "1.000000")
    ]


def test_change_keeps_units_unless_sent(accountant, unit):
    item = make(accountant, unit).json()
    changed = call(accountant, "patch", f"items/{item['id']}/", {"hsn": "1701", "is_active": False})
    assert changed.status_code == 200, changed.json()
    assert changed.json()["is_active"] is False
    assert len(changed.json()["units"]) == 4

    fewer = call(accountant, "patch", f"items/{item['id']}/", {"units": chain(unit)[:2]})
    assert fewer.status_code == 200, fewer.json()
    assert [r["unit_name"] for r in fewer.json()["units"]] == ["Packet", "Inner box"]

    entries = call(accountant, "get", f"audit/?type=item&id={item['id']}").json()["entries"]
    assert [e["action"] for e in entries] == ["update", "update", "create"]
    added = {c["label"]: c["new"] for c in entries[2]["changes"]}
    assert added["Item number"] == "ITEM-00001"
    assert "Carton = 4 Inner box (24 Packet)" in added["Units"]


def test_chain_checks(accountant, unit):
    def error(units, **data):
        r = make(accountant, unit, units=units, **data)
        assert r.status_code == 400, r.json()
        return r.json()

    packet = {"unit": unit("Packet")}
    assert "units" in error([packet, {"unit": unit("Packet")}])  # twice
    assert "units" in error([packet, {"unit": unit("Carton")}])  # says nothing
    assert "units" in error(
        [packet, {"unit": unit("Carton"), "contains_qty": "0", "contains_unit": unit("Packet")}]
    )
    assert "units" in error(
        [packet, {"unit": unit("Carton"), "contains_qty": "4", "contains_unit": unit("Pallet")}]
    )  # Pallet is not listed
    assert "units" in error(
        [packet, {"unit": unit("Carton"), "contains_qty": "4", "contains_unit": unit("Carton")}]
    )
    assert "units" in error(
        [
            packet,
            {"unit": unit("Carton"), "contains_qty": "4", "contains_unit": unit("Pallet")},
            {"unit": unit("Pallet"), "contains_qty": "4", "contains_unit": unit("Carton")},
        ]
    )  # a circle
    assert "units" in error(
        [{"unit": unit("Packet"), "contains_qty": "2", "contains_unit": unit("Nos")}]
    )  # the stock unit contains nothing


def test_item_checks(accountant, unit):
    assert make(accountant, unit).status_code == 201
    clash = make(accountant, unit, name="jaggery powder 500 G", units=[])
    assert clash.status_code == 400 and "name" in clash.json()
    assert "hsn" in make(accountant, unit, name="X", units=[], hsn="17A1").json()
    # the same barcode on another item
    again = make(accountant, unit, name="Other", units=chain(unit)[:1])
    assert again.status_code == 400 and "barcode" in str(again.json())


def test_disabled_units_cannot_be_newly_added(accountant, unit):
    call(accountant, "patch", f"units/{unit('Pallet')}/", {"is_active": False})
    r = make(
        accountant,
        unit,
        name="New",
        units=[
            {"unit": unit("Packet")},
            {"unit": unit("Pallet"), "contains_qty": "5", "contains_unit": unit("Packet")},
        ],
    )
    assert r.status_code == 400 and "disabled" in str(r.json())


def test_changing_the_stock_unit_must_keep_the_chain_whole(accountant, unit):
    item = make(accountant, unit).json()
    r = call(accountant, "patch", f"items/{item['id']}/", {"stock_unit": unit("Carton")})
    # Carton becomes the stock unit, but Packet no longer chains to it.
    assert r.status_code == 400, r.json()


def test_viewer_may_read_but_not_change(viewer, accountant, unit):
    make(accountant, unit)
    assert len(call(viewer, "get", "items/").json()) == 1
    assert (
        call(
            viewer, "post", "items/", {"name": "X", "stock_unit": unit("Nos"), "hsn": "0902"}
        ).status_code
        == 403
    )


def test_sales_and_purchase_details(accountant, unit):
    made = make(
        accountant,
        unit,
        sales_description="  Organic jaggery powder, 500 g pouch  ",
        sales_unit=unit("Carton"),
        purchase_description="Jaggery powder in 25 kg bags",
        purchase_unit=unit("Pallet"),
    )
    assert made.status_code == 201, made.json()
    item = made.json()
    assert item["sales_description"] == "Organic jaggery powder, 500 g pouch"
    assert item["sales_unit_name"] == "Carton"
    assert item["purchase_unit_name"] == "Pallet"

    # a default unit must be one of the item's units
    bad = make(accountant, unit, name="Other", sales_unit=unit("Kilogram"))
    assert bad.status_code == 400
    assert "not one of the item's units" in bad.json()["sales_unit"][0]

    # dropping the unit from the list while it is the default is refused
    fewer = call(accountant, "patch", f"items/{item['id']}/", {"units": chain(unit)[:3]})
    assert fewer.status_code == 400
    assert "Pallet" in fewer.json()["purchase_unit"][0]

    cleared = call(
        accountant,
        "patch",
        f"items/{item['id']}/",
        {"purchase_unit": None, "units": chain(unit)[:3]},
    )
    assert cleared.status_code == 200, cleared.json()
    assert cleared.json()["purchase_unit"] is None


def test_gst_rates_are_dated(accountant, unit, alpha):
    from datetime import date

    from core.items import gst_rate_on
    from core.models import Item

    made = make(
        accountant,
        unit,
        gst_rates=[
            {"valid_from": "2025-09-22", "rate": "5"},
            {"valid_from": "2017-07-01", "rate": "18"},
        ],
    )
    assert made.status_code == 201, made.json()
    item = made.json()
    assert item["gst_rates"] == [
        {"valid_from": "2017-07-01", "rate": "18.00"},
        {"valid_from": "2025-09-22", "rate": "5.00"},
    ]
    with use_tenant(alpha):
        row = Item.objects.get(pk=item["id"])
        assert gst_rate_on(row, date(2017, 6, 30)) is None
        assert gst_rate_on(row, date(2025, 9, 21)) == Decimal(18)
        assert gst_rate_on(row, date(2025, 9, 22)) == Decimal(5)

    # a new law: add a row, the old ones stay
    later = item["gst_rates"] + [{"valid_from": "2027-04-01", "rate": "3"}]
    changed = call(accountant, "patch", f"items/{item['id']}/", {"gst_rates": later})
    assert changed.status_code == 200, changed.json()
    assert len(changed.json()["gst_rates"]) == 3
    entries = call(accountant, "get", f"audit/?type=item&id={item['id']}").json()["entries"]
    now = {c["label"]: c["new"] for c in entries[0]["changes"]}
    assert "3% from 01-04-2027" in now["GST rates"]

    # other edits leave the rates alone
    kept = call(accountant, "patch", f"items/{item['id']}/", {"notes": "x"})
    assert len(kept.json()["gst_rates"]) == 3

    twice = [{"valid_from": "2027-04-01", "rate": "3"}, {"valid_from": "2027-04-01", "rate": "5"}]
    bad = call(accountant, "patch", f"items/{item['id']}/", {"gst_rates": twice})
    assert bad.status_code == 400
    assert "Two rates start on 01-04-2027" in bad.json()["gst_rates"][0]

    over = call(
        accountant,
        "patch",
        f"items/{item['id']}/",
        {"gst_rates": [{"valid_from": "2027-04-01", "rate": "140"}]},
    )
    assert over.status_code == 400


def test_gst_rates_of_an_item_in_use_lock(accountant, unit, alpha, monkeypatch):
    """Sidharth, 2026-12-08: once entries use an item, only an Owner changes its
    GST rates, and only from a day after its last entry (backdating is fine
    where no entry falls on or after the new date)."""
    from datetime import date

    from core import items, locks

    with use_tenant(alpha):
        boss = User.objects.create_user("boss@x.in", full_name="Boss")
        boss.roles.set(Role.objects.filter(code="owner"))
        owner = Client()
        owner.force_login(boss)
    item = make(accountant, unit, gst_rates=[{"valid_from": "2022-04-01", "rate": "5"}]).json()
    url = f"items/{item['id']}/"
    old = [{"valid_from": "2022-04-01", "rate": "5"}]

    # not in use yet: still open to anyone who may edit items
    changed = {"gst_rates": [{"valid_from": "2022-04-01", "rate": "18"}]}
    assert call(accountant, "patch", url, changed).status_code == 200
    assert call(accountant, "patch", url, {"gst_rates": old}).status_code == 200

    fn = lambda record: "2 purchase invoices"  # noqa: E731
    locks.register("item", fn)
    monkeypatch.setattr(items, "last_entry_date", lambda item: date(2026, 6, 30))
    try:
        assert call(accountant, "get", url).json()["lock"]["entries_until"] == "2026-06-30"
        # the same rows sent back (any save of the form) are fine
        assert call(accountant, "patch", url, {"gst_rates": old, "notes": "x"}).status_code == 200
        # only an Owner changes the rates
        added = old + [{"valid_from": "2026-07-01", "rate": "18"}]
        refused = call(accountant, "patch", url, {"gst_rates": added})
        assert refused.status_code == 400
        assert "Only an Owner" in refused.json()["gst_rates"][0]
        assert "2 purchase invoices" in refused.json()["gst_rates"][0]
        # a rate entries have taken can be neither changed nor removed, even by the Owner
        res = call(owner, "patch", url, changed)
        assert res.status_code == 400
        assert "entries use this item up to 30-06-2026" in res.json()["gst_rates"][0]
        gone = call(
            owner, "patch", url, {"gst_rates": [{"valid_from": "2026-07-01", "rate": "18"}]}
        )
        assert gone.status_code == 400
        # a new rate may not start on or before the last entry
        back = call(
            owner, "patch", url, {"gst_rates": old + [{"valid_from": "2026-06-30", "rate": "18"}]}
        )
        assert back.status_code == 400
        assert "cannot be added" in back.json()["gst_rates"][0]
        # backdated, but after the last entry: fine; and it may still change
        assert call(owner, "patch", url, {"gst_rates": added}).status_code == 200
        moved = old + [{"valid_from": "2026-07-01", "rate": "3"}]
        res = call(owner, "patch", url, {"gst_rates": moved})
        assert res.status_code == 200, res.json()
        assert [r["rate"] for r in res.json()["gst_rates"]] == ["5.00", "3.00"]
    finally:
        locks._USES["item"].remove(fn)


def test_last_entry_date_reads_the_entries(accountant, unit, alpha):
    from core.items import last_entry_date
    from core.models import Item

    item = make(accountant, unit).json()
    with use_tenant(alpha):
        assert last_entry_date(Item.objects.get(pk=item["id"])) is None


def test_item_gst_rates_come_from_the_central_list(accountant, unit):
    item = make(accountant, unit).json()
    url = f"items/{item['id']}/"
    odd = call(accountant, "patch", url, {"gst_rates": [{"valid_from": "2027-04-01", "rate": "7"}]})
    assert odd.status_code == 400
    assert "7% is not in the GST rates list" in str(odd.json())
    # 28% is in the list but disabled: refused when new, kept when the item already had it.
    off = [{"valid_from": "2017-07-01", "rate": "28"}]
    assert call(accountant, "patch", url, {"gst_rates": off}).status_code == 400
    from tenancy.models import GstRate

    GstRate.objects.filter(rate=28).update(is_active=True)
    assert call(accountant, "patch", url, {"gst_rates": off}).status_code == 200
    GstRate.objects.filter(rate=28).update(is_active=False)
    again = off + [{"valid_from": "2027-04-01", "rate": "18"}]
    assert call(accountant, "patch", url, {"gst_rates": again}).status_code == 200

    # A disabled rate is taken as history, before a later row with an active rate.
    history = [
        {"valid_from": "2017-07-01", "rate": "12"},
        {"valid_from": "2025-09-22", "rate": "5"},
    ]
    res = call(accountant, "patch", url, {"gst_rates": history})
    assert res.status_code == 200, res.json()
    last = [{"valid_from": "2017-07-01", "rate": "5"}, {"valid_from": "2025-09-22", "rate": "12"}]
    res = call(accountant, "patch", url, {"gst_rates": last})
    assert "12% is not in the GST rates list" in str(res.json())


def test_item_ticks_allow_purchase_sales_and_stock(accountant, unit):
    item = make(accountant, unit).json()
    assert item["allow_purchase"] is True and item["allow_sales"] is True
    assert item["item_type"] == "goods"
    changed = call(
        accountant,
        "patch",
        f"items/{item['id']}/",
        {"allow_purchase": False, "allow_sales": False},
    ).json()
    assert changed["allow_purchase"] is False and changed["allow_sales"] is False
    listed = {i["id"]: i for i in call(accountant, "get", "items/").json()}
    assert listed[item["id"]]["allow_purchase"] is False
    entries = call(accountant, "get", f"audit/?type=item&id={item['id']}").json()["entries"]
    assert any("Allow purchase" in str(e) for e in entries)


def test_items_can_be_marked_no_commission(accountant, unit):
    """Sidharth 2026-12-04: items on which the salesman or the purchaser gets no
    commission; both start unticked and stay open to change."""
    item = make(accountant, unit).json()
    assert item["no_salesman_commission"] is False
    assert item["no_purchaser_commission"] is False
    changed = call(
        accountant, "patch", f"items/{item['id']}/", {"no_salesman_commission": True}
    ).json()
    assert changed["no_salesman_commission"] is True
    assert changed["no_purchaser_commission"] is False
    page = call(accountant, "get", "items/?page=1&sort=-no_salesman_commission").json()
    assert page["results"][0]["id"] == item["id"]
    entries = call(accountant, "get", f"audit/?type=item&id={item['id']}").json()["entries"]
    assert any("No commission to salesman" in str(e) for e in entries)


def test_maintain_stock_is_separate_from_goods_or_service(accountant, unit):
    plain = make(accountant, unit).json()
    assert plain["item_type"] == "goods" and plain["maintain_stock"] is True
    service = make(
        accountant, unit, name="Freight", item_type="service", units=[], delivery_hsn="0910"
    ).json()
    assert service["item_type"] == "service" and service["maintain_stock"] is True
    goods = call(accountant, "patch", f"items/{plain['id']}/", {"maintain_stock": False}).json()
    assert goods["item_type"] == "goods" and goods["maintain_stock"] is False


def test_services_count_apart_from_goods(alpha, accountant, unit, company):
    """Goods take IT-/ITEM- numbers, services SER- numbers (Sidharth, 2026-12-29).
    A first service carries on after SER- codes already brought in from ERPNext."""
    from core.models import Item, NumberSeries

    goods = make(accountant, unit).json()
    assert goods["item_number"] == "ITEM-00001"
    with use_tenant(alpha):
        # Brought in from ERPNext: most services with IT- codes, some with SER-,
        # and an expense item marked Goods with a SER- code.
        for number, name, kind in [
            ("IT-012600", "Old courier", Item.SERVICE),
            ("IT-012601", "Old repairs", Item.SERVICE),
            ("SER-0153", "Old freight", Item.SERVICE),
            ("SER-0160", "Old electricity", Item.GOODS),
        ]:
            kept = Item.objects.get(pk=goods["id"])
            kept.pk, kept.item_number, kept.name, kept.item_type = None, number, name, kind
            kept.save()
        assert not NumberSeries.objects.filter(key="service_item").exists()
    service = make(
        accountant, unit, name="Loading", item_type="service", units=[], delivery_hsn="0910"
    ).json()
    assert service["item_number"] == "SER-0161"
    more = make(accountant, unit, name="Turmeric", units=[]).json()
    assert more["item_number"] == "ITEM-00002"
    masters = call(accountant, "get", f"companies/{company}/numbering/").json()["masters"]
    shown = {m["key"]: (m["label"], m["next"]) for m in masters}
    assert shown["service_item"] == ("Item numbers (services)", "SER-0162")
    assert shown["item"] == ("Item numbers (goods)", "ITEM-00003")
    # After an import both series move on; the services stay SER- although
    # most services hold IT- codes.
    from core.items import _follow_item_numbers
    from tenancy.context import tenant_atomic

    with use_tenant(alpha), tenant_atomic():
        _follow_item_numbers(None)
        got = {s.key: (s.prefix, s.last) for s in NumberSeries.objects.all()}
    assert got["item"] == ("ITEM-", 2)  # goods keep their own series
    assert got["service_item"] == ("SER-", 161)


def test_sales_and_purchase_tab_fields(accountant, unit):
    made = make(
        accountant,
        unit,
        mrp="125.50",
        usp="  Rs. 1.65/g ",
        best_before_value=12,
        best_before_unit="months",
        batch_no="  B-2627  ",
        lead_time_days=14,
        min_order_qty="100",
    )
    assert made.status_code == 201, made.json()
    item = made.json()
    assert item["mrp"] == "125.50" and item["batch_no"] == "B-2627"
    assert item["usp"] == "Rs. 1.65/g"  # Unit Selling Price, printed as typed
    # A blank USP sent as null (older screens, Excel) saves as blank.
    cleared = call(accountant, "patch", f"items/{item['id']}/", {"usp": None})
    assert cleared.status_code == 200, cleared.json()
    assert cleared.json()["usp"] == ""
    assert (item["best_before_value"], item["best_before_unit"]) == (12, "months")
    assert item["lead_time_days"] == 14 and item["min_order_qty"] == "100.000000"
    assert "sales_name" not in item and "purchase_name" not in item
    assert "shelf_life_days" not in item
    # no negative quantities
    path = f"items/{item['id']}/"
    assert call(accountant, "patch", path, {"min_order_qty": "-1"}).status_code == 400
    assert call(accountant, "patch", path, {"mrp": "-1"}).status_code == 400
    assert call(accountant, "patch", path, {"best_before_unit": "years"}).status_code == 400
    # the defaults for an item with none of them
    plain = make(accountant, unit, name="Plain", units=[]).json()
    assert plain["mrp"] is None and plain["best_before_unit"] == "days"


def test_default_material_request_type(accountant, unit, alpha):
    # A Customer Provided item names its customer (Sidharth, 2026-11-23, preview 18).
    asked = make(accountant, unit, default_request_type="customer_provided")
    assert asked.status_code == 400 and "customer" in asked.json()
    from core.models import Party

    with use_tenant(alpha):
        theirs = Party.objects.create(name="Organic Harvest", customer_number="CUST-0001").pk
    made = make(accountant, unit, default_request_type="customer_provided", customer=theirs).json()
    assert (made["default_request_type"], made["customer_name"]) == (
        "customer_provided", "Organic Harvest",
    )  # fmt: skip
    path = f"items/{made['id']}/"
    assert (
        call(accountant, "patch", path, {"default_request_type": "manufacture"}).status_code == 200
    )
    assert call(accountant, "patch", path, {"default_request_type": "rent"}).status_code == 400
    assert (
        call(accountant, "patch", path, {"default_request_type": ""}).json()["default_request_type"]
        == ""
    )
    plain = make(accountant, unit, name="Plain", units=[]).json()
    assert plain["default_request_type"] == ""


def test_hsn_code_is_required(accountant, unit):
    body = {"name": "No HSN", "stock_unit": unit("Packet"), "units": []}
    refused = call(accountant, "post", "items/", body)
    assert refused.status_code == 400
    assert "hsn" in refused.json()
    assert call(accountant, "post", "items/", {**body, "hsn": "0902"}).status_code == 201


def test_hsn_code_must_be_in_the_central_list(accountant, unit):
    body = {"name": "Odd HSN", "stock_unit": unit("Packet"), "units": [], "hsn": "9999"}
    refused = call(accountant, "post", "items/", body)
    assert refused.status_code == 400
    assert "not in the list" in str(refused.json()["hsn"])
    made = call(accountant, "post", "items/", {**body, "hsn": "0902"})
    assert made.status_code == 201
    other = call(accountant, "patch", f"items/{made.json()['id']}/", {"hsn": "8888"})
    assert other.status_code == 400


def test_a_service_that_keeps_stock_needs_a_delivery_hsn(accountant, unit):
    """Job work: the service code (SAC) goes on the invoice, the goods code on the challan."""
    from tenancy.models import HsnCode

    HsnCode.objects.get_or_create(hsn_code="998818", defaults={"description": "Job work, food"})
    body = {
        "name": "Private label tea, packed",
        "item_type": "service",
        "maintain_stock": True,
        "stock_unit": unit("Packet"),
        "units": [],
        "hsn": "998818",
    }
    refused = call(accountant, "post", "items/", body)
    assert refused.status_code == 400 and "delivery_hsn" in refused.json()
    digits = call(accountant, "post", "items/", {**body, "delivery_hsn": "09A2"})
    assert digits.status_code == 400 and "digits only" in str(digits.json()["delivery_hsn"])
    odd = call(accountant, "post", "items/", {**body, "delivery_hsn": "99999999"})
    assert odd.status_code == 400 and "not in the list" in str(odd.json()["delivery_hsn"])
    made = call(accountant, "post", "items/", {**body, "delivery_hsn": "0902"})
    assert made.status_code == 201, made.json()
    assert made.json()["hsn"] == "998818" and made.json()["delivery_hsn"] == "0902"
    blank = call(accountant, "patch", f"items/{made.json()['id']}/", {"delivery_hsn": ""})
    assert blank.status_code == 400


def test_the_delivery_hsn_is_cleared_when_it_does_not_apply(accountant, unit):
    plain = {"name": "Loose tea", "stock_unit": unit("Packet"), "units": [], "hsn": "0902"}
    made = call(accountant, "post", "items/", {**plain, "delivery_hsn": "0910"})
    assert made.status_code == 201 and made.json()["delivery_hsn"] == ""  # goods: not used
    service = {**plain, "name": "Blending charges", "item_type": "service", "maintain_stock": False}
    free = call(accountant, "post", "items/", {**service, "delivery_hsn": "0910"})
    assert free.status_code == 201 and free.json()["delivery_hsn"] == ""  # no stock: not used


def test_items_list_pages_of_25_with_column_searches(accountant, unit):
    """A long catalogue opens a page of 25 at a time, and the column searches look
    through every item on the server (Sidharth, 2026-11-24)."""
    for n in range(30):
        made = call(
            accountant,
            "post",
            "items/",
            {"name": f"Tea {n:02d}", "stock_unit": unit("Kilogram"), "hsn": "0902"},
        )
        assert made.status_code == 201, made.json()
    make(accountant, unit, name="Jaggery Powder", hsn="1701")

    first = call(accountant, "get", "items/?page=1").json()
    assert (first["count"], first["pages"], first["page"]) == (31, 2, 1)
    assert len(first["results"]) == 25
    assert first["results"][0]["name"] == "Jaggery Powder"
    second = call(accountant, "get", "items/?page=2").json()
    assert [i["name"] for i in second["results"]] == [f"Tea {n}" for n in range(24, 30)]
    # a page past the end shows the last page
    assert call(accountant, "get", "items/?page=9").json()["page"] == 2

    def names(query):
        rows = call(accountant, "get", f"items/?page=1&{query}").json()["results"]
        return [i["name"] for i in rows]

    assert names("name=tea+05") == ["Tea 05"]
    assert names("name=jag+pow") == ["Jaggery Powder"]
    assert names("hsn=1701") == ["Jaggery Powder"]
    # Item No also finds a barcode
    assert names("no=8901234500011") == ["Jaggery Powder"]
    assert names("no=ITEM-00031") == ["Jaggery Powder"]
    assert names("unit=pack") == ["Jaggery Powder"]
    assert len(names("unit=kg")) == 25
    assert names("name=tea&hsn=1701") == []
    # the list without a page stays the whole catalogue for other screens
    assert len(call(accountant, "get", "items/").json()) == 31


def test_items_list_searches_group_and_gst_rate(accountant, unit, alpha):
    from core.models import ItemGroup, ItemGstRate

    with use_tenant(alpha):
        tea = ItemGroup.objects.create(name="Tea")
        green = ItemGroup.objects.create(name="Green", parent=tea)
    a = make(accountant, unit, name="Sencha", item_group=green.pk).json()
    make(accountant, unit, name="Salt", units=[])
    with use_tenant(alpha):
        ItemGstRate.objects.create(item_id=a["id"], valid_from="2025-09-22", rate="18")

    def names(query):
        rows = call(accountant, "get", f"items/?page=1&{query}").json()["results"]
        return [i["name"] for i in rows]

    assert names(f"group={tea.pk}") == ["Sencha"]
    assert names("group_name=gre") == ["Sencha"]
    assert names("gst=18") == ["Sencha"]
    assert names("gst=5") == []
    # columns added with "Choose Columns…" search too
    with use_tenant(alpha):
        from core.models import Brand

        Brand.objects.create(name="Apurvam Gold")
    gold = call(accountant, "get", "brands/").json()[0]["id"]
    call(accountant, "patch", f"items/{a['id']}/", {"brand": gold})
    assert names("brand=gold") == ["Sencha"]
    assert names("sales_unit=zz") == []


def test_inactive_items_hidden_or_in_name_order(accountant, unit):
    made = make(accountant, unit, name="Almond", units=[]).json()
    make(accountant, unit, name="Basil", units=[])
    call(accountant, "patch", f"items/{made['id']}/", {"is_active": False})
    # hidden unless "Show Inactive Items" is ticked; then in A to Z order with the
    # active ones, not at the end (Sidharth, 2026-12-29)
    rows = call(accountant, "get", "items/?page=1").json()["results"]
    assert [i["name"] for i in rows] == ["Basil"]
    rows = call(accountant, "get", "items/?page=1&inactive=1").json()["results"]
    assert [i["name"] for i in rows] == ["Almond", "Basil"]
    assert [i["is_active"] for i in rows] == [False, True]


def test_items_list_sorts_by_a_column(accountant, unit, alpha):
    """Click a heading to sort the whole list by it (Sidharth, 2026-11-24)."""
    from core.models import ItemGstRate

    made = {}
    rows = [("Basil", "1701", "18"), ("Almond", "0902", "5"), ("Cumin", "0910", "12")]
    for name, hsn, rate in rows:
        made[name] = make(accountant, unit, name=name, hsn=hsn, units=[]).json()["id"]
        with use_tenant(alpha):
            ItemGstRate.objects.create(item_id=made[name], valid_from="2025-09-22", rate=rate)
    gone = make(accountant, unit, name="Aardvark", units=[]).json()
    call(accountant, "patch", f"items/{gone['id']}/", {"is_active": False})

    def names(query):
        rows = call(accountant, "get", f"items/?page=1&inactive=1&{query}").json()["results"]
        return [i["name"] for i in rows]

    assert names("") == ["Aardvark", "Almond", "Basil", "Cumin"]
    assert names("sort=-name") == ["Cumin", "Basil", "Almond", "Aardvark"]
    assert names("sort=hsn") == ["Aardvark", "Almond", "Cumin", "Basil"]  # same HSN: by name
    # numbers sort as numbers: 5, 12, 18 (Aardvark has no rate: last)
    assert names("sort=gst") == ["Almond", "Cumin", "Basil", "Aardvark"]
    assert names("sort=-gst") == ["Basil", "Cumin", "Almond", "Aardvark"]
    assert names("sort=nonsense") == ["Aardvark", "Almond", "Basil", "Cumin"]


def test_a_picker_asks_for_the_items_it_needs_not_the_whole_catalogue(accountant, unit):
    """The pickers on the masters screens (batches, BOMs, price lists, a party's
    products, the stock reports) ask with ?search=1: the first 50 matches plus the
    items already chosen. The whole list was 16 MB of JSON with 12,457 items
    (2026-11-25)."""
    for name in ("Darjeeling Tea", "Assam Tea", "Nilgiri Tea"):
        body = {"name": name, "stock_unit": unit("Kilogram"), "hsn": "0902"}
        if name == "Assam Tea":
            body["batch_tracked"] = True
        assert call(accountant, "post", "items/", body).status_code == 201
    jaggery = make(accountant, unit, name="Jaggery Powder", hsn="1701").json()["id"]

    def names(query):
        return [i["name"] for i in call(accountant, "get", f"items/?search=1&{query}").json()]

    assert names("q=darj") == ["Darjeeling Tea"]
    assert names("q=jag") == ["Jaggery Powder"]
    # Nothing typed: only the items already on the form's lines.
    assert names(f"ids={jaggery}") == ["Jaggery Powder"]
    assert names(f"q=darj&ids={jaggery}") == ["Darjeeling Tea", "Jaggery Powder"]
    # The Batches screen asks for the items that keep batches, the stock reports
    # for those that keep stock.
    assert names("q=tea&batch_tracked=1") == ["Assam Tea"]
    assert len(names("q=tea&maintain_stock=1")) == 3


def test_the_dashboard_counts_items_without_a_brand(accountant, unit, alpha):
    """A number from the server, instead of reading the whole item list (2026-11-25)."""
    from core.models import Brand, Item

    assert call(accountant, "get", "items/counts/").json() == {"without_brand": 0}
    first = make(accountant, unit).json()["id"]
    assert call(accountant, "get", "items/counts/").json() == {"without_brand": 0}
    with use_tenant(alpha):
        Item.objects.filter(pk=first).update(brand=None)
        Brand.objects.all()  # the item above keeps its brand only if one was set
    assert call(accountant, "get", "items/counts/").json() == {"without_brand": 1}
    with use_tenant(alpha):
        Item.objects.filter(pk=first).update(is_active=False)
    # A disabled item is not asked about.
    assert call(accountant, "get", "items/counts/").json() == {"without_brand": 0}


def test_an_item_unit_follows_the_units_whole_numbers_unless_told(accountant, unit):
    # Bug found on staging (2026-11-30): a PO for 2.5 kg said "Kilogram is counted
    # in whole numbers" although the Kilogram unit allows decimals.
    made = call(
        accountant,
        "post",
        "items/",
        {
            "name": "Loose tea",
            "stock_unit": unit("Kilogram"),
            "hsn": "0902",
            "units": [
                {"unit": unit("Kilogram")},
                {"unit": unit("Carton"), "contains_qty": "20", "contains_unit": unit("Kilogram")},
            ],
        },
    )
    assert made.status_code == 201, made.json()
    rows = {r["unit_name"]: r["whole_numbers"] for r in made.json()["units"]}
    assert rows == {"Kilogram": False, "Carton": True}

    bare = call(
        accountant,
        "post",
        "items/",
        {"name": "Dust tea", "stock_unit": unit("Kilogram"), "hsn": "0902"},
    )
    assert [r["whole_numbers"] for r in bare.json()["units"]] == [False]

    told = call(
        accountant,
        "post",
        "items/",
        {
            "name": "Tea sample",
            "stock_unit": unit("Kilogram"),
            "hsn": "0902",
            "units": [{"unit": unit("Kilogram"), "whole_numbers": True}],
        },
    )
    assert [r["whole_numbers"] for r in told.json()["units"]] == [True]


def test_bill_and_hold_links_a_purchased_item_to_the_customers_own_item(accountant, unit, alpha):
    """Sidharth, 2026-12-01 (mockups/bill-and-hold): a purchased item bought for one
    customer names that customer's own "Customer Provided" item, in the same unit."""
    from core.items import held_as
    from core.models import Item, Party

    with use_tenant(alpha):
        theirs = Party.objects.create(name="Organic Harvest", customer_number="CUST-0001").pk
    twin = make(
        accountant, unit, name="OHF Tea (customer's)", units=[],
        default_request_type="customer_provided", customer=theirs,
    ).json()  # fmt: skip
    other = make(accountant, unit, name="Loose Tea", units=[]).json()
    # Sidharth, 2026-12-08: the link needs Main Fulfilment "Purchase for Customer (Bill and Hold)",
    # and that Main Fulfilment needs the link.
    plain = make(accountant, unit, name="Assam Tea", units=[], customer_item=twin["id"])
    assert "Purchase for Customer (Bill and Hold)" in str(plain.json()["customer_item"])
    bare = make(
        accountant, unit, name="Assam Tea", units=[], default_request_type="purchase_customer"
    )
    assert "CA Item" in str(bare.json()["customer_item"])
    bought = make(
        accountant, unit, name="Assam Tea", units=[], customer_item=twin["id"],
        default_request_type="purchase_customer",
    )  # fmt: skip
    assert bought.status_code == 201, bought.json()
    got = bought.json()
    assert (got["customer_item_number"], got["customer_item_customer"]) == (
        twin["item_number"],
        "Organic Harvest",
    )
    with use_tenant(alpha):
        assert held_as(Item.objects.get(pk=got["id"])) == (
            f"Customer Item {twin['item_number']} (OHF Tea (customer's))"
        )
        assert held_as(Item.objects.get(pk=other["id"])) == ""
        # Stock planning buys it like any purchased item.
        assert Item.objects.get(pk=got["id"]).planned_as == "purchase"

    path = f"items/{got['id']}/"
    # Only a customer's own item, never itself, and in the same stock unit.
    refused = call(accountant, "patch", path, {"customer_item": other["id"]})
    assert 'not "Customer Provided"' in str(refused.json()["customer_item"])
    refused = call(accountant, "patch", path, {"customer_item": got["id"]})
    assert refused.status_code == 400
    cartons = make(
        accountant, unit, name="OHF Cartons (customer's)", units=[], stock_unit=unit("Carton"),
        default_request_type="customer_provided", customer=theirs,
    ).json()  # fmt: skip
    other_unit = call(accountant, "patch", path, {"customer_item": cartons["id"]})
    assert "same unit" in str(other_unit.json()["customer_item"])
    # Batches go across with the bags.
    batch = call(accountant, "patch", path, {"batch_tracked": True})
    assert "Track batches" in str(batch.json()["customer_item"])
    # A customer's own item has no customer item of its own.
    mine = call(accountant, "patch", f"items/{twin['id']}/", {"customer_item": twin["id"]})
    assert mine.status_code == 400
    # Back to plain Purchase: the link goes with it.
    back = call(
        accountant, "patch", path, {"default_request_type": "purchase", "customer_item": None}
    )
    assert back.status_code == 200, back.json()
    assert back.json()["customer_item"] is None
    # The search behind the picker offers only customers' own items.
    found = call(accountant, "get", "items/?search=1&request_type=customer_provided&q=")
    assert {r["id"] for r in found.json()} == {twin["id"], cartons["id"]}


def test_stock_report_customer_on_one_item_and_many(accountant, viewer, unit, alpha):
    """Sidharth, 2026-12-05 (mockups/customer-stock-report): a white-label pack we
    buy and own is tagged with the one customer it is packed for, on the item or
    for many ticked items at once; only a customer may be picked."""
    from core.models import Item, Party

    with use_tenant(alpha):
        theirs = Party.objects.create(name="Chai Bliss Foods", customer_number="CUST-0001").pk
        seller = Party.objects.create(name="Tea Estates", vendor_number="VEND-0001").pk
    pack = make(
        accountant, unit, name="Assam 500g Chai Bliss", units=[], stock_report_customer=theirs
    )
    assert pack.status_code == 201, pack.json()
    assert pack.json()["stock_report_customer_name"] == "Chai Bliss Foods"
    refused = make(accountant, unit, name="Other pack", units=[], stock_report_customer=seller)
    assert "not a customer" in str(refused.json()["stock_report_customer"])

    loose = make(accountant, unit, name="Loose Tea", units=[]).json()
    own = make(
        accountant, unit, name="Their Masala", units=[],
        default_request_type="customer_provided", customer=theirs,
    ).json()  # fmt: skip
    ids = [pack.json()["id"], loose["id"], own["id"]]
    body = {"items": ids, "customer": theirs}
    assert call(viewer, "post", "items/stock-report-customer/", body).status_code == 403
    done = call(accountant, "post", "items/stock-report-customer/", body).json()
    # The pack had it already; the Customer Provided item keeps its own customer.
    assert done == {"changed": 1, "skipped": 1}
    with use_tenant(alpha):
        assert Item.objects.get(pk=loose["id"]).stock_report_customer_id == theirs
        assert Item.objects.get(pk=own["id"]).stock_report_customer_id is None
    bad = call(accountant, "post", "items/stock-report-customer/", {**body, "customer": seller})
    assert bad.status_code == 400
    cleared = call(
        accountant, "post", "items/stock-report-customer/", {"items": ids, "customer": None}
    )
    assert cleared.json()["changed"] == 2
    # The list finds items by it.
    found = call(accountant, "get", "items/?page=1&report_customer=bliss").json()
    assert found["count"] == 0
