"""Reports › Sales › GST and E-invoice › GSTR-1 Return (Sidharth, 2026-12-15,
preview mockups/gstr-1/1).

The outward supplies of one GSTIN for one month, sorted into the tables the GST
portal asks for, with the checks to make before filing and the GSTR-1 JSON to
upload (Returns › GSTR-1 › Prepare Offline › Upload). No GST API is used.

* An invoice belongs to the GSTIN of its "Bill From" branch (else its despatch
  branch; a branch with no GSTIN of its own uses the company's).
* Its table comes from the customer's GST type and the invoice: B2B (regular or
  composition, 4A), SEZ (6B, filed in the B2B list as SEWP / SEWOP), Export
  (overseas, 6A, WPAY when IGST is charged), B2CL (unregistered, interstate,
  invoice value over ₹1 lakh, 5) and B2CS (every other unregistered sale, summed
  by place of supply and rate, 7). Lines at 0% to Indian customers go to table 8
  (nil rated) instead.
* Credit notes dated in the month: to registered customers (and SEZ) 9B CDNR; to
  unregistered ones 9B CDNUR when the invoice was B2CL or an export; otherwise
  they lower B2CS, as the portal wants.
* Table 12 (HSN summary) in its two tabs, B2B (registered and SEZ) and B2C
  (everything else), by HSN, GST unit (UQC) and rate, credit notes as minus.
* Table 13 (documents issued): each invoice and credit-note series, first and
  last number, how many, how many cancelled.

"Mark as Filed…" keeps the filing date and ARN (Gstr1Filing); it locks nothing.
"""

from __future__ import annotations

import calendar
import datetime
import json
import re
from collections import defaultdict
from decimal import Decimal

from django.db.models import Q, Sum
from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import paging
from core.api import Signed
from core.india import STATES
from core.models import Item, Party
from posting import accounts
from posting.models import GLEntry
from selling.api import SUBMIT, VIEW, _check, _company
from selling.models import (
    CreditNote,
    CreditNoteLine,
    Gstr1Filing,
    SalesInvoice,
    SalesInvoiceCharge,
    SalesInvoiceLine,
)

ZERO = Decimal("0")
PAISE = Decimal("0.01")
B2CL_LIMIT = Decimal("100000")  # invoice value, from 1 August 2024
REGISTERED = (Party.REGULAR, Party.COMPOSITION)
TAXES = ("igst", "cgst", "sgst")

TABLES = [
    # key, table number, what
    ("b2b", "4A", "B2B – registered customers"),
    ("b2cl", "5", "B2CL – large interstate to unregistered (over ₹1 lakh)"),
    ("exp", "6A", "Exports (with / without payment of tax)"),
    ("sez", "6B", "SEZ supplies"),
    ("b2cs", "7", "B2CS – other unregistered (by state and rate)"),
    ("nil", "8", "Nil rated, exempt, non-GST"),
    ("cdnr", "9B", "Credit / debit notes – registered (CDNR)"),
    ("cdnur", "9B", "Credit / debit notes – unregistered (CDNUR)"),
    ("hsn_b2b", "12", "HSN summary – B2B tab"),
    ("hsn_b2c", "12", "HSN summary – B2C tab"),
    ("docs", "13", "Documents issued (series, from–to, cancelled)"),
]
TAB_KEYS = [t[0] for t in TABLES]


def _money(v) -> str:
    return str(Decimal(v or 0).quantize(PAISE))


def _q(v) -> Decimal:
    return Decimal(v or 0).quantize(PAISE)


def _rate(rate) -> str:
    return f"{Decimal(rate).normalize():f}"


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def _period(params) -> tuple[str, datetime.date, datetime.date]:
    text = params.get("period", "")
    if not text:
        last = datetime.date.today().replace(day=1) - datetime.timedelta(days=1)
        text = last.strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-\d{2}", text) or not 1 <= int(text[5:]) <= 12:
        raise ValidationError({"period": ["Give the month as YYYY-MM."]})
    y, m = int(text[:4]), int(text[5:])
    return text, datetime.date(y, m, 1), datetime.date(y, m, calendar.monthrange(y, m)[1])


def _gstin_of(branch, company) -> str:
    return (branch.gstin or company.gstin) if branch else company.gstin


