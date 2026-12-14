"""Manufacturing Orders (Sidharth, 2026-11-23, preview 15d in mockups/planning):
the BOM version (default, or another active one), fixed BOM materials and
added ones, Pack Details with the expiry worked out from the Pkd Date, the
Stock Check figures, and what stays open after Submit."""

import datetime
from decimal import Decimal

import pytest

from buying import planning
from core import locks
from core.models import Branch, Item, Party
from manufacturing.models import Bom, ManufacturingOrder
from manufacturing.orders import expiry
from tenancy.context import use_tenant
from tests.test_boms import add_item, bom, line
from tests.test_sales_orders import TODAY, call, owner, stock_in, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def url(w):
    return f"companies/{w['company']}/manufacturing-orders/"


def order(w, qty="40", **more):
    return {
        "branch": w["branch"],
        "order_date": TODAY.isoformat(),
        "item": w["tea"],
        "qty": qty,
        "unit": w["case"],
        "start_date": TODAY.isoformat(),
        "due_date": (TODAY + datetime.timedelta(days=3)).isoformat(),
        **more,
    }


def setup_boms(owner, w):  # noqa: F811
    pouch = add_item(w, "Pouch Laminate", unit="pcs")
    v1 = call(owner, "post", "boms/", bom(w, "tea", [line(w["loose"], "2.4", w["kg"], "0.5")]))
    lines = [line(w["loose"], "2.4", w["kg"], "0.5"), line(pouch, "24", w["pcs"], "2")]
    v2 = call(owner, "post", "boms/", bom(w, "tea", lines, name="New pouch", packing_notes="12 µ"))
    assert v1.status_code == v2.status_code == 201, (v1.json(), v2.json())
    return v1.json(), v2.json(), pouch


