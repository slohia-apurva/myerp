"""Entries From ERPNext, a month at a time (Sidharth, 2026-12-03, preview
mockups/erpnext-entries/1): the month file is checked line by line, imported
step by step, compared with ERPNext's own balances at the month end, and the
latest month can be removed again and brought in once more."""

import io
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook

from core import erpnext_months
from core.models import ErpnextEntry, ErpnextMonth, Item, MigrationLink, WarehouseLocation
from posting.service import stock_value
from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_erpnext_entries import ready  # noqa: F401  (fixture)
from tests.test_sales_orders import HOST, owner, world  # noqa: F401  (fixtures)
from tests.test_stock_transfers import depot  # noqa: F401  (fixture)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

D = Decimal


def book(**sheets) -> bytes:
    wb = Workbook()
    for n, (title, rows) in enumerate(sheets.items()):
        ws = wb.active if n == 0 else wb.create_sheet()
        ws.title = title.replace("_", " ")
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def month_file(w, day="2026-04-10", issue_qty="40", tb=True):
    with use_tenant(w["tenant"]):
        code = Item.objects.get(pk=w["tea"]).item_number
    entries = [
        ["Type", "Purpose", "Number", "Posting Date", "Party Type", "Party", "Bill No",
         "Grand Total"],
        ["Purchase Receipt", "", "MAT-PRE-1", day, "", "", "ATB/1", "25000"],
        ["Delivery Note", "", "MAT-DN-1", "2026-04-12", "", "", "", "10400"],
        ["Stock Entry", "Material Transfer", "MAT-STE-1", "2026-04-13", "", "", "", ""],
    ]  # fmt: skip
    gl = [
        ["Type", "Number", "Account", "Debit", "Credit"],
        ["Purchase Receipt", "MAT-PRE-1", "Stock - AOL", "25000", "0"],
        ["Purchase Receipt", "MAT-PRE-1", "Assam Brokers - AOL", "0", "25000"],
        ["Delivery Note", "MAT-DN-1", "Cost of Tea - AOL", "10400", "0"],
        ["Delivery Note", "MAT-DN-1", "Stock - AOL", "0", "10400"],
        ["Delivery Note", "MAT-DN-1", "Stock - AOL", "0", "0"],  # nil: left out
    ]
    stock = [
        ["Type", "Number", "Item Code", "Warehouse", "Batch", "Qty", "Value"],
        ["Purchase Receipt", "MAT-PRE-1", code, "Stores - AOL", "", "100", "25000"],
        ["Delivery Note", "MAT-DN-1", code, "Stores - AOL", "", f"-{issue_qty}", "-10400"],
        ["Stock Entry", "MAT-STE-1", code, "Stores - AOL", "", "-10", "-2600"],
        ["Stock Entry", "MAT-STE-1", code, "Kolkata Depot - AOL", "", "10", "2600"],
    ]
    sheets = {"Entries": entries, "GL": gl, "Stock": stock}
    if tb:
        sheets["Trial_Balance"] = [
            ["Account", "Debit", "Credit"],
            ["Assam Brokers - AOL", "0", "25000"],
            ["Cost of Tea - AOL", "10400", "0"],
        ]
        sheets["Stock_Balance"] = [
            ["Item Code", "Warehouse", "Batch", "Qty", "Value"],
            [code, "Stores - AOL", "", "50", "12000"],
            [code, "Kolkata Depot - AOL", "", "10", "2600"],
        ]
    return book(**sheets)


def post(client, path, content, **data):
    return client.post(
        f"/api/v1/{path}",
        {"file": SimpleUploadedFile("month.xlsx", content), **data},
        HTTP_HOST=HOST,
    )


def store_map(w) -> bytes:
    with use_tenant(w["tenant"]):
        here = WarehouseLocation.objects.select_related("branch").get(pk=w["bin"])
    store = f"{here.branch.name} › {here.name}"
    return book(
        Warehouses=[["ERPNext", "MyERP store"], ["Stores - AOL", store]],
        Accounts=[["ERPNext", "MyERP ledger"], ["Stock - AOL", "Stock"]],
    )


def run(client, month_id):
    for _ in range(20):
        out = client.post(f"/api/v1/erpnext-months/{month_id}/step/", HTTP_HOST=HOST).json()
        if out["status"] != "importing":
            return out
    raise AssertionError(out)