def gstins(company) -> list[dict]:
    """The company's GSTINs: the company's own and each branch's."""
    found: dict[str, dict] = {}
    for b in company.branches.order_by("-is_head_office", "name"):
        g = _gstin_of(b, company)
        if g and g not in found:
            found[g] = {"gstin": g, "state": STATES.get(g[:2], ""), "branches": [b.name]}
        elif g:
            found[g]["branches"].append(b.name)
    if company.gstin and company.gstin not in found:
        found[company.gstin] = {
            "gstin": company.gstin,
            "state": STATES.get(company.gstin[:2], ""),
            "branches": [],
        }
    return list(found.values())


def _branch_ids(company, gstin: str) -> list[int]:
    return [b.pk for b in company.branches.all() if _gstin_of(b, company) == gstin]


def _of_gstin(rows, ids: list[int]):
    return rows.filter(Q(bill_from_id__in=ids) | Q(bill_from__isnull=True, branch_id__in=ids))


def _kind(party: Party | None, inv: SalesInvoice) -> str:
    """The table of an invoice: b2b, sez, exp, b2cl or b2cs."""
    t = party.gst_type if party else ""
    if t in REGISTERED:
        return "b2b"
    if t == Party.SEZ:
        return "sez"
    if t == Party.OVERSEAS:
        return "exp"
    if inv.interstate and inv.total > B2CL_LIMIT:
        return "b2cl"
    return "b2cs"


def _parts(lines) -> dict[Decimal, dict]:
    """A document's taxable value and tax per GST rate."""
    out: dict[Decimal, dict] = defaultdict(lambda: {"taxable": ZERO, **{k: ZERO for k in TAXES}})
    for ln, taxable in lines:
        o = out[ln.gst_rate]
        o["taxable"] += taxable
        for k in TAXES:
            o[k] += getattr(ln, k)
    return dict(sorted(out.items()))


def _pos(code: str, party: Party | None) -> str:
    return "96" if party and party.gst_type == Party.OVERSEAS else (code or "")


def _pos_label(code: str) -> str:
    return "96-Other Countries" if code == "96" else f"{code}-{STATES.get(code, '')}"


def _series(number: str) -> str:
    """The series of a number: everything before its last run of digits."""
    m = re.match(r"^(.*?)(\d+)$", number or "")
    return m.group(1) if m else number


