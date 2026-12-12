"""Statement of Profit and Loss: Schedule III lines from the income and expense
groups, a note behind each carrying on from the Balance Sheet's, the same period a
year before, checks against the Balance Sheet, and its classic print."""

from datetime import date
from decimal import Decimal

import pytest

from core.models import Company, ItemGroup, ItemGroupAccount, Ledger, LedgerGroup
from posting.models import GLEntry
from tenancy.context import use_tenant
from tests.test_balance_sheet import books, sheet  # noqa: F401  (fixtures)
from tests.test_purchase_orders import call, client_for, owner  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db(databases="__all__")


def statement(client, company, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    res = call(client, "get", f"companies/{company}/profit-and-loss/?{query}")
    assert res.status_code == 200, res.json()
    return res.json()


def test_the_year_with_the_year_before(owner, books):  # noqa: F811
    body = statement(owner, books["company"], to=date(2026, 3, 31))
    assert (body["from"], body["compare_from"]) == ("2025-04-01", "2024-04-01")
    [revenue] = body["income"]
    assert (revenue["letter"], revenue["label"]) == ("I", "Revenue from Operations")
    assert (revenue["now"], revenue["before"]) == ("80000.00", "30000.00")
    [other] = body["expenses"]
    assert (other["letter"], other["label"], other["now"]) == ("a", "Other Expenses", "20000.00")
    assert body["total_income"]["now"] == "80000.00"
    assert body["before_tax"] == {"now": "60000.00", "before": "25000.00"}
    assert body["taxes"] == [] and body["partners"] is None
    # An LLP: Partners' Remuneration has its own step before tax (ICAI Guidance Note).
    assert body["firm"] is True
    assert body["before_partners"]["now"] == "60000.00"
    assert body["steps"]["profit"] == "IX. Profit for the Year (VII − VIII)"
    assert body["profit"] == {"now": "60000.00", "before": "25000.00"}
    # The profit is the one on the Balance Sheet as on To.
    assert body["checks"]["balance_sheet_profit"] == "60000.00"
    assert body["checks"]["matches_balance_sheet"] is True
    assert body["checks"]["gross_profit"] == "80000.00"
    assert body["checks"]["margin"] == "75.00"


def test_notes_carry_on_from_the_balance_sheet(owner, books):  # noqa: F811
    bs = sheet(owner, books["company"], as_on="2026-03-31")
    body = statement(owner, books["company"], to="2026-03-31")
    first = len(bs["notes"]) + 1
    assert [n["number"] for n in body["notes"]] == [first, first + 1]
    rent = next(n for n in body["notes"] if n["line"] == "other_expenses")
    # The groups the line is made of, down to the ledgers.
    assert [(r["kind"], r["name"], r["depth"]) for r in rent["rows"]] == [
        ("group", "Indirect Expenses", 0),
        ("group", "Other Expenses", 1),
        ("ledger", "Rent", 2),
    ]
    assert rent["rows"][-1]["now"] == "20000.00"


def test_a_part_of_the_year(owner, books):  # noqa: F811
    body = statement(owner, books["company"], **{"from": "2025-08-01", "to": "2025-08-31"})
    assert body["profit"]["now"] == "80000.00"
    assert body["checks"]["balance_sheet_profit"] is None
    none = statement(owner, books["company"], to="2026-03-31", compare="none")
    assert none["compare_to"] is None and none["profit"]["before"] is None


def test_print_is_the_classic_pdf(owner, books):  # noqa: F811
    import pypdfium2

    res = call(owner, "get", f"companies/{books['company']}/profit-and-loss/pdf/?to=2026-03-31")
    assert res.status_code == 200 and res.content.startswith(b"%PDF")
    doc = pypdfium2.PdfDocument(res.content)
    text = " ".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))
    text = " ".join(text.split())  # headings may wrap
    for words in (
        "APURVAM ORGANICS LLP",
        "Statement of Profit and Loss for the year ended 31st March, 2026",
        "Year ended 31.03.2025",
        "Revenue from Operations",
        "60,000.00",
        "Designated Partner",
        "NOTE 8:",
        "VI. Partners' Remuneration",
        "Rent",
    ):
        assert words in text, words


