"""Entries From ERPNext, one month at a time (Admin › Migration Tools; preview
mockups/erpnext-entries/1, approved by Sidharth 2026-12-03).

A month file is an Excel workbook made from the ERPNext database backup, one
sheet per kind of line, every line naming its entry by ERPNext's "Type" and
"Number":

- Entries: Type, Purpose, Number, Posting Date, Party Type, Party, Bill No,
  Bill Date, Due Date, Grand Total, Remarks
- Items: Type, Number, Item Code, Item Name, Batch, Qty, Unit, Rate, Amount, Tax Amount
- GL: Type, Number, Account, Debit, Credit, Party Type, Party, Against, Remarks
- Stock: Type, Number, Item Code, Warehouse, Batch, Qty, Value (signed)
- Trial Balance (for the check): Account, Debit, Credit, the closing balances
  at the month end
- Stock Balance (for the check): Item Code, Warehouse, Batch, Qty, Value at the
  month end

Names are found as follows: items by their item number (ERPNext's item code,
kept by the item import), parties through the customers and suppliers import
(core.MigrationLink) or by name, a GL line with a party in that party's own
customer or supplier ledger, other accounts and warehouses through the name
map (sheets "Accounts" and "Warehouses", kept as MigrationLinks) or else by
their name without ERPNext's " - ABBR" ending. A warehouse may map to a branch
(its default store) or to a place in it, written "Branch › Place".

The check finds every name and plays the month's stock through, so nothing is
imported until every line is right. The import then makes one ErpnextEntry
per entry (core.erpnext_entries.make_entry), STEP entries a request, and the
screen asks for the next step until the month is in; leaving the page and
coming back carries on. At the end MyERP's balances at the month end are
compared with ERPNext's trial balance and stock balance. Months come oldest
first, from the month the books begin; only the latest month can be removed
again (its entries are cancelled, newest first).
"""

from __future__ import annotations

import calendar
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db.models import Count, Sum
from django.utils import timezone
from rest_framework.exceptions import ParseError, PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import Signed, _company
from core.erpnext import _find, _key
from core.erpnext_entries import EntryData, ItemLine, LedgerLine, StockRow, cancel_entry, make_entry
from core.exchange import _date, read_tables
from core.models import (
    Batch,
    Company,
    ErpnextEntry,
    ErpnextEntryLedgerLine,
    ErpnextMonth,
    Item,
    Ledger,
    MigrationLink,
    Party,
    WarehouseLocation,
)
from posting.models import GLEntry, StockMove
from tenancy.context import require_tenant, tenant_atomic

SOURCE = "erpnext"
STEP = 50  # entries a request: each posts through the posting engine
MAX_BYTES = 40 * 1024 * 1024
ZERO = Decimal("0")
ABBR_RE = re.compile(r"\s+-\s+[A-Za-z0-9&.]{1,12}$")  # ERPNext's " - AOL" company ending

KEY = {"type": ("type", "voucher type", "doctype"), "number": ("number", "voucher no", "id")}
ENTRIES = {
    **KEY,
    "purpose": ("purpose", "stock entry type"),
    "date": ("posting date", "date"),
    "party_type": ("party type",),
    "party": ("party", "supplier", "customer"),
    "bill_no": ("bill no", "supplier invoice no"),
    "bill_date": ("bill date", "supplier invoice date"),
    "due_date": ("due date",),
    "total": ("grand total", "total"),
    "remarks": ("remarks",),
}
ITEMS = {
    **KEY,
    "item": ("item code", "item"),
    "item_name": ("item name",),
    "batch": ("batch", "batch no"),
    "qty": ("qty", "quantity"),
    "unit": ("unit", "uom"),
    "rate": ("rate",),
    "amount": ("amount",),
    "tax": ("tax amount", "gst", "tax"),
}
GL = {
    **KEY,
    "account": ("account",),
    "debit": ("debit",),
    "credit": ("credit",),
    "party_type": ("party type",),
    "party": ("party",),
    "against": ("against voucher", "against"),
    "remarks": ("remarks",),
}
STOCK = {
    **KEY,
    "item": ("item code", "item"),
    "warehouse": ("warehouse",),
    "batch": ("batch", "batch no"),
    "qty": ("qty", "actual qty", "qty change"),
    "value": ("value", "stock value difference"),
}
TB = {
    "account": ("account",),
    "debit": ("closing debit", "debit"),
    "credit": ("closing credit", "credit"),
}
BALANCE = {
    "item": ("item code", "item"),
    "warehouse": ("warehouse",),
    "batch": ("batch", "batch no"),
    "qty": ("qty", "balance qty"),
    "value": ("value", "balance value"),
}
SHEETS = {
    "entries": ("entries",),
    "items": ("items", "item lines"),
    "gl": ("gl", "gl entries", "ledger lines"),
    "stock": ("stock", "stock lines", "stock ledger"),
    "tb": ("trial balance",),
    "balance": ("stock balance",),
}
NEEDED = {"entries": ("type", "number", "date"), "items": ("type", "number"),
          "gl": ("type", "number", "account"), "stock": ("type", "number", "item", "warehouse"),
          "tb": ("account",), "balance": ("item", "warehouse")}  # fmt: skip
