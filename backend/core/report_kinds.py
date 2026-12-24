"""The reports that can be mailed on a schedule (core/report_schedules.py).

Each report registers once with `register(Report(...))`. Its `build` makes the
report on the server, for one run, as the person who made the schedule: the
print / Excel tables (core/printout.py sheets) and, where the report has a
coloured print of its own, that PDF. Most builds call the report's own screen
API (`fetch`), so the same filters, rights and checks apply as on the screen.

A report is either for one company (`company=True`) or for the whole group,
and either "as on" one day (`dates=("as_on",)`) or for a period
(`dates=("from", "to")`); the scheduler fills those from the schedule's Period.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from core import printout

# The permission codes of the screens (kept here as text, so this file does not
# load every app on import).
SEE_STOCK = "stock.view"
SEE_PURCHASE = "purchase.view"
SEE_SALES = "sales.view"
SEE_BOOKS = "accounts.view"


class Refused(Exception):
    """The report could not be made for this person, in words they can act on."""


@dataclass
class Run:
    user: object
    company: object | None
    params: dict  # the schedule's filters with the period's dates filled in
    start: datetime.date | None
    end: datetime.date


@dataclass
class Built:
    scope: str
    sheets: list[dict]
    rows: int
    pdf: bytes | None = None  # the report's own print; else made from the sheets
    summary: str = ""  # one line for the mail, e.g. "14 suppliers · Due ₹3,42,610.00"


@dataclass
class Report:
    key: str
    title: str
    page: str  # the screen, e.g. "stock-summary" (#/companies/<id>/<page>)
    build: Callable[[Run], Built]
    need: str
    company: bool = True
    module: str = ""  # the company must use this module (purchase, sales)
    dates: tuple[str, ...] = ("as_on",)
    party: str = ""  # a filter holding a customer whose contacts are offered as recipients

    @property
    def ranged(self) -> bool:
        return len(self.dates) == 2


REPORTS: dict[str, Report] = {}


def register(report: Report) -> Report:
    REPORTS[report.key] = report
    return report


def get(key: str) -> Report:
    report = REPORTS.get(key)
    if report is None:
        raise ValidationError({"report": ["This report cannot be mailed on a schedule."]})
    return report


def refusal(report: Report, user, company) -> str:
    """Why this person may not have this report now; blank when they may."""
    from core.companies import visible_companies

    if not getattr(user, "is_active", False):
        return f"{user} is no longer an active user."
    if not user.can(report.need):
        return f"The role of {user} no longer allows the {report.title}."
    if report.company:
        if company is None or not visible_companies(user).filter(pk=company.pk).exists():
            return f"{user} can no longer open this company."
        if report.module and report.module not in company.modules:
            return f"{company.name} no longer uses this module."
    return ""


# Calling a report's own screen API --------------------------------------------------


def fetch(user, view, params: dict, **kwargs):
    """GET the report's API view as this person; the response (data or content)."""
    from rest_framework.test import APIRequestFactory, force_authenticate

    request = APIRequestFactory().get("/", {k: v for k, v in params.items() if v not in (None, "")})
    force_authenticate(request, user=user)
    response = view.as_view()(request, **kwargs)
    if hasattr(response, "render"):
        response.render()
    if response.status_code >= 400:
        raise Refused(_words(getattr(response, "data", None)) or "The report could not be made.")
    return response


def _words(data) -> str:
    if isinstance(data, dict):
        for value in data.values():
            text = _words(value)
            if text:
                return text
        return ""
    if isinstance(data, list):
        return _words(data[0]) if data else ""
    return str(data or "")


# Formatting ---------------------------------------------------------------------------


def dmy(d) -> str:
    if not d:
        return ""
    if isinstance(d, str):
        d = datetime.date.fromisoformat(d[:10])
    return d.strftime("%d-%m-%Y")


def rupees(v) -> str:
    return printout.indian(f"{Decimal(str(v or 0)):.2f}")


def count(n: int, one: str, many: str) -> str:
    return f"{n:,} {one if n == 1 else many}"


def _sheet(title: str, columns: list[str], rows: list[list[str]], text: list[int]) -> dict:
    return {"title": title, "columns": columns, "rows": rows, "text": text}


