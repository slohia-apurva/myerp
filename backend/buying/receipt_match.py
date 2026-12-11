"""Reports › Purchase › Order, Receipt and Bill Match (Sidharth, 2026-12-05,
preview mockups/three-way-match/1): the 3-way match of GRN, bill and PO.

One line per submitted goods receipt line, set against its purchase order line
and every submitted bill line for it:

* Qty Gap = (billed - debited) - (accepted - returned): what the bills charge
  for, less the goods debit notes settled, against what was kept. Below zero
  the rest is still to bill; above zero we were billed for goods sent back
  (a "Goods returned" debit note settles it). This is the same "over" the
  debit note screen offers (buying/debit_notes.py).
* Rate: each bill line's rate against the order rate (after discount, before
  GST), plus supplementary bills, less rate debit notes ("Rate charged
  higher"), in rupees; ignored when under the "Ignore Rate Differences Under"
  percent.
* GST: the bill's GST rate against the order's.
* Received More Than Ordered: the order line's received qty above its ordered
  qty, shown on that line's latest receipt.

A line with none of these is "Matched". Bills without a goods receipt are
expense bills and are left out.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Max
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.api import VIEW, _check, _company, _letterhead
from buying.invoices import _receipt_rate
from buying.models import (
    DebitNote,
    DebitNoteLine,
    GoodsReceipt,
    GoodsReceiptLine,
    PurchaseInvoice,
    PurchaseInvoiceLine,
    PurchaseInvoiceRateLine,
    PurchaseReturn,
    PurchaseReturnLine,
)
from buying.rate_variance import _tolerance
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from posting.service import money

ZERO = Decimal("0")
ALL_LIMIT = 5000
AMBER = "#7A4B00"
OLD = 30  # days a receipt may wait for its bill before "Watch" names it
SHOWS = {"open", "all", "unbilled", "more", "rate", "gst", "over"}
GROUPS = {"line", "receipt", "order", "supplier"}
_money = ia._money
_day = ia._day
_dmy = ia._dmy


def _rate(v) -> str:
    return str(Decimal(v).quantize(Decimal("0.01")))


def _qty(v: Decimal) -> str:
    return f"{v.normalize():f}" if v else "0"


def _lines(company, start, end, params):
    q = GoodsReceiptLine.objects.filter(
        receipt__company=company,
        receipt__status=GoodsReceipt.SUBMITTED,
        receipt__receipt_date__gte=start,
        receipt__receipt_date__lte=end,
    )
    if (b := params.get("branch", "")).isdigit():
        q = q.filter(receipt__branch_id=int(b))
    if (s := params.get("supplier", "")).isdigit():
        q = q.filter(receipt__supplier_id=int(s))
    return q.select_related(
        "receipt",
        "receipt__supplier",
        "item",
        "unit",
        "order_line",
        "order_line__order",
    ).order_by("receipt__receipt_date", "receipt_id", "position")


def _bills(ids) -> dict[int, list[PurchaseInvoiceLine]]:
    out: dict[int, list] = defaultdict(list)
    for ln in (
        PurchaseInvoiceLine.objects.filter(
            receipt_line_id__in=ids, invoice__status=PurchaseInvoice.SUBMITTED
        )
        .exclude(invoice__kind=PurchaseInvoice.SUPPLEMENTARY)
        .select_related("invoice")
        .order_by("invoice__posting_date", "invoice_id", "position")
    ):
        out[ln.receipt_line_id].append(ln)
    return out


def _per_receipt_line(rows) -> dict[int, Decimal]:
    out: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for pk, v in rows:
        out[pk] += v
    return out


def _over_lines(order_line_ids) -> set[int]:
    """The latest submitted receipt line of each order line, where the warning
    "Received More Than Ordered" is shown."""
    latest: dict[int, tuple] = {}
    for pk, ol, day in GoodsReceiptLine.objects.filter(
        order_line_id__in=order_line_ids, receipt__status=GoodsReceipt.SUBMITTED
    ).values_list("id", "order_line_id", "receipt__receipt_date"):
        if ol not in latest or (day, pk) > latest[ol]:
            latest[ol] = (day, pk)
    return {v[1] for v in latest.values()}


def _draft_bills(receipt_ids) -> dict[int, int]:
    """Per goods receipt: a saved draft bill taking it, which "Make Bill" opens."""
    out: dict[int, int] = {}
    for grn, inv in (
        PurchaseInvoiceLine.objects.filter(
            receipt_line__receipt_id__in=receipt_ids, invoice__status=PurchaseInvoice.DRAFT
        )
        .order_by("invoice_id")
        .values_list("receipt_line__receipt_id", "invoice_id")
    ):
        out.setdefault(grn, inv)
    return out


def _draft_notes(invoice_ids) -> dict[int, int]:
    return dict(
        DebitNote.objects.filter(invoice_id__in=invoice_ids, status=DebitNote.DRAFT)
        .order_by("-id")
        .values_list("invoice_id", "id")
    )


LABELS = {
    "unbilled": "Not Billed",
    "part": "Part Billed",
    "more": "Billed More",
    "higher": "Rate Higher",
    "lower": "Rate Lower",
    "gst": "GST % Differs",
    "over": "Received More Than Ordered",
    "matched": "Matched",
}


def facts(company, start, end, params, lines=None) -> list[dict]:
    """`lines`: these receipt lines instead of the dates' (Supplier Performance)."""
    tol = _tolerance(params)
    today = timezone.localdate()
    if lines is None:
        lines = list(_lines(company, start, end, params))
    ids = [rl.pk for rl in lines]
    bills = _bills(ids)
    bill_line_ids = [b.pk for v in bills.values() for b in v]
    raised = _per_receipt_line(
        PurchaseInvoiceRateLine.objects.filter(
            original_line_id__in=bill_line_ids, invoice__status=PurchaseInvoice.SUBMITTED
        ).values_list("original_line__receipt_line_id", "taxable")
    )
    noted = _per_receipt_line(
        DebitNoteLine.objects.filter(
            invoice_line_id__in=bill_line_ids,
            note__status=DebitNote.SUBMITTED,
            note__reason="rate",
        ).values_list("invoice_line__receipt_line_id", "taxable")
    )
    over_here = _over_lines({rl.order_line_id for rl in lines})
    draft_bills = _draft_bills({rl.receipt_id for rl in lines})
    draft_notes = _draft_notes({b.invoice_id for v in bills.values() for b in v})
    out = []
    for rl in lines:
        grn, ol = rl.receipt, rl.order_line
        order = ol.order
        mine = bills.get(rl.pk, [])
        agreed = _receipt_rate(rl)
        billed = sum((b.qty for b in mine), ZERO)
        kept = rl.accepted_qty - rl.returned_qty
        net = billed - rl.debited_qty
        gap = net - kept
        # The rate: each bill line in the order's currency, at that bill's exchange rate.
        rate_gap, at_order, worth = ZERO, ZERO, ZERO
        for b in mine:
            fx = b.invoice.exchange_rate or Decimal("1")
            rate = b.fc_rate if b.fc_rate is not None else b.rate
            rate_gap += money((rate - agreed) * b.qty * fx)
            at_order += agreed * b.qty * fx
            worth += rate * b.qty
        rate_gap += raised.get(rl.pk, ZERO) - noted.get(rl.pk, ZERO)
        bill_rate = (worth / billed).quantize(Decimal("0.000001")) if billed else None
        pct = (rate_gap * 100 / at_order).quantize(Decimal("0.1")) if at_order else None
        rate_off = pct is not None and rate_gap != 0 and abs(pct) >= tol and pct != 0
        gst = sorted({b.gst_rate for b in mine})
        gst_off = bool(mine) and any(r != ol.gst_rate for r in gst)
        extra = ol.received_qty - ol.qty if rl.pk in over_here else ZERO
        flags = []
        if gap < 0:
            flags.append("unbilled" if net <= 0 else "part")
        elif gap > 0:
            flags.append("more")
        if rate_off:
            flags.append("higher" if rate_gap > 0 else "lower")
        if gst_off:
            flags.append("gst")
        if extra > 0:
            flags.append("over")
        # Value: the qty gap at the bill rate (or, not billed, the order rate),
        # plus the rate difference when it counts, in rupees before GST.
        fx_grn = grn.exchange_rate or Decimal("1")
        if gap > 0:
            fx_bill = mine[-1].invoice.exchange_rate or Decimal("1")
            qty_value = money(gap * (bill_rate or agreed) * fx_bill)
        else:
            qty_value = money(gap * agreed * fx_grn)
        value = qty_value + (rate_gap if rate_off else ZERO)
        last_bill = mine[-1].invoice if mine else None
        days = (today - grn.receipt_date).days
        labels = []
        for f in flags:
            if f == "unbilled":
                labels.append(f"Not Billed · {days} day{'s' if days != 1 else ''}")
            elif f == "more":
                labels.append(f"Billed {_qty(gap)} {rl.unit.short_name} More")
            elif f == "gst":
                labels.append(
                    f"GST {ol.gst_rate.normalize():f}% → "
                    + ", ".join(f"{r.normalize():f}%" for r in gst)
                )
            elif f == "over":
                labels.append(f"Received {_qty(extra)} {rl.unit.short_name} More Than Ordered")
            else:
                labels.append(LABELS[f])
        if "unbilled" in flags or "part" in flags:
            action = "bill"
        elif "more" in flags or "higher" in flags:
            action = "note"
        else:
            action = ""
        out.append(
            {
                "line_id": rl.pk,
                "receipt_id": grn.pk,
                "receipt": grn.number,
                "challan": grn.challan_no,
                "date": grn.receipt_date,
                "days": days,
                "order_id": order.pk,
                "order": order.number,
                "order_line_id": ol.pk,
                "supplier_id": grn.supplier_id,
                "supplier": grn.supplier.name,
                "item_id": rl.item_id,
                "code": rl.item.item_number,
                "item": rl.item.name,
                "unit": rl.unit.short_name or rl.unit.name,
                "ordered": ol.qty,
                "accepted": rl.accepted_qty,
                "rejected": rl.rejected_qty,
                "returned": rl.returned_qty,
                "debited": rl.debited_qty,
                "billed": billed,
                "gap": gap,
                "bills": [
                    {"id": i, "number": n, "bill_no": no}
                    for i, n, no in dict.fromkeys(
                        (b.invoice_id, b.invoice.number, b.invoice.bill_no) for b in mine
                    )
                ],
                "agreed": agreed,
                "bill_rate": bill_rate,
                "pct": pct,
                "rate_gap": rate_gap,
                "order_gst": ol.gst_rate,
                "bill_gst": gst,
                "extra": max(extra, ZERO),
                "unbilled_value": -qty_value if gap < 0 else ZERO,
                "more_value": qty_value if gap > 0 else ZERO,
                "above": rate_gap if rate_off and rate_gap > 0 else ZERO,
                "below": -rate_gap if rate_off and rate_gap < 0 else ZERO,
                "value": value,
                "flags": flags,
                "labels": labels,
                "match": ", ".join(labels) or LABELS["matched"],
                "matched": not flags,
                "action": action,
                "invoice_id": last_bill.pk if last_bill else None,
                "draft": (
                    draft_bills.get(grn.pk)
                    if action == "bill"
                    else draft_notes.get(last_bill.pk)
                    if action == "note" and last_bill
                    else None
                ),
                "note_reason": "returned" if "more" in flags else "rate",
            }
        )
    return out


