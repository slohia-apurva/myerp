"""ERPNext entries as they were posted (Sidharth chose "faithful copies",
2026-12-02; preview mockups/erpnext-entries/2): ERPNext's own ledger and stock
lines, values included, through the posting engine; read only; cancelled to
take a month out again."""

from datetime import date
from decimal import Decimal

import pytest

from core.erpnext_entries import (
    EntryData,
    ItemLine,
    LedgerLine,
    StockRow,
    cancel_entry,
    make_entry,
)
from core.locks import lock_status
from core.models import Branch, Company, Item, Ledger, LedgerGroup, WarehouseLocation
from posting.models import GLEntry, StockLot, StockMove
from posting.service import stock_value
from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_sales_orders import HOST, call, owner, world  # noqa: F401  (fixtures)
from tests.test_stock_transfers import depot  # noqa: F401  (fixture)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

D = Decimal


@pytest.fixture
def ready(depot):  # noqa: F811
    w = depot
    with use_tenant(w["tenant"]):
        company = Company.objects.get(pk=w["company"])
        if company.books_start > date(2026, 4, 1):
            company.books_start = date(2026, 4, 1)
            company.save(update_fields=["books_start"])
        creditors = LedgerGroup.objects.get(company=company, code="sundry_creditors")
        supplier = Ledger.objects.create(company=company, group=creditors, name="Assam Brokers")
        w = {**w, "supplier": supplier.pk}
    return w


def objects(w):
    company = Company.objects.get(pk=w["company"])
    return (
        company,
        Branch.objects.get(pk=w["branch"]),
        Item.objects.get(pk=w["tea"]),
        WarehouseLocation.objects.get(pk=w["bin"]),
        Ledger.objects.get(company=company, name="Stock"),
        Ledger.objects.get(pk=w["supplier"]),
        Ledger.objects.get(company=company, name="Cost of Tea"),
    )


def receipt(w, number="ACC-PINV-2026-00001", qty="100", value="25000.00", day=10):
    company, branch, tea, bin_, stock, supplier, _ = objects(w)
    return make_entry(
        company,
        EntryData(
            doctype="Purchase Invoice",
            number=number,
            posting_date=date(2026, 6, day),
            branch=branch,
            party_name="Assam Brokers",
            bill_no="ATB/0981",
            bill_date=date(2026, 6, day - 2),
            grand_total=D(value),
            items=[
                ItemLine(tea, "IT-1", "Tea", qty=D(qty), unit="Kg", rate=D("250"), amount=D(value))
            ],  # fmt: skip
            gl=[
                LedgerLine(stock, debit=D(value)),
                LedgerLine(supplier, credit=D(value)),
            ],
            stock=[StockRow(tea, bin_, D(qty), D(value))],
        ),
    )


def issue(w, number="MAT-DN-2026-00001", qty="40", value="10400.00", day=12, gl=None):
    company, branch, tea, bin_, stock, _, cogs = objects(w)
    return make_entry(
        company,
        EntryData(
            doctype="Delivery Note",
            number=number,
            posting_date=date(2026, 6, day),
            branch=branch,
            gl=gl
            if gl is not None
            else [LedgerLine(cogs, debit=D(value)), LedgerLine(stock, credit=D(value))],
            stock=[StockRow(tea, bin_, -D(qty), -D(value))],
        ),
    )


