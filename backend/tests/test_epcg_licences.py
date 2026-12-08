# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""EPCG licences (Sidharth, 2026-12-07/08, previews mockups/epcg-licence/1-4):
an Owner enters the licence (the real 0231010599 of 05-03-2026); the
obligation is 6 x the duty saved, half by the end of year 4; our items count
for a product by its full HSN; extensions move the dates; the Owners are
reminded 180, 90 and 30 days before each date ends."""

import datetime
from decimal import Decimal as D

import pytest
from django.utils import timezone

from buying import epcg_licences
from buying.models import EpcgLicence
from core.models import Item, Notification
from tenancy.context import use_tenant
from tests.test_purchase_orders import buyer, call, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _url(w):
    return f"companies/{w['company']}/epcg-licences/"


def licence(w, **more):
    return {
        "number": "0231010599",
        "licence_date": "2026-03-05",
        "issued_by": "DGFT  Kolkata",
        "file_no": "02EAEPC04641AM26",
        "port_code": "inccu1",
        "notification": "26/2023 dated 01-04-2023",
        "annual_average": "139550",
        "fob_inr": "91525500",
        "fob_fc": "1014695.12",
        "install_at": "B2-73/2 New Shibtala Road, Maheshtala",
        "imports": [
            {"serial": 1, "description": "Tea Bag Machine PT 221B", "hsn": "84223000",
             "qty": "2", "unit": w["pack"], "duty_saved_inr": "15254250"},
        ],
        "products": [
            {"serial": 1, "description": "Packaged Tea Bag", "hsn": "09024040"},
            {"serial": 10, "description": "Instant tea", "hsn": "21012010"},
        ],
    } | more  # fmt: skip


def test_an_owner_enters_the_licence_and_its_obligation_is_worked_out(owner, buyer, world, alpha):
    body = licence(world)
    assert call(buyer, "post", _url(world), body).status_code == 403
    with use_tenant(alpha):
        Item.objects.filter(pk=world["tea"]).update(hsn="09024040")
    made = call(owner, "post", _url(world), body)
    assert made.status_code == 201, made.json()
    lic = made.json()
    # 24 months to import, 6 years for the obligation, Block 1 = years 1-4.
    assert (lic["import_till"], lic["obligation_till"], lic["block_ends"]) == (
        "2028-03-05", "2032-03-05", "2030-03-04",
    )  # fmt: skip
    assert (lic["issued_by"], lic["port_code"], lic["duty_saved_limit"]) == (
        "DGFT Kolkata", "INCCU1", "15254250.00",
    )  # fmt: skip
    # Before any bill of entry the obligation is the licence's own: 6 x duty saved.
    assert (lic["obligation"], lic["obligation_basis"], lic["block1"], lic["block2"]) == (
        "91525500.00", "licence", "45762750.00", "45762750.00",
    )  # fmt: skip
    assert lic["at_risk"] == "0.00"  # nothing saved yet
    # Our items count for a product by the full HSN.
    assert [(p["serial"], p["our_items"]) for p in lic["products"]] == [(1, 1), (10, 0)]
    # Licensing years: 2025-26 is a part year; the average is kept from 2026-27.
    years = {y["year"]: y for y in lic["years"]}
    assert years["2025-26"]["part"] is True and years["2025-26"]["average"] is None
    assert years["2026-27"]["average"] == "139550.00"
    # Everyone who may see purchases sees it; the same number twice is refused.
    got = call(buyer, "get", f"epcg-licences/{lic['id']}/")
    assert got.status_code == 200 and got.json()["number"] == "0231010599"
    twice = call(owner, "post", _url(world), body)
    assert twice.status_code == 400 and "already has EPCG licence" in str(twice.json())


def test_lines_and_dates_are_checked_and_extensions_move_them(owner, world):
    bad = licence(world, products=[{"serial": 1, "description": "Tea", "hsn": "0902"}])
    res = call(owner, "post", _url(world), bad)
    assert res.status_code == 400 and "8-digit HSN" in str(res.json())
    res = call(owner, "post", _url(world), licence(world, number="23101059"))
    assert res.status_code == 400 and "10 digits" in str(res.json())
    lic = call(owner, "post", _url(world), licence(world)).json()
    body = licence(world, extensions=[
        {"date": "2029-12-01", "what": "block", "letter_no": "DGFT/EXT/7",
         "new_date": "2032-03-04"},
    ])  # fmt: skip
    moved = call(owner, "patch", f"epcg-licences/{lic['id']}/", body)
    assert moved.status_code == 200, moved.json()
    assert moved.json()["block_ends"] == "2032-03-04"
    early = licence(world, extensions=[{"date": "2027-01-01", "what": "import",
                                        "new_date": "2027-06-01"}])  # fmt: skip
    res = call(owner, "patch", f"epcg-licences/{lic['id']}/", early)
    assert res.status_code == 400 and "not after" in str(res.json())


def test_the_list_and_its_views(owner, world):
    call(owner, "post", _url(world), licence(world))
    got = call(owner, "get", _url(world)).json()
    assert len(got["rows"]) == 1 and got["totals"]["open"] == 1
    assert got["totals"]["still_due"] == "91525500.00"
    closed = call(owner, "get", _url(world) + "?view=closed").json()
    assert closed["rows"] == []


def test_owners_are_reminded_once_at_180_90_and_30_days(owner, world, alpha):
    today = timezone.localdate()
    day = today - datetime.timedelta(days=600)
    body = licence(world, licence_date=day.isoformat(),
                   import_till=(today + datetime.timedelta(days=170)).isoformat())  # fmt: skip
    lic = call(owner, "post", _url(world), body)
    assert lic.status_code == 201, lic.json()
    now = timezone.now()
    with use_tenant(alpha):
        assert epcg_licences.remind(now) == 1
        bells = Notification.objects.filter(title__contains="0231010599")
        assert "imports end" in bells[0].title
        assert epcg_licences.remind(now) == 0  # once only
        row = EpcgLicence.objects.get(pk=lic.json()["id"])
        assert row.import_reminded == 180
        assert row.duty_saved_limit == D("15254250")