# Reports › Stock ---------------------------------------------------------------------


def _stock_summary(run: Run) -> Built:
    """One line per item, or with its batch and bin lines under it when the
    schedule was saved with "Show Batches and Bins" ticked ("lines" =
    "batches"; schedules saved before 2026-12-14 have no "lines" and keep
    every batch line, as they did)."""
    from posting.reports import StockSummaryView

    keys = ("as_on", "branch", "item", "companies", "origin", "certification")
    params = {k: run.params.get(k) for k in keys}
    data = fetch(run.user, StockSummaryView, params, pk=run.company.pk).data
    sheet = stock_summary_sheet(data["lines"], (run.params.get("lines") or "batches") == "batches")
    items = len({r["item"] for r in data["lines"]})
    total = data["total_value"]
    return Built(
        scope=f"{data['company_name']} · As on {dmy(run.end)}",
        sheets=[sheet],
        rows=items,
        summary=f"{count(items, 'item', 'items')} · Value ₹{rupees(total)}",
    )


def stock_summary_sheet(lines: list[dict], batches: bool) -> dict:
    """The Stock Summary's print: each item's total line, and with `batches`
    its batch and bin lines under it, the item line in bold (Sidharth,
    2026-12-14, preview mockups/stock-summary/8-stock-summary-print-preview.png)."""
    groups: dict[int, list[dict]] = {}
    for r in lines:
        groups.setdefault(r["item"], []).append(r)
    rows: list[list[str]] = []
    bold: list[int] = []
    total = Decimal(0)
    for parts in groups.values():
        first = parts[0]
        q = sum((Decimal(str(r["qty"])) for r in parts), Decimal(0))
        v = sum((Decimal(str(r["value"])) for r in parts), Decimal(0))
        total += v
        rate = rupees(v / q) if q else ""
        if not batches:
            rows.append(
                [
                    first["item_number"],
                    first["item_name"],
                    first["item_group"],
                    first["brand"],
                    first["unit"],
                    printout.indian(_qty(q)),
                    rate,
                    rupees(v),
                ]  # fmt: skip
            )
            continue
        bold.append(len(rows))
        under = " · ".join(x for x in (first["item_group"], first["brand"]) if x)
        name = f"{first['item_name']}\n{under}" if under else first["item_name"]
        rows.append(
            [
                first["item_number"],
                name,
                "",
                "",
                first["unit"],
                printout.indian(_qty(q)),
                rate,
                rupees(v),
            ]
        )
        for r in parts:
            batch = f"Batch {r['batch']}" if r["batch"] else "No batch"
            rows.append(
                [
                    "",
                    batch,
                    # With All Companies, the company's short name first (2026-12-21).
                    " · ".join(x for x in (r.get("company_abbr"), r["warehouse"]) if x),
                    r["bin"],
                    "",
                    printout.indian(_qty(r["qty"])),
                    rupees(r["rate"]) if r["rate"] else "",
                    rupees(r["value"]),
                ]  # fmt: skip
            )
    rows.append(["Total", "", "", "", "", "", "", rupees(total)])
    if batches:
        middle = ["Item Name / Batch", "Warehouse", "Bin"]
    else:
        middle = ["Item Name", "Item Group", "Brand"]
    return {
        "title": "Stock Summary",
        "columns": ["Item No", *middle, "Unit", "Quantity", "Rate ₹", "Value ₹"],
        "rows": rows,
        "text": [0, 1, 2, 3, 4],
        "bold": bold,
    }


def _qty(v) -> str:
    text = f"{Decimal(str(v)):.6f}".rstrip("0").rstrip(".")
    return text or "0"


def _customer_party(run: Run):
    from core import customer_item_stock

    raw = str(run.params.get("customer") or "")
    if not raw.isdigit():
        raise Refused("The schedule has no customer.")
    try:
        return customer_item_stock.customer(int(raw))
    except Exception as exc:
        raise Refused(_words(getattr(exc, "detail", None)) or str(exc)) from exc