HEADS = {"entries": ENTRIES, "items": ITEMS, "gl": GL, "stock": STOCK, "tb": TB,
         "balance": BALANCE}  # fmt: skip
TITLES = {"entries": "Entries", "items": "Items", "gl": "GL", "stock": "Stock",
          "tb": "Trial Balance", "balance": "Stock Balance"}  # fmt: skip


def _num(text: str) -> Decimal:
    text = str(text or "").replace(",", "").strip()
    if not text:
        return ZERO
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f'"{text}" is not a number') from exc


def _day(text: str) -> date | None:
    text = str(text or "").strip()
    if not text:
        return None
    return date.fromisoformat(_date(text[:10]))


def month_end(first: date) -> date:
    return first.replace(day=calendar.monthrange(first.year, first.month)[1])


def _next(first: date) -> date:
    return date(first.year + (first.month == 12), first.month % 12 + 1, 1)


def _bare(name: str) -> str:
    """ERPNext's name without its company ending: "Stores - AOL" is "Stores"."""
    return ABBR_RE.sub("", name.strip())


class Problems(list):
    def add(self, sheet: str, row: int | str, number: str, problem: str) -> None:
        if len(self) < 2000:
            self.append({"sheet": sheet, "row": row, "number": number, "problem": problem})


def _rows(tables: list, what: str, problems: Problems) -> list[tuple[int, dict]]:
    """The sheet's rows as {field: text}, with their Excel row numbers."""
    found = [rows for title, rows in tables if _key(title) in SHEETS[what]]
    if not found:
        if what in ("entries",):
            problems.add(TITLES[what], "", "", f'The file has no sheet "{TITLES[what]}".')
        return []
    rows = found[0]
    if not rows:
        return []
    at = _find(rows[0], HEADS[what])
    missing = [f for f in NEEDED[what] if f not in at]
    if missing:
        problems.add(TITLES[what], 1, "", f"No column for {', '.join(missing)}.")
        return []
    out = []
    for n, row in enumerate(rows[1:], start=2):
        if not any(str(c).strip() for c in row):
            continue
        out.append((n, {f: (str(row[i]).strip() if i < len(row) else "") for f, i in at.items()}))
    return out