def _shown(x: dict, show: str) -> bool:
    f = x["flags"]
    if show == "all":
        return True
    if show == "open":
        return bool(f)
    if show == "unbilled":
        return "unbilled" in f or "part" in f
    if show == "rate":
        return "higher" in f or "lower" in f
    return show in f


SEARCHES = {
    "receipt": ("receipt", "challan", "order"),
    "supplier_text": ("supplier",),
    "item": ("code", "item"),
    "billed": ("bill_text",),
    "match": ("match",),
}
SORTS = {
    "date": "date",
    "receipt": "receipt",
    "supplier": "supplier",
    "item": "item",
    "gap": "gap",
    "value": "value",
    "match": "match",
    "name": "name",
    "lines": "lines",
    "open": "open",
    "unbilled": "unbilled_value",
    "more": "more_value",
    "above": "above",
}


def _group(rows: list[dict], by: str) -> list[dict]:
    keys = {
        "receipt": ("receipt_id", "receipt"),
        "order": ("order_id", "order"),
        "supplier": ("supplier_id", "supplier"),
    }
    pk, name = keys[by]
    out: dict = {}
    for x in rows:
        g = out.get(x[pk])
        if g is None:
            g = out[x[pk]] = {
                "key": f"{by}:{x[pk]}",
                "id": x[pk],
                "name": x[name],
                "supplier": x["supplier"],
                "date": x["date"],
                "lines": 0,
                "open": 0,
                "unbilled_value": ZERO,
                "more_value": ZERO,
                "above": ZERO,
                "below": ZERO,
                "value": ZERO,
            }
        g["lines"] += 1
        g["open"] += 0 if x["matched"] else 1
        for k in ("unbilled_value", "more_value", "above", "below", "value"):
            g[k] += x[k]
    return list(out.values())