def test_a_month_checked_imported_compared_and_removed(owner, ready):  # noqa: F811
    w = ready
    url = f"companies/{w['company']}/erpnext-months/"
    # Without the name map the warehouse "Stores" is not found.
    out = post(owner, url, month_file(w)).json()
    assert any("Stores - AOL" in p["problem"] for p in out["problems"]), out
    assert out["started"] is None

    m = post(owner, f"companies/{w['company']}/erpnext-maps/", store_map(w)).json()
    assert m["saved"] and m["maps"] == {"warehouses": 1, "accounts": 1}, m

    out = post(owner, url, month_file(w)).json()
    assert out["problems"] == [] and out["month"] == "2026-04-01", out
    assert ["Delivery Note", 1, "ERPNext Entry · stock + GL"] in out["types"]
    with use_tenant(w["tenant"]):
        assert not ErpnextEntry.objects.exists()  # only checked

    out = post(owner, url, month_file(w), commit="1").json()
    done = run(owner, out["started"]["id"])
    assert done["status"] == "imported" and done["done"] == 3, done
    assert done["check"]["tb"] == {"difference": "0", "lines": []}, done["check"]
    stock = done["check"]["stock"]
    assert (stock["value_difference"], stock["qty_differences"]) == ("0.00", 0), stock

    listed = owner.get(f"/api/v1/{url}", HTTP_HOST=HOST).json()
    assert listed["next_label"] == "May 2026" and listed["latest"] == done["id"]
    with use_tenant(w["tenant"]):
        company_tea = Item.objects.get(pk=w["tea"])
        from core.models import Company

        company = Company.objects.get(pk=w["company"])
        assert stock_value(company, company_tea) == D("14600.00")
        assert ErpnextEntry.objects.filter(month_id=done["id"]).count() == 3

    # Taken out again: newest entries first, stock back to nil, and the month can come again.
    for _ in range(5):
        gone = owner.post(f"/api/v1/erpnext-months/{done['id']}/remove/", HTTP_HOST=HOST).json()
        if gone["status"] == "removed":
            break
    assert gone["status"] == "removed" and not gone["error"], gone
    with use_tenant(w["tenant"]):
        assert stock_value(company, company_tea) == D("0")
        assert set(ErpnextEntry.objects.values_list("status", flat=True)) == {"cancelled"}
    again = post(owner, url, month_file(w), commit="1").json()
    assert again["problems"] == [], again
    redo = run(owner, again["started"]["id"])
    assert redo["status"] == "imported", redo["error"]


def test_problems_stop_the_month(owner, ready):  # noqa: F811
    w = ready
    url = f"companies/{w['company']}/erpnext-months/"
    post(owner, f"companies/{w['company']}/erpnext-maps/", store_map(w))
    out = post(owner, url, month_file(w, day="2026-05-02", issue_qty="140"), commit="1").json()
    problems = " | ".join(p["problem"] for p in out["problems"])
    assert "April 2026 only" in problems
    assert "below zero" in problems
    assert out["started"] is None
    bad_map = book(Accounts=[["ERPNext", "MyERP ledger"], ["Rent - AOL", "No Such Ledger"]])
    m = post(owner, f"companies/{w['company']}/erpnext-maps/", bad_map).json()
    assert not m["saved"] and "No Such Ledger" in m["problems"][0]["problem"]
    with use_tenant(w["tenant"]):
        assert not MigrationLink.objects.filter(doctype="Account", name="Rent - AOL").exists()
        assert not ErpnextMonth.objects.exists()


def test_owner_only(ready, world):  # noqa: F811
    from tests.test_exchange import _client

    w = ready
    viewer = _client(w["tenant"], "acc2@x.in", "accountant")
    got = viewer.get(f"/api/v1/companies/{w['company']}/erpnext-months/", HTTP_HOST=HOST)
    assert got.status_code in (403, 404)


def test_step_size_is_small():
    assert erpnext_months.STEP <= 100


def test_the_first_month_is_the_files_own(owner, ready):  # noqa: F811
    """ERPNext may begin after the books do (Sidharth, 2026-12-03: earlier years
    came from Tally): the first file sets the first month."""
    w = ready
    post(owner, f"companies/{w['company']}/erpnext-maps/", store_map(w))
    url = f"companies/{w['company']}/erpnext-months/"
    with use_tenant(w["tenant"]):
        code = Item.objects.get(pk=w["tea"]).item_number
    may = book(
        Entries=[["Type", "Number", "Posting Date"], ["Purchase Receipt", "P-1", "2026-05-04"]],
        GL=[["Type", "Number", "Account", "Debit", "Credit"],
            ["Purchase Receipt", "P-1", "Stock - AOL", "100", "0"],
            ["Purchase Receipt", "P-1", "Assam Brokers - AOL", "0", "100"]],
        Stock=[["Type", "Number", "Item Code", "Warehouse", "Qty", "Value"],
               ["Purchase Receipt", "P-1", code, "Stores - AOL", "1", "100"]],
    )  # fmt: skip
    out = post(owner, url, may).json()
    assert out["problems"] == [] and out["month"] == "2026-05-01", out
