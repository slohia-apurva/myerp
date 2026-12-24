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


# Machines under the licence (preview mockups/epcg-licence/5, approved
# 2026-12-08): an imported one on its bill of entry, an Indian one on its bill.


def _lines(client, w):
    return call(client, "get", _url(w) + "lines/").json()


def test_an_imported_machine_under_the_licence_pays_no_duty(owner, buyer, world, alpha):
    from tests.test_fixed_assets import add, add_ledger, asset_line, usd_supplier

    plant = add_ledger(owner, world["company"], "Plant & Machinery", "Fixed Assets")
    lic = call(owner, "post", _url(world), licence(world)).json()
    sno = _lines(buyer, world)[0]
    assert (sno["serial"], sno["left"], sno["port_code"]) == (1, "2", "INCCU1")
    ima = usd_supplier(owner, world, alpha)
    a = add(owner, world, plant, supplier=ima).json()
    bill = call(buyer, "post", f"companies/{world['company']}/direct-bills/", {
        "supplier": ima, "branch": world["branch"], "bill_no": "IMA/2026/88",
        "bill_date": "2026-09-12", "exchange_rate": "88.5", "bill_total": "275000",
        "lines": [asset_line(a["id"], "275000", hsn="84223000", what="PT 221B")], "submit": True,
    }).json()  # fmt: skip
    base = f"companies/{world['company']}/bills-of-entry/"
    row = call(buyer, "get", f"{base}draft-from/?bill={bill['id']}").json()["lines"][0]
    entry = {"supplier": ima, "branch": world["branch"], "boe_no": "4870211",
             "boe_date": "2026-09-20", "port_code": "INMAA1", "customs_rate": "88",
             "paid_by": "us",
             "lines": [{"bill_line": row["bill_line"], "qty": "1", "bcd_rate": "7.5",
                        "other_duty": "0", "igst_rate": "18", "epcg_line": sno["id"]}]}  # fmt: skip
    # Another port than the licence's, or more sets than are left, is refused.
    wrong = call(buyer, "post", base, entry)
    assert wrong.status_code == 400 and "port INCCU1" in str(wrong.json())
    entry["port_code"] = "INCCU1"
    too_many = call(buyer, "post", base, {**entry, "lines": [{**entry["lines"][0], "qty": "3"}]})
    assert too_many.status_code == 400
    done = call(buyer, "post", base, {**entry, "submit": True})
    assert done.status_code == 201, done.json()
    e = done.json()
    # Nothing is paid or posted; BCD + SWS + IGST is saved.
    assert (e["total"], e["duty_saved"]) == ("0.00", "6711870.00")
    assert e["lines"][0]["epcg_label"].startswith("0231010599 · S.No 1")
    assert e["lines"][0]["asset_cost"] == "0.00"
    assert call(owner, "get", f"fixed-assets/{a['id']}/").json()["cost"] == "24337500.00"
    got = call(owner, "get", f"epcg-licences/{lic['id']}/").json()
    # The obligation now follows the duty actually saved: 6 times it.
    assert (got["duty_saved"], got["obligation"], got["obligation_basis"]) == (
        "6711870.00", "40271220.00", "actual",
    )  # fmt: skip
    assert got["imports"][0]["used_qty"] == "1.000000"
    m = got["machines"][0]
    assert (m["kind_label"], m["number"], m["asset_label"], m["times"]) == (
        "Imported", e["number"], f"{a['number']} {a['name']}", "6 ×",
    )  # fmt: skip
    # The installation certificate is due 6 months from the bill of entry.
    assert m["install_due"] == "2027-03-19"
    assert _lines(buyer, world)[0]["left"] == "1"
    # The S.No cannot leave the licence while a bill of entry is on it.
    gone = call(owner, "patch", f"epcg-licences/{lic['id']}/", licence(world, imports=[
        {"serial": 2, "description": "Other", "qty": "1", "unit": world["pack"]}]))  # fmt: skip
    assert gone.status_code == 400 and "S.No 1 is on a bill of entry" in str(gone.json())
    # Cancelling the bill of entry puts it all back.
    back = call(owner, "post", f"bills-of-entry/{e['id']}/cancel/", {"reason": "Wrong"})
    assert back.status_code == 200, back.json()
    got = call(owner, "get", f"epcg-licences/{lic['id']}/").json()
    assert (got["duty_saved"], got["obligation_basis"], got["machines"]) == ("0", "licence", [])


