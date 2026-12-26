"""The "Ledger Posting" and "Stock Entries" boxes on entry prints (Sidharth,
2026-12-09: "check all prints so that ledger posting details and stock posting
details is printed"; previews mockups/print-postings/1-2).

A document that goes to a supplier, customer or driver keeps its copy as it is;
our own Office Copy adds these boxes. Internal documents (bills, stock entries)
print them after the lines, always. Both read what the entry's screen shows:
the GL lines from each entry's own `ledger_posting` (a draft previews what
Submit will post) and the stock moves from the stock ledger (posting/api.py).

Two shapes: `sheets(...)` for the plain columnar prints (core/printout.py) and
`stock_table(...)` for the coloured document prints (buying/po_pdf.order_pdf,
its "linked_tables")."""

from decimal import Decimal

from core.models import Company
from core.printout import indian
from posting.api import MOVED_BY, STOCK_KINDS, moving_docs, stock_entries
from posting.service import money

ZERO = Decimal("0")
STOCK_HEADS = [
    "Item", "Item Code", "Store › Bin", "Batch", "In", "Out", "Unit", "Rate ₹", "Value ₹",
]  # fmt: skip


def ledger_sheet(posting: dict, none_note: str = "") -> dict:
    """The Ledger Posting table: Ledger, Ledger Group, Debit, Credit, Total."""
    rows, dr, cr = [], ZERO, ZERO
    for r in posting.get("rows") or []:
        d, c = Decimal(r["debit"] or 0), Decimal(r["credit"] or 0)
        dr, cr = dr + d, cr + c
        name = f"{r['ledger_name']} (not set yet)" if r.get("missing") else r["ledger_name"]
        rows.append(
            [
                name,
                r.get("group_name") or "",
                str(money(d)) if d else "",
                str(money(c)) if c else "",
            ]
        )
    if rows:
        rows.append(["Total", "", str(money(dr)), str(money(cr))])
    else:
        rows.append([(posting.get("note") or none_note or "No ledger entry.").strip(), "", "", ""])
    return {
        "title": f"Ledger Posting{_state(posting)}",
        "columns": ["Ledger", "Ledger Group", "Debit ₹", "Credit ₹"],
        "rows": rows,
    }


def _state(box: dict) -> str:
    if box.get("posted") is False:
        return " · Not yet posted: what Submit will post"
    if box.get("reversed"):
        return " · Cancelled: reversed"
    return ""


def _stock_rows(rows: list[dict]) -> tuple[list[list[str]], Decimal]:
    out, value = [], ZERO
    for m in rows:
        value += Decimal(m["value"] or 0)
        out.append(
            [
                m["item_name"],
                m["item_number"],
                m["place"],
                m["batch"],
                m["qty_in"] and f"{Decimal(m['qty_in']).normalize():f}",
                m["qty_out"] and f"{Decimal(m['qty_out']).normalize():f}",
                m["unit"],
                m["rate"] and str(money(Decimal(m["rate"]))),
                m["value"] and str(money(Decimal(m["value"]))),
            ]
        )
    return out, value


def stock_sheet(company: Company, kinds: list[str], pk: int, draft: bool) -> dict:
    """The Stock Entries table of a stock-moving entry. A draft has no moves yet."""
    if draft:
        return {
            "title": "Stock Entries · Not yet posted",
            "columns": STOCK_HEADS,
            "rows": [["The stock moves when this entry is submitted."] + [""] * 8],
        }
    box = stock_entries(company, kinds, pk)
    rows, value = _stock_rows(box["rows"])
    if rows:
        rows.append(["Total", "", "", "", "", "", "", "", str(money(value))])
    else:
        rows.append(["This entry moved no stock."] + [""] * 8)
    title = "Stock Entries · Cancelled: reversed" if box.get("reversed") else "Stock Entries"
    return {"title": title, "columns": STOCK_HEADS, "rows": rows}


