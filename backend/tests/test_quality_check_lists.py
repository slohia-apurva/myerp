"""Quality checks at receiving, part 1 (Sidharth, 2026-12-12, mockups/quality-
receiving/1): Quality Check Lists, where a list applies (item, else its item
group; supplier extras; the company's Receipt Checks), Owner only."""

import datetime
import io

import pytest
from openpyxl import load_workbook

from core.models import Item, Party, QualityCheckList
from core.quality import check_list_for, extra_checks_for, packages_to_open
from tenancy.context import use_tenant
from tests.test_brands import accountant, call, company, kg  # noqa: F401
from tests.test_parties import add_ledger, gstin
from tests.test_party_verification import owner  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

RAW_TEA = {
    "name": "Raw Tea Receiving",
    "sample_rule": "root",
    "checks": [
        {
            "name": "Moisture",
            "kind": "reading",
            "max_value": "7",
            "unit": "%",
            "each_package": True,
            "must_pass": True,
        },
        {"name": "Grade / Sieve", "kind": "choice", "choices": "As ordered, One grade off"},
        {"name": "Liquor And Aroma", "kind": "pass_fail"},
        {"name": "Certificate Of Analysis", "kind": "document", "must_pass": True},
    ],
}


def _list(client, **more):
    got = call(client, "post", "quality-check-lists/", {**RAW_TEA, **more})
    assert got.status_code == 201, got.json()
    return got.json()


def test_owner_adds_and_changes_a_list(owner):  # noqa: F811
    made = _list(owner)
    assert [c["name"] for c in made["checks"]] == [
        "Moisture",
        "Grade / Sieve",
        "Liquor And Aroma",
        "Certificate Of Analysis",
    ]
    assert made["checks"][0]["max_value"] == "7.000000"
    # A document check is never per package; non-readings keep no limits.
    assert made["checks"][3]["each_package"] is False
    changed = call(
        owner,
        "patch",
        f"quality-check-lists/{made['id']}/",
        {"sample_rule": "fixed", "sample_value": "3", "checks": RAW_TEA["checks"][:2]},
    )
    assert changed.status_code == 200, changed.json()
    assert len(changed.json()["checks"]) == 2
    assert changed.json()["sample_value"] == "3.00"
    off = call(owner, "patch", f"quality-check-lists/{made['id']}/", {"is_active": False})
    assert off.json()["is_active"] is False
    log = call(owner, "get", f"audit/?type=quality_check_list&id={made['id']}")
    assert log.status_code == 200, log.json()
    assert len(log.json()["entries"]) == 3


def test_list_checks(owner):  # noqa: F811
    def refused(**more):
        got = call(owner, "post", "quality-check-lists/", {**RAW_TEA, **more})
        assert got.status_code == 400, got.json()
        return str(got.json())

    assert "at least one check" in refused(checks=[])
    assert "Min, a Max" in refused(checks=[{"name": "Moisture", "kind": "reading"}])
    assert "Min is more than Max" in refused(
        checks=[{"name": "GSM", "kind": "reading", "min_value": "370", "max_value": "330"}]
    )
    assert "at least two answers" in refused(
        checks=[{"name": "Shade", "kind": "choice", "choices": "Matches"}]
    )
    assert "Two checks are called" in refused(
        checks=[{"name": "Seal"}, {"name": "seal  ", "kind": "pass_fail"}]
    )
    assert "whole number" in refused(sample_rule="fixed", sample_value="2.5")
    assert "1 to 100" in refused(sample_rule="percent", sample_value="0")
    _list(owner)
    assert "already a quality check list" in refused(name="raw tea  receiving")


def test_only_an_owner_changes_lists_and_settings(owner, accountant, company):  # noqa: F811
    assert call(accountant, "post", "quality-check-lists/", RAW_TEA).status_code == 403
    made = _list(owner)
    # Everyone may read them (pickers).
    assert call(accountant, "get", "quality-check-lists/").status_code == 200
    item = call(
        accountant,
        "post",
        "items/",
        {"name": "Assam CTC BOP", "stock_unit": kg(accountant), "hsn": "0902"},
    ).json()
    refused = call(accountant, "patch", f"items/{item['id']}/", {"qc_required": True})
    assert refused.status_code == 400
    assert "Only an Owner" in str(refused.json())
    refused = call(accountant, "patch", f"items/{item['id']}/", {"qc_check_list": made["id"]})
    assert refused.status_code == 400
    # The same value again (a whole file imported back) passes.
    same = call(accountant, "patch", f"items/{item['id']}/", {"qc_required": False})
    assert same.status_code == 200
    put = {"company": company, "receipt_check_list": made["id"]}
    assert call(accountant, "put", "quality-settings/", put).status_code == 403