def match_data(company, params) -> dict:
    today = timezone.localdate()
    start = _day(params, "from") or (today.replace(day=1) - datetime.timedelta(days=1)).replace(
        day=1
    )
    end = _day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    show = params.get("show", "open") or "open"
    if show not in SHOWS:
        raise ValidationError({"show": [f"Pick one of {', '.join(sorted(SHOWS))}."]})
    by = params.get("by", "line") or "line"
    if by not in GROUPS:
        raise ValidationError({"by": [f"Pick one of {', '.join(sorted(GROUPS))}."]})
    every = facts(company, start, end, params)
    for x in every:
        x["bill_text"] = " ".join(f"{b['number']} {b['bill_no']}" for b in x["bills"])
    shown = [x for x in every if _shown(x, show)]
    rows = shown
    for name, keys in SEARCHES.items():
        for word in paging.words(params.get(name, "")):
            w = word.lower()
            rows = [x for x in rows if any(w in str(x[k] or "").lower() for k in keys)]
    if by != "line":
        rows = _group(rows, by)
        rows.sort(key=lambda g: (-g["open"], g["name"].lower()))
    else:
        rows.sort(key=lambda x: (x["date"], x["receipt"], x["line_id"]), reverse=True)
    key = params.get("sort", "")
    if (field := SORTS.get(key.removeprefix("-"))) and (not rows or field in rows[0]):

        def value(x):
            v = x[field]
            return v.lower() if isinstance(v, str) else v

        have = [x for x in rows if x[field] not in (None, "")]
        empty = [x for x in rows if x[field] in (None, "")]
        have.sort(key=value, reverse=key.startswith("-"))
        rows = have + empty
    return {"start": start, "end": end, "show": show, "by": by, "every": every, "rows": rows}


