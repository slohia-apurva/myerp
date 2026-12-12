"""Balance Sheet: Schedule III lines from the ledger groups, profit lines,
notes behind each line, the year before beside it, and its classic print."""

from datetime import date
from decimal import Decimal

import pytest

from core.companies import create_company
from core.models import Company, Ledger, LedgerGroup
from posting.models import GLEntry
from tenancy.context import use_tenant
from tests.test_purchase_orders import call, client_for, owner  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db(databases="__all__")

ON = date(2026, 3, 31)
LAST = date(2025, 3, 31)


@pytest.fixture
def books(alpha):
    """An LLP whose books begin 01-04-2024, with a year of entries each side of 01-04-2025."""
    with use_tenant(alpha):
        company = create_company(
            name="Apurvam Organics LLP",
            state_code="19",
            entity_type=Company.LLP,
            cin="AAN-2511",
            books_start=date(2024, 4, 1),
        )
        branch = company.branches.get(is_head_office=True)
        group = {g.code: g for g in LedgerGroup.objects.filter(company=company)}
        fixed = LedgerGroup.objects.create(
            company=company,
            name="Partners' Fixed Capital Account",
            parent=group["capital_account"],
            nature="liability",
        )
        own_loans = LedgerGroup.objects.create(
            company=company,
            name="From Partners",
            parent=group["unsecured_loans"],
            nature="liability",
        )

        def ledger(name, g, opening=None):
            led = Ledger(company=company, group=g, name=name)
            if opening:
                led.opening_side, led.opening_amount = opening
            led.save()
            return led

        led = {
            "capital": ledger("Hansa Lohia Capital", fixed, ("Cr", Decimal("100000"))),
            "bank": ledger("HDFC Bank", group["bank_accounts"], ("Dr", Decimal("100000"))),
            "loan": ledger("Sidharth Loan", own_loans),
            "debtor": ledger("Fresh Mart", group["sundry_debtors"]),
            "sales": ledger("Sales", group["sales_accounts"]),
            "rent": ledger("Rent", group["other_expenses"]),
            "machine": ledger("Packing Machine", group["fixed_assets"]),
        }
        number = iter(range(1, 100))

        def post(day, dr, cr, amount):
            n = next(number)
            for side, ledger_ in (("debit", dr), ("credit", cr)):
                GLEntry.objects.create(
                    company=company,
                    branch=branch,
                    date=day,
                    ledger=led[ledger_],
                    voucher_type="journal",
                    voucher_id=n,
                    voucher_no=f"JV-{n}",
                    **{side: Decimal(amount)},
                )

        # Year to 31-03-2025: sold 30,000, rent 5,000 -> earlier profit 25,000.
        post(date(2024, 6, 1), "debtor", "sales", "30000")
        post(date(2024, 7, 1), "rent", "bank", "5000")
        # Year to 31-03-2026: loan 50,000 buys a machine; sold 80,000, rent 20,000.
        post(date(2025, 5, 1), "bank", "loan", "50000")
        post(date(2025, 5, 2), "machine", "bank", "50000")
        post(date(2025, 8, 1), "debtor", "sales", "80000")
        post(date(2025, 9, 1), "rent", "bank", "20000")
        post(date(2026, 4, 2), "debtor", "sales", "999")  # after As On: left out
    return {"company": company.pk, **{k: v.pk for k, v in led.items()}}