class Names:
    """Finds ERPNext's names among the company's MyERP records, once each."""

    def __init__(self, company: Company):
        self.company = company
        self.links = {
            (doctype, _key(name)): rid
            for doctype, name, rid in MigrationLink.objects.filter(source=SOURCE).values_list(
                "doctype", "name", "record_id"
            )
        }
        self.ledgers = {
            lg.pk: lg for lg in Ledger.objects.filter(company=company).select_related("party")
        }
        self.ledger_names = {_key(lg.name): lg.pk for lg in self.ledgers.values()}
        self.party_ledgers = {
            (lg.party_id, lg.party_side): lg.pk for lg in self.ledgers.values() if lg.party_id
        }
        self.places = {
            p.pk: p
            for p in WarehouseLocation.objects.filter(branch__company=company).select_related(
                "branch"
            )
        }
        self.branches = {_key(b.name): b for b in company.branches.all()}
        self._items: dict[str, Item | None] = {}
        self._parties: dict[tuple, Party | None] = {}
        self._places: dict[str, int | None] = {}
        self._accounts: dict[str, int | None] = {}

    def items(self, codes) -> None:
        wanted = {c for c in codes if c and _key(c) not in self._items}
        found = {_key(i.item_number): i for i in Item.objects.filter(item_number__in=wanted)}
        lower = {_key(c) for c in wanted} - set(found)
        if lower:
            for i in Item.objects.filter(
                item_number__iregex=r"^(" + "|".join(re.escape(c) for c in lower) + r")$"
            ):
                found[_key(i.item_number)] = i
        for c in wanted:
            self._items[_key(c)] = found.get(_key(c))

    def item(self, code: str) -> Item | None:
        if _key(code) not in self._items:
            self.items([code])
        return self._items[_key(code)]

    def party(self, kind: str, name: str) -> Party | None:
        k = (_key(kind), _key(name))
        if k not in self._parties:
            pid = self.links.get((kind.strip().title(), _key(name)))
            party = Party.objects.filter(pk=pid).first() if pid else None
            if party is None:
                party = Party.objects.filter(name__iexact=" ".join(name.split())).first()
            self._parties[k] = party
        return self._parties[k]

    def party_ledger(self, kind: str, name: str) -> int | None:
        party = self.party(kind, name)
        if party is None:
            return None
        side = "supplier" if _key(kind) == "supplier" else "customer"
        return self.party_ledgers.get((party.pk, side))

    def account(self, name: str) -> int | None:
        k = _key(name)
        if k not in self._accounts:
            rid = self.links.get(("Account", k))
            if rid not in self.ledgers:
                rid = self.ledger_names.get(_key(name)) or self.ledger_names.get(_key(_bare(name)))
            self._accounts[k] = rid
        return self._accounts[k]

    def place(self, name: str) -> int | None:
        k = _key(name)
        if k not in self._places:
            rid = self.links.get(("Warehouse", k))
            if rid not in self.places:
                rid = self.store(_bare(name)) or self.store(name)
            self._places[k] = rid
        return self._places[k]

    def store(self, text: str) -> int | None:
        """A MyERP store written as "Branch" (its default store) or "Branch › Place"."""
        parts = [p.strip() for p in re.split(r"›|>|/", text) if p.strip()]
        if not parts:
            return None
        branch = self.branches.get(_key(parts[0]))
        if branch is None:
            return None
        here = [p for p in self.places.values() if p.branch_id == branch.pk]
        if len(parts) == 1:
            return next((p.pk for p in here if p.is_default), None)
        return next((p.pk for p in here if _key(p.name) == _key(parts[-1])), None)


def next_month(company: Company) -> tuple[date | None, ErpnextMonth | None]:
    """The month to import next, and a month still being imported or removed."""
    months = list(company.erpnext_months.exclude(status=ErpnextMonth.REMOVED).order_by("month"))
    busy = next(
        (m for m in months if m.status not in (ErpnextMonth.IMPORTED,)),
        None,
    )
    if months:
        return _next(months[-1].month), busy
    start = company.books_start
    return (start.replace(day=1) if start else None), busy