def summary(a: dict) -> dict:
    every = a["every"]
    matched = [x for x in every if x["matched"]]
    unbilled = [x for x in every if x["unbilled_value"] > 0]
    more = [x for x in every if x["more_value"] > 0]
    above = [x for x in every if x["above"] > 0]
    below = [x for x in every if x["below"] > 0]
    gst = [x for x in every if "gst" in x["flags"]]
    over = [x for x in every if "over" in x["flags"]]
    suppliers: dict = {}
    for x in every:
        s = suppliers.setdefault(
            x["supplier_id"],
            {"name": x["supplier"], "lines": 0, "matched": 0, "unbilled": ZERO, "more": ZERO,
             "rate": ZERO},
        )  # fmt: skip
        s["lines"] += 1
        s["matched"] += 1 if x["matched"] else 0
        s["unbilled"] += x["unbilled_value"]
        s["more"] += x["more_value"]
        s["rate"] += x["above"] - x["below"]
    gaps = [s for s in suppliers.values() if s["matched"] < s["lines"]]
    gaps.sort(key=lambda s: (-(s["unbilled"] + s["more"] + max(s["rate"], ZERO)), s["name"]))
    watch = []
    for x in sorted(more, key=lambda x: -x["more_value"])[:3]:
        bill = x["bills"][-1]["number"] if x["bills"] else ""
        watch.append(
            {
                "kind": "more",
                "label": "Billed, not kept",
                "name": x["supplier"],
                "note": f"{bill} bills {_qty(x['gap'])} {x['unit']} more than {x['receipt']} "
                "kept; no debit note",
            }
        )
    for x in sorted((x for x in unbilled if x["days"] >= OLD), key=lambda x: -x["days"])[:3]:
        watch.append(
            {
                "kind": "old",
                "label": f"No bill {OLD}+ days",
                "name": x["supplier"],
                "note": f"{x['receipt']} received {x['days']} days ago, "
                + ("still no bill" if "unbilled" in x["flags"] else "only part billed"),
            }
        )
    for x in gst[:3]:
        bills = ", ".join(b["number"] for b in x["bills"])
        watch.append(
            {
                "kind": "gst",
                "label": "GST % differs",
                "name": x["supplier"],
                "note": f"order at {x['order_gst'].normalize():f}%, billed at "
                + ", ".join(f"{r.normalize():f}%" for r in x["bill_gst"])
                + f" on {bills}: check the HSN",
            }
        )
    for x in over[:3]:
        watch.append(
            {
                "kind": "over",
                "label": "Over ordered qty",
                "name": x["supplier"],
                "note": f"{_qty(x['extra'])} {x['unit']} received above the "
                f"{_qty(x['ordered'])} {x['unit']} ordered on {x['order']}",
            }
        )
    n = len(every)
    return {
        "checked": n,
        "receipts": len({x["receipt_id"] for x in every}),
        "matched": len(matched),
        "matched_pct": round(len(matched) * 100 / n) if n else 0,
        "unbilled": _money(sum((x["unbilled_value"] for x in unbilled), ZERO)),
        "unbilled_lines": len(unbilled),
        "oldest": max((x["days"] for x in unbilled), default=0),
        "more": _money(sum((x["more_value"] for x in more), ZERO)),
        "more_lines": len(more),
        "above": _money(sum((x["above"] for x in above), ZERO)),
        "above_lines": len(above),
        "below": _money(sum((x["below"] for x in below), ZERO)),
        "below_lines": len(below),
        "gst": len(gst),
        "over": len(over),
        "by_supplier": [
            {
                "name": s["name"],
                "lines": s["lines"],
                "matched": s["matched"],
                "unbilled": _money(s["unbilled"]),
                "more": _money(s["more"]),
                "rate": _money(s["rate"]),
            }
            for s in gaps[:10]
        ],
        "watch": watch[:8],
    }