def _customer_stock(run: Run) -> Built:
    from core import customer_item_stock

    party = _customer_party(run)
    sheets = customer_item_stock.sheets(party, run.end)
    rows = sum(len(s["rows"]) for s in sheets)
    return Built(
        scope=f"{party.name} · As on {dmy(run.end)} · all group companies",
        sheets=sheets,
        rows=rows,
        summary=count(rows, "item and batch", "items and batches"),
    )


def _customer_summary(run: Run) -> Built:
    from core import customer_item_summary

    party = _customer_party(run)
    sheets = customer_item_summary.sheets(party, run.start, run.end)
    rows = sum(len(s["rows"]) for s in sheets)
    return Built(
        scope=f"{party.name} · {dmy(run.start)} to {dmy(run.end)} · all group companies",
        sheets=sheets,
        rows=rows,
        summary=count(rows, "item", "items"),
    )


# Accounts Payable and Receivable ----------------------------------------------------------

AGEING = {
    "view": "",
    "as_on": "",
    "age_by": "",
    "branch": "",
    "purchaser": "",
    "salesman": "",
    "group": "",
    "overdue": "",
    "over_limit": "",
}


def _ageing(run: Run, *, party: str, person: str, view, pdf_view) -> Built:
    params = {k: run.params.get(k) for k in AGEING}
    params["all"] = "1"
    bills = params.get("view") == "bills"
    data = fetch(run.user, view, params, pk=run.company.pk).data
    results, t, labels = data["results"], data["totals"], data["labels"]
    who = party.capitalize()
    if bills:
        columns = [
            who, "Bill No", "Our Entry", "Bill Date", "Due Date", "Bill Amount ₹", "TDS ₹",
            "Notes ₹", "Paid ₹", "Balance ₹", "Days Overdue", "Age",
        ]  # fmt: skip
        rows = [
            [
                r[party],
                r["bill_no"],
                r["our_no"],
                dmy(r["bill_date"]),
                dmy(r["due_date"]),
                rupees(r["amount"]),
                rupees(r["tds"]),
                rupees(r["dn"]),
                rupees(r["paid"]),
                rupees(r["balance"]),
                str(r["late"] or ""),
                r["age"],
            ]  # fmt: skip
            for r in results
        ]
        rows.append(
            ["Total", "", "", "", "", rupees(t["amount"]), rupees(t["tds"]), rupees(t["dn"]),
             rupees(t["paid"]), rupees(t["balance"]), "", ""]
        )  # fmt: skip
        text, due = [0, 1, 2, 3, 4, 11], t["balance"]
    else:
        columns = [who, "Code", "Credit Term", person.capitalize(), "Bills"]
        columns += [f"{label} ₹" for label in labels] + [
            "Total Due ₹",
            "Overdue ₹",
            "Oldest Overdue",
        ]
        rows = [
            [r[party], r["code"], r["term"], r.get(person, ""), str(r["bills"])]
            + [rupees(v) for v in r["b"]]
            + [rupees(r["due"]), rupees(r["overdue"]), str(r["oldest"] or "")]
            for r in results
        ]
        rows.append(
            ["Total", "", "", "", str(t["bills"])]
            + [rupees(v) for v in t["b"]]
            + [rupees(t["due"]), "", ""]
        )
        text, due = [0, 1, 2, 3], t["due"]
    layout = "bills" if bills else "summary"
    pdf = fetch(run.user, pdf_view, {**params, "layout": layout}, pk=run.company.pk).content
    aged = "Aged by Bill Date" if params.get("age_by") == "bill" else "Aged by Due Date"
    scope = " · ".join(
        x
        for x in (
            data["company_name"],
            f"As on {dmy(run.end)}",
            aged,
            "Overdue only" if params.get("overdue") == "1" else "",
        )
        if x
    )
    many = f"{party}s"
    counted = count(len({r.get(f"{party}_id", r.get("id")) for r in results}), party, many)
    return Built(
        scope=scope,
        sheets=[_sheet(data["company_name"], columns, rows, text)],
        rows=len(results),
        pdf=pdf,
        summary=f"{counted} · Due ₹{rupees(due)}",
    )


def _payables(run: Run) -> Built:
    from buying.payables import PayablesView
    from buying.payables_pdf import PayablesPdfView

    return _ageing(
        run, party="supplier", person="purchaser", view=PayablesView, pdf_view=PayablesPdfView
    )