def check_month(company: Company, tables: list) -> tuple[dict, Problems]:
    """Read and check a month file. Returns the data to import (every name
    found) and the problems; the data is only good when there are none."""
    problems = Problems()
    first, busy = next_month(company)
    if busy:
        problems.add("", "", "", f"{busy} is not finished: carry on with it or remove it first.")
    if first is None:
        problems.add("", "", "", 'Set the company\'s "Books Beginning From" date first.')
    sheets = {what: _rows(tables, what, problems) for what in SHEETS}
    if first and not company.erpnext_months.exclude(status=ErpnextMonth.REMOVED).exists():
        # The first month is the file's own: ERPNext may begin after the books do
        # (years brought from Tally before it), never before.
        days = []
        for _, r in sheets["entries"]:
            try:
                days.append(_day(r.get("date", "")))
            except ValueError:
                pass
        days = [d for d in days if d]
        if days and min(days).replace(day=1) >= first:
            first = min(days).replace(day=1)
    last = month_end(first) if first else None
    names = Names(company)
    names.items(
        [r["item"] for w in ("items", "stock", "balance") for _, r in sheets[w] if r.get("item")]
    )

    entries: dict[tuple, dict] = {}
    order: list[tuple] = []
    for n, r in sheets["entries"]:
        key = (r["type"], r["number"])
        if not r["type"] or not r["number"]:
            problems.add("Entries", n, r.get("number", ""), "Give the type and the number.")
            continue
        if key in entries:
            problems.add("Entries", n, r["number"], "This entry is in the file twice.")
            continue
        try:
            day = _day(r["date"])
            bill_date = _day(r.get("bill_date", ""))
            due_date = _day(r.get("due_date", ""))
            total = _num(r.get("total", ""))
        except ValueError as exc:
            problems.add("Entries", n, r["number"], str(exc))
            continue
        if day is None:
            problems.add("Entries", n, r["number"], "Give the posting date.")
            continue
        if first and not (first <= day <= last):
            problems.add(
                "Entries", n, r["number"],
                f"Dated {day:%d-%m-%Y}: this file must hold {first:%B %Y} only.",
            )  # fmt: skip
        party_id, party_name = None, r.get("party", "")
        if party_name:
            party = names.party(r.get("party_type", "") or _party_type(r["type"]), party_name)
            party_id = party.pk if party else None
            if party is None and _key(r.get("party_type", "")) in ("customer", "supplier"):
                problems.add(
                    "Entries", n, r["number"],
                    f'{r["party_type"]} "{party_name}" is not in MyERP: import it first.',
                )  # fmt: skip
        entries[key] = {
            "type": r["type"],
            "purpose": r.get("purpose", ""),
            "number": r["number"],
            "date": day.isoformat(),
            "party": party_id,
            "party_name": party_name,
            "bill_no": r.get("bill_no", ""),
            "bill_date": bill_date.isoformat() if bill_date else None,
            "due_date": due_date.isoformat() if due_date else None,
            "total": str(total),
            "remarks": r.get("remarks", ""),
            "items": [],
            "gl": [],
            "stock": [],
            "_row": n,
        }
        order.append(key)

    def owner(sheet: str, n: int, r: dict) -> dict | None:
        e = entries.get((r["type"], r["number"]))
        if e is None:
            problems.add(sheet, n, r["number"], f'{r["type"]} {r["number"]} is not on "Entries".')
        return e

    for n, r in sheets["items"]:
        e = owner("Items", n, r)
        if e is None:
            continue
        item = names.item(r.get("item", "")) if r.get("item") else None
        try:
            qty, rate = _num(r.get("qty")), _num(r.get("rate"))
            amount, tax = _num(r.get("amount")), _num(r.get("tax"))
        except ValueError as exc:
            problems.add("Items", n, r["number"], str(exc))
            continue
        e["items"].append(
            [item.pk if item else None, r.get("item", ""), r.get("item_name", "") or
             (item.name if item else ""), r.get("batch", "") if item and item.batch_tracked
             else "", str(qty), r.get("unit", ""), str(rate), str(amount), str(tax)]
        )  # fmt: skip

    for n, r in sheets["gl"]:
        e = owner("GL", n, r)
        if e is None:
            continue
        try:
            debit, credit = _num(r.get("debit")), _num(r.get("credit"))
        except ValueError as exc:
            problems.add("GL", n, r["number"], str(exc))
            continue
        net = debit - credit
        if not net:
            continue  # ERPNext keeps lines of nil; the books have nothing to post
        if r.get("party") and _key(r.get("party_type", "")) in ("customer", "supplier"):
            ledger = names.party_ledger(r["party_type"], r["party"])
            if ledger is None:
                problems.add(
                    "GL", n, r["number"],
                    f'{r["party_type"]} "{r["party"]}" has no {r["party_type"].lower()} ledger in '
                    f"{company.name}: import it with this company ticked.",
                )  # fmt: skip
                continue
        else:
            ledger = names.account(r["account"])
            if ledger is None:
                problems.add(
                    "GL", n, r["number"],
                    f'Account "{r["account"]}" has no ledger in MyERP: add it to the "Accounts" '
                    "sheet of the name map.",
                )  # fmt: skip
                continue
        e["gl"].append(
            [ledger, str(max(net, ZERO)), str(max(-net, ZERO)), r.get("remarks", "")[:250],
             r.get("against", ""), r["account"]]
        )  # fmt: skip

    for n, r in sheets["stock"]:
        e = owner("Stock", n, r)
        if e is None:
            continue
        item = names.item(r["item"])
        place = names.place(r["warehouse"])
        try:
            qty, value = _num(r.get("qty")), _num(r.get("value"))
        except ValueError as exc:
            problems.add("Stock", n, r["number"], str(exc))
            continue
        if item is None:
            problems.add("Stock", n, r["number"], f'Item "{r["item"]}" is not in MyERP.')
            continue
        if place is None:
            problems.add(
                "Stock", n, r["number"],
                f'Warehouse "{r["warehouse"]}" has no store in MyERP: add it to the '
                '"Warehouses" sheet of the name map.',
            )  # fmt: skip
            continue
        batch = r.get("batch", "") if item.batch_tracked else ""
        if item.batch_tracked and not batch:
            problems.add("Stock", n, r["number"], f"{item.name} keeps batches: give the batch.")
            continue
        if not qty:
            continue
        e["stock"].append([item.pk, place, batch, str(qty), str(value)])

    for key in order:
        e = entries[key]
        dr = sum((Decimal(x[1]) for x in e["gl"]), ZERO)
        cr = sum((Decimal(x[2]) for x in e["gl"]), ZERO)
        if dr != cr:
            problems.add(
                "GL", "", e["number"],
                f"Debits ₹{dr:,.2f} and credits ₹{cr:,.2f} do not balance.",
            )  # fmt: skip
        if not e["gl"] and not e["stock"]:
            problems.add("Entries", e["_row"], e["number"], "Has no GL or stock lines to post.")
        stock_places = {names.places[s[1]].branch_id for s in e["stock"]}
        e["branch"] = (
            names.places[e["stock"][0][1]].branch_id
            if e["stock"]
            else company.branches.values_list("pk", flat=True).first()
        )
        if len(stock_places - {e["branch"]}) > 1:
            problems.add("Stock", "", e["number"], "Moves stock in more than two branches.")

    rows = sorted((entries[k] for k in order), key=lambda e: e["date"])  # stable: file order
    _play_stock(company, names, rows, problems)

    tb = []
    for n, r in sheets["tb"]:
        try:
            tb.append([r["account"], str(_num(r.get("debit")) - _num(r.get("credit")))])
        except ValueError as exc:
            problems.add("Trial Balance", n, "", str(exc))
    balance = []
    for n, r in sheets["balance"]:
        item, place = names.item(r["item"]), names.place(r["warehouse"])
        if item is None or place is None:
            what = f'Item "{r["item"]}"' if item is None else f'Warehouse "{r["warehouse"]}"'
            problems.add("Stock Balance", n, "", f"{what} is not in MyERP.")
            continue
        try:
            balance.append(
                [item.pk, place, r.get("batch", "") if item.batch_tracked else "",
                 str(_num(r.get("qty"))), str(_num(r.get("value"))), r["item"], r["warehouse"]]
            )  # fmt: skip
        except ValueError as exc:
            problems.add("Stock Balance", n, "", str(exc))
    for e in rows:
        e.pop("_row", None)
    data = {
        "month": first.isoformat() if first else None,
        "entries": rows,
        "tb": tb,
        "balance": balance,
    }
    return data, problems