def out(x: dict) -> dict:
    return {
        "key": f"line:{x['line_id']}",
        "line_id": x["line_id"],
        "receipt_id": x["receipt_id"],
        "receipt": x["receipt"],
        "challan": x["challan"],
        "date": x["date"],
        "order_id": x["order_id"],
        "order": x["order"],
        "supplier_id": x["supplier_id"],
        "supplier": x["supplier"],
        "item_id": x["item_id"],
        "code": x["code"],
        "item": x["item"],
        "unit": x["unit"],
        "ordered": _qty(x["ordered"]),
        "accepted": _qty(x["accepted"]),
        "rejected": _qty(x["rejected"]),
        "returned": _qty(x["returned"]),
        "debited": _qty(x["debited"]),
        "billed": _qty(x["billed"]),
        "gap": _qty(x["gap"]),
        "bills": x["bills"],
        "agreed": _rate(x["agreed"]),
        "bill_rate": None if x["bill_rate"] is None else _rate(x["bill_rate"]),
        "pct": None if x["pct"] is None else str(x["pct"]),
        "value": _money(x["value"]),
        "flags": x["flags"],
        "labels": x["labels"],
        "matched": x["matched"],
        "action": x["action"],
        "invoice_id": x["invoice_id"],
        "draft": x["draft"],
        "note_reason": x["note_reason"],
    }


def out_group(g: dict) -> dict:
    return {
        "key": g["key"],
        "id": g["id"],
        "name": g["name"],
        "supplier": g["supplier"],
        "date": g["date"],
        "lines": g["lines"],
        "open": g["open"],
        "unbilled": _money(g["unbilled_value"]),
        "more": _money(g["more_value"]),
        "above": _money(g["above"]),
        "below": _money(g["below"]),
        "value": _money(g["value"]),
    }


