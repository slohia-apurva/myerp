"""Reports › Purchase › GSTR-2B Reconciliation (Sidharth, 2026-12-01, preview
mockups/gstr-2b/3).

The GSTR-2B JSON a person downloads from the GST portal (Returns › GSTR-2B ›
Download JSON) is uploaded once per GSTIN and month. Each of its lines is set
against our submitted purchase invoices (and its credit notes against our debit
notes) on the supplier's GSTIN and the bill number, with capitals, spaces, signs
and leading zeros ignored. Each line then gets an action, as on the portal's
Invoice Management System: "Accepted" (its input credit goes into "ITC to Claim
in 3B" for the month chosen, possibly less than the supplier's figure), "Pending"
with a reason (it comes back every month until settled) or "Rejected". Exact
matches are accepted on upload. A line or bill not settled in an earlier month
shows again in the next one, so a September bill the supplier files in October is
reconciled in October.

The statuses ("match"): matched, amount (taxable or GST differs by more than ₹1),
date, itc_na (2B says the credit is not available), probable (same supplier, date
and amounts, number written differently: "Match" links it, "Not the Same" keeps
them apart), not_in_2b and not_in_books.
"""

from __future__ import annotations

import datetime
import json
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import SUBMIT, VIEW, _check, _company, _letterhead
from buying.models import (
    DebitNote,
    GstAction,
    GstBillAction,
    Gstr2bLine,
    Gstr2bReturn,
    PurchaseInvoice,
)
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import Ledger
from tenancy.context import tenant_atomic

ZERO = Decimal("0")
PAISE = Decimal("0.01")
RUPEE = Decimal("1")  # the tolerance: amounts within ₹1 agree
ALL_LIMIT = 5000
MAX_FILE = 30 * 1024 * 1024

MATCHES = {
    "matched": "Matched",
    "amount": "Amount Differs",
    "date": "Date Differs",
    "probable": "Probable Match",
    "itc_na": "ITC Not Available",
    "not_in_2b": "Not in 2B",
    "not_in_books": "Not in Books",
}
ACTION_LABELS = {"": "No action yet", **dict(GstAction.ACTIONS)}
TABS = {
    "settle": lambda r: r["action"] == "",
    "pending": lambda r: r["action"] == GstAction.PENDING,
    "accepted": lambda r: r["action"] == GstAction.ACCEPTED,
    "rejected": lambda r: r["action"] == GstAction.REJECTED,
    "all": lambda r: True,
}
# The "ITC not available" reasons GSTR-2B gives (rsn).
ITC_REASONS = {
    "P": "Place of supply in the supplier's state, ours is another",
    "C": "Filed after the time limit (Sec 16(4))",
}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


# The file ----------------------------------------------------------------------


def number_key(text: str) -> str:
    """ "DT/0011 " and "dt-11" are the same bill: capitals, signs and leading zeros go."""
    pieces = re.split(r"[^A-Z0-9]+", (text or "").upper())
    return "".join(re.sub(r"(?<!\d)0+(?=\d)", "", p) for p in pieces)[:40]


def _amount(v) -> Decimal:
    try:
        return Decimal(str(v or 0)).quantize(PAISE)
    except InvalidOperation:
        return ZERO


def _portal_date(text) -> datetime.date | None:
    try:
        return datetime.datetime.strptime(str(text), "%d-%m-%Y").date()
    except ValueError:
        return None


WRONG_FILE = (
    "This is not a GSTR-2B JSON file. Download it from the GST portal: "
    "Returns › GSTR-2B › Download JSON."
)


def parse(raw: bytes) -> dict:
    """The GSTIN, month, date generated and lines of a GSTR-2B JSON file."""
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as err:
        raise ValidationError({"file": [WRONG_FILE]}) from err
    data = doc.get("data", doc) if isinstance(doc, dict) else None
    if not isinstance(data, dict) or not data.get("gstin") or not data.get("rtnprd"):
        raise ValidationError({"file": [WRONG_FILE]})
    rtnprd = str(data["rtnprd"])
    try:
        period = datetime.date(int(rtnprd[2:]), int(rtnprd[:2]), 1)
    except ValueError as err:
        raise ValidationError({"file": [WRONG_FILE]}) from err
    docdata = data.get("docdata") or {}
    lines: dict[tuple[str, str, str], dict] = {}

    def add(kind, supplier, number, d):
        key = number_key(number)
        if not key:
            return
        reason = str(d.get("rsn") or "")
        lines[(kind, supplier.get("ctin", "").upper(), key)] = {
            "kind": kind,
            "supplier_gstin": str(supplier.get("ctin", "")).upper()[:15],
            "supplier_name": str(supplier.get("trdnm", ""))[:200],
            "number": str(number)[:40],
            "key": key,
            "doc_date": _portal_date(d.get("dt")),
            "taxable": _amount(d.get("txval")),
            "igst": _amount(d.get("igst")),
            "cgst": _amount(d.get("cgst")),
            "sgst": _amount(d.get("sgst")),
            "cess": _amount(d.get("cess")),
            "itc_available": str(d.get("itcavl", "Y")).upper() != "N",
            "itc_reason": ITC_REASONS.get(reason, reason)[:200],
            "reverse_charge": str(d.get("rev", "N")).upper() == "Y",
        }

    # Amended invoices (b2ba) come after the originals, so the amended figures win.
    for section in ("b2b", "b2ba"):
        for supplier in docdata.get(section) or []:
            for inv in supplier.get("inv") or []:
                add(Gstr2bLine.INVOICE, supplier, inv.get("inum", ""), inv)
    for section in ("cdnr", "cdnra"):
        for supplier in docdata.get(section) or []:
            for nt in supplier.get("nt") or []:
                kind = Gstr2bLine.DEBIT if nt.get("typ") == "D" else Gstr2bLine.CREDIT
                add(kind, supplier, nt.get("ntnum", ""), nt)
    return {
        "gstin": str(data["gstin"]).upper(),
        "period": period,
        "generated_on": _portal_date(data.get("gendt")),
        "lines": lines,
    }


