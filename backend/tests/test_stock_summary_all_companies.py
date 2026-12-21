"""Stock Summary for "All Companies" (Sidharth, 2026-12-21): every company the
person may work in on one screen, each line saying whose stock it is."""

from datetime import date

import pytest

from accounts.models import Role, User
from core.companies import create_company
from core.models import Branch, ItemGroupAccount, Ledger, LedgerGroup, WarehouseLocation
from tenancy.context import tenant_atomic, use_tenant
from tests.test_posting import books, receive  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db(databases="__all__")

DAY = date(2026, 11, 10)


@pytest.fixture
def two(books):  # noqa: F811
    """30 kg Assam CTC in the LLP's store, 20 kg in the Ltd's."""
    b = books
    with use_tenant(b["tenant"]), tenant_atomic():
        ltd = create_company(
            name="Apurvam Foods Ltd", state_code="19", books_start=date(2026, 4, 1)
        )
        branch = Branch.objects.get(company=ltd, is_head_office=True)
        group = LedgerGroup.objects.get(company=ltd, code="stock_in_hand")
        stock_ledger = Ledger.objects.create(company=ltd, group=group, name="Stock RM")
        ItemGroupAccount.objects.create(
            group=b["tea"].item_group.parent, company=ltd, stock_ledger=stock_ledger
        )
        c = {
            **b,
            "company": ltd,
            "branch": branch,
            "store": WarehouseLocation.objects.get(branch=branch, is_default=True),
            "stock_ledger": stock_ledger,
        }
        receive(b, 1, "30", "10", DAY)
        receive(c, 2, "20", "12", DAY)
    return b, c


def person(books, logged_in, email, companies=()):  # noqa: F811
    client = logged_in("alpha", email)
    with use_tenant(books["tenant"]):
        user = User.objects.get(email=email)
        user.roles.set(Role.objects.filter(code="storekeeper"))
        user.companies.set(companies)
    return client


def summary(client, company, **params):
    q = "&".join(f"{k}={v}" for k, v in {"as_on": DAY.isoformat(), **params}.items())
    res = client.get(
        f"/api/v1/companies/{company.pk}/stock-summary/?{q}", HTTP_HOST="alpha.localhost"
    )
    assert res.status_code == 200, res.json()
    return res.json()


def test_all_companies_adds_every_company_and_names_each_line(two, logged_in):
    b, c = two
    client = person(b, logged_in, "all-co@x.in")
    one = summary(client, b["company"])
    assert one["company_name"] == "Apurvam Organics LLP" and not one["all_companies"]
    assert [r["qty"] for r in one["lines"]] == ["30.000000"]

    body = summary(client, b["company"], companies="all")
    assert body["company_name"] == "All Companies" and body["all_companies"]
    got = [(r["company_id"], r["qty"], r["value"]) for r in body["lines"]]
    assert sorted(got) == sorted(
        [(b["company"].pk, "30.000000", "300.00"), (c["company"].pk, "20.000000", "240.00")]
    )
    assert {r["company_abbr"] for r in body["lines"]} == {b["company"].abbr, c["company"].abbr}
    assert body["total_value"] == "540.00"


def test_all_companies_keeps_to_the_companies_a_person_may_see(two, logged_in):
    b, c = two
    client = person(b, logged_in, "llp-only@x.in", [b["company"]])
    body = summary(client, b["company"], companies="all")
    assert [r["company_id"] for r in body["lines"]] == [b["company"].pk]
    assert body["total_value"] == "300.00"


def test_scheduled_print_names_the_company_before_the_warehouse(two, logged_in):
    from core.report_kinds import stock_summary_sheet

    b, c = two
    body = summary(person(b, logged_in, "sheet@x.in"), b["company"], companies="all")
    sheet = stock_summary_sheet(body["lines"], batches=True)
    places = {cell for row in sheet["rows"] for cell in row if "·" in str(cell)}
    assert {
        f"{b['company'].abbr} · {b['branch'].name}",
        f"{c['company'].abbr} · {c['branch'].name}",
    } <= places