def _party_type(doctype: str) -> str:
    low = doctype.lower()
    if "purchase" in low:
        return "Supplier"
    if "sales" in low or "delivery" in low:
        return "Customer"
    return ""


def _play_stock(company: Company, names: Names, rows: list[dict], problems: Problems) -> None:
    """Stock may never go below zero: the month's lines played through in date
    order from what MyERP holds now (per place and batch)."""
    items = {s[0] for e in rows for s in e["stock"]}
    if not items:
        return
    held: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    for item, place, batch, qty in (
        StockMove.objects.filter(company=company, item__in=items, owner__isnull=True)
        .values_list("item", "location", "batch__number")
        .annotate(q=Sum("qty"))
    ):
        held[(item, place, _key(batch or ""))] += qty
    told = set()
    for e in rows:
        for item, place, batch, qty, _ in e["stock"]:
            k = (item, place, _key(batch))
            held[k] += Decimal(qty)
            if held[k] < 0 and k not in told:
                told.add(k)
                it = Item.objects.get(pk=item)
                where = names.places[place]
                problems.add(
                    "Stock", "", e["number"],
                    f"{it.name} in {where.branch.name} › {where.name}"
                    f"{' batch ' + batch if batch else ''} would go below zero on "
                    f"{date.fromisoformat(e['date']):%d-%m-%Y}.",
                )  # fmt: skip


# Import, step by step -------------------------------------------------------------------


def _batch(item: Item, number: str) -> Batch | None:
    if not number or not item.batch_tracked:
        return None
    found = Batch.objects.filter(item=item, number__iexact=number.strip()).first()
    return found or Batch.objects.create(item=item, number=number.strip(), notes="From ERPNext")