def test_an_order_takes_the_default_version_and_fixes_its_materials(owner, world):  # noqa: F811
    w = world
    v1, v2, pouch = setup_boms(owner, w)
    stock_in(w, "store", "60", item="loose")
    made = call(owner, "post", url(w), order(w, mrp="120", batch_no="AGT-1"))
    assert made.status_code == 201, made.json()
    mo = made.json()
    assert (mo["bom"], mo["bom_default"], mo["status"], mo["number"]) == (
        v1["id"],
        True,
        "draft",
        "",
    )
    [blend] = mo["lines"]
    # 2.4 kg a carton for 40 cartons, plus 0.5 %.
    assert (blend["required"], blend["from_bom"], blend["free"]) == ("96.48", True, "60")
    assert blend["short"] and mo["stock_qty"] == "960"
    with use_tenant(w["tenant"]):
        head = Branch.objects.get(pk=w["branch"])
        assert planning.reserved(head, [w["loose"]])[w["loose"]] == Decimal("96.48")
        assert planning.incoming(head, [w["tea"]])[w["tea"]] == 960  # cartons of 24
    # Another version, and a material added on the order.
    extra = [{"item": pouch, "unit": w["pcs"], "total": "40"}]
    body = order(w, bom=v2["id"], added=extra, packing_notes="12 µ")
    changed = call(owner, "patch", f"manufacturing-orders/{mo['id']}/", body)
    assert changed.status_code == 400 and "already on the order" in str(changed.json())
    sachet = add_item(w, "Silica Sachet", unit="pcs")
    body["added"] = [{"item": sachet, "unit": w["pcs"], "total": "40"}]
    mo = call(owner, "patch", f"manufacturing-orders/{mo['id']}/", body).json()
    assert [(ln["item_name"], ln["required"], ln["from_bom"]) for ln in mo["lines"]] == [
        ("Loose Leaf", "96.48", True),
        ("Pouch Laminate", "979.2", True),  # 24 x 40 + 2 %
        ("Silica Sachet", "40", False),
    ]
    assert mo["packing_notes"] == "12 µ"
    # Submit: the branch, item, quantity and version stay; added materials stay open.
    done = call(owner, "post", f"manufacturing-orders/{mo['id']}/submit/").json()
    assert done["status"] == "not_started" and "/MO/" in done["number"]
    bigger = call(owner, "patch", f"manufacturing-orders/{mo['id']}/", {**body, "qty": "50"})
    assert bigger.status_code == 400 and "keeps its branch" in str(bigger.json())
    later = (TODAY + datetime.timedelta(days=1)).isoformat()
    moved = call(owner, "patch", f"manufacturing-orders/{mo['id']}/", {**body, "order_date": later})
    assert moved.status_code == 400 and "keeps its Order Date" in str(moved.json())
    relabel = call(owner, "patch", f"manufacturing-orders/{mo['id']}/", {**body, "batch_no": "X"})
    assert relabel.status_code == 400 and "Batch No" in str(relabel.json())
    body["start_date"] = body["due_date"]
    body["added"] = [{"item": sachet, "unit": w["pcs"], "total": "80"}]
    more = call(owner, "patch", f"manufacturing-orders/{mo['id']}/", body)
    assert more.status_code == 200, more.json()
    assert more.json()["lines"][2]["required"] == "80" and more.json()["status"] == "not_started"
    # An added material is typed as the total for the order; Per Unit is worked out.
    assert (more.json()["lines"][2]["per_unit"], more.json()["lines"][2]["loss_pct"]) == ("2", "0")
    body["added"] = [{"item": sachet, "unit": w["pcs"], "total": "80.5"}]
    half = call(owner, "patch", f"manufacturing-orders/{mo['id']}/", body)
    assert half.status_code == 400 and "counted in whole" in str(half.json())
    # The version is now in use: its materials stop changing.
    with use_tenant(w["tenant"]):
        assert locks.uses("bom", Bom.objects.get(pk=v2["id"])) == ["1 manufacturing order"]
    stuck = call(owner, "patch", f"boms/{v2['id']}/", {"lines": [line(pouch, "25", w["pcs"])]})
    assert stuck.status_code == 400 and "Duplicate as new version" in str(stuck.json())
    pdf = call(owner, "get", f"manufacturing-orders/{mo['id']}/pdf/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    closed = call(owner, "post", f"manufacturing-orders/{mo['id']}/close/").json()
    assert closed["status"] == "closed"
    with use_tenant(w["tenant"]):
        assert planning.incoming(head, [w["tea"]]).get(w["tea"], 0) == 0


def test_job_work_takes_the_customer_from_the_items(owner, world):  # noqa: F811
    w = world
    with use_tenant(w["tenant"]):
        party = Party.objects.get(name="Organic Harvest Foods")
    theirs = add_item(
        w, "OHF CTC", default_request_type=Item.CUSTOMER_PROVIDED, customer_id=party.pk
    )
    setup_boms(owner, w)
    job = call(owner, "post", "boms/", bom(w, "tea", [line(theirs, "2.4", w["kg"])])).json()
    made = call(owner, "post", url(w), order(w, bom=job["id"]))
    assert made.status_code == 201, made.json()
    assert made.json()["customer_name"] == "Organic Harvest Foods"
    assert made.json()["lines"][0]["source_text"] == "Customer's stock"
    own = call(
        owner, "post", url(w), order(w, added=[{"item": theirs, "unit": w["kg"], "total": "5"}])
    )
    assert own.status_code == 400 and "only a job work order" in str(own.json())


def test_pack_details_and_the_expiry_date(owner, world):  # noqa: F811
    w = world
    setup_boms(owner, w)
    assert expiry(datetime.date(2026, 11, 24), 18, Item.MONTHS) == datetime.date(2028, 5, 23)
    assert expiry(datetime.date(2026, 11, 24), 30, Item.DAYS) == datetime.date(2026, 12, 23)
    body = order(
        w, pkd_date="2026-11-24", best_before_value=18, best_before_unit="months",
        usp="1.20", usp_per=w["kg"],
    )  # fmt: skip
    mo = call(owner, "post", url(w), body).json()
    assert (mo["expiry_date"], mo["usp"], mo["usp_per_name"]) == (
        datetime.date(2028, 5, 23).isoformat(), "1.20", "kg",
    )  # fmt: skip
    # The Operator Copy (preview 10) reads how the item is packed from its units.
    full = call(owner, "get", f"manufacturing-orders/{mo['id']}/").json()
    packs = full["pack_levels"]
    levels = [(v["unit_name"], v["contains_qty"], v["contains_unit_name"]) for v in packs]
    assert levels == [(full["unit_name"], "24", full["stock_unit_name"])]
    assert full["letterhead"]["name"]
    assert [ln["issued"] for ln in full["lines"]] == ["0"] * len(full["lines"])
    form = call(owner, "get", f"{url(w)}form/").json()
    tea = next(i for i in form["makes"] if i["id"] == w["tea"])
    assert [v["is_default"] for v in tea["versions"]] == [True, False]
    cancel = call(owner, "post", f"manufacturing-orders/{mo['id']}/cancel/", {"reason": "Trial"})
    assert cancel.json()["status"] == "cancelled"
    with use_tenant(w["tenant"]):
        assert ManufacturingOrder.objects.get(pk=mo["id"]).cancel_reason == "Trial"


def test_submit_picks_the_materials_and_holds_them(owner, world):  # noqa: F811
    """Preview 17: the order is its own pick list."""
    w = world
    setup_boms(owner, w)
    stock_in(w, "store", "60", item="loose")
    stock_in(w, "bin", "20", item="loose", n=2)
    mo = call(owner, "post", url(w), order(w, submit=True)).json()
    [blend] = mo["lines"]
    # 96.48 kg needed; 80 kg in stock: picked in full from both places, 16.48 short.
    assert sum(Decimal(p["qty"]) for p in blend["picks"]) == 80
    assert blend["pick_short"] == "16.48"
    # The picks are held: another order finds nothing free, and the stock check agrees.
    other = call(owner, "post", url(w), order(w, qty="5", submit=True)).json()
    assert other["lines"][0]["picks"] == [] and other["lines"][0]["pick_short"] == "12.06"
    # Change the picks: only 50 kg from the store.
    rows = [{"location": w["store"], "qty": "50"}]
    body = {"item": w["loose"], "rows": rows}
    changed = call(owner, "patch", f"manufacturing-orders/{mo['id']}/picks/", body).json()
    assert [(p["location"], p["qty"]) for p in changed["lines"][0]["picks"]] == [(w["store"], "50")]
    too_much = {"item": w["loose"], "rows": [{"location": w["store"], "qty": "61"}]}
    refused = call(owner, "patch", f"manufacturing-orders/{mo['id']}/picks/", too_much)
    assert refused.status_code == 400 and "free" in str(refused.json())
    places = call(owner, "get", f"manufacturing-orders/{mo['id']}/places/?item={w['loose']}")
    assert sum(Decimal(s["free"]) for s in places.json()) == 80  # its own picks not kept aside
    # The other order picks again and finds the 30 kg let go.
    again = call(owner, "post", f"manufacturing-orders/{other['id']}/pick-again/").json()
    assert again["lines"][0]["pick_short"] == "0"
    pdf = call(owner, "get", f"manufacturing-orders/{mo['id']}/pick-list/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    # Cancelling lets the stock go.
    call(owner, "post", f"manufacturing-orders/{mo['id']}/cancel/", {"reason": "Trial"})
    free = call(owner, "get", f"manufacturing-orders/{other['id']}/places/?item={w['loose']}")
    assert sum(Decimal(s["free"]) for s in free.json()) == 80


def _page_ids(client, base, **params):
    """One page of the list as the screen asks for it (core/paging.py entry_page)."""
    q = "&".join(f"{k}={v}" for k, v in {"view": "all", "page": 1, **params}.items())
    r = call(client, "get", f"{base}{'&' if '?' in base else '?'}{q}")
    assert r.status_code == 200, r.json()
    assert r.json()["page_size"] == 25
    return [x["id"] for x in r.json()["results"]]


def test_list_pages_searches_and_sorts_on_the_server(owner, world):  # noqa: F811
    """Sidharth, 2026-11-30: 25 a page, every search and sort on the server."""
    w = world
    setup_boms(owner, w)
    mo = call(owner, "post", url(w), order(w, batch_no="AGT-9")).json()
    assert _page_ids(owner, url(w), batch="agt-9", qty="40", sort="-due") == [mo["id"]]
    name = mo["item_name"][:4]
    assert _page_ids(owner, url(w), item_name=name, bom=mo["bom_number"]) == [mo["id"]]
    assert _page_ids(owner, url(w), status="completed") == []


def test_pre_production_cleaning_comes_from_the_company_and_the_bom(owner, world):  # noqa: F811
    """Preview 10c (Sidharth, 2026-12-12): the company's checks, then the BOM version's
    own Cleaning Notes, copied onto the order and changeable there."""
    from core.models import Company
    from manufacturing.orders import cleaning_for

    w = world
    with use_tenant(w["tenant"]):
        Company.objects.filter(pk=w["company"]).update(
            cleaning_checklist="Line emptied of the last product\nFloor swept"
        )
    lines = [line(w["loose"], "2.4", w["kg"])]
    made = call(owner, "post", "boms/", bom(w, "tea", lines, cleaning_notes="Alcohol wipe of jaws"))
    assert made.status_code == 201, made.json()
    assert made.json()["cleaning_notes"] == "Alcohol wipe of jaws"
    form = call(owner, "get", f"{url(w)}form/").json()
    assert form["cleaning_standard"] == "Line emptied of the last product\nFloor swept"
    tea = next(i for i in form["makes"] if i["id"] == w["tea"])
    assert tea["versions"][0]["cleaning_notes"] == "Alcohol wipe of jaws"
    with use_tenant(w["tenant"]):
        version = Bom.objects.get(pk=made.json()["id"])
        start = cleaning_for(Company.objects.get(pk=w["company"]), version)
    assert start == "Line emptied of the last product\nFloor swept\nAlcohol wipe of jaws"
    mo = call(owner, "post", url(w), order(w, cleaning_checklist=start + "\nNew gloves")).json()
    assert mo["cleaning_checklist"].endswith("Alcohol wipe of jaws\nNew gloves")
    assert mo["cleaning_standard"].startswith("Line emptied")