def test_an_indian_machine_under_the_licence_and_its_certificate(owner, buyer, world, alpha):
    from tests.test_fixed_assets import add, add_ledger, asset_line, bill

    plant = add_ledger(owner, world["company"], "Plant & Machinery", "Fixed Assets")
    lic = call(owner, "post", _url(world), licence(world)).json()
    sno = _lines(buyer, world)[0]["id"]
    a = add(owner, world, plant, name="Carton Erector CE-40", serial_no="CE-1").json()
    url = f"companies/{world['company']}/direct-bills/"
    line = asset_line(a["id"], "4000000", hsn="84224000", what="Carton erector")
    # The duty saved must be typed before Submit (a draft made from a purchase
    # order may wait for it).
    res = call(buyer, "post", url, bill(world, [{**line, "epcg_line": sno}], bill_no="KE/888",
                                        total="4720000", submit=True))  # fmt: skip
    assert res.status_code == 400 and "duty saved" in str(res.json())
    line |= {"epcg_line": sno, "epcg_duty_saved": "1040000"}
    made = call(buyer, "post", url, bill(world, [line], bill_no="KE/889", total="4720000",
                                         submit=True))  # fmt: skip
    assert made.status_code == 201, made.json()
    b = made.json()
    # GST is charged as usual; the licence records the duty saved.
    assert b["total"] == "4720000.00"
    el = b["expense_lines"][0]
    assert (el["epcg_duty_saved"], el["epcg_obligation"]) == ("1040000.00", "4680000.00")
    got = call(owner, "get", f"epcg-licences/{lic['id']}/").json()
    m = got["machines"][0]
    # An Indian machine's obligation is 6 x 75% of the duty saved.
    assert (m["kind_label"], m["times"], m["obligation"]) == ("Indian", "6 × 75%", "4680000.00")
    assert (got["obligation"], m["install_due"]) == ("4680000.00", "2027-03-21")
    # An Owner types the certificate; others cannot.
    rows = [{"key": m["key"], "line": m["line"], "certificate_from": "Chartered Engineer",
             "certificate_date": "2027-01-10", "sent_on": "2027-01-15"}]  # fmt: skip
    url_i = f"epcg-licences/{lic['id']}/installations/"
    assert call(buyer, "patch", url_i, rows).status_code == 403
    saved = call(owner, "patch", url_i, rows)
    assert saved.status_code == 200, saved.json()
    assert saved.json()["machines"][0]["certificate_from"] == "Chartered Engineer"


def test_owners_are_reminded_of_a_certificate_due(owner, buyer, world, alpha):
    from tests.test_fixed_assets import add, add_ledger, asset_line, bill

    today = timezone.localdate()
    plant = add_ledger(owner, world["company"], "Plant & Machinery", "Fixed Assets")
    start = today - datetime.timedelta(days=200)
    lic = call(owner, "post", _url(world), licence(world, licence_date=start.isoformat())).json()
    sno = _lines(buyer, world)[0]["id"]
    a = add(owner, world, plant, name="Carton Erector CE-40", serial_no="CE-1").json()
    day = epcg_licences.months_on(today, -6) + datetime.timedelta(days=21)  # due in about 20 days
    body = bill(world, [asset_line(a["id"], "100000", hsn="84224000") |
                        {"epcg_line": sno, "epcg_duty_saved": "26000"}],
                total="118000", submit=True) | {"bill_date": day.isoformat()}  # fmt: skip
    made = call(buyer, "post", f"companies/{world['company']}/direct-bills/", body)
    assert made.status_code == 201, made.json()
    with use_tenant(alpha):
        assert epcg_licences.remind(timezone.now()) >= 1
        bells = Notification.objects.filter(title__contains="installation certificate")
        assert bells.count() == 1
        epcg_licences.remind(timezone.now())
        assert bells.count() == 1  # once only
    m = call(owner, "get", f"epcg-licences/{lic['id']}/").json()["machines"][0]
    assert 0 <= (datetime.date.fromisoformat(m["install_till"]) - today).days <= 30
