# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Advance licences (Sidharth, 2026-12-07, previews mockups/advance-licence/1-3):
an Owner enters a licence with its imports allowed and export obligation; the
list shows what is left and the dates; extensions move the dates; the Owners
are reminded 90, 30 and 7 days before each date ends."""

import datetime
from decimal import Decimal as D

import pytest
from django.utils import timezone

from buying import advance_licences
from buying.models import AdvanceLicence
from core.models import Notification
from tenancy.context import use_tenant
from tests.test_goods_receipts import grn, store  # noqa: F401
from tests.test_import_bills import imported  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _url(w):
    return f"companies/{w['company']}/advance-licences/"


def licence(w, **more):
    day = TODAY - datetime.timedelta(days=30)
    return {
        "number": "0211004567",
        "licence_date": day.isoformat(),
        "issued_by": "DGFT  Kolkata",
        "port_code": "inccu1",
        "norms": "SION E-5",
        "import_till": (day + datetime.timedelta(days=364)).isoformat(),
        "export_till": (day + datetime.timedelta(days=548)).isoformat(),
        "imports": [
            {
                "serial": 1,
                "description": "Black Tea CTC",
                "hsn": "09024020",
                "qty": "50000",
                "unit": w["kg"],
                "value_fc": "125000",
                "value_inr": "10562500",
                "items": [w["tea"]],
            },
            {
                "serial": 2,
                "description": "Tea box",
                "qty": "2000",
                "unit": w["pack"],
                "value_fc": "6000",
                "value_inr": "507000",
                "items": [w["box"]],
            },
        ],
        "exports": [
            {
                "serial": 1,
                "description": "Blended tea in packets",
                "hsn": "09024020",
                "qty": "47500",
                "unit": w["kg"],
                "value_fc": "160000",
                "value_inr": "13520000",
            }
        ],
    } | more


def test_only_an_owner_enters_a_licence_and_everyone_in_purchase_sees_it(owner, buyer, world):
    body = licence(world)
    assert call(buyer, "post", _url(world), body).status_code == 403
    made = call(owner, "post", _url(world), body)
    assert made.status_code == 201, made.json()
    lic = made.json()
    assert (lic["number"], lic["port_code"], lic["issued_by"]) == (
        "0211004567",
        "INCCU1",
        "DGFT Kolkata",
    )
    assert (lic["stage"], lic["stage_label"], lic["allowed_fc"], lic["left_fc"]) == (
        "open",
        "Open",
        "131000.00",
        "131000.00",
    )
    assert lic["still_due_fc"] == "160000.00" and lic["at_risk"] == "0.00"
    assert lic["import_days_left"] == 334 and lic["export_days_left"] == 518
    assert [(i["serial"], i["left_qty"]) for i in lic["imports"]] == [
        (1, "50000.000000"),
        (2, "2000.000000"),
    ]
    assert lic["imports"][0]["items"][0]["name"] == "CTC Tea"
    listed = call(buyer, "get", _url(world)).json()
    assert [r["number"] for r in listed["rows"]] == ["0211004567"]
    assert listed["totals"]["open"] == 1 and listed["totals"]["left_fc"] == "131000.00"
    assert call(buyer, "get", f"advance-licences/{lic['id']}/").status_code == 200
    assert call(buyer, "patch", f"advance-licences/{lic['id']}/", body).status_code == 403


def test_a_licence_is_checked_before_it_is_saved(owner, world):
    def refused(**more):
        got = call(owner, "post", _url(world), licence(world, **more))
        assert got.status_code == 400, got.json()
        return str(got.json())

    assert "10 digits" in refused(number="AB12")
    assert "port code" in refused(port_code="Kolkata")
    assert "before the licence date" in refused(
        import_till=(TODAY - datetime.timedelta(days=60)).isoformat()
    )
    body = licence(world)
    twice = [body["imports"][0], {**body["imports"][1], "serial": 1}]
    assert "S.No 1 is already on line 1" in refused(imports=twice)
    same_item = [body["imports"][0], {**body["imports"][1], "items": [world["tea"]]}]
    assert "CTC Tea is already on line 1" in refused(imports=same_item)
    assert "export items" in refused(exports=[])
    assert "closing (EODC) was applied" in refused(status="closing_applied")
    assert call(owner, "post", _url(world), body).status_code == 201
    assert "already has advance licence" in refused()


def test_norms_link_each_import_to_its_export_with_wastage(owner, world):
    """Preview 8, from licence 0211010066: each import line names the Export
    S.No it goes into; net per export unit or wastage % is typed and the other
    is worked out; duty saved per line totals into the limit."""
    body = licence(world, norm_type="self", norms="SION E-5", amendment_no="1")
    body["exports"][0] |= {"qty": "100000", "unit": world["pack"]}
    body["imports"][0] |= {"qty": "1000.65", "export_serial": 1, "wastage_pct": "5"}
    body["imports"][0] |= {"duty_saved_inr": "611889.40", "duty_saved_pct": "22.33"}
    body["imports"][1] |= {"qty": "4209", "export_serial": 1, "net_per_unit": "0.041667"}
    body["imports"][1] |= {"duty_saved_inr": "146880.51"}
    body |= {"export_rate": "89.6", "import_rate": "91.3"}
    made = call(owner, "post", _url(world), body)
    assert made.status_code == 201, made.json()
    lic = made.json()
    assert (lic["norms"], lic["norm_type_label"], lic["amendment_no"]) == (
        "",  # the SION No is kept only for a SION licence
        "No Norms / Self Declaration",
        "1",
    )
    assert lic["duty_saved_limit"] == "758769.91"
    assert lic["value_addition"] == "22.14"  # (160000 - 131000) / 131000
    herbs, box = lic["imports"]
    assert (herbs["net_per_unit"], herbs["wastage_pct"]) == ("0.009530", "5.000")
    assert herbs["norm"]["for_export"] == "1000.650" and herbs["norm"]["matches"]
    assert box["wastage_pct"] == "1.015"  # 4209 / 4166.7 - 1
    assert box["norm"]["matches"] is True
    assert lic["imports"][0]["duty_saved_pct"] == "22.33"
    wrong = licence(world)
    wrong["imports"][0] |= {"export_serial": 7}
    got = call(owner, "post", _url(world), wrong | {"number": "0211004568"})
    assert got.status_code == 400 and "no Export S.No 7" in str(got.json())
    loose = licence(world)
    loose["imports"][0] |= {"net_per_unit": "1"}
    got = call(owner, "post", _url(world), loose | {"number": "0211004569"})
    assert got.status_code == 400 and "Export S.No this input goes into" in str(got.json())


def test_extensions_move_the_dates_and_closed_licences_leave_the_list(owner, buyer, world):
    lic = call(owner, "post", _url(world), licence(world)).json()
    new_end = (TODAY + datetime.timedelta(days=700)).isoformat()
    body = licence(world) | {
        "extensions": [
            {"date": TODAY.isoformat(), "what": "export", "letter_no": "EXT/9", "new_date": new_end}
        ]
    }
    changed = call(owner, "patch", f"advance-licences/{lic['id']}/", body)
    assert changed.status_code == 200, changed.json()
    got = changed.json()
    assert got["export_valid_till"] == new_end and got["export_days_left"] == 700
    assert got["export_till"] == licence(world)["export_till"]  # as issued, kept
    # Lines keep their ids while they are changed.
    assert [i["id"] for i in got["imports"]] == [i["id"] for i in lic["imports"]]
    closed = body | {"status": "closed", "closed_on": TODAY.isoformat()}
    assert call(owner, "patch", f"advance-licences/{lic['id']}/", closed).status_code == 200
    assert call(buyer, "get", _url(world)).json()["rows"] == []
    for view in ("closed", "all"):
        shown = call(buyer, "get", _url(world) + f"?view={view}").json()["rows"]
        assert [(r["number"], r["stage_label"]) for r in shown] == [("0211004567", "Closed")]
    assert call(buyer, "get", _url(world) + "?view=lapsed").json()["rows"] == []


def test_a_licence_past_its_import_date_shows_imports_done(owner, world):
    day = TODAY - datetime.timedelta(days=400)
    body = licence(
        world,
        licence_date=day.isoformat(),
        import_till=(day + datetime.timedelta(days=364)).isoformat(),
        export_till=(day + datetime.timedelta(days=548)).isoformat(),
    )
    lic = call(owner, "post", _url(world), body).json()
    assert lic["stage_label"] == "Imports Done" and lic["export_days_left"] == 148
    for view, n in (("open", 1), ("imports_done", 1), ("export_done", 0)):
        assert len(call(owner, "get", _url(world) + f"?view={view}").json()["rows"]) == n


def test_owners_are_reminded_once_at_90_30_and_7_days(owner, world, alpha):
    day = TODAY - datetime.timedelta(days=300)
    body = licence(
        world,
        licence_date=day.isoformat(),
        import_till=(TODAY + datetime.timedelta(days=80)).isoformat(),
        export_till=(TODAY + datetime.timedelta(days=200)).isoformat(),
    )
    lic = call(owner, "post", _url(world), body).json()
    now = timezone.now()
    with use_tenant(alpha):
        assert advance_licences.remind(now) == 1
        bells = Notification.objects.filter(title__contains="0211004567")
        assert [b.title for b in bells] == [
            f"Advance licence 0211004567: imports end on {body['import_till'][8:10]}-"
            f"{body['import_till'][5:7]}-{body['import_till'][:4]}"
        ]
        assert "Not mailed" in bells[0].body  # no mailbox set up in the tests
        assert advance_licences.remind(now) == 0  # once only
        assert AdvanceLicence.objects.get(pk=lic["id"]).import_reminded == 90
        later = now + datetime.timedelta(days=55)
        assert advance_licences.remind(later) == 1
        assert AdvanceLicence.objects.get(pk=lic["id"]).import_reminded == 30


# Purchase orders under a licence (preview 6, approved 2026-12-07) ---------------


@pytest.fixture
def ceylon(world, owner, alpha):
    """An overseas supplier billing in USD, and the licence with tea linked."""
    from core.models import Currency, Ledger

    detail = call(owner, "get", f"companies/{world['company']}/").json()
    group = next(x["id"] for x in detail["ledger_groups"] if x["name"] == "Sundry Creditors")
    party = {"gst_type": "overseas", "country": "Sri Lanka", "state_code": ""}
    made = call(owner, "post", f"companies/{world['company']}/ledgers/",
                {"name": "Ceylon Spice Exports", "group": group, "party": party})  # fmt: skip
    assert made.status_code == 201, made.json()
    with use_tenant(alpha):
        usd = Currency.objects.get_or_create(code="USD", defaults={"name": "US Dollar"})[0]
        Ledger.objects.filter(pk=made.json()["id"]).update(currency=usd)
    lic = call(owner, "post", _url(world), licence(world)).json()
    return {**world, "ceylon": made.json()["id"], "licence": lic}


def _po(w, buyer, lines, **more):
    from tests.test_purchase_orders import order

    return call(buyer, "post", f"companies/{w['company']}/purchase-orders/",
                order(w, supplier="ceylon", lines=lines, **more))  # fmt: skip


def test_each_import_order_line_picks_its_own_licence_item(buyer, owner, ceylon):
    w = ceylon
    tea_sno = w["licence"]["imports"][0]["id"]
    box_sno = w["licence"]["imports"][1]["id"]
    picks = call(buyer, "get", f"{_url(w)}lines/").json()
    assert [(p["number"], p["serial"], p["items"]) for p in picks] == [
        ("0211004567", 1, [w["tea"]]),
        ("0211004567", 2, [w["box"]]),
    ]
    # An item not linked to that S.No is refused; a rupee order cannot use a licence.
    bad = _po(w, buyer, [{"item": w["tea"], "unit": w["kg"], "qty": "100", "rate": "2.5",
                          "licence_line": box_sno}])  # fmt: skip
    assert bad.status_code == 400 and "not linked to S.No 2" in str(bad.json())
    from tests.test_purchase_orders import order

    rupee = call(buyer, "post", f"companies/{w['company']}/purchase-orders/",
                 order(w, lines=[{"item": w["tea"], "unit": w["kg"], "qty": "1", "rate": "180",
                                  "licence_line": tea_sno}]))  # fmt: skip
    assert rupee.status_code == 400 and "Only an import order" in str(rupee.json())

    lines = [
        {"item": w["tea"], "unit": w["kg"], "qty": "10000", "rate": "2.51",
         "licence_line": tea_sno},
        {"item": w["box"], "unit": w["pack"], "qty": "50", "rate": "0.8", "licence_line": None},
    ]  # fmt: skip
    po = _po(w, buyer, lines, submit=True)
    assert po.status_code == 201, po.json()
    po = po.json()
    assert [x["licence_label"] for x in po["lines"]] == [
        "0211004567 · S.No 1 Black Tea CTC",
        "",
    ]
    assert [
        (r["number"], r["serial"], r["left_qty"], r["this_qty"], r["after_qty"], r["this_fc"])
        for r in po["licences"]
    ] == [("0211004567", 1, "50000.000000", "10000.000000", "40000.000000", "25100.00")]

    # A second order sees the first as "on other orders"; the licence page shows it.
    second = _po(w, buyer, [lines[0] | {"qty": "45000"}]).json()
    row = second["licences"][0]
    assert (row["other_qty"], row["after_qty"], row["over"]) == (
        "10000.000000",
        "-5000.000000",
        True,
    )
    page = call(buyer, "get", f"advance-licences/{w['licence']['id']}/").json()
    assert page["imports"][0]["on_order_qty"] == "10000.000000"
    assert [(o["number"], o["pending_qty"]) for o in page["orders"]] == [
        (po["number"], "10000.000000")
    ]
    # An S.No on an order cannot be taken off the licence.
    body = licence(w)
    body["imports"] = body["imports"][1:]
    gone = call(owner, "patch", f"advance-licences/{w['licence']['id']}/", body)
    assert gone.status_code == 400 and "S.No 1 is on purchase orders" in str(gone.json())


def test_the_licence_item_list_prints_landscape(buyer, ceylon, alpha):
    w = ceylon
    tea_sno = w["licence"]["imports"][0]["id"]
    lines = [
        {"item": w["tea"], "unit": w["kg"], "qty": "10000", "rate": "2.51",
         "licence_line": tea_sno},
        {"item": w["box"], "unit": w["pack"], "qty": "50", "rate": "0.8"},
    ]  # fmt: skip
    po = _po(w, buyer, lines, submit=True).json()
    got = call(buyer, "get", f"purchase-orders/{po['id']}/licence-list/pdf/?to=Speedway&bl=MSCU77")
    assert got.status_code == 200 and got["Content-Type"] == "application/pdf"
    assert b"/MediaBox [ 0 0 841.8898 595.2756 ]" in got.content  # A4 landscape
    from buying.api import _orders
    from buying.licence_list_pdf import rows_for
    from buying.models import PurchaseOrder

    with use_tenant(alpha):
        o = PurchaseOrder.objects.get(pk=po["id"])
        rows = rows_for(_orders(o.company).get(pk=o.pk))
    tea, box = rows
    assert (tea["licence"]["number"], tea["licence"]["serial"]) == ("0211004567", 1)
    assert tea["licence"]["before"][0] == "50,000 kg" and tea["licence"]["after"][0] == "40,000 kg"
    assert box["licence"] is None


def test_bills_of_entry_take_goods_off_their_licence_lines(buyer, owner, imported, alpha):  # noqa: F811
    """Preview 9: a bill of entry line under an advance licence pays no duty (it is
    shown as saved), posts nothing, and takes its quantity and CIF off the licence
    line on Submit; the port, the date and the balance are checked; cancelling
    puts it back."""
    from posting import accounts
    from posting.service import gl_balance
    from tests.test_bills_of_entry import _body, _company

    g = imported
    body = licence(g)
    body["imports"][0] |= {"qty": "500", "value_fc": "2000", "value_inr": "188000"}
    lic = call(owner, "post", _url(g), body)
    assert lic.status_code == 201, lic.json()
    lic = lic.json()
    tea_line = lic["imports"][0]["id"]
    base = f"companies/{g['company']}/bills-of-entry/"
    draft = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}").json()
    assert draft["lines"][0]["licence_line"] is None  # the order line was not tagged

    def bill(qty, **more):
        b = _body(draft, customs_rate="94.00", **more)
        b["lines"][0] |= {"qty": qty, "licence_line": tea_line}
        return b

    made = call(buyer, "post", base, bill("1000"))
    assert made.status_code == 201, made.json()
    e = made.json()
    ln = e["lines"][0]
    assert ln["licence_label"] == "0211004567 · S.No 1 Black Tea CTC"
    saved = sum(D(ln[k]) for k in ("bcd", "sws", "other_duty", "igst"))
    assert (e["total"], e["duty_total"], e["duty_saved"]) == ("0.00", "0.00", str(saved))
    row = e["licences"][0]
    assert (row["before_qty"], row["this_qty"], row["after_qty"]) == (
        "500.000000",
        "1000.000000",
        "-500.000000",
    )
    refused = call(buyer, "patch", f"bills-of-entry/{e['id']}/", bill("1000", submit=True))
    assert refused.status_code == 400 and "only 500 kg is left" in str(refused.json())
    wrong_port = bill("400", port_code="INMAA1", submit=True)
    refused = call(buyer, "patch", f"bills-of-entry/{e['id']}/", wrong_port)
    assert refused.status_code == 400 and "registered at INCCU1" in str(refused.json())

    done = call(buyer, "patch", f"bills-of-entry/{e['id']}/", bill("400", submit=True))
    assert done.status_code == 200, done.json()
    with use_tenant(alpha):
        payable = accounts.system_ledger(_company(g), accounts.CUSTOMS_DUTY_PAYABLE)
        assert gl_balance(payable) == 0  # nothing paid, nothing posted
    after = call(owner, "get", f"advance-licences/{lic['id']}/").json()
    tea = after["imports"][0]
    # 400 Kg at 2.55 USD; CIF = assessable / customs rate.
    assert (tea["used_qty"], tea["left_qty"], tea["used_fc"]) == (
        "400.000000",
        "100.000000",
        "1020.00",
    )
    assert after["bills"][0]["boe_no"] == "4821937" and D(after["duty_saved"]) > 0
    # A second bill finds only 100 Kg left on the licence.
    more = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}").json()
    second = _body(more, boe_no="4821938", customs_rate="94.00", submit=True)
    second["lines"][0] |= {"licence_line": tea_line}
    refused = call(buyer, "post", base, second)
    assert refused.status_code == 400 and "only 100 kg is left" in str(refused.json())

    gone = call(owner, "post", f"bills-of-entry/{e['id']}/cancel/", {"reason": "Wrong licence"})
    assert gone.status_code == 200, gone.json()
    back = call(owner, "get", f"advance-licences/{lic['id']}/").json()
    assert back["imports"][0]["used_qty"] == "0" and back["bills"] == []