def test_posted_as_erpnext_posted_it_values_included(owner, ready):  # noqa: F811
    w = ready
    with use_tenant(w["tenant"]):
        r = receipt(w)
        # ERPNext valued the issue at 260 a kg; the lot came in at 250: ERPNext's value wins.
        i = issue(w)
        company, _, tea, *_ = objects(w)
        assert stock_value(company, tea) == D("14600.00")
        [lot] = StockLot.objects.filter(item=tea)
        assert (lot.qty_left, lot.value_left) == (D("60"), D("14600.00"))
        out = StockMove.objects.get(voucher_type="erpnext_entry", voucher_id=i.pk)
        assert out.value == D("-10400.00") and out.voucher_no == "MAT-DN-2026-00001"
        assert GLEntry.objects.filter(voucher_type="erpnext_entry", voucher_id=r.pk).count() == 2
        # Cancelled (a month taken out again), the lot gets its stock and value back.
        cancel_entry(i, reason="Remove This Month")
        lot.refresh_from_db()
        assert (lot.qty_left, lot.value_left) == (D("100"), D("25000.00"))
        assert stock_value(company, tea) == D("25000.00")
        i.refresh_from_db()
        assert i.status == "cancelled"

    shown = call(owner, "get", f"erpnext-entries/{r.pk}/").json()
    assert (shown["doctype"], shown["number"], shown["bill_no"]) == (
        "Purchase Invoice",
        "ACC-PINV-2026-00001",
        "ATB/0981",
    )
    assert [(x["ledger_name"], x["debit"], x["credit"]) for x in shown["gl"]] == [
        ("Stock", "25000.00", "0.00"),
        ("Assam Brokers", "0.00", "25000.00"),
    ]
    assert shown["stock"][0]["qty"] == "100.000000" and shown["stock"][0]["value"] == "25000.00"
    listed = call(owner, "get", f"companies/{w['company']}/erpnext-entries/?page=1").json()
    assert listed["count"] == 2
    assert ["Delivery Note", 1] in listed["doctypes"]
    found = call(owner, "get", f"companies/{w['company']}/erpnext-entries/?page=1&doctype=deliv")
    assert [x["number"] for x in found.json()["results"]] == ["MAT-DN-2026-00001"]


def test_the_books_rules_still_hold(ready):
    w = ready
    with use_tenant(w["tenant"]):
        receipt(w)
        company, _, _, _, stock, _, cogs = objects(w)
        with pytest.raises(Exception, match="does not balance"):
            issue(w, gl=[LedgerLine(cogs, debit=D("100")), LedgerLine(stock, credit=D("90"))])
        with pytest.raises(Exception, match="Only 100"):
            issue(w, number="MAT-DN-2", qty="150", value="37500")
        with pytest.raises(Exception, match="already in MyERP"):
            receipt(w)
        # A ledger an ERPNext entry posts to is in use.
        assert lock_status("ledger", Ledger.objects.get(pk=w["supplier"]))["in_use"]


def test_stock_in_a_second_branch_posts_there(ready):
    w = ready
    with use_tenant(w["tenant"]):
        receipt(w)
        company, branch, tea, bin_, *_ = objects(w)
        there = WarehouseLocation.objects.get(pk=w["depot_store"])
        e = make_entry(
            company,
            EntryData(
                doctype="Stock Entry",
                purpose="Material Transfer",
                number="MAT-STE-2026-00001",
                posting_date=date(2026, 6, 11),
                branch=branch,
                stock=[
                    StockRow(tea, bin_, D("-30"), D("-7500")),
                    StockRow(tea, there, D("30"), D("7500")),
                ],
            ),
        )
        moved = StockMove.objects.filter(voucher_id=e.pk, voucher_type__startswith="erpnext")
        assert sorted((m.voucher_type, m.branch_id, m.qty) for m in moved) == sorted(
            [("erpnext_entry", branch.pk, D("-30")), ("erpnext_entry_in", w["depot"], D("30"))]
        )
        cancel_entry(e)
        assert stock_value(company, tea) == D("25000.00")


def test_only_those_who_see_the_books(ready, world):  # noqa: F811
    from tests.test_exchange import _client

    w = ready
    with use_tenant(w["tenant"]):
        r = receipt(w)
    viewer = _client(w["tenant"], "stores2@x.in", "storekeeper")
    assert viewer.get(f"/api/v1/erpnext-entries/{r.pk}/", HTTP_HOST=HOST).status_code == 403


def test_a_cancelled_issue_no_longer_blocks_an_earlier_receipt(ready):
    """Posting rule: a receipt may not be dated before a later issue, but an
    issue since cancelled takes nothing from the lots, so it does not count
    (needed to import a removed month again)."""
    w = ready
    with use_tenant(w["tenant"]):
        receipt(w)
        i = issue(w, day=20)
        with pytest.raises(Exception, match="already been issued"):
            receipt(w, number="ACC-PINV-2", day=15)
        cancel_entry(i)
        receipt(w, number="ACC-PINV-2", day=15)