def build(company, params) -> dict:
    """The whole return for ?period=YYYY-MM&gstin=…"""
    period, start, end = _period(params)
    choices = gstins(company)
    gstin = params.get("gstin", "") or (choices[0]["gstin"] if choices else "")
    if choices and gstin not in {c["gstin"] for c in choices}:
        raise ValidationError({"gstin": ["Pick one of the company's GSTINs."]})
    ids = _branch_ids(company, gstin)

    invoices = list(
        _of_gstin(SalesInvoice.objects.filter(company=company), ids)
        .filter(invoice_date__range=(start, end))
        .exclude(number="")
        .select_related("customer__party")
        .order_by("invoice_date", "number")
    )
    live = [i for i in invoices if i.status == SalesInvoice.SUBMITTED]
    notes_all = list(
        _of_gstin(CreditNote.objects.filter(company=company), ids)
        .filter(note_date__range=(start, end))
        .exclude(number="")
        .select_related("customer__party", "invoice__customer__party")
        .order_by("note_date", "number")
    )
    notes = [n for n in notes_all if n.status == CreditNote.SUBMITTED]

    inv_lines: dict[int, list] = defaultdict(list)
    for ln in SalesInvoiceLine.objects.filter(invoice__in=live).select_related("item", "unit"):
        inv_lines[ln.invoice_id].append((ln, ln.taxable))
    for c in SalesInvoiceCharge.objects.filter(invoice__in=live).select_related("item"):
        inv_lines[c.invoice_id].append((c, c.amount))
    note_lines: dict[int, list] = defaultdict(list)
    for ln in CreditNoteLine.objects.filter(note__in=notes).select_related("item", "unit"):
        note_lines[ln.note_id].append((ln, ln.taxable))

    tabs: dict[str, list] = {k: [] for k in TAB_KEYS}
    b2cs: dict[tuple, dict] = defaultdict(lambda: {"taxable": ZERO, **{k: ZERO for k in TAXES}})
    nil: dict[str, Decimal] = defaultdict(lambda: ZERO)
    hsn: dict[str, dict] = {"hsn_b2b": {}, "hsn_b2c": {}}
    counts: dict[str, int] = defaultdict(int)
    checks: list[dict] = []
    no_irn, no_sb, short_hsn, no_uqc = [], [], set(), set()
    kinds: dict[int, str] = {}

    def add_hsn(tab: str, ln, taxable: Decimal, sign: int):
        item = ln.item
        service = item.item_type == Item.SERVICE or isinstance(ln, SalesInvoiceCharge)
        code = (item.hsn or "").strip()
        uqc = "NA" if service else ((getattr(ln, "unit", None) and ln.unit.gst_code) or "OTH")
        if not service and len(code) < 6:
            short_hsn.add(code or "(none)")
        if not service and uqc == "OTH":
            no_uqc.add(ln.unit.name if getattr(ln, "unit", None) else item.name)
        key = (code, uqc, ln.gst_rate)
        h = hsn[tab].setdefault(
            key,
            {"hsn": code, "desc": item.name[:30], "uqc": uqc, "rate": ln.gst_rate, "qty": ZERO,
             "taxable": ZERO, **{k: ZERO for k in TAXES}},
        )  # fmt: skip
        h["qty"] += sign * (Decimal(getattr(ln, "qty", 0) or 0) if not service else ZERO)
        h["taxable"] += sign * taxable
        for k in TAXES:
            h[k] += sign * getattr(ln, k)

    for inv in live:
        party = inv.customer.party if inv.customer.party_id else None
        kind = _kind(party, inv)
        kinds[inv.pk] = kind
        pos = _pos(inv.place_of_supply, party)
        lines = inv_lines.get(inv.pk, [])
        domestic = kind != "exp"
        taxed = [(ln, t) for ln, t in lines if not (domestic and ln.gst_rate == 0)]
        for ln, t in lines:
            if domestic and ln.gst_rate == 0:
                reg = "B2B" if kind in ("b2b", "sez") else "B2C"
                nil[f"{'INTER' if inv.interstate else 'INTRA'}{reg}"] += t
            add_hsn("hsn_b2b" if kind in ("b2b", "sez") else "hsn_b2c", ln, t, 1)
        if kind in ("b2b", "sez", "exp") and not inv.irn:
            no_irn.append(inv.number)
        if kind == "exp" and not (inv.shipping_bill_no and inv.shipping_bill_date):
            no_sb.append(inv.number)
        base = {
            "id": inv.pk,
            "number": inv.number,
            "date": inv.invoice_date,
            "customer": inv.customer.name,
            "gstin": party.gstin if party else "",
            "pos": _pos_label(pos),
            "value": _money(inv.total),
            "irn": bool(inv.irn),
        }
        if kind == "b2cs":
            for rate, s in _parts(taxed).items():
                b = b2cs[("INTER" if inv.interstate else "INTRA", pos, rate)]
                for k in ("taxable", *TAXES):
                    b[k] += s[k]
            counts["b2cs"] += 1
            continue
        if not taxed:
            continue
        counts[kind] += 1
        for rate, s in _parts(taxed).items():
            row = {**base, "rate": _rate(rate), **{k: _money(v) for k, v in s.items()}}
            if kind == "sez":
                row["inv_typ"] = "SEZ with payment" if inv.igst_total else "SEZ without payment"
            if kind == "exp":
                row["exp_typ"] = "WPAY" if inv.igst_total else "WOPAY"
                row["port"] = inv.port_of_loading
                row["sb_no"] = inv.shipping_bill_no
                row["sb_date"] = inv.shipping_bill_date
            tabs[kind].append(row)

    for n in notes:
        party = n.customer.party if n.customer.party_id else None
        t = party.gst_type if party else ""
        lines = note_lines.get(n.pk, [])
        inv_kind = kinds.get(n.invoice_id) or _kind(
            n.invoice.customer.party if n.invoice.customer.party_id else None, n.invoice
        )
        pos = _pos(n.place_of_supply, party)
        hsn_tab = "hsn_b2b" if t in REGISTERED or t == Party.SEZ else "hsn_b2c"
        for ln, tx in lines:
            add_hsn(hsn_tab, ln, tx, -1)
        if t in REGISTERED or t == Party.SEZ:
            tab, ur = "cdnr", ""
        elif inv_kind in ("b2cl", "exp"):
            tab = "cdnur"
            ur = "B2CL" if inv_kind == "b2cl" else ("EXPWP" if n.igst_total else "EXPWOP")
        else:
            # A small B2C credit lowers B2CS for its state and rate.
            for rate, s in _parts(lines).items():
                b = b2cs[("INTER" if n.interstate else "INTRA", pos, rate)]
                for k in ("taxable", *TAXES):
                    b[k] -= s[k]
            counts["b2cs_notes"] += 1
            continue
        counts[tab] += 1
        for rate, s in _parts(lines).items():
            tabs[tab].append(
                {
                    "id": n.pk,
                    "number": n.number,
                    "date": n.note_date,
                    "customer": n.customer.name,
                    "gstin": party.gstin if party else "",
                    "against": n.invoice.number,
                    "ur_type": ur,
                    "pos": _pos_label(pos),
                    "value": _money(-n.total),
                    "rate": _rate(rate),
                    **{k: _money(-v) for k, v in s.items()},
                }
            )

    for (typ, pos, rate), s in sorted(b2cs.items()):
        if not any(s.values()):
            continue
        tabs["b2cs"].append(
            {"type": typ, "pos": _pos_label(pos), "rate": _rate(rate),
             **{k: _money(v) for k, v in s.items()}}
        )  # fmt: skip
    nil_names = {
        "INTERB2B": "Inter-state to registered",
        "INTRAB2B": "Intra-state to registered",
        "INTERB2C": "Inter-state to unregistered",
        "INTRAB2C": "Intra-state to unregistered",
    }
    for key, label in nil_names.items():
        if nil.get(key):
            tabs["nil"].append({"type": key, "what": label, "nil": _money(nil[key])})
    for tab in ("hsn_b2b", "hsn_b2c"):
        for h in sorted(hsn[tab].values(), key=lambda x: (x["hsn"], x["uqc"], x["rate"])):
            total = h["taxable"] + sum(h[k] for k in TAXES)
            tabs[tab].append(
                {
                    **{k: h[k] for k in ("hsn", "desc", "uqc")},
                    "rate": _rate(h["rate"]),
                    "qty": f"{h['qty'].normalize():f}",
                    "value": _money(total),
                    **{k: _money(h[k]) for k in ("taxable", *TAXES)},
                }
            )
    tabs["docs"] = _docs(invoices, notes_all)

    summary = []
    for key, table, what in TABLES:
        rows = tabs[key]
        sums = {k: _q(sum((Decimal(r.get(k, 0) or 0) for r in rows), ZERO)) for k in TAXES}
        taxable = sum((Decimal(r.get("taxable", r.get("nil", 0)) or 0) for r in rows), ZERO)
        if key == "docs":
            docs = len(rows)
        elif key.startswith("hsn") or key == "nil":
            docs = len(rows)
        elif key == "b2cs":
            docs = counts["b2cs"] + counts["b2cs_notes"]
        else:
            docs = counts[key]
        summary.append(
            {
                "key": key,
                "table": table,
                "what": what,
                "docs": docs,
                "taxable": "" if key == "docs" else _money(taxable),
                **{k: "" if key == "docs" else _money(v) for k, v in sums.items()},
            }
        )
    # The return's totals: every table but the HSN summary (which repeats them) and docs.
    main = [s for s in summary if s["key"] not in ("hsn_b2b", "hsn_b2c", "docs")]
    totals = {k: _money(sum((Decimal(s[k]) for s in main), ZERO)) for k in ("taxable", *TAXES)}
    totals["invoices"] = len(live)
    totals["credit_notes"] = len(notes)
    tax = sum((Decimal(totals[k]) for k in TAXES), ZERO)
    totals["tax"] = _money(tax)
    books = _books_tax(company, ids, start, end)
    totals["books_tax"] = _money(books)

    fixes = [
        (no_irn, "bad", f"{len(no_irn)} invoice(s) without IRN",
         "Make the e-invoice first; the portal fills these from the IRN."),
        (no_sb, "bad", f"{len(no_sb)} export(s) without shipping bill",
         "Add the shipping bill number and date on the invoice."),
        (sorted(no_uqc), "bad", "Units without a GST unit (UQC)",
         "Set the GST unit on the unit (Masters › Units); OTH is sent."),
        (sorted(short_hsn), "warn", "HSN codes shorter than 6 digits",
         "Six digits are needed above ₹5 crore turnover."),
    ]  # fmt: skip
    for items, level, title, hint in fixes:
        if items:
            checks.append(_check_row(level, title, items, hint))
    if books != tax:
        checks.append(_check_row(
            "bad", "Tax here differs from the Output GST ledgers", [],
            f"Return ₹{_money(tax)}, ledgers ₹{_money(books)} for the month. "
            "Look for journal entries on Output GST.",
        ))  # fmt: skip
    else:
        checks.append(_check_row("ok", "Tax equals the Output GST ledgers for the month", [], ""))
    filing = Gstr1Filing.objects.filter(company=company, gstin=gstin, period=period).first()
    due = (end + datetime.timedelta(days=11)).replace(day=11)
    return {
        "period": period,
        "gstin": gstin,
        "gstins": choices,
        "due": due,
        "filed": {"on": filing.filed_on, "arn": filing.arn} if filing else None,
        "summary": summary,
        "totals": totals,
        "checks": checks,
        "to_fix": sum(1 for c in checks if c["level"] == "bad"),
        "tabs": tabs,
    }