def trail(company, line_id: int) -> dict:
    """One receipt line's trail: order, receipt, returns, bills, debit notes and
    supplementary bills."""
    rl = (
        GoodsReceiptLine.objects.filter(pk=line_id, receipt__company=company)
        .select_related("receipt", "unit", "order_line", "order_line__order")
        .first()
    )
    if rl is None:
        return {"steps": []}
    ol, grn = rl.order_line, rl.receipt
    agreed = _receipt_rate(rl)
    unit = rl.unit.short_name or rl.unit.name
    taken = f"{_qty(rl.accepted_qty)} accepted"
    taken += f", {_qty(rl.rejected_qty)} rejected" if rl.rejected_qty else ", nothing rejected"
    if grn.challan_no:
        taken += f"; challan {grn.challan_no}"
    steps = [
        {
            "step": "Ordered",
            "kind": "purchase-orders",
            "id": ol.order_id,
            "number": ol.order.number,
            "date": ol.order.order_date,
            "qty": _qty(ol.qty),
            "rate": _rate(agreed),
            "gst": f"{ol.gst_rate.normalize():f}",
            "taxable": _money(ol.taxable),
            "note": ol.rate_source or "typed on the order",
        },
        {
            "step": "Received",
            "kind": "goods-receipts",
            "id": grn.pk,
            "number": grn.number,
            "date": grn.receipt_date,
            "qty": _qty(rl.accepted_qty),
            "rate": _rate(agreed),
            "gst": "",
            "taxable": _money(money(agreed * rl.accepted_qty)),
            "note": taken,
        },
    ]
    for r in PurchaseReturnLine.objects.filter(
        receipt_line=rl, ret__status=PurchaseReturn.SUBMITTED
    ).select_related("ret"):
        steps.append(
            {
                "step": "Returned",
                "kind": "purchase-returns",
                "id": r.ret_id,
                "number": r.ret.number,
                "date": r.ret.return_date,
                "qty": _qty(r.qty),
                "rate": "",
                "gst": "",
                "taxable": "",
                "note": "sent back to the supplier",
            }
        )
    bill_lines = list(
        PurchaseInvoiceLine.objects.filter(
            receipt_line=rl, invoice__status=PurchaseInvoice.SUBMITTED
        )
        .exclude(invoice__kind=PurchaseInvoice.SUPPLEMENTARY)
        .select_related("invoice")
        .order_by("invoice__posting_date", "invoice_id")
    )
    for b in bill_lines:
        rate = b.fc_rate if b.fc_rate is not None else b.rate
        steps.append(
            {
                "step": "Billed",
                "kind": "purchase-invoices",
                "id": b.invoice_id,
                "number": b.invoice.number,
                "date": b.invoice.posting_date,
                "qty": _qty(b.qty),
                "rate": _rate(rate),
                "gst": f"{b.gst_rate.normalize():f}",
                "taxable": _money(b.taxable),
                "note": f"supplier bill {b.invoice.bill_no}" if b.invoice.bill_no else "",
            }
        )
    for s in PurchaseInvoiceRateLine.objects.filter(
        original_line__in=bill_lines, invoice__status=PurchaseInvoice.SUBMITTED
    ).select_related("invoice"):
        steps.append(
            {
                "step": "Supplementary Bill",
                "kind": "purchase-invoices",
                "id": s.invoice_id,
                "number": s.invoice.number,
                "date": s.invoice.posting_date,
                "qty": _qty(s.qty),
                "rate": _rate(s.new_rate),
                "gst": "",
                "taxable": _money(s.taxable),
                "note": "rate raised",
            }
        )
    names = dict(DebitNote.REASONS)
    for d in DebitNoteLine.objects.filter(
        invoice_line__in=bill_lines, note__status=DebitNote.SUBMITTED
    ).select_related("note"):
        steps.append(
            {
                "step": "Debit Note",
                "kind": "debit-notes",
                "id": d.note_id,
                "number": d.note.number,
                "date": d.note.note_date,
                "qty": _qty(d.qty),
                "rate": _rate(d.new_rate if d.new_rate is not None else d.rate),
                "gst": f"{d.gst_rate.normalize():f}",
                "taxable": _money(d.taxable),
                "note": names.get(d.note.reason, d.note.reason),
            }
        )
    return {"unit": unit, "steps": steps}


def _pickers(company) -> dict:
    from core.models import Ledger

    used = GoodsReceipt.objects.filter(company=company, status=GoodsReceipt.SUBMITTED)
    suppliers = Ledger.objects.filter(pk__in=used.values("supplier_id"), company=company).order_by(
        "name"
    )
    return {
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
        "suppliers": [{"id": s.pk, "name": s.name} for s in suppliers],
        "latest": used.aggregate(d=Max("receipt_date"))["d"],
    }


def _totals(a: dict) -> dict:
    rows = a["rows"]
    return {
        "lines": sum(x.get("lines", 1) for x in rows),
        "open": sum(x.get("open", 0 if x.get("matched", True) else 1) for x in rows),
        "value": _money(sum((x["value"] for x in rows), ZERO)),
    }