def _receivables(run: Run) -> Built:
    from selling.receivables import ReceivablesView
    from selling.receivables_pdf import ReceivablesPdfView

    return _ageing(
        run, party="customer", person="salesman", view=ReceivablesView, pdf_view=ReceivablesPdfView
    )


# Reports › Purchase -----------------------------------------------------------------------

REGISTER_FILTERS = ("from", "to", "branch", "kind", "debit_notes", "split", "rcm", "sort")


def _purchase_register(run: Run) -> Built:
    from buying.register import PurchaseRegisterPdfView, PurchaseRegisterView

    params = {k: run.params.get(k) for k in REGISTER_FILTERS}
    data = fetch(run.user, PurchaseRegisterView, {**params, "all": "1"}, pk=run.company.pk).data
    results, t = data["results"], data["totals"]
    money = ("taxable", "cgst", "sgst", "igst", "round_off", "total", "tds")
    columns = [
        "Entry No", "Date", "Supplier", "GSTIN", "Bill No", "Bill Date", "Type", "Branch",
        "Taxable ₹", "CGST ₹", "SGST ₹", "IGST ₹", "Round Off ₹", "Total ₹", "TDS ₹",
    ]  # fmt: skip
    rows = [
        [
            r["number"],
            dmy(r["date"]),
            r["supplier"],
            r["gstin"],
            r["bill_no"],
            dmy(r["bill_date"]),
            r["type"],
            r["branch"],
        ]  # fmt: skip
        + [rupees(r[k]) for k in money]
        for r in results
    ]
    rows.append(["Total", "", "", "", "", "", "", ""] + [rupees(t[k]) for k in money])
    pdf = fetch(run.user, PurchaseRegisterPdfView, params, pk=run.company.pk).content
    return Built(
        scope=f"{data['company_name']} · {dmy(run.start)} to {dmy(run.end)}",
        sheets=[_sheet("Purchase Register", columns, rows, list(range(8)))],
        rows=len(results),
        pdf=pdf,
        summary=f"{count(t['bills'], 'bill', 'bills')} · Total ₹{rupees(t['total'])}",
    )


SALES_REGISTER_FILTERS = ("from", "to", "branch", "kind", "salesman", "credit_notes", "split")
SALES_REGISTER_FILTERS += ("sort",)


def _sales_register(run: Run) -> Built:
    from selling.register import SalesRegisterPdfView, SalesRegisterView

    params = {k: run.params.get(k) for k in SALES_REGISTER_FILTERS}
    data = fetch(run.user, SalesRegisterView, {**params, "all": "1"}, pk=run.company.pk).data
    results, t = data["results"], data["totals"]
    money = ("taxable", "cgst", "sgst", "igst", "round_off", "total")
    columns = [
        "Invoice No", "Date", "Customer", "GSTIN", "Place of Supply", "Type", "Branch",
        "Taxable ₹", "CGST ₹", "SGST ₹", "IGST ₹", "Round Off ₹", "Total ₹", "E-invoice",
    ]  # fmt: skip
    rows = [
        [r["number"], dmy(r["date"]), r["customer"], r["gstin"], r["pos"], r["type"], r["branch"]]
        + [rupees(r[k]) for k in money]
        + ["Yes" if r["irn"] else ""]
        for r in results
    ]
    rows.append(["Total", "", "", "", "", "", ""] + [rupees(t[k]) for k in money] + [""])
    pdf = fetch(run.user, SalesRegisterPdfView, params, pk=run.company.pk).content
    return Built(
        scope=f"{data['company_name']} · {dmy(run.start)} to {dmy(run.end)}",
        sheets=[_sheet("Sales Register", columns, rows, list(range(7)) + [13])],
        rows=len(results),
        pdf=pdf,
        summary=f"{count(t['invoices'], 'invoice', 'invoices')} · Total ₹{rupees(t['total'])}",
    )


register(
    Report(
        "sales-register",
        "Sales Register",
        "sales-register",
        _sales_register,
        SEE_SALES,
        module="sales",
        dates=("from", "to"),
    )
)


GROSS_MARGIN_FILTERS = ("from", "to", "view", "group", "customer", "salesman", "branch")
GROSS_MARGIN_FILTERS += ("notes", "sort")