def _check_row(level: str, title: str, items: list, hint: str) -> dict:
    return {"level": level, "title": title, "items": items[:20], "more": max(0, len(items) - 20),
            "hint": hint}  # fmt: skip


def _books_tax(company, branch_ids, start, end) -> Decimal:
    """Output GST booked in the month at the GSTIN's branches (credit less debit)."""
    codes = (accounts.OUTPUT_IGST, accounts.OUTPUT_CGST, accounts.OUTPUT_SGST)
    got = GLEntry.objects.filter(
        company=company,
        ledger__system_code__in=codes,
        branch_id__in=branch_ids,
        date__range=(start, end),
    ).aggregate(c=Sum("credit"), d=Sum("debit"))
    return _q((got["c"] or ZERO) - (got["d"] or ZERO))


def _docs(invoices, notes) -> list[dict]:
    """Table 13: each series with its first and last number, count and cancelled."""
    out = []
    for nature, num, docs, cancelled in (
        ("Invoices for outward supply", 1, invoices, SalesInvoice.CANCELLED),
        ("Credit Note", 5, notes, CreditNote.CANCELLED),
    ):
        by: dict[str, list] = defaultdict(list)
        for d in docs:
            by[_series(d.number)].append(d)
        for series, items in sorted(by.items()):
            items.sort(key=lambda d: (len(d.number), d.number))
            gone = sum(1 for d in items if d.status == cancelled)
            out.append(
                {
                    "nature": nature,
                    "doc_num": num,
                    "series": series,
                    "from": items[0].number,
                    "to": items[-1].number,
                    "total": len(items),
                    "cancelled": gone,
                    "net": len(items) - gone,
                }
            )
    return out