def gstins(company) -> dict[str, str]:
    """The company's GSTINs (its own and its branches'), each with a label."""
    out: dict[str, str] = {}
    if company.gstin:
        out[company.gstin] = company.name
    for name, gstin in company.branches.exclude(gstin="").values_list("name", "gstin"):
        if gstin in out:
            continue
        out[gstin] = name
    return out


LINE_FIELDS = [
    "supplier_name",
    "number",
    "doc_date",
    "taxable",
    "igst",
    "cgst",
    "sgst",
    "cess",
    "itc_available",
    "itc_reason",
    "reverse_charge",
]


def upload(company, user, file_name: str, raw: bytes) -> Gstr2bReturn:
    """Saves the file's lines; a second upload for the same month updates them in place,
    so the actions already taken stay."""
    parsed = parse(raw)
    if parsed["gstin"] not in gstins(company):
        raise ValidationError(
            {
                "file": [
                    f"This GSTR-2B is for {parsed['gstin']}, which is not a GSTIN of this company."
                ]
            }
        )
    lines = parsed["lines"]
    with tenant_atomic():
        ret, _ = Gstr2bReturn.objects.update_or_create(
            company=company,
            gstin=parsed["gstin"],
            period=parsed["period"],
            defaults={
                "file_name": file_name[:200],
                "generated_on": parsed["generated_on"],
                "uploaded_by": user,
                "uploaded_at": timezone.now(),
                "bills": sum(1 for x in lines.values() if x["kind"] == Gstr2bLine.INVOICE),
                "notes": sum(1 for x in lines.values() if x["kind"] != Gstr2bLine.INVOICE),
            },
        )
        old = {(x.kind, x.supplier_gstin, x.key): x for x in ret.lines.all()}
        keep = []
        for k, fields in lines.items():
            line = old.get(k)
            if line is None:
                line = Gstr2bLine.objects.create(ret=ret, **fields)
            else:
                for f in LINE_FIELDS:
                    setattr(line, f, fields[f])
                line.save()
            keep.append(line.pk)
        ret.lines.exclude(pk__in=keep).delete()
    link(company, ret.gstin)
    return ret


# Our side ----------------------------------------------------------------------


@dataclass
class Doc:
    ref: str  # "B12" a purchase invoice, "N3" a debit note
    side: str  # "bill" or "note": which 2B lines it can match
    id: int
    number: str
    bill_no: str
    key: str
    date: datetime.date | None
    posted: datetime.date
    supplier: str
    gstin: str
    taxable: Decimal
    gst: Decimal
    reverse_charge: bool = False


def _ours(gstin: str) -> Q:
    return Q(branch__gstin=gstin) | (Q(branch__gstin="") & Q(company__gstin=gstin))


def docs(company, gstin, start=None, end=None, suppliers=None, refs=None) -> list[Doc]:
    """Our submitted bills and debit notes for this GSTIN; debit notes as minus."""
    bills = PurchaseInvoice.objects.filter(company=company, status=PurchaseInvoice.SUBMITTED)
    notes = DebitNote.objects.filter(company=company, status=DebitNote.SUBMITTED)
    bills, notes = bills.filter(_ours(gstin)), notes.filter(_ours(gstin))
    if start:
        bills, notes = bills.filter(posting_date__gte=start), notes.filter(note_date__gte=start)
    if end:
        bills, notes = bills.filter(posting_date__lte=end), notes.filter(note_date__lte=end)
    if suppliers is not None:
        bills = bills.filter(supplier__party__gstin__in=suppliers)
        notes = notes.filter(supplier__party__gstin__in=suppliers)
    if refs is not None:
        bills = bills.filter(pk__in=[int(r[1:]) for r in refs if r[0] == "B"])
        notes = notes.filter(pk__in=[int(r[1:]) for r in refs if r[0] == "N"])
    out = []
    for b in bills.values(
        "pk",
        "number",
        "bill_no",
        "bill_date",
        "posting_date",
        "supplier__name",
        "supplier__party__gstin",
        "taxable_total",
        "cgst_total",
        "sgst_total",
        "igst_total",
        "reverse_charge",
    ):
        out.append(
            Doc(
                ref=f"B{b['pk']}",
                side="bill",
                id=b["pk"],
                number=b["number"],
                bill_no=b["bill_no"],
                key=number_key(b["bill_no"]),
                date=b["bill_date"] or b["posting_date"],
                posted=b["posting_date"],
                supplier=b["supplier__name"],
                gstin=(b["supplier__party__gstin"] or "").upper(),
                taxable=b["taxable_total"],
                gst=b["cgst_total"] + b["sgst_total"] + b["igst_total"],
                reverse_charge=b["reverse_charge"],
            )
        )
    for n in notes.values(
        "pk",
        "number",
        "supplier_note_no",
        "supplier_note_date",
        "note_date",
        "supplier__name",
        "supplier__party__gstin",
        "taxable_total",
        "cgst_total",
        "sgst_total",
        "igst_total",
    ):
        out.append(
            Doc(
                ref=f"N{n['pk']}",
                side="note",
                id=n["pk"],
                number=n["number"],
                bill_no=n["supplier_note_no"],
                key=number_key(n["supplier_note_no"]),
                date=n["supplier_note_date"] or n["note_date"],
                posted=n["note_date"],
                supplier=n["supplier__name"],
                gstin=(n["supplier__party__gstin"] or "").upper(),
                taxable=-n["taxable_total"],
                gst=-(n["cgst_total"] + n["sgst_total"] + n["igst_total"]),
            )
        )
    return out


