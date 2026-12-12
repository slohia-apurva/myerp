"""Statement of Profit and Loss: Schedule III lines from the income and expense
groups, a note behind each carrying on from the Balance Sheet's, the same period a
year before, checks against the Balance Sheet, and its classic print."""

from datetime import date

import pytest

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
    assert body["tax"] is None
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
        "Rent",
    ):
        assert words in text, words


def test_needs_the_right_to_see_accounts(alpha, books):  # noqa: F811
    store = client_for(alpha, "stores@x.in", "storekeeper")
    res = call(store, "get", f"companies/{books['company']}/profit-and-loss/")
    assert res.status_code == 403