def sheets(
    posting: dict,
    company: Company,
    kinds: list[str],
    pk: int,
    draft: bool,
    none_note: str = "",
    office: bool = False,
) -> list[dict]:
    """Both boxes for a plain columnar print, right after its own table. An Office
    Copy (`office`) says so in the first box's title; the boxes follow on the same
    page (Sidharth, 2026-12-26: "please put together")."""
    out = [ledger_sheet(posting, none_note), stock_sheet(company, kinds, pk, draft)]
    if office:
        out[0] = {**out[0], "title": f"Office Copy · {out[0]['title']}"}
    return out


def stock_table(
    company: Company, kind: str, pk: int, draft: bool = False, kinds: list[str] | None = None
) -> dict:
    """The Stock Entries box for a coloured document print. An invoice moves no
    stock itself: the box lists what its goods receipts (delivery notes) moved.
    `kinds`: the voucher types the entry moves stock under, if not just `kind`."""
    note = ""
    if kind in MOVED_BY:
        source = MOVED_BY[kind]
        docs = list(moving_docs(company, kind, pk))
        label = "Goods Receipt" if source == "goods_receipt" else "Delivery Note"
        rows: list[dict] = []
        for d in docs:
            rows += stock_entries(company, [source], d.pk)["rows"]
        names = ", ".join(d.number or "draft" for d in docs)
        note = (
            f"This bill moves no stock itself. The goods moved with {label} {names}."
            if docs
            else "This bill moves no stock: it has no goods receipt or delivery note."
        )
        box = {"rows": rows}
    elif kind not in STOCK_KINDS and not kinds:
        box, note = {"rows": []}, "This entry moves no stock."
    elif draft:
        box, note = {"rows": []}, "Not yet posted: the stock moves when this entry is submitted."
    else:
        box = stock_entries(company, kinds or [kind], pk)
        if box.get("reversed"):
            note = "Cancelled: these moves were reversed."
        elif not box["rows"]:
            note = "This entry moved no stock."
    rows_, value = _stock_rows(box["rows"])
    # The coloured print shows numbers as given: write them the Indian way.
    rows_ = [[indian(v) if i in (4, 5, 7, 8) else v for i, v in enumerate(r)] for r in rows_]
    return {
        "title": "Stock Entries",
        "heads": STOCK_HEADS,
        "right": [False, False, False, False, True, True, False, True, True],
        "widths": [0.2, 0.09, 0.17, 0.11, 0.07, 0.07, 0.06, 0.1, 0.13],
        "rows": rows_,
        "total": (["Total"] + [""] * 7 + [indian(str(money(value)))]) if rows_ else None,
        "note": note,
    }


def entries_of(posting: dict) -> list[dict]:
    """An entry's Ledger Posting (posting/api.py shape) as the coloured print's
    posting rows, with the ledger's group as the second column."""
    return [
        {
            "ledger": f"{r['ledger_name']} (not set yet)" if r.get("missing") else r["ledger_name"],
            "why": r.get("group_name") or "",
            "debit": r["debit"],
            "credit": r["credit"],
        }
        for r in posting.get("rows") or []
    ]


def office_page(
    entries: list[dict],
    company: Company,
    kind: str,
    pk: int,
    status: str,
    second: str = "Ledger Group",
    kinds: list[str] | None = None,
    no_posting: str = "No ledger entry.",
) -> dict:
    """`o["office"]` for buying.po_pdf.order_pdf: the postings our Office Copy adds
    to the document as the party gets it, right after its totals."""
    state = {
        "draft": " Not yet posted: these lines are what Submit will post.",
        "cancelled": " Cancelled: these entries were reversed.",
    }.get(status, "")
    entries = [e for e in entries if e.get("ledger")]
    return {
        "intro": "For our office file only: the party's copy leaves these postings out." + state,
        "posting": entries,
        "second": second,
        "no_posting": no_posting,
        "tables": [stock_table(company, kind, pk, status == "draft", kinds)],
    }