def _gross_margin(run: Run) -> Built:
    from selling.gross_margin import GrossMarginPdfView, GrossMarginView

    params = {k: run.params.get(k) for k in GROSS_MARGIN_FILTERS}
    data = fetch(run.user, GrossMarginView, {**params, "all": "1"}, pk=run.company.pk).data
    results, t = data["results"], data["totals"]
    view = data["view"]
    first = {"item": "Item", "invoice": "Invoice", "customer": "Customer"}[view]
    columns = [first, "Customer" if view == "invoice" else "Group / Salesman", "Qty", "Sales ₹"]
    columns += ["Cost of Goods Sold ₹", "Gross Margin ₹", "Margin %", "Last Year %"]

    def lead(r):
        if view == "item":
            return [f"{r['code']} {r['name']}", r["group"], f"{r['qty']} {r['unit']}"]
        if view == "invoice":
            return [f"{r['number']} {dmy(r['date'])}", r["customer"], ""]
        return [r["customer"], r["salesman"], ""]

    rows = [
        lead(r)
        + [rupees(r[k]) for k in ("sales", "cost", "margin")]
        + [r["pct"] or "", r["last_year"] or ""]
        for r in results
    ]
    rows.append(["Total", "", ""] + [rupees(t[k]) for k in ("sales", "cost", "margin")])
    rows[-1] += [t["pct"] or "", ""]
    pdf = fetch(run.user, GrossMarginPdfView, params, pk=run.company.pk).content
    return Built(
        scope=f"{data['company_name']} · {dmy(run.start)} to {dmy(run.end)}",
        sheets=[_sheet("Gross Margin", columns, rows, [0, 1, 2])],
        rows=len(results),
        pdf=pdf,
        summary=f"Margin ₹{rupees(t['margin'])} on ₹{rupees(t['sales'])} ({t['pct'] or 0}%)",
    )


CUSTOMER_SALES_FILTERS = ("from", "to", "compare", "salesman", "state", "group", "branch")
CUSTOMER_SALES_FILTERS += ("notes", "same_pan", "sort")


def _customer_sales(run: Run) -> Built:
    from selling.customer_summary import CustomerSummaryPdfView, CustomerSummaryView

    params = {k: run.params.get(k) for k in CUSTOMER_SALES_FILTERS}
    data = fetch(run.user, CustomerSummaryView, {**params, "all": "1"}, pk=run.company.pk).data
    results, t = data["results"], data["totals"]
    money = ("taxable", "gst", "notes", "net")
    columns = ["Customer", "GSTIN", "State", "Salesman", "Invoices", "Taxable ₹", "GST ₹"]
    columns += ["Credit Notes ₹", "Net Sales ₹", "Share %", "Change %", "Still Owed ₹"]
    columns += ["Overdue ₹", "Last Invoice", "Grade"]
    rows = [
        [r["name"], r["gstin"], r["state"], r["salesman"], str(r["invoices"])]
        + [rupees(r[k]) for k in money]
        + [r["share"], r["change"] or "", rupees(r["owed"]), rupees(r["overdue"])]
        + [dmy(r["last"]), r["grade"]]
        for r in results
    ]
    rows.append(
        ["Total", "", "", "", str(t["invoices"])]
        + [rupees(t[k]) for k in money]
        + ["", "", rupees(t["owed"]), rupees(t["overdue"]), "", ""]
    )
    pdf = fetch(run.user, CustomerSummaryPdfView, params, pk=run.company.pk).content
    return Built(
        scope=f"{data['company_name']} · {dmy(run.start)} to {dmy(run.end)}",
        sheets=[_sheet("Customer-wise Sales Summary", columns, rows, [0, 1, 2, 3, 13, 14])],
        rows=len(results),
        pdf=pdf,
        summary=f"{count(len(results), 'customer', 'customers')} · Net ₹{rupees(t['net'])}",
    )


register(
    Report(
        "gross-margin",
        "Gross Margin",
        "gross-margin",
        _gross_margin,
        SEE_BOOKS,
        module="sales",
        dates=("from", "to"),
    )
)