def test_needs_the_right_to_see_accounts(alpha, books):  # noqa: F811
    store = client_for(alpha, "stores@x.in", "storekeeper")
    res = call(store, "get", f"companies/{books['company']}/profit-and-loss/")
    assert res.status_code == 403


def _add(alpha, company_pk, ledgers, entries):
    """Ledgers {key: (name, group code, opening)} and entries (day, kind, dr, cr, amount)."""
    with use_tenant(alpha):
        company = Company.objects.get(pk=company_pk)
        branch = company.branches.get(is_head_office=True)
        group = {g.code: g for g in LedgerGroup.objects.filter(company=company)}
        led = {}
        for key, (name, code, opening) in ledgers.items():
            x = Ledger(company=company, group=group[code], name=name)
            if opening:
                x.opening_side, x.opening_amount = "Dr", Decimal(opening)
            x.save()
            led[key] = x
        for n, (day, kind, dr, cr, amount) in enumerate(entries, start=500):
            for side, key in (("debit", dr), ("credit", cr)):
                GLEntry.objects.create(
                    company=company,
                    branch=branch,
                    date=day,
                    ledger=led[key],
                    voucher_type=kind,
                    voucher_id=n,
                    voucher_no=f"V-{n}",
                    **{side: Decimal(amount)},
                )
        return company, led


def test_stock_working_and_changes_in_inventories(owner, alpha, books):  # noqa: F811
    company, led = _add(
        alpha,
        books["company"],
        {
            "raw": ("Raw Material Stock", "stock_in_hand", "10000"),
            "used": ("Materials Consumed", "material_purchases", None),
            "goods": ("Traded Goods Stock", "stock_in_hand", None),
            "sold": ("Cost of Traded Goods", "stock_in_trade_purchases", None),
            "grni": ("Goods Received not Billed", "sundry_creditors", None),
        },
        [
            (date(2025, 6, 1), "goods_receipt", "raw", "grni", "50000"),
            (date(2025, 7, 1), "journal", "used", "raw", "45000"),
            (date(2025, 6, 2), "goods_receipt", "goods", "grni", "30000"),
            (date(2025, 7, 2), "journal", "sold", "goods", "20000"),
        ],
    )
    with use_tenant(alpha):
        tea = ItemGroup.objects.create(name="Traded Tea")
        ItemGroupAccount.objects.create(
            group=tea, company=company, stock_ledger=led["goods"], cogs_ledger=led["sold"]
        )
    body = statement(owner, books["company"], to="2026-03-31")
    got = {r["key"]: r for r in body["expenses"]}
    assert [r["letter"] for r in body["expenses"]] == ["a", "b", "c", "d"]
    assert got["materials"]["now"] == "45000.00"
    assert got["stock_in_trade"]["now"] == "30000.00"  # bought, not sold
    assert got["changes_in_inventories"]["now"] == "-10000.00"  # an increase
    # The total stays the total of the cost ledgers: 45,000 + 20,000 + rent 20,000.
    assert body["total_expenses"]["now"] == "85000.00"
    assert body["checks"]["gross_profit"] == "15000.00"
    notes = {n["line"]: n for n in body["notes"]}
    materials = [(r["kind"], r["name"], r["now"]) for r in notes["materials"]["rows"]]
    assert materials == [
        ("text", "Opening Stock of Materials", "10000.00"),
        ("text", "Add: Purchases", "50000.00"),
        ("text", "Less: Closing Stock of Materials", "-15000.00"),
    ]
    change = [(r["name"], r["now"]) for r in notes["changes_in_inventories"]["rows"]]
    assert change == [
        ("Opening Stock of Stock-in-Trade", "0.00"),
        ("Less: Closing Stock of Stock-in-Trade", "-10000.00"),
    ]
    # A stock entry that is not a purchase shows as "Other Stock Movements".
    _add(
        alpha,
        books["company"],
        {"gain": ("Stock Found", "indirect_incomes", None)},
        [],
    )
    with use_tenant(alpha):
        gain = Ledger.objects.get(company=company, name="Stock Found")
        branch = company.branches.get(is_head_office=True)
        for side, x in (("debit", led["raw"]), ("credit", gain)):
            GLEntry.objects.create(
                company=company,
                branch=branch,
                date=date(2025, 8, 5),
                ledger=x,
                voucher_type="stock_adjustment",
                voucher_id=900,
                voucher_no="SA-1",
                **{side: Decimal("1000")},
            )
    body = statement(owner, books["company"], to="2026-03-31")
    notes = {n["line"]: n for n in body["notes"]}
    rows = {r["name"]: r["now"] for r in notes["materials"]["rows"]}
    assert rows["Add: Other Stock Movements"] == "1000.00"  # found in stock
    assert rows["Less: Closing Stock of Materials"] == "-16000.00"
    assert notes["materials"]["now"] == "45000.00"