# The JSON the portal's offline upload takes --------------------------------------


def _n(v) -> float:
    return float(Decimal(v or 0).quantize(PAISE))


def _itm(r: dict, num: int, cgst: bool = True) -> dict:
    det = {"rt": float(r["rate"]), "txval": _n(r["taxable"]), "iamt": _n(r["igst"])}
    if cgst:
        det.update(camt=_n(r["cgst"]), samt=_n(r["sgst"]))
    det["csamt"] = 0
    return {"num": num, "itm_det": det}


def _grouped(rows: list[dict], key) -> dict:
    out: dict = defaultdict(list)
    for r in rows:
        out[key(r)].append(r)
    return out


def portal_json(data: dict) -> dict:
    y, m = data["period"].split("-")
    tabs = data["tabs"]
    doc: dict = {"gstin": data["gstin"], "fp": f"{m}{y}", "version": "GST3.2.1", "hash": "hash"}

    def invs(rows, extra):
        out = []
        for (_id, _n2), parts in _grouped(rows, lambda r: (r["id"], r["number"])).items():
            r0 = parts[0]
            out.append(
                {
                    "inum": r0["number"],
                    "idt": _dmy(r0["date"]),
                    "val": _n(r0["value"]),
                    **extra(r0),
                    "itms": [_itm(p, i) for i, p in enumerate(parts, 1)],
                }
            )
        return out

    b2b_rows = tabs["b2b"] + tabs["sez"]
    if b2b_rows:
        doc["b2b"] = [
            {
                "ctin": ctin,
                "inv": invs(
                    rows,
                    lambda r: {
                        "pos": r["pos"][:2],
                        "rchrg": "N",
                        "inv_typ": {"SEZ with payment": "SEWP", "SEZ without payment": "SEWOP"}.get(
                            r.get("inv_typ", ""), "R"
                        ),
                    },
                ),
            }
            for ctin, rows in _grouped(b2b_rows, lambda r: r["gstin"]).items()
        ]
    if tabs["b2cl"]:
        doc["b2cl"] = [
            {"pos": pos, "inv": invs(rows, lambda r: {})}
            for pos, rows in _grouped(tabs["b2cl"], lambda r: r["pos"][:2]).items()
        ]
    if tabs["b2cs"]:
        doc["b2cs"] = []
        for r in tabs["b2cs"]:
            row = {"sply_ty": r["type"], "pos": r["pos"][:2], "typ": "OE",
                   "rt": float(r["rate"]), "txval": _n(r["taxable"])}  # fmt: skip
            if r["type"] == "INTER":
                row["iamt"] = _n(r["igst"])
            else:
                row.update(camt=_n(r["cgst"]), samt=_n(r["sgst"]))
            row["csamt"] = 0
            doc["b2cs"].append(row)
    if tabs["exp"]:
        doc["exp"] = []
        for typ, rows in _grouped(tabs["exp"], lambda r: r["exp_typ"]).items():
            out = []
            for (_id, _num), parts in _grouped(rows, lambda r: (r["id"], r["number"])).items():
                r0 = parts[0]
                inv = {"inum": r0["number"], "idt": _dmy(r0["date"]), "val": _n(r0["value"])}
                if r0["port"]:
                    inv["sbpcode"] = r0["port"]
                if r0["sb_no"]:
                    inv["sbnum"] = r0["sb_no"]
                if r0["sb_date"]:
                    inv["sbdt"] = _dmy(r0["sb_date"])
                inv["itms"] = [
                    {"txval": _n(p["taxable"]), "rt": float(p["rate"]), "iamt": _n(p["igst"]),
                     "csamt": 0}
                    for p in parts
                ]  # fmt: skip
                out.append(inv)
            doc["exp"].append({"exp_typ": typ, "inv": out})
    if tabs["nil"]:
        doc["nil"] = {
            "inv": [
                {"sply_ty": r["type"], "nil_amt": _n(r["nil"]), "expt_amt": 0, "ngsup_amt": 0}
                for r in tabs["nil"]
            ]
        }

    def notes(rows, extra):
        out = []
        for (_id, _num), parts in _grouped(rows, lambda r: (r["id"], r["number"])).items():
            r0 = parts[0]
            out.append(
                {
                    "ntty": "C",
                    "nt_num": r0["number"],
                    "nt_dt": _dmy(r0["date"]),
                    "val": abs(_n(r0["value"])),
                    **extra(r0),
                    "itms": [_itm({**p, **{k: abs(Decimal(p[k])) for k in ("taxable", *TAXES)}}, i)
                             for i, p in enumerate(parts, 1)],
                }
            )  # fmt: skip
        return out

    if tabs["cdnr"]:
        doc["cdnr"] = [
            {"ctin": ctin, "nt": notes(rows, lambda r: {"pos": r["pos"][:2], "rchrg": "N",
                                                         "inv_typ": "R"})}
            for ctin, rows in _grouped(tabs["cdnr"], lambda r: r["gstin"]).items()
        ]  # fmt: skip
    if tabs["cdnur"]:
        doc["cdnur"] = notes(tabs["cdnur"], lambda r: {"typ": r["ur_type"], "pos": r["pos"][:2]})
    hsn = {}
    for tab, key in (("hsn_b2b", "hsn_b2b"), ("hsn_b2c", "hsn_b2c")):
        if tabs[tab]:
            hsn[key] = [
                {
                    "num": i,
                    "hsn_sc": r["hsn"],
                    "desc": r["desc"],
                    "uqc": r["uqc"],
                    "qty": float(r["qty"]),
                    "rt": float(r["rate"]),
                    "txval": _n(r["taxable"]),
                    "iamt": _n(r["igst"]),
                    "camt": _n(r["cgst"]),
                    "samt": _n(r["sgst"]),
                    "csamt": 0,
                }
                for i, r in enumerate(tabs[tab], 1)
            ]
    if hsn:
        doc["hsn"] = hsn
    if tabs["docs"]:
        doc["doc_issue"] = {
            "doc_det": [
                {
                    "doc_num": num,
                    "docs": [
                        {
                            "num": i,
                            "from": r["from"],
                            "to": r["to"],
                            "totnum": r["total"],
                            "cancel": r["cancelled"],
                            "net_issue": r["net"],
                        }
                        for i, r in enumerate(rows, 1)
                    ],
                }  # fmt: skip
                for num, rows in _grouped(tabs["docs"], lambda r: r["doc_num"]).items()
            ]
        }
    return doc


