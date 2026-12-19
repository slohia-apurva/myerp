"""Reports › Sales › GST and E-invoice › TDS Deducted by Customers (Sidharth,
2026-12-16, preview mockups/tds-deducted-by-customers/1; built after the Receipt
entry, 2026-12-19).

The TDS customers held back when paying us (Receipt "TDS Deducted", per invoice,
with its section), checked against our Form 26AS, so the money is claimed in our
own return and customers who did not deposit it are chased.

* Form 26AS is uploaded once per financial year as the text file TRACES gives
  (View Tax Credit › Export as Text, a "^"-separated file, also inside its zip).
  Part I lines are kept by deductor TAN; a new upload for the year replaces them.
* A customer is found in 26AS by the TAN on its party ("TAN" beside "PAN"). When
  a 26AS deductor's name is the customer's name and the customer has no TAN yet,
  the upload fills it in (the change shows in the customer's Activity).
* Each receipt line with TDS is paired with one 26AS line of the customer's TAN:
  first the same amount (within ₹1) and section, then the same amount under
  another section ("Wrong section"), then any line left in the same quarter
  ("Amount differs"). What is left is "Not in 26AS"; a 26AS line left over is
  "Not in our books" (deducted, but no receipt records it yet).
* "Claimable" is the TDS of paired lines whose 26AS booking is F (final): the
  credit our return can take. U, P or O bookings show in Watch as "Not deposited".

TDS Receivable posts on the Receipt, not here.
"""

from __future__ import annotations

import datetime
import io
import re
import zipfile
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.api import _letterhead
from buying.purchase_mis import fy_start
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.india import TAN_RE
from core.models import Ledger, Party
from selling.api import _company
from selling.models import Form16a, Form26asFile, Form26asLine, Receipt, ReceiptLine
from selling.receipts import SUBMIT, VIEW, _check
from tenancy.context import tenant_atomic

ZERO = Decimal("0")
RUPEE = Decimal("1")  # amounts within ₹1 agree
MAX_FILE = 10 * 1024 * 1024
FINAL = "F"
SHOWS = ("all", "missing", "differs", "matched", "no_tan", "not_in_books")
STATUS_LABEL = {
    "matched": "In 26AS",
    "section": "In 26AS, other section",
    "differs": "Amount differs",
    "missing": "Not in 26AS",
    "no_tan": "No TAN",
    "not_in_books": "Not in our books",
    "no_file": "26AS not uploaded",
}
_money = ia._money
_dmy = ia._dmy

SEARCHES = {
    "customer_text": ("customer", "tan"),
    "bill_text": ("bill",),
    "receipt_text": ("receipt",),
    "section_text": ("section", "as_section"),
}
SORTS = {
    "customer": "customer",
    "bill": "bill",
    "bill_date": "bill_date",
    "bill_amount": "bill_amount",
    "section": "section",
    "tds": "tds",
    "as_tds": "as_tds",
    "status": "status",
}


# Quarters ----------------------------------------------------------------------