def test_tax_split_and_partners_remuneration(owner, alpha, books):  # noqa: F811
    _add(
        alpha,
        books["company"],
        {
            "pay": ("Partners' Remuneration", "employee_benefits", None),
            "staff": ("Staff Salary", "employee_benefits", None),
            "tax": ("Income Tax", "tax_expense", None),
            "deferred": ("Deferred Tax", "tax_expense", None),
            "bank": ("ICICI Bank", "bank_accounts", "100000"),
        },
        [
            (date(2025, 10, 1), "journal", "pay", "bank", "12000"),
            (date(2025, 10, 1), "journal", "staff", "bank", "8000"),
            (date(2026, 3, 31), "journal", "tax", "bank", "5000"),
            (date(2026, 3, 31), "journal", "deferred", "bank", "1000"),
        ],
    )
    body = statement(owner, books["company"], to="2026-03-31")
    staff = next(r for r in body["expenses"] if r["key"] == "employee_benefits")
    assert staff["now"] == "8000.00"
    assert body["before_partners"]["now"] == "52000.00"  # 80,000 - 20,000 - 8,000
    assert (body["partners"]["label"], body["partners"]["now"]) == (
        "Partners' Remuneration",
        "12000.00",
    )
    assert body["before_tax"]["now"] == "40000.00"
    assert [(t["letter"], t["label"], t["now"]) for t in body["taxes"]] == [
        ("1", "Current Tax", "5000.00"),
        ("2", "Deferred Tax", "1000.00"),
    ]
    assert body["profit"]["now"] == "34000.00"
    assert body["checks"]["matches_balance_sheet"] is True
    notes = {n["line"]: n for n in body["notes"]}
    assert [r["name"] for r in notes["employee_benefits"]["rows"]] == ["Staff Salary"]
    assert [r["name"] for r in notes["partners"]["rows"]] == ["Partners' Remuneration"]
    # A company: no partners' step; the pay stays in Employee Benefits.
    with use_tenant(alpha):
        Company.objects.filter(pk=books["company"]).update(entity_type=Company.PRIVATE)
    body = statement(owner, books["company"], to="2026-03-31")
    assert body["firm"] is False and body["partners"] is None
    staff = next(r for r in body["expenses"] if r["key"] == "employee_benefits")
    assert staff["now"] == "20000.00"
    assert body["steps"]["before_tax"] == "V. Profit Before Tax (III − IV)"
    assert body["profit"]["now"] == "34000.00"
    bs = sheet(owner, books["company"], as_on="2026-03-31")
    assert bs["sides"][0]["heads"][0]["title"] == "(1) Shareholders' Funds"