def import_step(month: ErpnextMonth, user) -> ErpnextMonth:
    """Make the next STEP entries of the month; stops at the first refused one."""
    company = month.company
    rows = month.data.get("entries", [])[month.done : month.done + STEP]
    if month.status == ErpnextMonth.STOPPED:
        month.status, month.error = ErpnextMonth.IMPORTING, ""
    items = {
        i.pk: i
        for i in Item.objects.filter(
            pk__in={x[0] for e in rows for x in e["items"] if x[0]}
            | {s[0] for e in rows for s in e["stock"]}
        )
    }
    ledgers = Ledger.objects.in_bulk({g[0] for e in rows for g in e["gl"]})
    places = WarehouseLocation.objects.select_related("branch").in_bulk(
        {s[1] for e in rows for s in e["stock"]}
    )
    branches = company.branches.in_bulk({e["branch"] for e in rows})
    parties = Party.objects.in_bulk({e["party"] for e in rows if e["party"]})
    for e in rows:
        try:
            data = EntryData(
                doctype=e["type"],
                purpose=e["purpose"],
                number=e["number"],
                posting_date=date.fromisoformat(e["date"]),
                branch=branches[e["branch"]],
                party=parties.get(e["party"]),
                party_name=e["party_name"],
                bill_no=e["bill_no"],
                bill_date=date.fromisoformat(e["bill_date"]) if e["bill_date"] else None,
                due_date=date.fromisoformat(e["due_date"]) if e["due_date"] else None,
                grand_total=Decimal(e["total"]),
                remarks=e["remarks"],
                items=[
                    ItemLine(
                        items.get(x[0]),
                        x[1],
                        x[2],
                        _batch(items[x[0]], x[3]) if x[0] and x[3] else None,
                        Decimal(x[4]),
                        x[5],
                        Decimal(x[6]),
                        Decimal(x[7]),
                        Decimal(x[8]),
                    )  # fmt: skip
                    for x in e["items"]
                ],
                gl=[
                    LedgerLine(ledgers[g[0]], Decimal(g[1]), Decimal(g[2]), g[3], g[4], g[5])
                    for g in e["gl"]
                ],
                stock=[
                    StockRow(
                        items[s[0]],
                        places[s[1]],
                        Decimal(s[3]),
                        Decimal(s[4]),
                        _batch(items[s[0]], s[2]),
                    )  # fmt: skip
                    for s in e["stock"]
                ],
            )
            make_entry(company, data, user, month=month)
        except ValidationError as exc:
            month.status = ErpnextMonth.STOPPED
            month.error = f"{e['type']} {e['number']}: {_text(exc.detail)}"
            month.save(update_fields=["status", "error", "done"])
            return month
        month.done += 1
    if month.done >= month.total:
        month.check_result = month_check(month)
        month.status = ErpnextMonth.IMPORTED
        month.finished_at = timezone.now()
        month.data = {**month.data, "entries": []}  # the entries are in now
    month.save()
    return month


def _text(detail) -> str:
    if isinstance(detail, dict):
        return " ".join(_text(v) for v in detail.values())
    if isinstance(detail, list):
        return " ".join(_text(v) for v in detail)
    return str(detail)


def remove_step(month: ErpnextMonth, user) -> ErpnextMonth:
    """Cancel the next STEP of the month's entries, newest first."""
    month.status, month.error = ErpnextMonth.REMOVING, ""
    rows = list(
        month.entries.filter(status=ErpnextEntry.POSTED).order_by("-posting_date", "-pk")[:STEP]
    )
    for e in rows:
        try:
            cancel_entry(e, user, reason=f"{month} removed")
        except ValidationError as exc:
            month.error = f"{e.doctype} {e.number}: {_text(exc.detail)}"
            month.save(update_fields=["status", "error"])
            return month
    if not month.entries.filter(status=ErpnextEntry.POSTED).exists():
        month.status = ErpnextMonth.REMOVED
        month.data = {}
    month.save()
    return month


# The month-end check ----------------------------------------------------------------------


