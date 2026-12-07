# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Advance licences (Sidharth, 2026-12-07, previews mockups/advance-licence/1-3):
an Owner enters a licence with its imports allowed and export obligation; the
list shows what is left and the dates; extensions move the dates; the Owners
are reminded 90, 30 and 7 days before each date ends."""

import datetime

import pytest
from django.utils import timezone

from buying import advance_licences
from buying.models import AdvanceLicence
from core.models import Notification
from tenancy.context import use_tenant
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
    shown = call(buyer, "get", _url(world) + "?closed=1").json()["rows"]
    assert [(r["number"], r["stage_label"]) for r in shown] == [("0211004567", "Closed")]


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