# Views ---------------------------------------------------------------------------


def _out(v):
    if isinstance(v, datetime.date):
        return v.isoformat()
    return v


class Gstr1View(APIView):
    """GET companies/<id>/gstr-1/?period=YYYY-MM&gstin=…: the summary, checks and
    totals; with &tab=b2b|…|docs one page of that table (&page=, &all=1, and a
    search per column by its key)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = build(company, params)
        out = {k: v for k, v in data.items() if k != "tabs"}
        out["company_name"] = company.name
        out["tab_counts"] = {k: len(v) for k, v in data["tabs"].items()}
        tab = params.get("tab", "")
        if not tab:
            return Response(out)
        if tab not in TAB_KEYS:
            raise ValidationError({"tab": [f"Pick one of {', '.join(TAB_KEYS)}."]})
        rows = data["tabs"][tab]
        for key in rows[0].keys() if rows else []:
            for word in paging.words(params.get(key, "")):
                rows = [r for r in rows if word.lower() in str(_show(r[key])).lower()]
        rows = [{k: _out(v) for k, v in r.items()} for r in rows]
        if params.get("all") == "1":
            return Response({**out, "tab": tab, "results": rows})
        size = paging.PAGE_SIZE
        last = max(1, -(-len(rows) // size))
        try:
            page = min(max(1, int(params.get("page", 1))), last)
        except ValueError:
            page = 1
        return Response(
            {
                **out,
                "tab": tab,
                "count": len(rows),
                "page": page,
                "pages": last,
                "page_size": size,
                "results": rows[(page - 1) * size : page * size],
            }
        )


def _show(v):
    return _dmy(v) if isinstance(v, datetime.date) else v


class Gstr1JsonView(APIView):
    """GET companies/<id>/gstr-1/json/?period=&gstin=: the file to upload on the portal."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        data = build(company, request.query_params)
        body = json.dumps(portal_json(data), indent=1)
        y, m = data["period"].split("-")
        name = f"GSTR1_{data['gstin']}_{m}{y}.json"
        response = HttpResponse(body, content_type="application/json")
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response