def _side(line: Gstr2bLine) -> str:
    return "note" if line.kind == Gstr2bLine.CREDIT else "bill"


def _sign(line: Gstr2bLine) -> int:
    return -1 if line.kind == Gstr2bLine.CREDIT else 1


def line_taxable(line: Gstr2bLine) -> Decimal:
    return _sign(line) * line.taxable


def line_gst(line: Gstr2bLine) -> Decimal:
    return _sign(line) * (line.igst + line.cgst + line.sgst + line.cess)


def not_claimable(line: Gstr2bLine) -> Decimal:
    """The GST on our matched bill or note of items not eligible for GST input
    (Sidharth, 2026-12-24): never part of "ITC to Claim in 3B"."""
    from buying import gst_input

    doc = line.invoice if line.invoice_id else (line.debit_note if line.debit_note_id else None)
    if doc is None:
        return ZERO
    rows = []
    for name in ("lines", "expense_lines", "rate_lines", "charges"):
        rel = getattr(doc, name, None)
        if rel is not None:
            rows += list(rel.select_related("item"))
    return _sign(line) * gst_input.blocked_gst(rows)


def _ref(line: Gstr2bLine) -> str | None:
    if line.invoice_id:
        return f"B{line.invoice_id}"
    if line.debit_note_id:
        return f"N{line.debit_note_id}"
    return None


def _agree(line: Gstr2bLine, doc: Doc) -> bool:
    return abs(line_taxable(line) - doc.taxable) <= RUPEE and abs(line_gst(line) - doc.gst) <= RUPEE


def _attach(line: Gstr2bLine, ref: str) -> None:
    line.invoice_id = int(ref[1:]) if ref[0] == "B" else None
    line.debit_note_id = int(ref[1:]) if ref[0] == "N" else None


def link(company, gstin: str) -> None:
    """Links each 2B line not yet linked to our bill or debit note with the same supplier
    and number, if there is one now; an exact match is accepted for its own month."""
    lines = list(
        Gstr2bLine.objects.filter(
            ret__company=company, ret__gstin=gstin, invoice__isnull=True, debit_note__isnull=True
        ).select_related("ret")
    )
    if not lines:
        return
    taken = {
        r
        for r in (
            _ref(x)
            for x in Gstr2bLine.objects.filter(ret__company=company, ret__gstin=gstin).exclude(
                invoice__isnull=True, debit_note__isnull=True
            )
        )
        if r
    }
    found = docs(company, gstin, suppliers={x.supplier_gstin for x in lines})
    index = {(d.gstin, d.side, d.key): d for d in found if d.ref not in taken}
    now = timezone.now()
    with tenant_atomic():
        for line in lines:
            d = index.pop((line.supplier_gstin, _side(line), line.key), None)
            if d is None:
                continue
            _attach(line, d.ref)
            if (
                not line.action
                and line.itc_available
                and d.date == line.doc_date
                and _agree(line, d)
            ):
                line.action = GstAction.ACCEPTED
                line.claim = line_gst(line) - not_claimable(line)
                line.settled_in = line.ret.period
                line.auto = True
                line.acted_at = now
            line.save()


# The reconciliation ------------------------------------------------------------


def _month(d: datetime.date) -> str:
    return f"{MONTHS[d.month - 1]} {d.year}"