register(
    Report(
        "customer-sales-summary",
        "Customer-wise Sales Summary",
        "customer-sales-summary",
        _customer_sales,
        SEE_SALES,
        module="sales",
        dates=("from", "to"),
    )
)


QUIET_FILTERS = ("as_on", "times", "min", "salesman", "group", "sort")


def _customers_quiet(run: Run) -> Built:
    from selling.customers_quiet import CustomersQuietPdfView, CustomersQuietView

    params = {k: run.params.get(k) for k in QUIET_FILTERS}
    data = fetch(run.user, CustomersQuietView, {**params, "all": "1"}, pk=run.company.pk).data
    results, s = data["results"], data["summary"]
    columns = ["Customer", "Salesman", "Last Order", "Days Since", "Usual Gap (Days)"]
    columns += ["Overdue By", "Last 12 Months ₹", "Used to Buy"]
    rows = [
        [r["name"], r["salesman"], dmy(r["last"]), str(r["days"]), str(r["gap"])]
        + [f"{r['overdue']}×", rupees(r["sales"]), r["used"]]
        for r in results
    ]
    rows.append(["Total", "", "", "", "", "", rupees(data["totals"]["sales"]), ""])
    pdf = fetch(run.user, CustomersQuietPdfView, params, pk=run.company.pk).content
    return Built(
        scope=f"{data['company_name']} · as on {dmy(run.end)}",
        sheets=[_sheet("Customers Gone Quiet", columns, rows, [0, 1, 2, 7])],
        rows=len(results),
        pdf=pdf,
        summary=f"{count(len(results), 'customer', 'customers')} gone quiet of {s['buying']}",
    )


register(
    Report(
        "customers-gone-quiet",
        "Customers Gone Quiet",
        "customers-gone-quiet",
        _customers_quiet,
        SEE_SALES,
        module="sales",
    )
)


ITEM_SALES_FILTERS = ("from", "to", "compare", "by", "group", "brand", "customer")
ITEM_SALES_FILTERS += ("salesman", "branch", "notes", "sort")


def _item_sales(run: Run) -> Built:
    from selling.item_analysis import ItemSalesAnalysisPdfView, ItemSalesAnalysisView

    params = {k: run.params.get(k) for k in ITEM_SALES_FILTERS}
    data = fetch(run.user, ItemSalesAnalysisView, {**params, "all": "1"}, pk=run.company.pk).data
    results = data["results"]
    columns = ["Code", "Name", "Group", "Qty Sold", "Unit", "Avg Rate ₹", "Last Rate ₹"]
    columns += ["Sales Value ₹", "Share %", "Change %", "Customers", "Top Customer"]
    rows = [
        [r["code"], r["name"], r["group"], r["qty"] or "", r["unit"]]
        + [rupees(r["avg"]) if r["avg"] else "", rupees(r["last_rate"]) if r["last_rate"] else ""]
        + [rupees(r["value"]), r["share"], r["value_change"] or "", str(r["customers"])]
        + [r["top_customer"]]
        for r in results
    ]
    rows.append(["Total", "", "", "", "", "", "", rupees(data["totals"]["value"])] + [""] * 4)
    pdf = fetch(run.user, ItemSalesAnalysisPdfView, params, pk=run.company.pk).content
    return Built(
        scope=f"{data['company_name']} · {dmy(run.start)} to {dmy(run.end)}",
        sheets=[_sheet("Item-wise Sales Analysis", columns, rows, [0, 1, 2, 4, 11])],
        rows=len(results),
        pdf=pdf,
        summary=f"{count(len(results), 'line', 'lines')} · "
        f"Sales ₹{rupees(data['totals']['value'])}",
    )


register(
    Report(
        "item-sales-analysis",
        "Item-wise Sales Analysis",
        "item-sales-analysis",
        _item_sales,
        SEE_SALES,
        module="sales",
        dates=("from", "to"),
    )
)


SALES_NOTE_FILTERS = ("from", "to", "branch", "kind", "reason", "customer", "salesman")
SALES_NOTE_FILTERS += ("by", "cancelled", "sort")