def month_check(month: ErpnextMonth) -> dict:
    """MyERP's balances at the month end against ERPNext's own."""
    company, end = month.company, month_end(month.month)
    names = Names(company)
    out: dict = {"tb": None, "stock": None}
    tb = month.data.get("tb") or []
    if tb:
        used = defaultdict(set)
        for account, ledger in (
            ErpnextEntryLedgerLine.objects.filter(
                entry__company=company, entry__status=ErpnextEntry.POSTED
            )
            .values_list("account", "ledger")
            .distinct()
        ):
            used[_key(account)].add(ledger)
        sums = {
            row["ledger"]: row["d"] - row["c"]
            for row in GLEntry.objects.filter(company=company, date__lte=end)
            .values("ledger")
            .annotate(d=Sum("debit"), c=Sum("credit"))
        }
        lines, total = [], ZERO
        for account, erp in tb:
            ledgers = set(used[_key(account)])
            if (mapped := names.account(account)) is not None:
                ledgers.add(mapped)
            mine = sum((names.ledgers[x].opening_signed + sums.get(x, ZERO) for x in ledgers), ZERO)
            diff = mine - Decimal(erp)
            if diff:
                lines.append([account, erp, str(mine), str(diff)])
                total += abs(diff)
        out["tb"] = {"difference": str(total), "lines": lines}
    balance = month.data.get("balance") or []
    if balance:
        moves = StockMove.objects.filter(company=company, date__lte=end, owner__isnull=True)
        lines, erp_value = [], ZERO
        for item, place, batch, qty, value, code, warehouse in balance:
            q = moves.filter(item=item, location=place)
            if batch:
                q = q.filter(batch__number__iexact=batch)
            got = q.aggregate(q=Sum("qty"), v=Sum("value"))
            mine_q, mine_v = got["q"] or ZERO, got["v"] or ZERO
            erp_value += Decimal(value)
            if mine_q != Decimal(qty) or mine_v != Decimal(value):
                lines.append(
                    [code, warehouse, batch, qty, str(mine_q), value, str(mine_v)]
                )  # fmt: skip
        mine_value = moves.aggregate(v=Sum("value"))["v"] or ZERO
        out["stock"] = {
            "value_difference": str(mine_value - erp_value),
            "qty_differences": sum(1 for x in lines if Decimal(x[3]) != Decimal(x[4])),
            "lines": lines,
        }
    return out


# The API --------------------------------------------------------------------------------


def _may(request) -> None:
    if not request.user.is_owner:
        raise PermissionDenied("Only an Owner may bring entries across from ERPNext.")
    if not require_tenant().migration_tools:
        raise PermissionDenied(
            "Migration Tools are switched off for your group. Ask MyERP support."
        )


def month_out(m: ErpnextMonth) -> dict:
    return {
        "id": m.id,
        "month": m.month,
        "label": f"{m.month:%B %Y}",
        "status": m.status,
        "status_label": m.get_status_display(),
        "file_name": m.file_name,
        "total": m.total,
        "done": m.done,
        "posted": m.entries.filter(status=ErpnextEntry.POSTED).count(),
        "error": m.error,
        "check": m.check_result,
        "created_by": m.created_by.full_name if m.created_by else "",
        "created_at": m.created_at,
        "finished_at": m.finished_at,
    }


def _months(company: Company) -> dict:
    first, busy = next_month(company)
    months = list(company.erpnext_months.exclude(status=ErpnextMonth.REMOVED).order_by("month"))
    counts = dict(
        MigrationLink.objects.filter(source=SOURCE, doctype__in=["Warehouse", "Account"])
        .values("doctype")
        .annotate(n=Count("pk"))
        .values_list("doctype", "n")
    )
    return {
        "company": company.pk,
        "company_name": company.name,
        "next_month": first,
        "next_label": f"{first:%B %Y}" if first else "",
        "busy": busy.pk if busy else None,
        "latest": months[-1].pk if months else None,
        "months": [month_out(m) for m in months],
        "maps": {"warehouses": counts.get("Warehouse", 0), "accounts": counts.get("Account", 0)},
    }


class ErpnextMonthsView(APIView):
    """GET the months imported and the month to import next. POST multipart
    `file` (the month file), commit ("1" starts the import when nothing is wrong)."""

    permission_classes = [Signed]
    parser_classes = [MultiPartParser]

    def get(self, request, pk: int):
        _may(request)
        return Response(_months(_company(request, pk)))

    def post(self, request, pk: int):
        _may(request)
        company = _company(request, pk)
        upload = request.FILES.get("file")
        if upload is None:
            raise ParseError("Choose the month file.")
        if upload.size > MAX_BYTES:
            raise ParseError("The month file is too big; at most 40 MB.")
        data, problems = check_month(company, read_tables(upload.name, upload.read()))
        kinds: dict[str, dict] = {}
        for e in data["entries"]:
            k = kinds.setdefault(e["type"], {"n": 0, "stock": False, "gl": False})
            k["n"] += 1
            k["stock"] |= bool(e["stock"])
            k["gl"] |= bool(e["gl"])
        out = {
            "month": data["month"],
            "entries": len(data["entries"]),
            "types": [
                [
                    t,
                    k["n"],
                    "ERPNext Entry · "
                    + " + ".join(x for x, on in (("stock", k["stock"]), ("GL", k["gl"])) if on),
                ]
                for t, k in sorted(kinds.items())
            ],  # fmt: skip
            "has_tb": bool(data["tb"]),
            "has_balance": bool(data["balance"]),
            "problems": problems,
            "started": None,
        }
        if request.data.get("commit") == "1" and not problems and data["entries"]:
            with tenant_atomic():
                m = ErpnextMonth.objects.create(
                    company=company,
                    month=date.fromisoformat(data["month"]),
                    file_name=upload.name[:200],
                    data=data,
                    total=len(data["entries"]),
                    created_by=request.user,
                )
            out["started"] = month_out(m)
        return Response(out)


