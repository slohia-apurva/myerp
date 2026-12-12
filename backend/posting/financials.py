"""The Balance Sheet in the Schedule III form (Sidharth, 2026-11-29 and
2026-12-12, previews mockups/balance-sheet/1-4), read straight from the general
ledger (design rule 1).

Each line of the statement is made from the standard ledger groups
(core/ledger_groups.py TREE) by code, so groups people add underneath follow
their parent. The Capital Account lines are the groups under Capital Account
(and its own ledgers). Profit not yet moved to capital shows on its own lines:
the profit of the year the date falls in, and any profit of earlier years.
Every line with an amount gets a note, numbered 1..n, listing the ledger
groups and ledgers behind it.

Amounts are shown the way a balance sheet reads them: liabilities credit
positive, assets debit positive; a line on the "wrong" side shows in brackets."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import Signed, _company
from core.models import Company, Ledger, LedgerGroup, fiscal_year_start
from posting.books import _see_books
from posting.models import GLEntry

ZERO = Decimal("0")
CENT = Decimal("0.01")
ASSET, LIABILITY, INCOME, EXPENSE = "asset", "liability", "income", "expense"
PROFIT = "profit"  # income and expense groups: they make up the profit lines
CAPITAL = "capital"  # under Capital Account: one line per group under it

# The lines of the statement, in Schedule III order: (key, label). A tuple of
# lines under a label is a captioned set ("(a) Property, Plant and Equipment
# and Intangible Assets" with (i), (ii), (iii) under it).
LIABILITY_HEADS = [
    ("capital", "Capital Account", []),  # lines made from the groups under it
    (
        "non_current_liabilities",
        "Non-current Liabilities",
        [
            ("long_term_borrowings", "Long-term Borrowings"),
            ("deferred_tax_liability", "Deferred Tax Liabilities (Net)"),
            ("other_long_term_liabilities", "Other Long-term Liabilities"),
            ("long_term_provisions", "Long-term Provisions"),
        ],
    ),
    (
        "current_liabilities",
        "Current Liabilities",
        [
            ("short_term_borrowings", "Short-term Borrowings"),
            ("sundry_creditors", "Trade Payables"),
            ("other_current_liabilities", "Other Current Liabilities"),
            ("provisions", "Short-term Provisions"),
            ("suspense", "Suspense Account"),
            ("branch_divisions", "Branch / Divisions"),
        ],
    ),
]
ASSET_HEADS = [
    (
        "non_current_assets",
        "Non-current Assets",
        [
            (
                "Property, Plant and Equipment and Intangible Assets",
                [
                    ("fixed_assets", "Property, Plant and Equipment"),
                    ("intangible_assets", "Intangible Assets"),
                    ("capital_wip", "Capital Work-in-Progress"),
                ],
            ),
            ("investments", "Non-current Investments"),
            ("deferred_tax_asset", "Deferred Tax Assets (Net)"),
            ("long_term_loans_advances", "Long-term Loans and Advances"),
            ("other_non_current_assets", "Other Non-current Assets"),
        ],
    ),
    (
        "current_assets",
        "Current Assets",
        [
            ("current_investments", "Current Investments"),
            ("stock_in_hand", "Inventories"),
            ("sundry_debtors", "Trade Receivables"),
            ("cash_bank", "Cash and Bank Balances"),
            ("loans_advances_asset", "Short-term Loans and Advances"),
            ("other_current_assets", "Other Current Assets"),
        ],
    ),
]

# Group code -> the line its ledgers go to. A group without a code takes its
# parent's line; a top-level group of people's own by its nature.
CODE_LINE = {
    "non_current_liabilities": "other_long_term_liabilities",
    "long_term_borrowings": "long_term_borrowings",
    "deferred_tax_liability": "deferred_tax_liability",
    "other_long_term_liabilities": "other_long_term_liabilities",
    "long_term_provisions": "long_term_provisions",
    "current_liabilities": "other_current_liabilities",
    "short_term_borrowings": "short_term_borrowings",
    "sundry_creditors": "sundry_creditors",
    "duties_taxes": "other_current_liabilities",
    "other_current_liabilities": "other_current_liabilities",
    "provisions": "provisions",
    "suspense": "suspense",
    "branch_divisions": "branch_divisions",
    "non_current_assets": "other_non_current_assets",
    "fixed_assets": "fixed_assets",
    "intangible_assets": "intangible_assets",
    "capital_wip": "capital_wip",
    "investments": "investments",
    "deferred_tax_asset": "deferred_tax_asset",
    "long_term_loans_advances": "long_term_loans_advances",
    "other_non_current_assets": "other_non_current_assets",
    "current_assets": "other_current_assets",
    "current_investments": "current_investments",
    "stock_in_hand": "stock_in_hand",
    "sundry_debtors": "sundry_debtors",
    "cash_in_hand": "cash_bank",
    "bank_accounts": "cash_bank",
    "other_bank_balances": "cash_bank",
    "loans_advances_asset": "loans_advances_asset",
    "other_current_assets": "other_current_assets",
}
BY_NATURE = {LIABILITY: "other_current_liabilities", ASSET: "other_current_assets"}
THIS_YEAR, EARLIER = "profit_this_year", "profit_earlier"
LETTERS = "abcdefghijklmnopqrstuvwxyz"
ROMAN = ["i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x"]
FIRMS = (Company.PROPRIETORSHIP, Company.PARTNERSHIP, Company.LLP)

# The Statement of Profit and Loss (Sidharth, approved 2026-12-12, previews
# mockups/profit-and-loss/1-3): income and expense group code -> line.
PL_CODE_LINE = {
    "sales_accounts": "revenue",
    "direct_incomes": "revenue",
    "indirect_incomes": "other_income",
    "purchase_accounts": "materials",
    "material_purchases": "materials",
    "stock_in_trade_purchases": "stock_in_trade",
    "direct_expenses": "other_expenses",
    "indirect_expenses": "other_expenses",
    "employee_benefits": "employee_benefits",
    "finance_costs": "finance_costs",
    "depreciation": "depreciation",
    "other_expenses": "other_expenses",
    "tax_expense": "tax",
}
# (roman, key, label): the income lines, then the expense lines lettered (a), (b) …
PL_INCOME = [("I", "revenue", "Revenue from Operations"), ("II", "other_income", "Other Income")]
PL_EXPENSES = [
    ("materials", "Cost of Materials Consumed"),
    ("stock_in_trade", "Purchases of Stock-in-Trade"),
    ("employee_benefits", "Employee Benefits Expense"),
    ("finance_costs", "Finance Costs"),
    ("depreciation", "Depreciation and Amortisation Expense"),
    ("other_expenses", "Other Expenses"),
]


def money(v: Decimal | None) -> str | None:
    return None if v is None else str(v.quantize(CENT))


@dataclass
class Chart:
    """A company's ledger groups and where each one's ledgers are reported."""

    company: Company
    groups: dict[int, LedgerGroup] = field(default_factory=dict)
    kids: dict[int | None, list[LedgerGroup]] = field(default_factory=lambda: defaultdict(list))
    line_of: dict[int, str] = field(default_factory=dict)
    capital_lines: list[tuple[str, str, int | None]] = field(default_factory=list)
    pl_line_of: dict[int, str] = field(default_factory=dict)

    @classmethod
    def of(cls, company: Company) -> Chart:
        chart = cls(company)
        for g in LedgerGroup.objects.filter(company=company):
            chart.groups[g.pk] = g
            chart.kids[g.parent_id].append(g)
        for v in chart.kids.values():
            v.sort(key=lambda g: (g.sequence, g.name.lower()))
        capital = next((g for g in chart.groups.values() if g.code == "capital_account"), None)
        if capital is not None:
            chart.capital_lines.append((f"capital:{capital.pk}", capital.name, capital.pk))
            for g in chart.kids.get(capital.pk, []):
                chart.capital_lines.append((f"capital:{g.pk}", g.name, g.pk))
        for g in chart.groups.values():
            chart.line_of[g.pk] = chart._line(g, capital)
            chart.pl_line_of[g.pk] = chart._pl_line(g)
        return chart

    def _pl_line(self, g: LedgerGroup) -> str:
        """The Profit and Loss line of an income or expense group ("" for others)."""
        if g.nature not in (INCOME, EXPENSE):
            return ""
        x = g
        while True:
            if x.code in PL_CODE_LINE:
                return PL_CODE_LINE[x.code]
            if x.parent_id is None:
                return "other_income" if x.nature == INCOME else "other_expenses"
            x = self.groups[x.parent_id]

    def _line(self, g: LedgerGroup, capital: LedgerGroup | None) -> str:
        if g.nature in (INCOME, EXPENSE):
            return PROFIT
        path = [g]
        while path[-1].parent_id is not None:
            path.append(self.groups[path[-1].parent_id])
        for i, x in enumerate(path):
            if capital is not None and x.pk == capital.pk:
                # The group right under Capital Account, or Capital Account itself.
                return f"capital:{path[i - 1].pk if i else x.pk}"
            if x.code in CODE_LINE:
                return CODE_LINE[x.code]
        return BY_NATURE.get(path[-1].nature, "other_current_liabilities")


def balances(company: Company, on: date, start: date | None = None) -> dict[int, Decimal]:
    """Each ledger's balance on `on`, debit positive: the opening entered on it
    plus every entry up to that day. With `start`, only the entries from that
    day on (no opening): the movement in a period."""
    entries = GLEntry.objects.filter(company=company, date__lte=on)
    if start is not None:
        entries = entries.filter(date__gte=start)
    out: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for r in entries.values("ledger").annotate(d=Sum("debit"), c=Sum("credit")):
        out[r["ledger"]] += (r["d"] or ZERO) - (r["c"] or ZERO)
    if start is None:
        for pk, side, amount in Ledger.objects.filter(company=company).values_list(
            "pk", "opening_side", "opening_amount"
        ):
            if amount:
                out[pk] += amount if side == "Dr" else -amount
    return out


@dataclass
class Column:
    """The figures for one date."""

    on: date
    year_start: date
    ledger: dict[int, Decimal]  # balance of each balance-sheet ledger, debit positive
    this_year: Decimal  # profit since the start of the year (credit positive)
    earlier: Decimal  # profit of earlier years still in the income and expense ledgers


def column(chart: Chart, ledgers: list[Ledger], on: date) -> Column:
    company = chart.company
    start = fiscal_year_start(on, company.fiscal_year_start_month)
    total = balances(company, on)
    year = balances(company, on, start)
    profit_this = profit_all = ZERO
    kept: dict[int, Decimal] = {}
    for led in ledgers:
        bal = total.get(led.pk, ZERO)
        if chart.line_of[led.group_id] == PROFIT:
            profit_all -= bal
            profit_this -= year.get(led.pk, ZERO)
        elif bal:
            kept[led.pk] = bal
    return Column(on, start, kept, profit_this, profit_all - profit_this)


def balance_sheet(company: Company, on: date, compare: date | None) -> dict:
    chart = Chart.of(company)
    ledgers = list(Ledger.objects.filter(company=company).order_by("name"))
    if compare is not None and compare < company.books_start:
        compare = None  # nothing was kept before the books began
    now = column(chart, ledgers, on)
    before = column(chart, ledgers, compare) if compare else None
    notes: list[dict] = []

    def amounts(key: str, liability: bool) -> tuple[Decimal, Decimal | None]:
        if key == THIS_YEAR:
            return now.this_year, (before.this_year if before else None)
        if key == EARLIER:
            return now.earlier, (before.earlier if before else None)
        a, b = _single(ledgers, chart, now, key), None
        if before:
            b = _single(ledgers, chart, before, key)
        return (-a, None if b is None else -b) if liability else (a, b)

    def line(key: str, label: str, liability: bool, level: int) -> dict | None:
        """The line with its note, or None when it is nil on both dates."""
        a, b = amounts(key, liability)
        if not a and not b:
            return None
        if key == THIS_YEAR:
            text = f"Profit for the period {_dmy(now.year_start)} to {_dmy(now.on)}"
            rows = [_row("text", None, text, 0, a, b)]
        elif key == EARLIER:
            text = "Profit of earlier years not yet moved to capital"
            rows = [_row("text", None, text, 0, a, b)]
        else:
            rows = _note_rows(chart, ledgers, key, liability, now, before)
        number = len(notes) + 1
        notes.append({"number": number, "line": key, "title": label, "rows": rows} | _pair(a, b))
        row = {"kind": "line", "key": key, "label": label, "level": level, "note": number}
        return row | _pair(a, b)

    sides = []
    for title, heads, liability in (
        ("I. CAPITAL AND LIABILITIES", LIABILITY_HEADS, True),
        ("II. ASSETS", ASSET_HEADS, False),
    ):
        side_heads = []
        tot_a, tot_b = ZERO, (ZERO if before else None)
        for code, label, lines in heads:
            if code == "capital":
                firm = company.entity_type in FIRMS or not company.entity_type
                label = "Capital Account" if firm else "Shareholders' Funds"
                lines = [(key, name) for key, name, _ in chart.capital_lines] + [
                    (THIS_YEAR, "Profit & Loss Account (this year, not yet transferred)"),
                    (EARLIER, "Profit & Loss Account (earlier years)"),
                ]
            out: list[dict] = []
            letters = iter(LETTERS)
            for key, name in lines:
                if isinstance(name, list):  # a caption with (i), (ii) … under it
                    romans = iter(ROMAN)
                    under = [r for r in (line(k, n, liability, 2) for k, n in name) if r]
                    if under:
                        out.append({"kind": "caption", "label": key, "letter": next(letters)})
                        out += [r | {"letter": next(romans)} for r in under]
                    continue
                row = line(key, name, liability, 1)
                if row:
                    out.append(row | {"letter": next(letters)})
            for row in out:
                if row["kind"] == "line":
                    tot_a += Decimal(row["now"])
                    if tot_b is not None:
                        tot_b += Decimal(row["before"])
            if out:
                side_heads.append({"title": f"({len(side_heads) + 1}) {label}", "lines": out})
        sides.append({"title": title, "heads": side_heads} | _pair(tot_a, tot_b))

    diff_now = Decimal(sides[0]["now"]) - Decimal(sides[1]["now"])
    diff_before = None
    if before:
        diff_before = Decimal(sides[0]["before"]) - Decimal(sides[1]["before"])
    return {
        "company_name": company.name,
        "registration": _registration(company),
        "signature": _signature(company),
        "as_on": on,
        "compare": compare,
        "year_start": now.year_start,
        "sides": sides,
        "notes": notes,
        "checks": {
            "difference": money(diff_now),
            "difference_before": money(diff_before),
            "profit_this_year": money(now.this_year),
            "profit_earlier": money(now.earlier),
            "suspense": money(-_single(ledgers, chart, now, "suspense")),
            "branch": money(-_single(ledgers, chart, now, "branch_divisions")),
        },
    }


def _single(ledgers, chart, col: Column, line: str) -> Decimal:
    return sum(
        (col.ledger.get(led.pk, ZERO) for led in ledgers if chart.line_of[led.group_id] == line),
        ZERO,
    )


def _pair(a: Decimal, b: Decimal | None) -> dict:
    return {"now": money(a), "before": money(b)}


def _row(kind, pk, name, depth, a, b) -> dict:
    return {"kind": kind, "id": pk, "name": name, "depth": depth} | _pair(a, b)


def _note_rows(chart: Chart, ledgers, key, liability, now, before, line_of=None) -> list[dict]:
    """The groups and ledgers behind a line: each group that starts the line
    (one whose parent goes elsewhere) and the groups and ledgers under it with
    an amount on either date. A line made of one group lists that group's
    ledgers directly, its sub-groups as headings."""
    if key in (THIS_YEAR, EARLIER):
        return []
    line_of = line_of if line_of is not None else chart.line_of
    by_group: dict[int, list[Ledger]] = defaultdict(list)
    for led in ledgers:
        by_group[led.group_id].append(led)
    roots = [
        g
        for g in chart.groups.values()
        if line_of[g.pk] == key and (g.parent_id is None or line_of[g.parent_id] != key)
    ]
    roots.sort(key=lambda g: (g.sequence, g.name.lower()))

    def amt(led: Ledger) -> tuple[Decimal, Decimal | None]:
        a = now.ledger.get(led.pk, ZERO)
        b = before.ledger.get(led.pk, ZERO) if before else None
        return (-a if liability else a), (None if b is None else (-b if liability else b))

    def walk(g: LedgerGroup, depth: int) -> tuple[list[dict], Decimal, Decimal | None]:
        rows: list[dict] = []
        ta, tb = ZERO, (ZERO if before else None)
        for led in by_group.get(g.pk, []):
            a, b = amt(led)
            if a or b:
                rows.append(_row("ledger", led.pk, led.name, depth, a, b))
                ta += a
                if tb is not None:
                    tb += b
        for child in chart.kids.get(g.pk, []):
            if line_of[child.pk] != key:
                continue
            sub, a, b = walk(child, depth + 1)
            if sub:
                rows.append(_row("group", child.pk, child.name, depth, a, b))
                rows.extend(sub)
                ta += a
                if tb is not None:
                    tb += b
        return rows, ta, tb

    out: list[dict] = []
    if len(roots) == 1:
        out, _, _ = walk(roots[0], 0)
        return out
    for g in roots:
        sub, a, b = walk(g, 1)
        if sub:
            out.append(_row("group", g.pk, g.name, 0, a, b))
            out.extend(sub)
    return out


def _dmy(d: date) -> str:
    return d.strftime("%d-%m-%Y")


def _registration(company: Company) -> str:
    """ "LLPIN : AAN-2511" or "CIN : …" under the name on the print."""
    if not company.cin:
        return ""
    return f"{'LLPIN' if company.entity_type == Company.LLP else 'CIN'} : {company.cin}"


def _signature(company: Company) -> dict:
    """Who signs: the LLP's designated partners, the board's directors …"""
    kind = company.entity_type
    if kind == Company.LLP:
        return {"for": "For and on behalf of the LLP", "signers": ["Designated Partner"] * 2}
    if kind == Company.PARTNERSHIP:
        return {"for": f"For {company.name}", "signers": ["Partner", "Partner"]}
    if kind == Company.PROPRIETORSHIP:
        return {"for": f"For {company.name}", "signers": ["Proprietor"]}
    if kind in (Company.PRIVATE, Company.PUBLIC, Company.OPC):
        return {"for": "For and on behalf of the Board of Directors", "signers": ["Director"] * 2}
    return {"for": f"For {company.name}", "signers": ["Authorised Signatory"]}


def profit_and_loss(
    company: Company, start: date, end: date, compare: tuple[date, date] | None
) -> dict:
    """Income and expenses in a period, in the Schedule III form, with the same
    period a year before beside it. The notes carry on from the Balance Sheet
    as on To, as they print one after the other."""
    chart = Chart.of(company)
    ledgers = list(Ledger.objects.filter(company=company).order_by("name"))
    if compare is not None and compare[1] < company.books_start:
        compare = None
    pl = [led for led in ledgers if chart.pl_line_of.get(led.group_id)]

    def moves(a: date, b: date) -> Column:
        got = balances(company, b, a)
        kept = {led.pk: got[led.pk] for led in pl if got.get(led.pk)}
        return Column(b, a, kept, ZERO, ZERO)

    now = moves(start, end)
    before = moves(*compare) if compare else None
    sheet = balance_sheet(company, end, compare[1] if compare else None)
    first = len(sheet["notes"]) + 1
    notes: list[dict] = []
    line_of = chart.pl_line_of

    def total(col: Column | None, key: str, income: bool) -> Decimal | None:
        if col is None:
            return None
        v = sum((col.ledger.get(led.pk, ZERO) for led in pl if line_of[led.group_id] == key), ZERO)
        return -v if income else v

    def line(key: str, label: str, income: bool, letter: str) -> dict | None:
        a, b = total(now, key, income), total(before, key, income)
        if not a and not b:
            return None
        number = first + len(notes)
        rows = _note_rows(chart, ledgers, key, income, now, before, line_of)
        notes.append({"number": number, "line": key, "title": label, "rows": rows} | _pair(a, b))
        return {
            "kind": "line",
            "key": key,
            "label": label,
            "letter": letter,
            "note": number,
        } | _pair(a, b)

    def add(x: Decimal | None, y: Decimal | None) -> Decimal | None:
        return None if x is None else x + (y or ZERO)

    income_lines = [r for r in (line(k, n, True, roman) for roman, k, n in PL_INCOME) if r]
    inc_a = sum((Decimal(r["now"]) for r in income_lines), ZERO)
    inc_b = sum((Decimal(r["before"]) for r in income_lines), ZERO) if before else None
    letters = iter(LETTERS)
    expense_lines = []
    for key, name in PL_EXPENSES:
        row = line(key, name, False, "")
        if row:
            expense_lines.append(row | {"letter": next(letters)})
    exp_a = sum((Decimal(r["now"]) for r in expense_lines), ZERO)
    exp_b = sum((Decimal(r["before"]) for r in expense_lines), ZERO) if before else None
    pbt_a = inc_a - exp_a
    pbt_b = None if before is None else inc_b - exp_b
    tax = line("tax", "Current and Deferred Tax", False, "1")
    tax_a = Decimal(tax["now"]) if tax else ZERO
    tax_b = (Decimal(tax["before"]) if tax else ZERO) if before else None
    profit_a = pbt_a - tax_a
    profit_b = None if before is None else pbt_b - tax_b

    # Checks: the profit is the one the Balance Sheet shows when the period is
    # the year so far; stock at the start and end from the books.
    year_start = fiscal_year_start(end, company.fiscal_year_start_month)
    stock = [led.pk for led in ledgers if chart.line_of[led.group_id] == "stock_in_hand"]
    at_end = balances(company, end)
    at_start = balances(company, start - timedelta(days=1))
    opening = sum((at_start.get(pk, ZERO) for pk in stock), ZERO)
    closing = sum((at_end.get(pk, ZERO) for pk in stock), ZERO)
    revenue = next((Decimal(r["now"]) for r in income_lines if r["key"] == "revenue"), ZERO)
    goods = sum(
        (Decimal(r["now"]) for r in expense_lines if r["key"] in ("materials", "stock_in_trade")),
        ZERO,
    )
    sheet_profit = sheet["checks"]["profit_this_year"] if start == year_start else None
    return {
        "company_name": company.name,
        "registration": _registration(company),
        "signature": _signature(company),
        "from": start,
        "to": end,
        "compare_from": compare[0] if compare else None,
        "compare_to": compare[1] if compare else None,
        "income": income_lines,
        "total_income": _pair(inc_a, inc_b),
        "expenses": expense_lines,
        "total_expenses": _pair(exp_a, exp_b),
        "before_tax": _pair(pbt_a, pbt_b),
        "tax": tax,
        "profit": _pair(profit_a, profit_b),
        "notes": notes,
        "first_note": first,
        "checks": {
            "balance_sheet_profit": sheet_profit,
            "matches_balance_sheet": sheet_profit is None or Decimal(sheet_profit) == profit_a,
            "opening_stock": money(opening),
            "closing_stock": money(closing),
            "gross_profit": money(revenue - goods),
            "margin": (str((profit_a / revenue * 100).quantize(CENT)) if revenue else None),
        },
    }


def _period_asked(request, company) -> tuple[date, date, tuple[date, date] | None]:
    """From (default the start of the year To falls in), To (default today) and
    Compare With: the same period a year before (default) or "none"."""
    from posting.reports import _day

    end = _day(request, "to", date.today())
    start = _day(request, "from", fiscal_year_start(end, company.fiscal_year_start_month))
    if start > end:
        from rest_framework.exceptions import ValidationError

        raise ValidationError({"from": "From is after To."})
    if request.query_params.get("compare") == "none":
        return start, end, None
    return start, end, (_year_back(start), _year_back(end))


def _year_back(d: date) -> date:
    try:
        return d.replace(year=d.year - 1)
    except ValueError:  # 29 February
        return d.replace(year=d.year - 1, day=28)


def _asked(request, company) -> tuple[date, date | None]:
    """As On (default today) and Compare With: a date, "none", or the same day
    a year before (the default)."""
    from posting.reports import _day

    on = _day(request, "as_on", date.today())
    raw = request.query_params.get("compare", "")
    if raw == "none":
        return on, None
    if raw:
        return on, _day(request, "compare", None)
    try:
        return on, on.replace(year=on.year - 1)
    except ValueError:  # 29 February
        return on, on.replace(year=on.year - 1, day=28)


class BalanceSheetView(APIView):
    """GET companies/<id>/balance-sheet/?as_on=&compare=(date|none)"""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see_books(request)
        company = _company(request, pk)
        on, compare = _asked(request, company)
        return Response(balance_sheet(company, on, compare))


class ProfitAndLossView(APIView):
    """GET companies/<id>/profit-and-loss/?from=&to=&compare=(none)"""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _see_books(request)
        company = _company(request, pk)
        start, end, compare = _period_asked(request, company)
        return Response(profit_and_loss(company, start, end, compare))