def quarter_of(day: datetime.date) -> datetime.date:
    """The first day of the financial quarter (April-June, July-September, …)."""
    return datetime.date(day.year, (day.month - 1) // 3 * 3 + 1, 1)


def quarter_end(q: datetime.date) -> datetime.date:
    nxt = datetime.date(q.year + (q.month == 10), (q.month + 2) % 12 + 1, 1)
    return nxt - datetime.timedelta(days=1)


def quarter_name(q: datetime.date) -> str:
    fy = fy_start(q)
    n = {4: 1, 7: 2, 10: 3, 1: 4}[q.month]
    return f"Q{n} {fy.year}-{str(fy.year + 1)[2:]}"


def _quarters(year_start: datetime.date) -> list[datetime.date]:
    y = year_start.year
    return [datetime.date(y, m, 1) for m in (4, 7, 10)] + [datetime.date(y + 1, 1, 1)]


# Reading the 26AS text file -----------------------------------------------------------


def _day(text: str) -> datetime.date | None:
    text = text.strip()
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%B-%Y"):
        try:
            return datetime.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _amount(text: str) -> Decimal:
    try:
        return Decimal((text or "0").replace(",", "").strip() or "0")
    except InvalidOperation:
        return ZERO


def _text_of(company, raw: bytes) -> str:
    """The text of the upload: the file itself, or the .txt inside TRACES' zip (its
    password is the date of incorporation as DDMMYYYY)."""
    if raw[:2] == b"PK":
        try:
            box = zipfile.ZipFile(io.BytesIO(raw))
        except zipfile.BadZipFile:
            raise ValidationError({"file": ["The zip file cannot be opened."]}) from None
        names = [n for n in box.namelist() if n.lower().endswith(".txt")] or box.namelist()
        if not names:
            raise ValidationError({"file": ["The zip file is empty."]})
        tries = [None]
        if company.incorporation_date:
            tries.append(company.incorporation_date.strftime("%d%m%Y").encode())
        for pwd in tries:
            try:
                raw = box.read(names[0], pwd=pwd)
                break
            except (RuntimeError, zipfile.BadZipFile, NotImplementedError):
                continue
        else:
            raise ValidationError(
                {
                    "file": [
                        "The zip needs a password: unzip it first (the password is the "
                        "date of incorporation, DDMMYYYY) and upload the .txt file."
                    ]
                }
            )
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def parse(text: str) -> dict:
    """{"pan", "year_start", "lines": [...]} from the TRACES 26AS text file: Part I
    (TDS other than salary), one line per transaction under each deductor."""
    pan = year_start = None
    lines: list[dict] = []
    in_part = False
    deductor = None
    cols = {"section": 2, "date": 3, "booking": 4, "booked": 5, "paid": 7, "tds": 8, "deposited": 9}
    for raw in text.splitlines():
        row = [c.strip() for c in raw.split("^")]
        head = row[0].upper()
        for i, c in enumerate(row[:-1]):
            cu = c.upper()
            if cu.startswith("PERMANENT ACCOUNT NUMBER") and not pan:
                pan = row[i + 1].upper()
            elif cu == "FINANCIAL YEAR" and not year_start:
                m = re.match(r"(\d{4})", row[i + 1])
                if m:
                    year_start = datetime.date(int(m.group(1)), 4, 1)
            elif cu == "ASSESSMENT YEAR" and not year_start:
                m = re.match(r"(\d{4})", row[i + 1])
                if m:
                    year_start = datetime.date(int(m.group(1)) - 1, 4, 1)
        if head.startswith("PART"):
            # "PART-I - Details of Tax Deducted at Source" (also "PART I"); Part II on is other.
            tag = re.match(r"PART[\s-]*([IVX]+)\b", head)
            in_part = bool(tag) and tag.group(1) == "I"
            deductor = None
            continue
        if not in_part:
            continue
        if any("TRANSACTION DATE" in c.upper() for c in row):
            for i, c in enumerate(row):
                cu = c.upper()
                if cu.startswith("SECTION"):
                    cols["section"] = i
                elif cu.startswith("TRANSACTION DATE"):
                    cols["date"] = i
                elif cu.startswith("STATUS OF BOOKING"):
                    cols["booking"] = i
                elif cu.startswith("DATE OF BOOKING"):
                    cols["booked"] = i
                elif cu.startswith("AMOUNT PAID"):
                    cols["paid"] = i
                elif cu.startswith("TAX DEDUCTED"):
                    cols["tds"] = i
                elif cu.startswith("TDS DEPOSITED"):
                    cols["deposited"] = i
            continue
        if len(row) > 2 and row[0].isdigit() and TAN_RE.match(row[2].upper()):
            deductor = {"name": row[1], "tan": row[2].upper()}
            continue
        if deductor and len(row) > cols["tds"] and row[0] == "" and row[1].isdigit():
            day = _day(row[cols["date"]])
            if day is None:
                continue

            def at(key, row=row):
                return row[cols[key]] if len(row) > cols[key] else ""

            lines.append(
                {
                    "deductor": deductor["name"][:200],
                    "tan": deductor["tan"],
                    "section": at("section").upper()[:12],
                    "txn_date": day,
                    "booking": at("booking").upper()[:2],
                    "booked_on": _day(at("booked")),
                    "paid": _amount(at("paid")),
                    "tds": _amount(at("tds")),
                    "deposited": _amount(at("deposited")),
                }
            )
    if year_start is None and lines:
        year_start = fy_start(min(x["txn_date"] for x in lines))
    return {"pan": pan or "", "year_start": year_start, "lines": lines}


def _name_key(name: str) -> str:
    words = re.findall(r"[a-z0-9]+", (name or "").lower())
    swap = {"private": "pvt", "limited": "ltd", "co": "company", "and": "&"}
    drop = {"m", "s", "the"}
    return " ".join(swap.get(w, w) for w in words if w not in drop)


def _fill_tans(company, lines: list[dict]) -> list[str]:
    """Gives a customer with no TAN the TAN of the 26AS deductor of its exact name.
    Returns the customers filled."""
    known = set(Party.objects.exclude(tan="").values_list("tan", flat=True))
    names: dict[str, str] = {}
    for x in lines:
        if x["tan"] not in known:
            names.setdefault(_name_key(x["deductor"]), x["tan"])
    if not names:
        return []
    filled = []
    customers = Party.objects.filter(
        tan="", ledgers__company=company, ledgers__party_side="customer"
    ).distinct()
    by_key = defaultdict(list)
    for p in customers:
        by_key[_name_key(p.name)].append(p)
    for key, tan in names.items():
        found = by_key.get(key, [])
        if len(found) == 1:
            p = found[0]
            p.tan = tan
            p.save(update_fields=["tan"])
            filled.append(p.name)
    return filled


def upload(company, user, name: str, raw: bytes) -> tuple[Form26asFile, list[str]]:
    got = parse(_text_of(company, raw))
    if got["year_start"] is None:
        raise ValidationError(
            {
                "file": [
                    "This does not look like a Form 26AS text file: no financial year "
                    "or Part I lines found. On TRACES use View Tax Credit (Form 26AS), "
                    "View As Text, then Export as Text."
                ]
            }
        )
    if got["pan"] and company.pan and got["pan"] != company.pan.upper():
        raise ValidationError(
            {"file": [f"This 26AS is for PAN {got['pan']}, not {company.name} ({company.pan})."]}
        )
    with tenant_atomic():
        f, _ = Form26asFile.objects.update_or_create(
            company=company,
            year_start=got["year_start"],
            defaults={
                "pan": got["pan"],
                "file_name": name[:200],
                "uploaded_by": user,
                "uploaded_at": timezone.now(),
            },
        )
        f.lines.all().delete()
        Form26asLine.objects.bulk_create(Form26asLine(file=f, **x) for x in got["lines"])
        filled = _fill_tans(company, got["lines"])
    return f, filled


# Pairing receipts with 26AS ----------------------------------------------------------


def _ours(company, start, end) -> list[dict]:
    """Every receipt line with TDS dated in the dates."""
    q = ReceiptLine.objects.filter(
        receipt__company=company,
        receipt__status=Receipt.SUBMITTED,
        receipt__receipt_date__gte=start,
        receipt__receipt_date__lte=end,
        tds__gt=0,
    ).select_related("receipt", "receipt__customer__party", "invoice", "opening_bill")
    out = []
    for x in q.order_by("receipt__receipt_date", "pk"):
        r, led = x.receipt, x.receipt.customer
        party = led.party
        if x.invoice_id:
            bill, day, amount = x.invoice.number, x.invoice.invoice_date, x.invoice.total
            bill_id = x.invoice_id
        else:
            ob = x.opening_bill
            bill, day, amount, bill_id = ob.ref, ob.bill_date, ob.amount, None
        out.append(
            {
                "key": f"r{x.pk}",
                "customer_id": led.pk,
                "customer": led.name,
                "tan": party.tan if party else "",
                "bill": bill,
                "bill_id": bill_id,
                "bill_date": day,
                "bill_amount": amount,
                "receipt_id": r.pk,
                "receipt": r.number,
                "date": r.receipt_date,
                "section": x.tds_section,
                "tds": x.tds,
                "as_line": None,
            }
        )
    return out


def _pair(ours: list[dict], theirs: list[Form26asLine]) -> list[Form26asLine]:
    """Sets each of ours' `as_line` and `status`; returns the 26AS lines left over."""
    left = list(theirs)
    by_tan = defaultdict(list)
    for t in left:
        by_tan[t.tan].append(t)

    def take(o, t, status):
        o["as_line"], o["status"] = t, status
        by_tan[t.tan].remove(t)

    def near(o, ts):
        return min(ts, key=lambda t: (abs((t.txn_date - o["date"]).days), t.pk))

    with_tan = [o for o in ours if o["tan"]]
    for o in ours:
        o["status"] = "missing" if o["tan"] else "no_tan"

    def same(o, t):
        return abs(t.tds - o["tds"]) <= RUPEE

    def same_section(o, t):
        return same(o, t) and t.section == o["section"].upper()

    def same_quarter(o, t):
        return quarter_of(t.txn_date) == quarter_of(o["date"])

    for test, status in ((same_section, "matched"), (same, "section"), (same_quarter, "differs")):
        for o in with_tan:
            if o["as_line"] is not None:
                continue
            fits = [t for t in by_tan[o["tan"]] if test(o, t)]
            if fits:
                take(o, near(o, fits), status)
    return [t for ts in by_tan.values() for t in ts]


def _row_of_theirs(t: Form26asLine, customers: dict[str, Ledger]) -> dict:
    led = customers.get(t.tan)
    return {
        "key": f"a{t.pk}",
        "customer_id": led.pk if led else None,
        "customer": led.name if led else t.deductor,
        "tan": t.tan,
        "bill": "",
        "bill_id": None,
        "bill_date": None,
        "bill_amount": None,
        "receipt_id": None,
        "receipt": "",
        "date": t.txn_date,
        "section": "",
        "tds": ZERO,
        "as_line": t,
        "status": "not_in_books",
    }


def _choices(company, params) -> dict:
    today = timezone.localdate()
    raw = params.get("quarter", "") or ""
    try:
        q = quarter_of(datetime.date.fromisoformat(raw)) if raw else quarter_of(today)
    except ValueError:
        raise ValidationError({"quarter": ["Pick a quarter."]}) from None
    show = params.get("show", "all") or "all"
    if show not in SHOWS:
        raise ValidationError({"show": [f"Pick one of {', '.join(SHOWS)}."]})
    customer = params.get("customer", "")
    return {
        "quarter": q,
        "end": quarter_end(q),
        "year_start": fy_start(q),
        "show": show,
        "customer": int(customer) if customer.isdigit() else None,
    }


def year_data(company, year_start: datetime.date) -> dict:
    """Every receipt line with TDS in the financial year, paired with its 26AS."""
    year_end = datetime.date(year_start.year + 1, 3, 31)
    f = Form26asFile.objects.filter(company=company, year_start=year_start).first()
    ours = _ours(company, year_start, year_end)
    theirs = list(f.lines.all()) if f else []
    left = _pair(ours, theirs)
    if f is None:
        for o in ours:
            if o["status"] == "missing":
                o["status"] = "no_file"
    tans = {o["tan"] for o in ours if o["tan"]} | {t.tan for t in left}
    customers: dict[str, Ledger] = {}
    for led in Ledger.objects.filter(
        company=company, party__tan__in=tans, party_side="customer"
    ).select_related("party"):
        customers.setdefault(led.party.tan, led)
    rows = ours + [_row_of_theirs(t, customers) for t in left]
    certs = {
        (c.customer_id, c.quarter): c
        for c in Form16a.objects.filter(
            company=company, quarter__gte=year_start, quarter__lte=year_end
        )
    }
    for r in rows:
        r["form16a"] = certs.get((r["customer_id"], quarter_of(r["date"])))
    return {"file": f, "rows": rows, "theirs": theirs, "certs": certs}


def report_data(company, params) -> dict:
    c = _choices(company, params)
    y = year_data(company, c["year_start"])
    q, end = c["quarter"], c["end"]
    every = [r for r in y["rows"] if q <= r["date"] <= end]
    if c["customer"]:
        every = [r for r in every if r["customer_id"] == c["customer"]]
    shown = every
    if c["show"] == "matched":
        shown = [r for r in every if r["status"] in ("matched", "section")]
    elif c["show"] != "all":
        shown = [r for r in every if r["status"] == c["show"]]
    for name, keys in SEARCHES.items():
        for word in paging.words(params.get(name, "")):
            w = word.lower()
            shown = [r for r in shown if any(w in str(_flat(r).get(k) or "").lower() for k in keys)]
    key = params.get("sort", "")
    if field := SORTS.get(key.removeprefix("-")):

        def value(r):
            v = _flat(r)[field]
            if v is None:
                return (1, "")
            return (0, v.lower() if isinstance(v, str) else v)

        shown = sorted(shown, key=value, reverse=key.startswith("-"))
    return {**c, **y, "every": every, "shown": shown}


def _flat(r: dict) -> dict:
    t = r["as_line"]
    return {
        **r,
        "as_tds": t.tds if t else None,
        "as_section": t.section if t else "",
        "status": STATUS_LABEL[r["status"]],
    }


def _claimable(r) -> Decimal:
    t = r["as_line"]
    if r["status"] in ("matched", "section") and t.booking == FINAL:
        return t.tds
    return ZERO


def summary(a: dict) -> dict:
    every, rows, f = a["every"], a["rows"], a["file"]
    ours = [r for r in every if r["receipt_id"]]
    deducted = sum((r["tds"] for r in ours), ZERO)
    paired = [r for r in ours if r["status"] in ("matched", "section")]
    in26 = sum((r["tds"] for r in paired), ZERO)
    by_quarter = []
    for q in _quarters(a["year_start"]):
        e = quarter_end(q)
        qs = [r for r in rows if r["receipt_id"] and q <= r["date"] <= e]
        d = sum((r["tds"] for r in qs), ZERO)
        i = sum((r["tds"] for r in qs if r["status"] in ("matched", "section")), ZERO)
        who = {r["customer_id"] for r in qs}
        got = {r["customer_id"] for r in qs if r["form16a"]}
        by_quarter.append(
            {
                "quarter": q,
                "name": quarter_name(q),
                "deducted": _money(d),
                "in_26as": _money(i),
                "gap": _money(d - i),
                "f16a_received": len(got),
                "f16a_due": len(who),
                "now": q == a["quarter"],
            }
        )
    watch = []
    for r in every:
        t = r["as_line"]
        if t is not None and t.booking and t.booking != FINAL:
            watch.append(
                {
                    "kind": "not_deposited",
                    "label": "Not deposited",
                    "note": f"{r['customer']}: ₹{_money(t.tds)} on {_dmy(t.txn_date)} "
                    f"booked {t.booking} in 26AS (not final): the deposit does not match yet",
                }
            )
    missing = defaultdict(lambda: ZERO)
    for r in ours:
        if r["status"] == "missing":
            missing[r["customer"]] += r["tds"]
    for name, amount in sorted(missing.items(), key=lambda x: -x[1])[:3]:
        watch.append(
            {
                "kind": "missing",
                "label": "Not in 26AS",
                "note": f"{name}: ₹{_money(amount)} deducted, not in 26AS "
                f"({quarter_name(a['quarter'])}): ask the customer to file its TDS return",
            }
        )
    for r in ours:
        if r["status"] == "section":
            watch.append(
                {
                    "kind": "section",
                    "label": "Wrong section",
                    "note": f"{r['customer']} deducted under {r['as_line'].section} in 26AS, "
                    f"{r['section']} on our receipt {r['receipt']}",
                }
            )
    no_tan = sorted({r["customer"] for r in ours if r["status"] == "no_tan"})
    if no_tan:
        watch.append(
            {
                "kind": "no_tan",
                "label": "No TAN",
                "note": ", ".join(no_tan[:5])
                + (" and others" if len(no_tan) > 5 else "")
                + ": add the customer's TAN to check its TDS",
            }
        )
    extra = [r for r in every if r["status"] == "not_in_books"]
    if extra:
        amount = sum((r["as_line"].tds for r in extra), ZERO)
        watch.append(
            {
                "kind": "not_in_books",
                "label": "Not in our books",
                "note": f"{len(extra)} 26AS line{'s' if len(extra) != 1 else ''} "
                f"(₹{_money(amount)}) with no receipt TDS: record it on the customer's receipt",
            }
        )
    this_quarter = quarter_of(timezone.localdate())
    for q in by_quarter:
        late = q["f16a_due"] - q["f16a_received"]
        if late and q["quarter"] < this_quarter:
            watch.append(
                {
                    "kind": "f16a",
                    "label": "Form 16A missing",
                    "note": f"{late} Form 16A missing for {q['name']}: "
                    'pick the quarter and use "Ask for 16A" on each customer',
                }
            )
    if f is None and ours:
        watch.append(
            {
                "kind": "no_file",
                "label": "Upload 26AS",
                "note": f"No Form 26AS for {fy_start(a['quarter']).year}-"
                f"{str(fy_start(a['quarter']).year + 1)[2:]} yet",
            }
        )
    return {
        "deducted": _money(deducted),
        "customers": len({r["customer_id"] for r in ours}),
        "in_26as": _money(in26),
        "not_in_26as": _money(deducted - in26),
        "claimable": _money(sum((_claimable(r) for r in every), ZERO)),
        "f16a_received": len({r["customer_id"] for r in ours if r["form16a"]}),
        "by_quarter": by_quarter,
        "watch": watch,
    }


def out(r: dict) -> dict:
    t = r["as_line"]
    return {
        "key": r["key"],
        "customer_id": r["customer_id"],
        "customer": r["customer"],
        "tan": r["tan"],
        "bill": r["bill"],
        "bill_id": r["bill_id"],
        "bill_date": r["bill_date"],
        "bill_amount": None if r["bill_amount"] is None else _money(r["bill_amount"]),
        "receipt_id": r["receipt_id"],
        "receipt": r["receipt"],
        "date": r["date"],
        "section": r["section"],
        "tds": _money(r["tds"]) if r["receipt_id"] else None,
        "as_tds": _money(t.tds) if t else None,
        "as_section": t.section if t else "",
        "as_date": t.txn_date if t else None,
        "as_booking": t.booking if t else "",
        "status": r["status"],
        "status_label": STATUS_LABEL[r["status"]],
        "form16a": _cert_out(r["form16a"]),
    }


def _cert_out(c: Form16a | None) -> dict | None:
    if c is None:
        return None
    return {
        "id": c.id,
        "certificate_no": c.certificate_no,
        "amount": _money(c.amount),
        "received_on": c.received_on,
    }


def _quarter_options(company) -> list[dict]:
    today = timezone.localdate()
    first = (
        Receipt.objects.filter(company=company, status=Receipt.SUBMITTED, tds_total__gt=0)
        .order_by("receipt_date")
        .values_list("receipt_date", flat=True)
        .first()
    )
    start = fy_start(min(first or today, today))
    out_ = []
    y = start.year
    while datetime.date(y, 4, 1) <= today:
        for q in _quarters(datetime.date(y, 4, 1)):
            if q <= today:
                out_.append({"value": q.isoformat(), "label": quarter_name(q)})
        y += 1
    return list(reversed(out_))


def _customers(company) -> list[dict]:
    return [
        {"id": pk, "name": name}
        for pk, name in Ledger.objects.filter(
            company=company, receipts__tds_total__gt=0, receipts__status=Receipt.SUBMITTED
        )
        .values_list("pk", "name")
        .distinct()
        .order_by("name")
    ]


def _file_out(f: Form26asFile | None) -> dict | None:
    if f is None:
        return None
    by = f.uploaded_by
    return {
        "year": f"{f.year_start.year}-{str(f.year_start.year + 1)[2:]}",
        "file_name": f.file_name,
        "uploaded_at": f.uploaded_at,
        "uploaded_by": (by.full_name or by.email) if by else "",
        "lines": f.lines.count(),
    }


class TdsCustomersView(APIView):
    """GET companies/<id>/tds-deducted-by-customers/?quarter=YYYY-MM-DD&customer=
    &show=all|missing|differs|matched|no_tan|not_in_books&page=&sort= and the searches.
    ?all=1: every row."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        a = report_data(company, params)
        head = {
            "company_name": company.name,
            "quarters": _quarter_options(company),
            "customers": _customers(company),
            "quarter": a["quarter"],
            "quarter_name": quarter_name(a["quarter"]),
            "upload": _file_out(a["file"]),
            "can_upload": request.user.is_owner or request.user.can(SUBMIT),
            "summary": summary(a),
            "totals": {
                "tds": _money(sum((r["tds"] for r in a["shown"]), ZERO)),
                "as_tds": _money(sum((r["as_line"].tds for r in a["shown"] if r["as_line"]), ZERO)),
            },
        }
        return ia.paging_response(params, head, a["shown"], out)


class Form26asUploadView(APIView):
    """POST companies/<id>/tds-deducted-by-customers/upload/ with `file`: the Form 26AS
    text file from TRACES (or its zip)."""

    permission_classes = [Signed]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, pk: int):
        _check(request, SUBMIT)
        company = _company(request, pk)
        f = request.FILES.get("file")
        if f is None:
            raise ValidationError({"file": ["Choose the Form 26AS text file."]})
        if f.size > MAX_FILE:
            raise ValidationError({"file": ["The file is over 10 MB."]})
        saved, filled = upload(company, request.user, f.name, f.read())
        return Response({**_file_out(saved), "tans_filled": filled}, status=201)


# Form 16A received, and asking for it -------------------------------------------------


def _customer(company, value) -> Ledger:
    led = (
        Ledger.objects.filter(company=company, pk=value, party_side="customer").first()
        if str(value or "").isdigit()
        else None
    )
    if led is None:
        raise ValidationError({"customer": ["Pick the customer."]})
    return led


def _quarter(value) -> datetime.date:
    try:
        return quarter_of(datetime.date.fromisoformat(str(value or "")))
    except ValueError:
        raise ValidationError({"quarter": ["Pick the quarter."]}) from None


class Form16aView(APIView):
    """POST companies/<id>/tds-deducted-by-customers/form-16a/ {customer, quarter,
    certificate_no, amount, received_on}: the Form 16A a customer gave for a
    quarter (saved again, it is changed). Its PDF goes in the Attachments box."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, SUBMIT)
        company = _company(request, pk)
        data = request.data
        led = _customer(company, data.get("customer"))
        q = _quarter(data.get("quarter"))
        try:
            received = datetime.date.fromisoformat(str(data.get("received_on") or ""))
        except ValueError:
            raise ValidationError({"received_on": ["Give the date it was received."]}) from None
        amount = _amount(str(data.get("amount") or "0"))
        if amount < 0:
            raise ValidationError({"amount": ["Type the TDS on the certificate."]})
        cert, _ = Form16a.objects.update_or_create(
            company=company,
            customer=led,
            quarter=q,
            defaults={
                "certificate_no": str(data.get("certificate_no") or "").strip()[:30],
                "amount": amount,
                "received_on": received,
                "added_by": request.user,
            },
        )
        return Response(_cert_out(cert), status=201)


class Form16aDetailView(APIView):
    """DELETE form-16a/<id>/: takes back a Form 16A marked by mistake."""

    permission_classes = [Signed]

    @tenant_atomic()
    def delete(self, request, pk: int, cert: int):
        _check(request, SUBMIT)
        company = _company(request, pk)
        found = Form16a.objects.filter(company=company, pk=cert).first()
        if found is None:
            raise ValidationError({"detail": "No such Form 16A."})
        from core.models import Attachment

        if Attachment.objects.filter(record_type="form_16a", record_id=found.pk).exists():
            raise ValidationError({"detail": "Remove its files first."})
        found.delete()
        return Response(status=204)


def _contacts(led: Ledger):
    if not led.party_id:
        return []
    people = list(led.party.contacts.exclude(email="").order_by("-is_primary", "name"))
    return sorted(people, key=lambda c: "accounts" not in (c.kinds or []))


def _asked(company, led: Ledger, q: datetime.date) -> list[dict]:
    rows = [r for r in _ours(company, q, quarter_end(q)) if r["customer_id"] == led.pk]
    if not rows:
        raise ValidationError(
            {"detail": f"{led.name} deducted no TDS on our receipts in {quarter_name(q)}."}
        )
    return rows


def ask_message(company, led: Ledger, q: datetime.date) -> tuple[str, str]:
    rows = _asked(company, led, q)
    total = sum((r["tds"] for r in rows), ZERO)
    lines = "\n".join(
        f"{r['receipt']} of {_dmy(r['date'])}: invoice {r['bill']}, "
        f"TDS ₹{printout.indian(_money(r['tds']))} under {r['section'] or 'the section'}"
        for r in rows
    )
    pan = f" (PAN {company.pan})" if company.pan else ""
    subject = f"Form 16A for {quarter_name(q)}: {company.name}"
    message = (
        f"You deducted TDS of ₹{printout.indian(_money(total))} when paying us in "
        f"{quarter_name(q)} ({_dmy(q)} to {_dmy(quarter_end(q))}):\n{lines}\n\n"
        f"Please send us the Form 16A for this quarter for {company.name}{pan}, and check "
        "that the TDS is shown against our PAN in your TDS return."
    )
    return subject, message


class Form16aMailView(APIView):
    """ "Ask for 16A": GET companies/<id>/tds-deducted-by-customers/mail/<customer>/<quarter>/
    gives the draft; POST {to, cc, subject, message} sends it from the
    company's mailbox and notes it on the customer's Activity."""

    permission_classes = [Signed]

    def get(self, request, pk: int, customer: int, quarter: str):
        from core import mail

        _check(request, SUBMIT)
        company = _company(request, pk)
        led = _customer(company, customer)
        q = _quarter(quarter)
        subject, message = ask_message(company, led, q)
        contacts = _contacts(led)
        acct = mail.account_of(company)
        people = [{"name": c.name, "email": c.email, "of": "Customer"} for c in contacts]
        return Response(
            {
                "customer_name": led.name,
                "mail_ready": bool(acct and acct.password),
                "from": acct.address if acct else "",
                "to": [{"name": c.name, "email": c.email} for c in contacts[:1]],
                "to_options": people,
                "cc": [{"name": request.user.display_name, "email": request.user.email}]
                if request.user.email
                else [],
                "cc_options": people,
                "subject": subject,
                "message": message,
                "signature": f"{request.user.display_name}\n{company.name}",
                "attachment": "",
            }
        )

    @tenant_atomic()
    def post(self, request, pk: int, customer: int, quarter: str):
        import html

        from audit.models import AuditEntry
        from buying.supplier_mail import _emails
        from core import mail

        _check(request, SUBMIT)
        company = _company(request, pk)
        data = request.data
        led = _customer(company, customer)
        q = _quarter(quarter)
        _asked(company, led, q)
        to = _emails(data.get("to"), "to")
        if not to:
            raise ValidationError({"to": ["Give at least one address to send to."]})
        cc = [e for e in _emails(data.get("cc"), "cc") if e not in to]
        subject = str(data.get("subject") or "").strip()[:200]
        if not subject:
            raise ValidationError({"subject": ["Give the subject."]})
        message = str(data.get("message") or "").strip()
        names = {c.email.lower(): c.name for c in _contacts(led)}
        greeting = names.get(to[0].lower(), "Sir/Madam")
        signature = f"{request.user.display_name}\n{company.name}"
        text = f"Dear {greeting},\n\n{message}\n\nRegards,\n{signature}\n"
        para = '<p style="margin:0 0 10px">{}</p>'
        body = (
            '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#1f2933">'
            + "".join(
                para.format(html.escape(x).replace("\n", "<br>"))
                for x in [f"Dear {greeting},", *message.split("\n\n"), f"Regards,\n{signature}"]
                if x.strip()
            )
            + "</div>"
        )
        try:
            mail.send(
                company,
                to=to,
                cc=cc,
                subject=subject,
                text=text,
                html=body,
                reply_to=[request.user.email] if request.user.email else [],
            )
        except mail.NotSetUp as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        record = f'Form 16A for {quarter_name(q)} asked: "{subject}" to {", ".join(to)}' + (
            f", copy to {', '.join(cc)}" if cc else ""
        )
        AuditEntry.objects.create(
            user=request.user,
            user_name=request.user.display_name[:150],
            company=company,
            record_type="ledger",
            record_id=led.pk,
            record_name=led.name[:200],
            action=AuditEntry.UPDATE,
            changes=[{"field": "form16a_mail", "label": "Mail", "old": None, "new": record}],
        )
        return Response({"sent_to": to, "cc": cc})


# The print -------------------------------------------------------------------------


def tds_pdf(company, params) -> bytes:
    from reportlab.platypus import Spacer

    from buying.payables_pdf import _build, _grid, _heading, _Kit, _width

    a = report_data(company, params)
    rows = a["shown"]
    if len(rows) > ia.ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    f = a["file"]
    story = [
        _heading(
            kit,
            _letterhead(company),
            "TDS DEDUCTED BY CUSTOMERS",
            [
                quarter_name(a["quarter"])
                + f" · {_dmy(a['quarter'])} to {_dmy(a['end'])}"
                + (
                    f" · Form 26AS uploaded {_dmy(timezone.localtime(f.uploaded_at).date())}"
                    if f and f.uploaded_at
                    else " · Form 26AS not uploaded"
                ),  # fmt: skip
                f"TDS deducted ₹{printout.indian(s['deducted'])} · in 26AS "
                f"₹{printout.indian(s['in_26as'])} · not in 26AS "
                f"₹{printout.indian(s['not_in_26as'])} · claimable "
                f"₹{printout.indian(s['claimable'])}",
                f"Printed {_dmy(datetime.date.today())}",
            ],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    heads = [("Customer · TAN", False), ("Invoice", False), ("Invoice ₹", True)]
    heads += [("Receipt", False), ("Section", False), ("TDS in Receipt ₹", True)]
    heads += [("26AS ₹", True), ("26AS", False)]
    body = []
    for r in rows:
        o = out(r)
        body.append(
            [
                kit.cell(o["customer"] + (f" · {o['tan']}" if o["tan"] else "")),
                kit.cell(" ".join(x for x in (o["bill"], _dmy(o["bill_date"])) if x)),
                kit.cell(printout.indian(o["bill_amount"]) if o["bill_amount"] else "", right=True),
                kit.cell(f"{o['receipt']} {_dmy(o['date'])}" if o["receipt"] else ""),
                kit.cell(o["section"] or o["as_section"]),
                kit.cell(printout.indian(o["tds"]) if o["tds"] else "", right=True),
                kit.cell(printout.indian(o["as_tds"]) if o["as_tds"] else "", right=True),
                kit.cell(o["status_label"], bold=o["status"] not in ("matched",)),
            ]
        )
    total = [kit.cell(f"Total: {len(rows)} line{'s' if len(rows) != 1 else ''}", bold=True)]
    total += [kit.cell("") for _ in range(4)]
    ours = _money(sum((r["tds"] for r in rows), ZERO))
    total.append(kit.cell(printout.indian(ours), right=True, bold=True))
    total.append(
        kit.cell(
            printout.indian(_money(sum((r["as_line"].tds for r in rows if r["as_line"]), ZERO))),
            right=True,
            bold=True,
        )
    )
    total.append(kit.cell(""))
    body.append(total)
    shares = [0.22, 0.15, 0.09, 0.15, 0.07, 0.09, 0.09]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    return _build(
        story,
        landscape=True,
        footer_text=f"TDS Deducted by Customers · {company.name} · {quarter_name(a['quarter'])}",
        mark=print_mark.mark(company),
        title="TDS Deducted by Customers",
    )


class TdsCustomersPdfView(APIView):
    """GET companies/<id>/tds-deducted-by-customers/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = tds_pdf(company, params)
        stem = printout._slug(f"tds-deducted-by-customers-{params.get('quarter', '')}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