class ReceiptMatchView(APIView):
    """GET companies/<id>/order-receipt-bill-match/?from=&to=&show=open|all|unbilled|more
    |rate|gst|over&tol=0.5&by=line|receipt|order|supplier&supplier=&branch=&page=&sort=
    and the searches (receipt, supplier, item, billed, match). ?all=1: every row.
    ?trail=<receipt line id>: the trail of one line."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        if (t := params.get("trail", "")).isdigit():
            return Response(trail(company, int(t)))
        a = match_data(company, params)
        rows = a["rows"]
        shape = out if a["by"] == "line" else out_group
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "to": a["end"],
            "by": a["by"],
            "summary": summary(a),
            "totals": _totals(a),
        }
        count = len(rows)
        if params.get("all") == "1":
            if count > ALL_LIMIT:
                raise ValidationError(
                    {"detail": f"{count:,} lines is too many to print. Narrow the dates."}
                )
            return Response({**head, "count": count, "results": [shape(x) for x in rows]})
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
                "results": [shape(x) for x in rows[(page - 1) * size : page * size]],
            }
        )


# The print -------------------------------------------------------------------------

BY_NAMES = {
    "line": "Receipt Line",
    "receipt": "Goods Receipt",
    "order": "Purchase Order",
    "supplier": "Supplier",
}
SHOW_NAMES = {
    "open": "Not matched",
    "all": "All lines",
    "unbilled": "Not billed or part billed",
    "more": "Billed more than kept",
    "rate": "Rate differs",
    "gst": "GST % differs",
    "over": "Received more than ordered",
}


def match_pdf(company, params) -> bytes:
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

    a = match_data(company, params)
    rows = a["rows"]
    if len(rows) > ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.6
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "ORDER, RECEIPT AND BILL MATCH",
            [period, f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}
    shown_lines = [
        "Goods receipt lines by GRN date",
        SHOW_NAMES[a["show"]],
        f"Rate differences under {_tolerance(params)}% left out",
        f"One line per {BY_NAMES[a['by']].lower()}",
    ]
    shown = [kit.p("SHOWN", **cap)] + [kit.p(kit.t(x), size=S.BODY) for x in shown_lines]

    def pairs_table(pairs, last_bold=False):
        body = [
            [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
            for k, v in pairs
        ]
        if last_bold:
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
                ]
            )
        )
        return t

    totals = [
        kit.p("TOTALS", **cap),
        pairs_table(
            [
                ("Receipt lines checked", str(s["checked"])),
                ("Fully matched", f"{s['matched']} ({s['matched_pct']}%)"),
                ("Received, not billed", printout.indian(s["unbilled"])),
                ("Billed more than kept", printout.indian(s["more"])),
                ("Billed above order rate", printout.indian(s["above"])),
                ("GST % differs · over ordered", f"{s['gst']} · {s['over']}"),
            ]
        ),
    ]
    sup = [kit.p("BY SUPPLIER: NOT BILLED · MORE · RATE ₹", **cap)]
    sup.append(
        pairs_table(
            [
                (
                    x["name"],
                    printout.indian(
                        _money(Decimal(x["unbilled"]) + Decimal(x["more"]) + Decimal(x["rate"]))
                    ),
                )
                for x in s["by_supplier"][:6]
            ]
            or [("Every line matched", "")]
        )
    )
    third = (width - 20) / 3
    boxes = Table([[shown, "", totals, "", sup]], colWidths=[third, 10, third, 10, third])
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

    def cell(main, note="", right=False, ink=INK, note_ink=SUB):
        text = kit.t(main)
        if note:
            text += f'<br/><font size="{S.NOTE}" color="{note_ink}">{kit.t(note)}</font>'
        return kit.p(
            text,
            size=kit.size,
            lead=kit.size * 1.25,
            colour=ink,
            align="right" if right else "left",
        )

    def amt(v) -> str:
        return printout.indian(_money(v)) if v else ""

    def signed(v) -> str:
        return ("+" if v > 0 else "") + printout.indian(_money(v)) if v else ""

    def num(v: Decimal) -> str:
        return printout.indian(f"{v:.3f}").rstrip("0").rstrip(".") if v else "0"

    if a["by"] == "line":
        heads = [("GRN Date", False), ("Goods Receipt · Order", False), ("Supplier", False)]
        heads += [("Item", False), ("Ordered", True), ("Accepted", True), ("Billed", True)]
        heads += [("Qty Gap", True), ("Order Rate ₹", True), ("Value Gap ₹", True)]
        heads += [("Match", False)]
        body = []
        for x in rows:
            kept = []
            if x["rejected"]:
                kept.append(f"{num(x['rejected'])} rejected")
            if x["returned"]:
                kept.append(f"{num(x['returned'])} returned")
            gap = x["gap"]
            body.append(
                [
                    cell(_dmy(x["date"])),
                    cell(x["receipt"], f"Order {x['order']}"),
                    cell(x["supplier"]),
                    cell(f"{x['code']} {x['item']}".strip()),
                    cell(f"{num(x['ordered'])} {x['unit']}", right=True),
                    cell(num(x["accepted"]), ", ".join(kept), right=True),
                    cell(num(x["billed"]), ", ".join(b["number"] for b in x["bills"]), right=True),
                    cell(
                        ("+" if gap > 0 else "") + num(gap) if gap else "",
                        right=True,
                        ink=RED if gap > 0 else AMBER,
                    ),
                    cell(
                        _rate(x["agreed"]),
                        "no bill yet"
                        if x["bill_rate"] is None
                        else f"bill {_rate(x['bill_rate'])}",
                        right=True,
                    ),
                    cell(
                        signed(x["value"]),
                        right=True,
                        ink=RED if x["value"] > 0 else AMBER,
                    ),
                    cell(x["match"], ink=LEAF if x["matched"] else INK),
                ]
            )
        n = len(rows)
        total = [kit.cell(f"Total: {n} line{'s' if n != 1 else ''}", bold=True)]
        total += [kit.cell("") for _ in range(8)]
        total.append(kit.cell(signed(sum((x["value"] for x in rows), ZERO)), right=True, bold=True))
        total.append(kit.cell(""))
        body.append(total)
        shares = [0.075, 0.135, 0.13, 0.13, 0.065, 0.065, 0.09, 0.055, 0.07, 0.075]
    else:
        heads = [(BY_NAMES[a["by"]], False)]
        if a["by"] != "supplier":
            heads.append(("Supplier", False))
        heads += [("Lines", True), ("Not Matched", True), ("Not Billed ₹", True)]
        heads += [("Billed More ₹", True), ("Rate Above ₹", True), ("Value Gap ₹", True)]
        body = []
        for g in rows:
            row = [cell(g["name"], _dmy(g["date"]) if a["by"] == "receipt" else "")]
            if a["by"] != "supplier":
                row.append(cell(g["supplier"]))
            row += [
                cell(str(g["lines"]), right=True),
                cell(str(g["open"]) if g["open"] else "", right=True),
                cell(amt(g["unbilled_value"]), right=True, ink=AMBER),
                cell(amt(g["more_value"]), right=True, ink=RED),
                cell(amt(g["above"]), right=True, ink=RED),
                cell(signed(g["value"]), right=True),
            ]
            body.append(row)
        total = [kit.cell(f"Total: {len(rows)}", bold=True)]
        if a["by"] != "supplier":
            total.append(kit.cell(""))
        total.append(kit.cell(str(sum(g["lines"] for g in rows)), right=True, bold=True))
        total.append(kit.cell(str(sum(g["open"] for g in rows)), right=True, bold=True))
        for k in ("unbilled_value", "more_value", "above"):
            total.append(kit.cell(amt(sum((g[k] for g in rows), ZERO)), right=True, bold=True))
        total.append(kit.cell(signed(sum((g["value"] for g in rows), ZERO)), right=True, bold=True))
        body.append(total)
        shares = [0.25] + ([0.22] if a["by"] != "supplier" else []) + [0.07, 0.08, 0.1, 0.1, 0.1]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    footer = f"Order, Receipt and Bill Match · {company.name} · {period}"
    return _build(
        story,
        landscape=True,
        footer_text=footer,
        mark=print_mark.mark(company),
        title="Order, Receipt and Bill Match",
    )


class ReceiptMatchPdfView(APIView):
    """GET companies/<id>/order-receipt-bill-match/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = match_pdf(company, params)
        stem = printout._slug(
            f"order-receipt-bill-match-{params.get('from', '')}-to-{params.get('to', '')}"
        )
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