def _sales_returns(run: Run) -> Built:
    from selling.note_register import SalesNoteRegisterPdfView, SalesNoteRegisterView

    params = {k: run.params.get(k) for k in SALES_NOTE_FILTERS}
    data = fetch(run.user, SalesNoteRegisterView, {**params, "all": "1"}, pk=run.company.pk).data
    results, t = data["results"], data["totals"]
    money = ("taxable", "gst", "total", "cost")
    if data["by"] == "note":
        columns = [
            "Date", "Credit Note", "Customer", "GSTIN", "Against Invoice", "Kind", "Reason",
            "Taxable ₹", "GST ₹", "Total ₹", "Goods Back at Cost ₹", "E-invoice",
        ]  # fmt: skip
        rows = [
            [dmy(r["date"]), r["number"], r["customer"], r["gstin"], r["invoice"]]
            + [r["kind_name"], r["reason_name"]]
            + [rupees(r[k]) for k in money]
            + [r["irn_label"]]
            for r in results
        ]
        rows.append(["Total", "", "", "", "", "", ""] + [rupees(t[k]) for k in money] + [""])
        text = list(range(7)) + [11]
    else:
        columns = ["Name", "Notes", "Taxable ₹", "GST ₹", "Total ₹", "Goods Back at Cost ₹"]
        rows = [[r["name"], str(r["notes"])] + [rupees(r[k]) for k in money] for r in results]
        rows.append(["Total", str(t["lines"])] + [rupees(t[k]) for k in money])
        text = [0]
    pdf = fetch(run.user, SalesNoteRegisterPdfView, params, pk=run.company.pk).content
    return Built(
        scope=f"{data['company_name']} · {dmy(run.start)} to {dmy(run.end)}",
        sheets=[_sheet("Sales Returns and Credit Notes", columns, rows, text)],
        rows=len(results),
        pdf=pdf,
        summary=f"{count(t['lines'], 'credit note', 'credit notes')} · Total ₹{rupees(t['total'])}",
    )


register(
    Report(
        "sales-returns-credit-notes",
        "Sales Returns and Credit Notes",
        "sales-returns-credit-notes",
        _sales_returns,
        SEE_SALES,
        module="sales",
        dates=("from", "to"),
    )
)


register(
    Report(
        "customer-item-stock",
        "Customer Item Stock Report",
        "customer-item-stock",
        _customer_stock,
        SEE_STOCK,
        company=False,
        party="customer",
    )
)
register(
    Report(
        "customer-item-summary",
        "Customer Item Summary",
        "customer-item-summary",
        _customer_summary,
        SEE_STOCK,
        company=False,
        dates=("from", "to"),
        party="customer",
    )
)
register(Report("stock-summary", "Stock Summary", "stock-summary", _stock_summary, SEE_STOCK))


def _item_setup(run: Run) -> Built:
    from stock.item_setup import ItemSetupCheckView

    keys = ("items", "branch", "check", "area", "group", "fulfilment", "skipped")
    params = {k: run.params.get(k) for k in keys}
    params["all"] = "1"
    data = fetch(run.user, ItemSetupCheckView, params, pk=run.company.pk).data
    lines = data["results"]
    columns = ["Item Code", "Item Name", "Item Group", "Main Fulfilment", "Missing", "Count"]
    rows = [
        [
            r["item_number"],
            r["name"],
            r["group"],
            r["fulfilment"],
            ", ".join(m["label"] for m in r["marks"] if not m["skipped"]),
            str(r["count"]),
        ]
        for r in lines
    ]
    which = "Items in use" if data["items"] == "in_use" else "All active items"
    return Built(
        scope=f"{data['company_name']} · {which} · As on {dmy(run.end)}",
        sheets=[_sheet("Item Setup Check", columns, rows, list(range(5)))],
        rows=len(lines),
        summary=f"{count(len(lines), 'item', 'items')} with setup missing",
    )


register(Report("item-setup-check", "Item Setup Check", "item-setup-check", _item_setup, SEE_STOCK))
register(
    Report(
        "accounts-payable",
        "Accounts Payable",
        "accounts-payable",
        _payables,
        SEE_PURCHASE,
        module="purchase",
    )
)
register(
    Report(
        "accounts-receivable",
        "Accounts Receivable",
        "accounts-receivable",
        _receivables,
        SEE_SALES,
        module="sales",
    )
)