class FilingSerializer(serializers.Serializer):
    period = serializers.RegexField(r"^\d{4}-\d{2}$")
    gstin = serializers.CharField(max_length=15)
    filed_on = serializers.DateField()
    arn = serializers.CharField(max_length=20, allow_blank=True, required=False, default="")


class Gstr1FiledView(APIView):
    """POST companies/<id>/gstr-1/filed/ {period, gstin, filed_on, arn}: "Mark as
    Filed…" (people who may submit sales entries). DELETE with ?period=&gstin= takes
    the mark off again."""

    permission_classes = [Signed]

    def post(self, request, pk: int):
        _check(request, SUBMIT)
        company = _company(request, pk)
        s = FilingSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if d["gstin"] not in {g["gstin"] for g in gstins(company)}:
            raise ValidationError({"gstin": ["Pick one of the company's GSTINs."]})
        if d["filed_on"] > datetime.date.today():
            raise ValidationError({"filed_on": ["The filing date cannot be in the future."]})
        f, _ = Gstr1Filing.objects.update_or_create(
            company=company,
            gstin=d["gstin"],
            period=d["period"],
            defaults={"filed_on": d["filed_on"], "arn": d["arn"].strip().upper(),
                      "recorded_by": request.user},
        )  # fmt: skip
        return Response({"on": f.filed_on, "arn": f.arn})

    def delete(self, request, pk: int):
        _check(request, SUBMIT)
        company = _company(request, pk)
        p = request.query_params
        Gstr1Filing.objects.filter(
            company=company, gstin=p.get("gstin", ""), period=p.get("period", "")
        ).delete()
        return Response(status=204)