def sheet(client, company, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    res = call(client, "get", f"companies/{company}/balance-sheet/?{query}")
    assert res.status_code == 200, res.json()
    return res.json()


def lines(body):
    return {
        line["label"]: line
        for side in body["sides"]
        for head in side["heads"]
        for line in head["lines"]
        if line["kind"] == "line"
    }


def test_lines_follow_schedule_iii_and_balance(owner, books):  # noqa: F811
    body = sheet(owner, books["company"], as_on=ON)
    got = lines(body)
    assert got["Partners' Fixed Capital Account"]["now"] == "100000.00"
    assert got["Long-term Borrowings"]["now"] == "50000.00"
    assert got["Property, Plant and Equipment"]["now"] == "50000.00"
    assert got["Trade Receivables"]["now"] == "110000.00"
    assert got["Cash and Bank Balances"]["now"] == "75000.00"
    # Profit: this year 80,000 - 20,000; earlier years 30,000 - 5,000.
    assert got["Profit & Loss Account (this year, not yet transferred)"]["now"] == "60000.00"
    assert got["Profit & Loss Account (earlier years)"]["now"] == "25000.00"
    liabilities, assets = body["sides"]
    assert liabilities["now"] == assets["now"] == "235000.00"
    assert body["checks"]["difference"] == "0.00"
    # Headings and letters as Schedule III numbers them; lines with nothing are left out.
    heads = [h["title"] for h in liabilities["heads"]]
    assert heads == ["(1) Partners' Funds", "(2) Non-current Liabilities"]
    ppe = assets["heads"][0]["lines"]
    assert ppe[0] == {
        "kind": "caption",
        "label": "Property, Plant and Equipment and Intangible Assets",
        "letter": "a",
    }
    assert (ppe[1]["letter"], ppe[1]["level"]) == ("i", 2)
    assert "Trade Payables" not in got


def test_the_year_before_sits_beside(owner, books):  # noqa: F811
    body = sheet(owner, books["company"], as_on=ON)
    assert body["compare"] == LAST.isoformat()
    got = lines(body)
    # On 31-03-2025 the year's profit was 25,000 and nothing was earlier.
    assert got["Profit & Loss Account (this year, not yet transferred)"]["before"] == "25000.00"
    assert got["Profit & Loss Account (earlier years)"]["before"] == "0.00"
    assert got["Long-term Borrowings"]["before"] == "0.00"
    assert body["sides"][0]["before"] == body["sides"][1]["before"] == "125000.00"
    none = sheet(owner, books["company"], as_on=ON, compare="none")
    assert none["compare"] is None and none["sides"][0]["before"] is None
    # Before the books begin there is nothing to compare with.
    early = sheet(owner, books["company"], as_on=date(2024, 12, 31))
    assert early["compare"] is None


def test_each_line_has_a_note_with_its_groups_and_ledgers(owner, books):  # noqa: F811
    body = sheet(owner, books["company"], as_on=ON)
    got = lines(body)
    notes = {n["number"]: n for n in body["notes"]}
    assert [n["number"] for n in body["notes"]] == list(range(1, len(notes) + 1))
    loans = notes[got["Long-term Borrowings"]["note"]]
    # A group under the line is a heading; its ledgers sit under it.
    assert [(r["kind"], r["name"], r["depth"]) for r in loans["rows"]] == [
        ("group", "Unsecured Loans", 0),
        ("group", "From Partners", 1),
        ("ledger", "Sidharth Loan", 2),
    ]
    assert loans["rows"][-1]["now"] == "50000.00"
    cash = notes[got["Cash and Bank Balances"]["note"]]
    assert [r["name"] for r in cash["rows"]] == ["Bank Accounts", "HDFC Bank"]


def test_print_is_the_classic_pdf(owner, books):  # noqa: F811
    res = call(owner, "get", f"companies/{books['company']}/balance-sheet/pdf/?as_on={ON}")
    assert res.status_code == 200
    assert res.content.startswith(b"%PDF")
    import pypdfium2

    doc = pypdfium2.PdfDocument(res.content)
    text = "\n".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))
    for words in (
        "APURVAM ORGANICS LLP",
        "LLPIN : AAN-2511",
        "Balance Sheet as at 31st March, 2026",
        "As on 31.03.2025",
        "2,35,000.00",
        "Designated Partner",
        "NOTE 1:",
        "Sidharth Loan",
    ):
        assert words in text, words
    lakhs = call(
        owner, "get", f"companies/{books['company']}/balance-sheet/pdf/?as_on={ON}&in=lakhs"
    )
    doc = pypdfium2.PdfDocument(lakhs.content)
    assert "2.35" in doc[0].get_textpage().get_text_range()


def test_needs_the_right_to_see_accounts(alpha, books):
    store = client_for(alpha, "stores@x.in", "storekeeper")
    res = call(store, "get", f"companies/{books['company']}/balance-sheet/")
    assert res.status_code == 403