def _month_end(p: datetime.date) -> datetime.date:
    nxt = (p.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    return nxt - datetime.timedelta(days=1)


def _fy_start(p: datetime.date) -> datetime.date:
    """1 April of the financial year before the one `p` is in."""
    year = p.year if p.month >= 4 else p.year - 1
    return datetime.date(year - 1, 4, 1)


def _money(v) -> str | None:
    return None if v is None else str(Decimal(v).quantize(PAISE))


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def _who(holder: GstAction) -> str:
    if not holder.action:
        return ""
    if holder.auto:
        return "Auto, on upload"
    u = holder.acted_by
    name = (u.full_name or u.email) if u else ""
    when = timezone.localtime(holder.acted_at).strftime("%d-%m-%Y") if holder.acted_at else ""
    return ", ".join(x for x in (name, when) if x)


def _settled_before(holder: GstAction | None, period: datetime.date) -> bool:
    return bool(
        holder
        and holder.action in (GstAction.ACCEPTED, GstAction.REJECTED)
        and holder.settled_in
        and holder.settled_in < period
    )


def _why(match: str, line: Gstr2bLine | None, doc: Doc | None, later: str = "") -> str:
    noun = (
        "debit note" if (doc and doc.side == "note") or (line and _side(line) == "note") else "bill"
    )
    out = []
    if match == "amount":
        gst = line_gst(line) - doc.gst
        tax = line_taxable(line) - doc.taxable
        if abs(gst) > RUPEE or not abs(tax) > RUPEE:
            out.append(
                f"Tax ₹{printout.indian(_money(abs(gst)))} {'more' if gst > 0 else 'less'} in 2B"
            )
        if abs(tax) > RUPEE:
            out.append(
                f"Taxable ₹{printout.indian(_money(abs(tax)))} "
                f"{'more' if tax > 0 else 'less'} in 2B"
            )
    elif match == "date":
        days = abs((line.doc_date - doc.date).days) if line.doc_date and doc.date else 0
        out.append(f"{noun.capitalize()} date {days} day{'s' if days != 1 else ''} apart")
    elif match == "probable":
        out.append(f"{noun.capitalize()} number written differently")
    elif match == "itc_na":
        out.append(
            "2B says ITC not available" + (f" ({line.itc_reason})" if line.itc_reason else "")
        )
    elif match == "not_in_2b":
        out.append(f"In 2B of {later}" if later else "Supplier has not filed it yet")
    elif match == "not_in_books":
        out.append(f"No {noun} entered for it")
    if line and doc and doc.side == "bill" and line.reverse_charge != doc.reverse_charge:
        out.append(
            "Reverse charge differs: "
            + (
                "2B says yes, our bill says no"
                if line.reverse_charge
                else "2B says no, our bill says yes"
            )
        )
    elif line and line.reverse_charge:
        out.append("Reverse charge")
    return "; ".join(out)


def _row(period, line=None, doc: Doc | None = None, act=None, probable=False, later="") -> dict:
    if line and doc and not probable:
        if not line.itc_available:
            match = "itc_na"
        elif not _agree(line, doc):
            match = "amount"
        elif line.doc_date != doc.date:
            match = "date"
        else:
            match = "matched"
    elif probable:
        match = "probable"
    else:
        match = "not_in_books" if line else "not_in_2b"
    holder = line if line else act
    earlier = ""
    if line and line.ret.period < period:
        earlier = f"{_month(line.ret.period)} 2B"
    elif doc and doc.posted < period:
        earlier = f"{_month(doc.posted)} {'debit note' if doc.side == 'note' else 'bill'}"
    gst_books = doc.gst if doc else None
    gst_2b = line_gst(line) if line else None
    if line:
        rid = f"L{line.pk}" + (f"+{doc.ref}" if probable else "")
    else:
        rid = doc.ref
    bill_no_2b = line.number if line else ""
    date_2b = line.doc_date if line else None
    return {
        "id": rid,
        "match": match,
        "match_label": MATCHES[match],
        "earlier": earlier,
        "kind": line.kind if line else ("credit" if doc.side == "note" else "invoice"),
        "supplier": (doc.supplier if doc else "")
        or (getattr(line, "our_name", "") or line.supplier_name if line else ""),
        "gstin": line.supplier_gstin if line else doc.gstin,
        "bill_no": doc.bill_no if doc else bill_no_2b,
        "bill_no_2b": bill_no_2b if doc and line and line.key != doc.key else "",
        "date": doc.date if doc else date_2b,
        "date_2b": date_2b if doc and line and date_2b != doc.date else None,
        "doc": (
            {
                "type": "purchase_invoice" if doc.side == "bill" else "debit_note",
                "id": doc.id,
                "number": doc.number,
            }
            if doc
            else None
        ),
        "taxable_books": doc.taxable if doc else None,
        "taxable_2b": line_taxable(line) if line else None,
        "gst_books": gst_books,
        "gst_2b": gst_2b,
        "diff": (gst_books or ZERO) - (gst_2b or ZERO),
        "itc": ("Yes" if line.itc_available else "No") if line else "",
        "why": _why(match, line, doc, later),
        "action": holder.action if holder else "",
        "action_label": ACTION_LABELS[holder.action if holder else ""],
        "action_by": _who(holder) if holder else "",
        "claim": holder.claim if holder else None,
        "settled_in": holder.settled_in if holder else None,
        "reason": holder.reason if holder else "",
        "note": holder.note if holder else "",
    }


def _period(params) -> datetime.date:
    text = params.get("period", "")
    try:
        return datetime.date.fromisoformat(text[:7] + "-01")
    except ValueError as err:
        raise ValidationError({"period": ["Give the month as YYYY-MM."]}) from err


def _gstin(company, params) -> str:
    known = gstins(company)
    g = params.get("gstin", "").upper() or next(iter(known), "")
    if g not in known:
        raise ValidationError({"gstin": ["This is not a GSTIN of this company."]})
    return g


def rows_for(company, gstin: str, period: datetime.date, earlier=True) -> list[dict]:
    """Every row of the reconciliation for this GSTIN and month, before any search."""
    link(company, gstin)
    end = _month_end(period)
    keep = Q(ret__period=period)
    if earlier:
        open_ = Q(action__in=["", GstAction.PENDING]) | Q(settled_in__isnull=True)
        keep |= Q(ret__period__lt=period) & (open_ | Q(settled_in__gte=period))
    lines = list(
        Gstr2bLine.objects.filter(ret__company=company, ret__gstin=gstin)
        .filter(keep)
        .select_related("ret", "acted_by")
    )
    # Which of our documents are linked to a 2B line, and the month of its return.
    linked = {}
    for inv, note, p in Gstr2bLine.objects.filter(
        ret__company=company, ret__gstin=gstin
    ).values_list("invoice_id", "debit_note_id", "ret__period"):
        if inv:
            linked[f"B{inv}"] = p
        if note:
            linked[f"N{note}"] = p
    shown_refs = {_ref(x) for x in lines} - {None}
    ours = docs(company, gstin, _fy_start(period) if earlier else period, end)
    ours += docs(company, gstin, refs=shown_refs - {d.ref for d in ours})
    by_ref = {d.ref: d for d in ours}
    acts = {}
    for a in (
        GstBillAction.objects.filter(company=company)
        .filter(
            Q(invoice_id__in=[d.id for d in ours if d.side == "bill"])
            | Q(debit_note_id__in=[d.id for d in ours if d.side == "note"])
        )
        .select_related("acted_by")
    ):
        acts[f"B{a.invoice_id}" if a.invoice_id else f"N{a.debit_note_id}"] = a

    rows = []
    lonely_lines = []
    for line in lines:
        doc = by_ref.get(_ref(line)) if _ref(line) else None
        if doc is None:
            lonely_lines.append(line)
        else:
            rows.append(_row(period, line, doc))
    lonely_docs = []
    for d in ours:
        if d.ref in linked and linked[d.ref] <= period:
            continue  # shown with its 2B line, or settled in an earlier month
        act = acts.get(d.ref)
        if d.posted < period and (_settled_before(act, period) or not earlier):
            continue
        later = _month(linked[d.ref]) if d.ref in linked else ""
        lonely_docs.append((d, act, later))
    # A line with no bill shows the supplier under our own name for it.
    names = dict(
        Ledger.objects.filter(
            company=company, party__gstin__in={x.supplier_gstin for x in lonely_lines}
        ).values_list("party__gstin", "name")
    )
    for line in lonely_lines:
        line.our_name = names.get(line.supplier_gstin, "")
    # A 2B line and a bill of the same supplier, date and amounts: a probable match.
    free = defaultdict(list)
    for d, act, later in lonely_docs:
        if not later and not (act and act.action):
            free[(d.gstin, d.side, d.date)].append(d)
    paired = set()
    for line in lonely_lines:
        pick = None
        for d in free.get((line.supplier_gstin, _side(line), line.doc_date), []):
            if d.ref not in paired and d.ref not in line.not_same and _agree(line, d):
                pick = d
                break
        if pick:
            paired.add(pick.ref)
            rows.append(_row(period, line, pick, probable=True))
        else:
            rows.append(_row(period, line))
    for d, act, later in lonely_docs:
        if d.ref not in paired:
            rows.append(_row(period, doc=d, act=act, later=later))
    return rows


def summary(rows: list[dict], period: datetime.date) -> dict:
    def count(test):
        return sum(1 for r in rows if test(r))

    def total(key, test):
        return _money(sum(((r[key] or ZERO) for r in rows if test(r)), ZERO))

    accepted = TABS["accepted"]
    pending = TABS["pending"]
    rejected = TABS["rejected"]

    def at_risk(r):
        return r["match"] in ("not_in_2b", "itc_na") and r["action"] != GstAction.REJECTED

    return {
        "accepted": count(accepted),
        "accepted_itc": total("claim", accepted),
        "to_settle": count(TABS["settle"]),
        "pending": count(pending),
        "pending_earlier": count(lambda r: pending(r) and r["earlier"]),
        "at_risk": total("gst_books", at_risk),
        "at_risk_count": count(at_risk),
        "rejected": count(rejected),
        "rejected_itc": total("gst_2b", rejected),
        "to_claim": total("claim", lambda r: accepted(r) and r["settled_in"] == period),
        "tabs": {k: count(t) for k, t in TABS.items()},
    }


def _has(r: dict, keys, word: str) -> bool:
    w = word.lower()
    for k in keys:
        v = r[k]
        if k == "doc":
            v = v["number"] if v else ""
        if isinstance(v, datetime.date):
            v = _dmy(v)
        if w in str(v or "").lower():
            return True
    return False


SEARCHES = {
    "match_text": ["match_label", "earlier"],
    "supplier": ["supplier", "gstin"],
    "bill_no": ["bill_no", "bill_no_2b", "date", "date_2b"],
    "entry": ["doc"],
    "action": ["action_label", "action_by", "reason", "note"],
    "why": ["why"],
}
SORTS = {
    "match": "match_label",
    "supplier": "supplier",
    "bill_no": "bill_no",
    "entry": "entry",
    "taxable": "taxable_books",
    "gst": "gst_books",
    "diff": "diff",
    "itc": "itc",
    "action": "action_label",
    "why": "why",
}
ORDER = list(MATCHES)


def pick(rows: list[dict], params) -> list[dict]:
    """The rows of the tab, the match picked and the column searches, sorted."""
    tab = TABS.get(params.get("tab", "all"), TABS["all"])
    rows = [r for r in rows if tab(r)]
    if params.get("settled") == "0":
        rows = [r for r in rows if r["action"] in ("", GstAction.PENDING)]
    if m := params.get("match", ""):
        wanted = {"differs": {"amount", "date"}}.get(m, {m})
        rows = [r for r in rows if r["match"] in wanted]
    for name, keys in SEARCHES.items():
        for word in paging.words(params.get(name, "")):
            rows = [r for r in rows if _has(r, keys, word)]
    rows.sort(key=lambda r: (ORDER.index(r["match"]), (r["supplier"] or "").lower(), r["bill_no"]))
    key = params.get("sort", "")
    field = SORTS.get(key.removeprefix("-"))
    if field:

        def value(r):
            v = r["doc"]["number"] if field == "entry" and r["doc"] else r.get(field)
            if v is None:
                v = (
                    r["taxable_2b"]
                    if field == "taxable_books"
                    else r["gst_2b"]
                    if field == "gst_books"
                    else v
                )
            return v.lower() if isinstance(v, str) else v

        have = [r for r in rows if value(r) not in (None, "")]
        empty = [r for r in rows if value(r) in (None, "")]
        have.sort(key=value, reverse=key.startswith("-"))
        rows = have + empty
    return rows


def suppliers(rows: list[dict]) -> list[dict]:
    """One line per supplier: its bills, what is missing and what differs."""
    out: dict[str, dict] = {}
    for r in rows:
        s = out.setdefault(
            r["gstin"],
            {
                "gstin": r["gstin"],
                "supplier": r["supplier"],
                "lines": 0,
                "taxable_books": ZERO,
                "taxable_2b": ZERO,
                "gst_books": ZERO,
                "gst_2b": ZERO,
                "not_in_2b": 0,
                "not_in_books": 0,
                "differs": 0,
                "to_settle": 0,
            },
        )
        s["lines"] += 1
        for k in ("taxable_books", "taxable_2b", "gst_books", "gst_2b"):
            s[k] += r[k] or ZERO
        s["not_in_2b"] += r["match"] == "not_in_2b"
        s["not_in_books"] += r["match"] == "not_in_books"
        s["differs"] += r["match"] in ("amount", "date", "probable", "itc_na")
        s["to_settle"] += r["action"] == ""
    found = sorted(
        out.values(), key=lambda s: (-(abs(s["gst_books"] - s["gst_2b"])), s["supplier"].lower())
    )
    for s in found:
        s["diff"] = s["gst_books"] - s["gst_2b"]
    return found


MONEY_OUT = ("taxable_books", "taxable_2b", "gst_books", "gst_2b", "diff", "claim")


def out(r: dict) -> dict:
    return {**r, **{k: _money(r[k]) for k in MONEY_OUT if k in r}}


def _periods(company, gstin) -> list[str]:
    today = timezone.localdate().replace(day=1)
    months = set()
    p = today
    for _ in range(18):
        months.add(p)
        p = (p - datetime.timedelta(days=1)).replace(day=1)
    months |= set(
        Gstr2bReturn.objects.filter(company=company, gstin=gstin).values_list("period", flat=True)
    )
    return [m.strftime("%Y-%m") for m in sorted(months, reverse=True)]


class Gstr2bView(APIView):
    """GET companies/<id>/gstr-2b/?period=YYYY-MM&gstin=&earlier=0|1&tab=settle|pending|
    accepted|rejected|all&match=&view=bills|suppliers&page=&sort= and the searches
    (match, supplier, bill_no, entry, action, why). ?all=1 gives every row."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        known = gstins(company)
        if not known:
            return Response(
                {
                    "company_name": company.name,
                    "gstins": [],
                    "periods": [],
                    "results": [],
                    "count": 0,
                }
            )
        period, gstin = _period(params), _gstin(company, params)
        every = rows_for(company, gstin, period, params.get("earlier", "1") == "1")
        ret = Gstr2bReturn.objects.filter(company=company, gstin=gstin, period=period).first()
        rows = pick(every, params)
        totals = {
            k: _money(sum((r[k] or ZERO for r in rows), ZERO))
            for k in ("taxable_books", "taxable_2b", "gst_books", "gst_2b", "diff")
        }
        found = suppliers(rows) if params.get("view") == "suppliers" else rows
        head = {
            "company_name": company.name,
            "gstins": [{"gstin": g, "name": n} for g, n in known.items()],
            "periods": _periods(company, gstin),
            "period": period.strftime("%Y-%m"),
            "gstin": gstin,
            "upload": ret
            and {
                "file_name": ret.file_name,
                "generated_on": ret.generated_on,
                "uploaded_by": (ret.uploaded_by.full_name or ret.uploaded_by.email)
                if ret.uploaded_by
                else "",
                "uploaded_at": ret.uploaded_at,
                "bills": ret.bills,
                "notes": ret.notes,
            },
            "summary": summary(every, period),
            "totals": totals,
            "can_act": request.user.can(SUBMIT),
        }
        count = len(found)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError({"detail": f"{count:,} lines is too many to print."})
            return Response({**head, "count": count, "results": [out(r) for r in found]})
        size = paging.PAGE_SIZE
        last = max(1, -(-count // size))
        try:
            page = min(max(1, int(params.get("page", 1))), last)
        except ValueError:
            page = 1
        return Response(
            {
                **head,
                "count": count,
                "page": page,
                "pages": last,
                "page_size": size,
                "results": [out(r) for r in found[(page - 1) * size : page * size]],
            }
        )


class Gstr2bUploadView(APIView):
    """POST companies/<id>/gstr-2b/upload/ with `file`: the GSTR-2B JSON."""

    permission_classes = [Signed]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, pk: int):
        _check(request, SUBMIT)
        company = _company(request, pk)
        f = request.FILES.get("file")
        if f is None:
            raise ValidationError({"file": ["Choose the GSTR-2B JSON file."]})
        if f.size > MAX_FILE:
            raise ValidationError({"file": ["The file is over 30 MB."]})
        ret = upload(company, request.user, f.name, f.read())
        return Response(
            {
                "gstin": ret.gstin,
                "period": ret.period.strftime("%Y-%m"),
                "bills": ret.bills,
                "notes": ret.notes,
            },
            status=201,
        )


# Actions -----------------------------------------------------------------------

ACTS = {"accept", "pending", "reject", "undo", "match", "not_same"}


def _holder(company, rid: str):
    """The 2B line (and the bill paired with it, for a probable match) or our own
    document's action record, for a row id."""
    line_part, _, pair = rid.partition("+")
    if line_part.startswith("L") and line_part[1:].isdigit():
        line = (
            Gstr2bLine.objects.filter(pk=int(line_part[1:]), ret__company=company)
            .select_related("ret")
            .first()
        )
        if line is None:
            raise ValidationError({"rows": [f"Line {rid} is not found."]})
        doc = None
        ref = pair or _ref(line)
        if ref:
            found = docs(company, line.ret.gstin, refs={ref})
            doc = found[0] if found else None
            if pair and doc is None:
                raise ValidationError({"rows": [f"Bill {pair} is not found."]})
        return line, doc, bool(pair)
    if rid[:1] in ("B", "N") and rid[1:].isdigit():
        model = PurchaseInvoice if rid[0] == "B" else DebitNote
        obj = model.objects.filter(pk=int(rid[1:]), company=company, status="submitted").first()
        if obj is None:
            raise ValidationError({"rows": [f"Entry {rid} is not found."]})
        field = "invoice" if rid[0] == "B" else "debit_note"
        act, _ = GstBillAction.objects.get_or_create(company=company, **{field: obj})
        return act, obj, False
    raise ValidationError({"rows": [f"{rid} is not a line of the reconciliation."]})


def act(company, user, data: dict) -> int:
    what = data.get("action", "")
    if what not in ACTS:
        raise ValidationError({"action": [f"Pick one of {', '.join(sorted(ACTS))}."]})
    rids = data.get("rows") or []
    if not isinstance(rids, list) or not rids:
        raise ValidationError({"rows": ["Tick at least one line."]})
    period = _period({"period": data.get("period", "")})
    reason = str(data.get("reason", "")).strip()[:100]
    note = str(data.get("note", "")).strip()
    if what in ("pending", "reject") and not reason:
        raise ValidationError({"reason": ["Give the reason."]})
    claim_in = period
    if data.get("claim_in"):
        claim_in = _period({"period": data["claim_in"]})
    now = timezone.now()
    with tenant_atomic():
        for rid in rids:
            holder, doc, probable = _holder(company, str(rid))
            line = holder if isinstance(holder, Gstr2bLine) else None
            name = f"{getattr(doc, 'bill_no', '') or (line.number if line else rid)}"
            if what in ("match", "not_same"):
                if not (line and probable):
                    raise ValidationError({"rows": [f"{name} is not a probable match."]})
                if what == "match":
                    _attach(line, doc.ref)
                    line.by_hand = True
                else:
                    line.not_same = [*line.not_same, doc.ref]
                line.save()
                continue
            if what == "undo":
                holder.action, holder.claim, holder.settled_in = "", None, None
                holder.reason, holder.note, holder.auto = "", "", False
                holder.acted_by, holder.acted_at = None, None
                holder.save()
                continue
            if what == "accept":
                if line is None:
                    raise ValidationError(
                        {
                            "rows": [
                                f"{name} is not in GSTR-2B, so its input credit cannot be "
                                "claimed yet. Keep it pending until the supplier files it."
                            ]
                        }
                    )
                if probable:
                    _attach(line, doc.ref)
                    line.by_hand = True
                if claim_in < line.ret.period:
                    raise ValidationError(
                        {
                            "claim_in": [
                                f"{name} is in the 2B of {_month(line.ret.period)}; "
                                "claim it then or later."
                            ]
                        }
                    )
                most = line_gst(line)
                how = str(data.get("claim", "supplier"))
                blocked = not_claimable(line)
                if not line.itc_available:
                    amount = ZERO
                elif how == "supplier":
                    amount = most - blocked
                elif how == "ours":
                    amount = (doc.gst if doc else most) - blocked
                else:
                    try:
                        amount = Decimal(how).quantize(PAISE) * (1 if most >= 0 else -1)
                    except InvalidOperation as err:
                        raise ValidationError(
                            {"claim": ["Give the input credit to claim as an amount."]}
                        ) from err
                if abs(amount) > abs(most):
                    raise ValidationError(
                        {
                            "claim": [
                                f"{name}: the credit claimed cannot be more than the supplier's "
                                f"₹{printout.indian(_money(abs(most)))} in 2B."
                            ]
                        }
                    )
                if amount < 0 < most or amount > 0 > most:
                    raise ValidationError(
                        {"claim": ["Give the input credit to claim as an amount."]}
                    )
                holder.action, holder.claim, holder.settled_in = (
                    GstAction.ACCEPTED,
                    amount,
                    claim_in,
                )
            elif what == "pending":
                holder.action, holder.claim, holder.settled_in = GstAction.PENDING, None, None
            else:
                holder.action, holder.claim, holder.settled_in = GstAction.REJECTED, None, period
            holder.reason = reason if what != "accept" else ""
            holder.note = note
            holder.auto = False
            holder.acted_by, holder.acted_at = user, now
            holder.save()
    return len(rids)


class Gstr2bActView(APIView):
    """POST companies/<id>/gstr-2b/act/ {rows: ["L12", "L13+B40", "B7"], action:
    accept|pending|reject|undo|match|not_same, period: YYYY-MM, claim: supplier|ours|
    <amount>, claim_in: YYYY-MM, reason, note}."""

    permission_classes = [Signed]
    parser_classes = [JSONParser]

    def post(self, request, pk: int):
        _check(request, SUBMIT)
        company = _company(request, pk)
        done = act(company, request.user, request.data)
        return Response({"done": done})


# The print -----------------------------------------------------------------------
# Landscape A4 in the coloured look of the Purchase Register: "Shown" and "Summary"
# boxes, then the lines with the books' figures over the 2B ones.


def gstr2b_pdf(company, params) -> bytes:
    from reportlab.lib import colors
    from reportlab.platypus import Spacer, Table, TableStyle

    from buying.payables_pdf import (
        CARD,
        DEEP,
        INK,
        LEAF,
        RED,
        SUB,
        _build,
        _grid,
        _heading,
        _Kit,
        _width,
    )

    period, gstin = _period(params), _gstin(company, params)
    every = rows_for(company, gstin, period, params.get("earlier", "1") == "1")
    rows = pick(every, params)
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(every, period)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    month = _month(period)
    not_settled = params.get("settled") == "0"
    title = "GSTR-2B RECONCILIATION"
    story = [
        _heading(
            kit,
            _letterhead(company),
            title,
            [
                f"{month} · GSTIN {gstin}",
                "Lines not settled" if not_settled else "All lines",
                f"Printed {_dmy(datetime.date.today())}",
            ],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}
    shown_lines = [
        f"Return period {month}",
        "Lines not yet accepted or rejected" if not_settled else "Every line",
        "Earlier months not yet settled included"
        if params.get("earlier", "1") == "1"
        else "This month only",
    ]
    if m := params.get("match"):
        shown_lines.append(MATCHES.get(m, "Amount or date differs"))
    shown = [kit.p("SHOWN", **cap)] + [kit.p(kit.t(x), size=S.BODY) for x in shown_lines]

    def two(pairs):
        body = [
            [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
            for k, v in pairs
        ]
        k, v = pairs[-1]
        body[-1] = [
            kit.p(kit.t(k), size=S.GRAND, bold=True, colour=DEEP),
            kit.p(kit.t(v), size=S.GRAND, bold=True, colour=DEEP, align="right"),
        ]
        t = Table(body, colWidths=[None, 90])
        t.setStyle(
            TableStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 1.2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2),
                    ("LINEABOVE", (0, -1), (-1, -1), 1.6, colors.HexColor(LEAF)),
                    ("TOPPADDING", (0, -1), (-1, -1), S.HEAD_PAD),
                ]
            )
        )
        return t

    left = [
        kit.p("SUMMARY", **cap),
        two(
            [
                ("Accepted", f"{s['accepted']} · ITC {printout.indian(s['accepted_itc'])}"),
                ("To settle", str(s["to_settle"])),
                ("Kept pending", str(s["pending"])),
                ("Rejected", f"{s['rejected']} · ITC {printout.indian(s['rejected_itc'])}"),
                ("ITC at risk", printout.indian(s["at_risk"])),
            ]
        ),
    ]
    right = [
        kit.p("THESE LINES", **cap),
        two(
            [
                ("Lines", str(len(rows))),
                (
                    "GST in books",
                    printout.indian(_money(sum((r["gst_books"] or ZERO for r in rows), ZERO))),
                ),
                (
                    "GST in 2B",
                    printout.indian(_money(sum((r["gst_2b"] or ZERO for r in rows), ZERO))),
                ),
                ("ITC to claim in 3B", printout.indian(s["to_claim"])),
            ]
        ),
    ]
    third = (width - 20) / 3
    boxes = Table([[shown, "", left, "", right]], colWidths=[third, 10, third, 10, third])
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), S.BOX_PAD),
        ("BOTTOMPADDING", (0, 0), (-1, -1), S.BOX_PAD),
    ]
    for col in (0, 2, 4):
        style.append(("BACKGROUND", (col, 0), (col, 0), colors.HexColor(CARD)))
    for col in (1, 3):
        style += [("LEFTPADDING", (col, 0), (col, 0), 0), ("RIGHTPADDING", (col, 0), (col, 0), 0)]
    boxes.setStyle(TableStyle(style))
    story += [boxes, Spacer(1, S.GAP)]

    heads = [("Match", False), ("Supplier · GSTIN", False), ("Bill No · Date", False)]
    heads += [("Entry No", False), ("Taxable ₹ Books · 2B", True), ("GST ₹ Books · 2B", True)]
    heads += [("GST Diff ₹", True), ("Your Action · Why", False)]

    def money(v):
        return printout.indian(_money(v)) if v is not None else ""

    def cell(main, note="", right=False, ink=INK):
        text = kit.t(main)
        if note:
            text += f'<br/><font size="{S.NOTE}" color="{SUB}">{kit.t(note)}</font>'
        return kit.p(
            text,
            size=kit.size,
            lead=kit.size * 1.25,
            colour=ink,
            align="right" if right else "left",
        )

    body = []
    for r in rows:
        bill_note = " · ".join(
            x
            for x in (
                r["bill_no_2b"] and f"2B: {r['bill_no_2b']}",
                _dmy(r["date"]),
                r["date_2b"] and f"2B: {_dmy(r['date_2b'])}",
            )
            if x
        )
        action = r["action_label"] + (f" ({r['action_by']})" if r["action_by"] else "")
        why = "; ".join(x for x in (r["reason"], r["note"], r["why"]) if x)
        body.append(
            [
                cell(
                    r["match_label"],
                    r["earlier"],
                    ink=RED if r["match"] in ("not_in_2b", "itc_na") else INK,
                ),
                cell(r["supplier"], r["gstin"]),
                cell(r["bill_no"], bill_note),
                cell(r["doc"]["number"] if r["doc"] else ""),
                cell(money(r["taxable_books"]), money(r["taxable_2b"]), right=True),
                cell(money(r["gst_books"]), money(r["gst_2b"]), right=True),
                cell(
                    money(r["diff"]) if r["diff"] else "", right=True, ink=RED if r["diff"] else INK
                ),
                cell(action, why),
            ]
        )
    total = [kit.cell(f"Total: {len(rows)} line{'s' if len(rows) != 1 else ''}", bold=True)]
    total += [kit.cell("")] * 3
    total += [
        kit.cell(
            printout.indian(_money(sum((r[k] or ZERO for r in rows), ZERO))), right=True, bold=True
        )
        for k in ("taxable_books", "gst_books", "diff")
    ]
    total.append(kit.cell(""))
    body.append(total)
    shares = [0.09, 0.19, 0.13, 0.11, 0.1, 0.09, 0.07]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares], span=4))
    footer = f"GSTR-2B Reconciliation · {company.name} · {gstin} · {month}"
    return _build(
        story,
        landscape=True,
        footer_text=footer,
        mark=print_mark.mark(company),
        title="GSTR-2B Reconciliation",
    )


class Gstr2bPdfView(APIView):
    """GET companies/<id>/gstr-2b/pdf/ with the screen's choices; &settled=0 prints the
    lines not yet accepted or rejected; &download=1 downloads it."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = gstr2b_pdf(company, params)
        stem = printout._slug(f"gstr-2b-reconciliation-{params.get('period', '')}")
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
