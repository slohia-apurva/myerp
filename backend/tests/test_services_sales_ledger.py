"""Services Sales Ledger on the main item group (Sidharth, 2026-12-26, preview
mockups/service-sales-ledger/1): sales invoice and credit note lines whose item is
a Service (job work too) book there; goods stay on the Sales Ledger; left blank,
services also stay on the Sales Ledger. The item's own type decides, never a
choice on the entry."""

import pytest

from core import locks
from core.models import Item, ItemGroupAccount, Ledger, LedgerGroup
from posting import accounts
from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_item_group_accounts import accountant, row  # noqa: F401
from tests.test_item_group_accounts import books as group_books  # noqa: F401
from tests.test_item_group_accounts import call as group_call
from tests.test_sales_invoices import FREIGHT, body, entries, sales_ledger, sent_note
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def services_ledger(w):
    with use_tenant(w["tenant"]):
        tea = Item.objects.get(pk=w["tea"])
        group = LedgerGroup.objects.get(company_id=w["company"], code="sales_accounts")
        led = Ledger.objects.create(company_id=w["company"], group=group, name="Sales Services")
        ItemGroupAccount.objects.filter(group=tea.item_group).update(services_sales_ledger=led)


def test_service_charge_books_to_services_ledger_goods_to_sales(seller, books):  # noqa: F811
    w = books
    sales_ledger(w)
    services_ledger(w)
    charges = [{"item": w[FREIGHT], "basis": "fixed", "rate": "500"}]
    note = sent_note(seller, w, charges=charges)
    inv = call(seller, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    assert call(seller, "patch", f"sales-invoices/{inv['id']}/", body(inv)).status_code == 200
    preview = call(seller, "get", f"sales-invoices/{inv['id']}/ledger-posting/").json()
    rows = {r["ledger_name"]: r["credit"] for r in preview["rows"]}
    assert rows["Sales Tea"] == "22800.00" and rows["Sales Services"] == "500.00"
    done = call(seller, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    got = {(name, str(cr)) for name, _dr, cr in entries(w, inv["id"])}
    assert ("Sales Tea", "22800.00") in got and ("Sales Services", "500.00") in got


def test_blank_services_ledger_keeps_services_on_sales_ledger(books):  # noqa: F811
    w = books
    sales_ledger(w)
    with use_tenant(w["tenant"]):
        company = Item.objects.get(pk=w["tea"]).item_group.accounts.get().company
        tea, freight = Item.objects.get(pk=w["tea"]), Item.objects.get(pk=w[FREIGHT])
        assert accounts.sales_ledger(company, freight).name == "Sales Tea"
    services_ledger(w)
    with use_tenant(w["tenant"]):
        assert accounts.sales_ledger(company, freight).name == "Sales Services"
        assert accounts.sales_ledger(company, tea).name == "Sales Tea"


def test_services_ledger_is_income_and_can_be_added_once_in_use(
    accountant,  # noqa: F811
    group_books,  # noqa: F811
    monkeypatch,
    alpha,
):
    b = group_books
    with use_tenant(alpha):
        income = LedgerGroup.objects.get(company_id=b["company"], code="sales_accounts")
        svc = Ledger.objects.create(company_id=b["company"], group=income, name="Sales Services")
    bad = group_call(
        accountant,
        "post",
        "item-groups/",
        {"name": "A", "accounts_in": [row(b, services_sales_ledger=b["cogs"])]},
    )
    assert "Services Sales Ledger" in str(bad.json()) and "income ledger" in str(bad.json())
    main = group_call(
        accountant, "post", "item-groups/", {"name": "Tea", "accounts_in": [row(b)]}
    ).json()
    monkeypatch.setattr(locks, "_ACCOUNT_USES", [lambda g, c: "3 stock entries"])
    added = group_call(
        accountant,
        "patch",
        f"item-groups/{main['id']}/",
        {"accounts_in": [row(b, services_sales_ledger=svc.pk)]},
    )
    assert added.status_code == 200, added.json()
    assert added.json()["accounts"][0]["services_sales_ledger_name"] == "Sales Services"
    cleared = group_call(
        accountant, "patch", f"item-groups/{main['id']}/", {"accounts_in": [row(b)]}
    )
    assert cleared.status_code == 400