def _month(request, pk: int) -> ErpnextMonth:
    _may(request)
    m = ErpnextMonth.objects.select_related("company").filter(pk=pk).first()
    if m is None:
        raise ValidationError({"detail": ["No such month."]})
    _company(request, m.company_id)
    return m


class ErpnextMonthStepView(APIView):
    """POST: import the next step of the month (also carries on a stopped one)."""

    permission_classes = [Signed]

    def post(self, request, pk: int):
        m = _month(request, pk)
        if m.status not in (ErpnextMonth.IMPORTING, ErpnextMonth.STOPPED):
            raise ValidationError({"detail": [f"{m} is {m.get_status_display().lower()}."]})
        return Response(month_out(import_step(m, request.user)))


class ErpnextMonthRemoveView(APIView):
    """POST: take the next step of the month out again. Only the latest month."""

    permission_classes = [Signed]

    def post(self, request, pk: int):
        m = _month(request, pk)
        if m.status == ErpnextMonth.REMOVED:
            raise ValidationError({"detail": [f"{m} has been removed already."]})
        later = m.company.erpnext_months.filter(month__gt=m.month).exclude(
            status=ErpnextMonth.REMOVED
        )
        if later.exists():
            raise ValidationError(
                {"detail": [f"Remove {later.last()} first: the latest month goes first."]}
            )
        return Response(month_out(remove_step(m, request.user)))


class ErpnextMonthCheckView(APIView):
    """POST: compare the month end again (after an entry was fixed by hand, say)."""

    permission_classes = [Signed]

    def post(self, request, pk: int):
        m = _month(request, pk)
        if m.status != ErpnextMonth.IMPORTED:
            raise ValidationError({"detail": [f"{m} is not imported yet."]})
        m.check_result = month_check(m)
        m.save(update_fields=["check_result"])
        return Response(month_out(m))


class ErpnextMapsView(APIView):
    """POST multipart `file`: the name map, sheets "Warehouses" (ERPNext
    warehouse -> "Branch" or "Branch › Place") and "Accounts" (ERPNext account
    -> MyERP ledger). Saved only when every row is found."""

    permission_classes = [Signed]
    parser_classes = [MultiPartParser]

    def post(self, request, pk: int):
        _may(request)
        company = _company(request, pk)
        upload = request.FILES.get("file")
        if upload is None:
            raise ParseError("Choose the name map file.")
        tables = read_tables(upload.name, upload.read())
        names = Names(company)
        problems = Problems()
        links: list[tuple[str, str, str, int]] = []
        for title, rows in tables:
            kind = {"warehouses": "Warehouse", "accounts": "Account"}.get(_key(title))
            if kind is None or not rows:
                continue
            to = next((i for i, h in enumerate(rows[0]) if "myerp" in _key(h)), 1)
            for n, row in enumerate(rows[1:], start=2):
                erp = str(row[0]).strip() if row else ""
                mine = str(row[to]).strip() if len(row) > to else ""
                if not erp:
                    continue
                if kind == "Warehouse":
                    rid = names.store(mine)
                    what = ("location", "store")
                else:
                    rid = names.ledger_names.get(_key(mine))
                    what = ("ledger", "ledger")
                if rid is None:
                    problems.add(title, n, erp, f'"{mine}" is not a {what[1]} of {company.name}.')
                    continue
                links.append((kind, erp, what[0], rid))
        if not links and not problems:
            problems.add("", "", "", 'The file has no "Warehouses" or "Accounts" sheet.')
        if not problems:
            with tenant_atomic():
                for kind, erp, record_type, rid in links:
                    MigrationLink.objects.update_or_create(
                        source=SOURCE,
                        doctype=kind,
                        name=erp[:200],
                        defaults={"record_type": record_type, "record_id": rid},
                    )
        return Response({"saved": not problems, "count": len(links), "problems": problems,
                         **_months(company)})  # fmt: skip