def _pending_despatch(run: Run) -> Built:
    """Reports › Sales › Pending Despatch: picked pick lists not yet sent."""
    from selling.sales_reports import PendingDespatchView

    params = {k: run.params.get(k) for k in ("branch", "late", "sort")}
    data = fetch(run.user, PendingDespatchView, {**params, "all": "1"}, pk=run.company.pk).data
    results, t = data["results"], data["totals"]
    columns = [
        "Pick List", "Order", "Customer", "Item", "Branch", "Picked On", "Waiting Days",
        "Delivery By", "Days Late", "Bags", "Qty", "Value ₹", "Delivery Note",
    ]  # fmt: skip
    rows = [
        [
            r["number"],
            r["order"],
            r["customer"],
            r["item"],
            r["branch"],
            dmy(r["picked"]),
            "" if r["waiting"] is None else str(r["waiting"]),
            dmy(r["delivery"]),
            str(r["late"] or ""),
            str(r["bags"]),
            f"{r['qty']} {r['unit']}".strip(),
            rupees(r["value"]),
            "Draft" if r["draft"] else "None yet",
        ]
        for r in results
    ]
    rows.append(["Total", "", "", "", "", "", "", "", "", "", "", rupees(t["value"]), ""])
    return Built(
        scope=f"{data['company_name']} · As on {dmy(run.end)}",
        sheets=[_sheet("Pending Despatch", columns, rows, [0, 1, 2, 3, 4, 5, 7, 12])],
        rows=len(results),
        summary=f"{count(t['lists'], 'pick list', 'pick lists')} · {t['late']} late · "
        f"Value ₹{rupees(t['value'])}",
    )


register(
    Report(
        "pending-despatch",
        "Pending Despatch",
        "pending-despatch",
        _pending_despatch,
        SEE_SALES,
        module="sales",
    )
)
register(
    Report(
        "purchase-register",
        "Purchase Register",
        "purchase-register",
        _purchase_register,
        SEE_PURCHASE,
        module="purchase",
        dates=("from", "to"),
    )
)


def _complaint_analysis(run: Run) -> Built:
    from buying.complaint_analysis import ComplaintAnalysisView

    params = {k: run.params.get(k) for k in ("from", "to", "by", "type", "supplier")}
    data = fetch(run.user, ComplaintAnalysisView, params, pk=run.company.pk).data
    bills = data["has_bills"]
    columns = [data["by_label"]] + (
        ["Bills", "Complaints", "% of Bills"] if bills else ["Complaints"]
    )
    columns += [data["main_label"], "Open", "Value Affected ₹", "Recovered ₹"]
    columns += ["Avg Days to Settle", "Last Complaint"]
    rows = []
    for r in data["rows"]:
        counts = [str(r["bills"]), str(r["complaints"]), f"{r['pct']}%" if r["pct"] else ""]
        rows.append(
            [r["label"]]
            + (counts if bills else [str(r["complaints"])])
            + [r["main"], str(r["open"]), rupees(r["value"]), rupees(r["recovered"])]
            + [r["avg_days"] or "", dmy(r["last"])]
        )
    t = data["summary"]
    total = [str(t["bills"]), str(t["complaints"]), f"{t['pct']}%" if t["pct"] else ""]
    rows.append(
        ["Total"]
        + (total if bills else [str(t["complaints"])])
        + ["", str(t["open"]), rupees(t["value"]), rupees(t["recovered"]), t["avg_days"] or "", ""]
    )
    text = [0, 4 if bills else 2]
    return Built(
        scope=f"{data['company_name']} · {dmy(run.start)} to {dmy(run.end)} "
        f"· By {data['by_label']}",
        sheets=[_sheet("Supplier Complaints Analysis", columns, rows, text)],
        rows=len(data["rows"]),
        summary=f"{count(t['complaints'], 'complaint', 'complaints')} · {t['open']} open · "
        f"Affected ₹{rupees(t['value'])}",
    )


register(
    Report(
        "supplier-complaints-analysis",
        "Supplier Complaints Analysis",
        "supplier-complaints-analysis",
        _complaint_analysis,
        SEE_PURCHASE,
        module="purchase",
        dates=("from", "to"),
    )
)