def test_item_list_else_its_groups(owner, company, alpha):  # noqa: F811
    raw = _list(owner)
    carton = _list(owner, name="Carton Receiving")
    main = call(owner, "post", "item-groups/", {"name": "Tea"}).json()
    sub = call(owner, "post", "item-groups/", {"name": "Tea - Raw", "parent": main["id"]}).json()
    got = call(owner, "patch", f"item-groups/{main['id']}/", {"qc_check_list": raw["id"]})
    assert got.status_code == 200 and got.json()["qc_check_list_name"] == "Raw Tea Receiving"
    body = {"stock_unit": kg(owner), "hsn": "0902", "item_group": sub["id"]}
    tea = call(owner, "post", "items/", {**body, "name": "Assam CTC", "qc_required": True}).json()
    plain = call(owner, "post", "items/", {**body, "name": "Assam Dust"}).json()
    own = call(
        owner,
        "post",
        "items/",
        {**body, "name": "Carton 100 g", "qc_required": True, "qc_check_list": carton["id"]},
    )
    assert own.status_code == 201, own.json()
    assert own.json()["qc_check_list_name"] == "Carton Receiving"
    with use_tenant(alpha):
        # The sub-group has none, so the main group's list is used.
        assert check_list_for(Item.objects.get(pk=tea["id"])).name == "Raw Tea Receiving"
        assert check_list_for(Item.objects.get(pk=own.json()["id"])).name == "Carton Receiving"
        assert check_list_for(Item.objects.get(pk=plain["id"])) is None
    # A disabled list cannot be picked.
    call(owner, "patch", f"quality-check-lists/{carton['id']}/", {"is_active": False})
    bad = call(owner, "patch", f"items/{tea['id']}/", {"qc_check_list": carton["id"]})
    assert bad.status_code == 400 and "disabled" in str(bad.json())


def test_supplier_extras_and_receipt_checks(owner, company, alpha):  # noqa: F811
    trial = _list(owner, name="New Supplier Trial")
    party = {
        "gst_type": "regular",
        "gstin": gstin("27"),
        "qc_extra_checks": trial["id"],
        "qc_extra_until": "2027-03-31",
    }
    got = add_ledger(owner, company, "Sundry Creditors", name="Hilltop Tea Traders", party=party)
    assert got.status_code == 201, got.json()
    assert got.json()["party"]["qc_extra_checks_name"] == "New Supplier Trial"
    with use_tenant(alpha):
        p = Party.objects.get(pk=got.json()["party"]["id"])
        assert extra_checks_for(p, datetime.date(2027, 3, 31)).name == "New Supplier Trial"
        assert extra_checks_for(p, datetime.date(2027, 4, 1)) is None
    put = {"company": company, "receipt_check_list": trial["id"]}
    saved = call(owner, "put", "quality-settings/", put)
    assert saved.status_code == 200, saved.json()
    row = next(c for c in saved.json()["companies"] if c["id"] == company)
    assert row["receipt_check_list_name"] == "New Supplier Trial"


def test_packages_to_open():
    lst = QualityCheckList(sample_rule=QualityCheckList.ROOT)
    assert [packages_to_open(lst, n) for n in (0, 1, 4, 25, 26)] == [0, 1, 3, 6, 7]
    lst.sample_rule, lst.sample_value = QualityCheckList.PERCENT, 10
    assert packages_to_open(lst, 25) == 3
    lst.sample_rule, lst.sample_value = QualityCheckList.FIXED, 5
    assert packages_to_open(lst, 3) == 3
    lst.sample_rule = QualityCheckList.ALL
    assert packages_to_open(lst, 25) == 25


def test_export_and_import_lists(owner):  # noqa: F811
    _list(owner)
    got = call(owner, "get", "exchange/quality-check-lists/")
    assert got.status_code == 200
    book = load_workbook(io.BytesIO(got.content))
    assert "Checks" in book.sheetnames
    rows = list(book["Checks"].values)
    assert "Moisture" in [r[1] for r in rows]
