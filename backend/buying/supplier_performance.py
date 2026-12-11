"""Reports › Purchase › Supplier Performance (Sidharth, 2026-12-05, preview
mockups/supplier-performance/1).

How each supplier did on the orders placed in the dates picked (submitted,
not cancelled; stock items only), with their receipts and bills up to today:

* On Time: order lines received in full by the order's expected date plus the
  "Late After" days. A line not yet due and not yet in full is left out; one
  past due, or closed short, is late.
* Qty Filled: received (up to the ordered qty) against ordered, on lines that
  are due, in full or closed.
* Lead Time: days from order to its first receipt.
* Rejected: rejected against received on the goods receipts; Returned:
  purchase returns against accepted.
* Billed Above Order: the rate difference of bill lines above the order rate
  (beyond the 0.5% margin) not yet taken back by a rate debit note.
* Bills Matched: receipt lines with no gap, as in Order, Receipt and Bill Match.
* In GSTR-2B: the supplier's bills with GST, up to the latest GSTR-2B
  uploaded, that were found in one.

Score out of 100: On Time 35, Quality 25 (100 less 10 for each 1% rejected or
returned, and less 10 more for each 1% of the supplier's billed value under
complaint in the period: supplier complaints not closed as "Explanation
Accepted"), Qty Filled 15, Price 15 (100 less 5 for each 1% of bill lines above
the order rate), Paperwork 10 (bills matched and in GSTR-2B). A part with
nothing to measure is left out and the others weigh in its place. 85 and over
is grade A, 70 and over B, below that C.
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

from buying import complaint_analysis, receipt_match
from buying import item_analysis as ia
from buying.api import VIEW, _check, _company, _letterhead
from buying.models import (
    GoodsReceipt,
    GoodsReceiptLine,
    Gstr2bLine,
    Gstr2bReturn,
    PurchaseInvoice,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseReturn,
    PurchaseReturnLine,
)
from core import paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import ItemGroup

ZERO = Decimal("0")
HUNDRED = Decimal("100")
WEIGHTS = {"on_time": 35, "quality": 25, "filled": 15, "price": 15, "paper": 10}
FELL = 5  # points a score may fall before "Watch" names the supplier
BAD_QUALITY = Decimal("3")  # % rejected or returned
OFTEN_LATE = Decimal("1") / 3  # share of orders late
COMPARES = {"previous", "year", "none"}
_money = ia._money
_day = ia._day
_dmy = ia._dmy
DONE = (PurchaseOrder.DRAFT, PurchaseOrder.CANCELLED)


def _int(params, name: str, default: int, low: int, high: int) -> int:
    raw = params.get(name, "")
    if raw == "":
        return default
    try:
        v = int(raw)
    except ValueError:
        raise ValidationError({name: ["Give a whole number."]}) from None
    if v < low or v > high:
        raise ValidationError({name: [f"Give a number from {low} to {high}."]})
    return v


def _pct(part, whole) -> Decimal | None:
    return (Decimal(part) * HUNDRED / Decimal(whole)).quantize(Decimal("0.1")) if whole else None


def _plain(v) -> str:
    """5.0 as 5, 1.50 as 1.5."""
    return f"{Decimal(v).normalize():f}"


def grade(score: int | None) -> str:
    if score is None:
        return ""
    return "A" if score >= 85 else "B" if score >= 70 else "C"


def _order_lines(company, start, end, params):
    q = PurchaseOrderLine.objects.filter(
        order__company=company,
        order__order_date__gte=start,
        order__order_date__lte=end,
        item__maintain_stock=True,
    ).exclude(order__status__in=DONE)
    if (b := params.get("branch", "")).isdigit():
        q = q.filter(order__branch_id=int(b))
    if (s := params.get("supplier", "")).isdigit():
        q = q.filter(order__supplier_id=int(s))
    if (g := params.get("group", "")).isdigit():
        q = q.filter(item__item_group_id__in=ia._subtree(int(g)))
    return list(
        q.select_related("order", "order__supplier", "item", "unit").order_by(
            "order__order_date", "order_id", "position"
        )
    )


def _receipt_lines(ol_ids) -> dict[int, list[GoodsReceiptLine]]:
    out: dict[int, list] = defaultdict(list)
    for rl in (
        GoodsReceiptLine.objects.filter(
            order_line_id__in=ol_ids, receipt__status=GoodsReceipt.SUBMITTED
        )
        .select_related(
            "receipt", "receipt__supplier", "item", "unit", "order_line", "order_line__order"
        )
        .order_by("receipt__receipt_date", "receipt_id", "position")
    ):
        out[rl.order_line_id].append(rl)
    return out


def _in_2b(company, supplier_ids) -> dict[int, dict]:
    """Per supplier: its bills with GST up to the latest GSTR-2B month, and the
    ones found in an uploaded GSTR-2B."""
    latest = Gstr2bReturn.objects.filter(company=company).aggregate(p=Max("period"))["p"]
    if latest is None:
        return {}
    upto = (latest + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1)
    bills = PurchaseInvoice.objects.filter(
        company=company,
        supplier_id__in=supplier_ids,
        status=PurchaseInvoice.SUBMITTED,
        reverse_charge=False,
        bill_date__lte=upto,
    ).exclude(kind=PurchaseInvoice.DIRECT)
    found = set(
        Gstr2bLine.objects.filter(ret__company=company, invoice__in=bills).values_list(
            "invoice_id", flat=True
        )
    )
    out: dict[int, dict] = defaultdict(lambda: {"bills": [], "found": 0})
    for pk, sup, number, bill_no, day in bills.values_list(
        "id", "supplier_id", "number", "bill_no", "bill_date"
    ):
        out[sup]["bills"].append((pk, number, bill_no, day, pk in found))
    # Only bills that carry GST are expected in a GSTR-2B.
    taxed = set(
        PurchaseInvoice.objects.filter(pk__in=bills)
        .exclude(cgst_total=0, sgst_total=0, igst_total=0)
        .values_list("id", flat=True)
    )
    for v in out.values():
        v["bills"] = [b for b in v["bills"] if b[0] in taxed]
        v["found"] = sum(1 for b in v["bills"] if b[4])
    return out


def facts(company, start, end, params) -> dict[int, dict]:
    """Per supplier: the measures for orders placed from `start` to `end`."""
    today = timezone.localdate()
    grace = datetime.timedelta(days=_int(params, "late", 1, 0, 60))
    lines = _order_lines(company, start, end, params)
    receipts = _receipt_lines([ol.pk for ol in lines])
    every_rl = [rl for v in receipts.values() for rl in v]
    matches = {
        x["line_id"]: x for x in receipt_match.facts(company, start, end, params, lines=every_rl)
    }
    returned_qty: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for pk, qty in PurchaseReturnLine.objects.filter(
        receipt_line__in=every_rl, ret__status=PurchaseReturn.SUBMITTED
    ).values_list("receipt_line_id", "qty"):
        returned_qty[pk] += qty
    out: dict[int, dict] = {}
    for ol in lines:
        o = ol.order
        s = out.get(o.supplier_id)
        if s is None:
            s = out[o.supplier_id] = {
                "id": o.supplier_id,
                "name": o.supplier.name,
                "orders": set(),
                "late_orders": set(),
                "lines": 0,
                "value": ZERO,
                "due": 0,
                "on_time": 0,
                "late_days": [],
                "late": [],
                "ordered": ZERO,
                "filled": ZERO,
                "first": {},
                "received": ZERO,
                "rejected": ZERO,
                "accepted": ZERO,
                "returned": ZERO,
                "rejects": [],
                "damaged": set(),
                "wrong_print": set(),
                "grns": set(),
                "bill_lines": 0,
                "above_lines": 0,
                "above": ZERO,
                "above_notes": [],
                "match_lines": 0,
                "matched": 0,
            }
        s["orders"].add(o.pk)
        s["lines"] += 1
        s["value"] += ol.taxable
        mine = receipts.get(ol.pk, [])
        got, full_on = ZERO, None
        for rl in mine:
            grn = rl.receipt
            s["first"].setdefault(o.pk, (o.order_date, grn.receipt_date))
            if grn.receipt_date < s["first"][o.pk][1]:
                s["first"][o.pk] = (o.order_date, grn.receipt_date)
            got += rl.received_qty
            if full_on is None and got >= ol.qty:
                full_on = grn.receipt_date
            s["received"] += rl.received_qty
            s["rejected"] += rl.rejected_qty
            s["accepted"] += rl.accepted_qty
            s["returned"] += returned_qty.get(rl.pk, ZERO)
            s["grns"].add(grn.pk)
            if grn.qc_cartons == GoodsReceipt.DAMAGED:
                s["damaged"].add(grn.pk)
            if grn.qc_batch_print == GoodsReceipt.WRONG:
                s["wrong_print"].add(grn.pk)
            if rl.rejected_qty:
                s["rejects"].append(
                    {
                        "receipt_id": grn.pk,
                        "receipt": grn.number,
                        "item": rl.item.name,
                        "qty": rl.rejected_qty,
                        "of": rl.received_qty,
                        "unit": rl.unit.short_name,
                    }
                )
            m = matches.get(rl.pk)
            if m:
                s["match_lines"] += 1
                s["matched"] += 1 if m["matched"] else 0
                if m["billed"]:
                    s["bill_lines"] += 1
                if "higher" in m["flags"]:
                    s["above_lines"] += 1
                    s["above"] += m["above"]
                    s["above_notes"].append(
                        {
                            "invoice_id": m["invoice_id"],
                            "number": m["bills"][-1]["number"] if m["bills"] else "",
                            "item": m["item"],
                            "agreed": m["agreed"],
                            "rate": m["bill_rate"],
                            "value": m["above"],
                        }
                    )
        expected = o.expected_date
        due = expected + grace if expected else None
        if full_on is not None:
            done = True
            late_by = (full_on - expected).days if expected else 0
            late = due is not None and full_on > due
        elif ol.closed_at or (due is not None and today > due):
            done = True
            end_day = timezone.localdate(ol.closed_at) if ol.closed_at else today
            late_by = (end_day - expected).days if expected else 0
            late = True
        else:
            done = False
            late, late_by = False, 0
        if done:
            s["due"] += 1
            s["ordered"] += ol.qty
            s["filled"] += min(got, ol.qty)
            if late:
                s["late_orders"].add(o.pk)
                s["late_days"].append(max(late_by, 0))
                last = mine[-1].receipt if mine else None
                s["late"].append(
                    {
                        "order_id": o.pk,
                        "order": o.number,
                        "item": ol.item.name,
                        "expected": expected,
                        "receipt_id": last.pk if last else None,
                        "receipt": last.number if last else "",
                        "received_on": full_on or (last.receipt_date if last else None),
                        "days": max(late_by, 0),
                        "got": got,
                        "qty": ol.qty,
                        "unit": ol.unit.short_name,
                        "closed": bool(ol.closed_at),
                    }
                )
            else:
                s["on_time"] += 1
    gst = _in_2b(company, list(out))
    against = complaint_analysis.per_supplier(company, start, end)
    for s in out.values():
        _complaints(s, against.get(s["id"]))
        _measure(s, gst.get(s["id"]))
    return out


def _complaints(s: dict, c: dict | None) -> None:
    s["complaints"] = c["count"] if c else 0
    s["complaint_value"] = c["value"] if c else ZERO
    s["complaint_pct"] = c["pct"] if c else None


def _measure(s: dict, gst: dict | None) -> None:
    s["on_time_pct"] = _pct(s["on_time"], s["due"])
    s["avg_late"] = (
        (Decimal(sum(s["late_days"])) / len(s["late_days"])).quantize(Decimal("0.1"))
        if s["late_days"]
        else None
    )
    s["filled_pct"] = _pct(s["filled"], s["ordered"])
    leads = [(r - o).days for o, r in s["first"].values()]
    s["lead"] = (Decimal(sum(leads)) / len(leads)).quantize(Decimal("0.1")) if leads else None
    s["rejected_pct"] = _pct(s["rejected"], s["received"])
    s["returned_pct"] = _pct(s["returned"], s["accepted"])
    s["above_pct"] = _pct(s["above_lines"], s["bill_lines"])
    s["matched_pct"] = _pct(s["matched"], s["match_lines"])
    if gst and gst["bills"]:
        s["gst_bills"] = len(gst["bills"])
        s["gst_pct"] = _pct(gst["found"], len(gst["bills"]))
        s["missing_2b"] = [b for b in gst["bills"] if not b[4]][:5]
    else:
        s["gst_bills"], s["gst_pct"], s["missing_2b"] = 0, None, []
    parts: dict[str, Decimal | None] = {
        "on_time": s["on_time_pct"],
        "filled": s["filled_pct"],
    }
    bad = None
    if s["rejected_pct"] is not None or s["returned_pct"] is not None:
        bad = (s["rejected_pct"] or ZERO) + (s["returned_pct"] or ZERO)
    # Complaints lower it too (Sidharth, 2026-12-06): 10 for each 1% of the
    # supplier's billed value under complaint (complaint_analysis.per_supplier).
    under = s.get("complaint_pct")
    if bad is not None or under is not None:
        parts["quality"] = max(ZERO, HUNDRED - (bad or ZERO) * 10 - (under or ZERO) * 10)
    else:
        parts["quality"] = None
    s["bad_pct"] = bad
    s["quality"] = parts["quality"]
    s["quality_without"] = None if bad is None else max(ZERO, HUNDRED - bad * 10)
    parts["price"] = max(ZERO, HUNDRED - s["above_pct"] * 5) if s["above_pct"] is not None else None
    paper = [x for x in (s["matched_pct"], s["gst_pct"]) if x is not None]
    parts["paper"] = sum(paper, ZERO) / len(paper) if paper else None
    weight = sum(WEIGHTS[k] for k, v in parts.items() if v is not None)
    s["parts"] = parts
    s["score"] = (
        int(
            (sum(v * WEIGHTS[k] for k, v in parts.items() if v is not None) / weight).quantize(
                Decimal("1")
            )
        )
        if weight
        else None
    )
    s["grade"] = grade(s["score"])
    s["order_count"] = len(s["orders"])
    s["late_order_count"] = len(s["late_orders"])


def _earlier(start, end, how: str) -> tuple[datetime.date, datetime.date] | None:
    if how == "none":
        return None
    if how == "year":
        try:
            return start.replace(year=start.year - 1), end.replace(year=end.year - 1)
        except ValueError:  # 29 February
            return start.replace(year=start.year - 1, day=28), end.replace(
                year=end.year - 1, day=28
            )
    days = (end - start).days + 1
    return start - datetime.timedelta(days=days), start - datetime.timedelta(days=1)


SORTS = {
    "name": "name",
    "on_time": "on_time_pct",
    "filled": "filled_pct",
    "lead": "lead",
    "rejected": "rejected_pct",
    "returned": "returned_pct",
    "complaints": "complaints",
    "quality": "quality",
    "above": "above",
    "matched": "matched_pct",
    "gst": "gst_pct",
    "score": "score",
    "change": "change",
    "orders": "order_count",
}


def performance_data(company, params) -> dict:
    today = timezone.localdate()
    first = today.replace(day=1)
    start = _day(params, "from") or (first - datetime.timedelta(days=62)).replace(day=1)
    end = _day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    how = params.get("compare", "previous") or "previous"
    if how not in COMPARES:
        raise ValidationError({"compare": ["Pick previous, year or none."]})
    least = _int(params, "least", 1, 1, 1000)
    now = facts(company, start, end, params)
    span = _earlier(start, end, how)
    before = facts(company, *span, params) if span else {}
    rows = []
    for s in now.values():
        if s["order_count"] < least:
            continue
        b = before.get(s["id"])
        s["was"] = b["score"] if b else None
        both = s["score"] is not None and s["was"] is not None
        s["change"] = s["score"] - s["was"] if both else None
        s["was_bad"] = b["bad_pct"] if b else None
        s["was_on_time"] = b["on_time_pct"] if b else None
        rows.append(s)
    rated = list(rows)
    for word in paging.words(params.get("supplier_text", "")):
        rows = [s for s in rows if word.lower() in s["name"].lower()]
    rows.sort(key=lambda s: (-(s["score"] if s["score"] is not None else -1), s["name"].lower()))
    key = params.get("sort", "")
    if field := SORTS.get(key.removeprefix("-")):

        def value(x):
            v = x[field]
            return v.lower() if isinstance(v, str) else v

        have = [x for x in rows if x[field] not in (None, "")]
        empty = [x for x in rows if x[field] in (None, "")]
        have.sort(key=value, reverse=key.startswith("-"))
        rows = have + empty
    return {
        "start": start,
        "end": end,
        "how": how,
        "span": span,
        "rated": rated,
        "rows": rows,
        "before": before,
    }


def summary(a: dict) -> dict:
    rated = a["rated"]
    due = sum(s["due"] for s in rated)
    on_time = sum(s["on_time"] for s in rated)
    was = [s for s in a["before"].values()]
    was_due = sum(s["due"] for s in was)
    received = sum((s["received"] for s in rated), ZERO)
    bad = sum((s["rejected"] + s["returned"] for s in rated), ZERO)
    above = [s for s in rated if s["above"] > 0]
    grades = {"A": 0, "B": 0, "C": 0}
    for s in rated:
        if s["grade"]:
            grades[s["grade"]] += 1
    fell = [s for s in rated if s["change"] is not None and s["change"] <= -FELL]
    watch = []
    for s in sorted(fell, key=lambda s: s["change"]):
        why = []
        if s["late_order_count"]:
            why.append(
                f"{s['late_order_count']} of {s['order_count']} orders late"
                + (f", avg {_plain(s['avg_late'])} days" if s["avg_late"] is not None else "")
            )
        if s["missing_2b"]:
            why.append(f"{len(s['missing_2b'])} bill(s) not in GSTR-2B")
        watch.append(
            {
                "kind": "fell",
                "label": "Score fell",
                "name": s["name"],
                "note": f"{s['score']} from {s['was']}" + (f" · {'; '.join(why)}" if why else ""),
            }
        )
    for s in rated:
        if s["bad_pct"] is not None and s["bad_pct"] > BAD_QUALITY:
            up = f", up from {_plain(s['was_bad'])}%" if s["was_bad"] is not None else ""
            watch.append(
                {
                    "kind": "quality",
                    "label": "Rejections" if s["rejected"] >= s["returned"] else "Returns",
                    "name": s["name"],
                    "note": f"{_plain(s['bad_pct'])}% of qty rejected or returned{up}",
                }
            )
    for s in rated:
        if s["order_count"] and Decimal(s["late_order_count"]) / s["order_count"] >= OFTEN_LATE:
            watch.append(
                {
                    "kind": "late",
                    "label": "Often late",
                    "name": s["name"],
                    "note": f"{s['late_order_count']} of {s['order_count']} orders late"
                    + (f", avg {_plain(s['avg_late'])} days" if s["avg_late"] is not None else ""),
                }
            )
    return {
        "rated": len(rated),
        "orders": sum(s["order_count"] for s in rated),
        "lines": sum(s["lines"] for s in rated),
        "on_time": None if not due else str(_pct(on_time, due)),
        "was_on_time": None if not was_due else str(_pct(sum(s["on_time"] for s in was), was_due)),
        "bad": None if not received else str(_pct(bad, received)),
        "above": _money(sum((s["above"] for s in rated), ZERO)),
        "above_suppliers": len(above),
        "grades": grades,
        "fell": len(fell),
        "weights": WEIGHTS,
        "watch": watch[:8],
    }


def _num(v) -> str | None:
    return None if v is None else f"{v:f}"


def _whole(v: Decimal | None) -> Decimal | None:
    return None if v is None else v.quantize(Decimal("1"))


def out(s: dict) -> dict:
    return {
        "key": f"supplier:{s['id']}",
        "id": s["id"],
        "name": s["name"],
        "orders": s["order_count"],
        "lines": s["lines"],
        "value": _money(s["value"]),
        "due": s["due"],
        "on_time": _num(s["on_time_pct"]),
        "late_orders": s["late_order_count"],
        "avg_late": _num(s["avg_late"]),
        "filled": _num(s["filled_pct"]),
        "lead": _num(s["lead"]),
        "rejected": _num(s["rejected_pct"]),
        "returned": _num(s["returned_pct"]),
        "above": _money(s["above"]),
        "above_pct": _num(s["above_pct"]),
        "matched": _num(s["matched_pct"]),
        "gst": _num(s["gst_pct"]),
        "complaints": s["complaints"],
        "complaint_pct": _num(s["complaint_pct"]),
        "quality": _num(_whole(s["parts"]["quality"])),
        "quality_without": _num(_whole(s["quality_without"])) if s["complaint_pct"] else None,
        "score": s["score"],
        "grade": s["grade"],
        "was": s["was"],
        "change": s["change"],
    }


def detail(s: dict) -> dict:
    """A supplier's late or short deliveries, and its quality, price and GSTR-2B notes."""
    qty = lambda v: f"{v.normalize():f}" if v else "0"  # noqa: E731
    return {
        "late": [
            {
                **{k: x[k] for k in ("order_id", "order", "item", "expected", "receipt_id")},
                "receipt": x["receipt"],
                "received_on": x["received_on"],
                "days": x["days"],
                "got": qty(x["got"]),
                "qty": qty(x["qty"]),
                "unit": x["unit"],
                "closed": x["closed"],
            }
            for x in sorted(s["late"], key=lambda x: -x["days"])[:10]
        ],
        "rejects": [
            {**x, "qty": qty(x["qty"]), "of": qty(x["of"])}
            for x in sorted(s["rejects"], key=lambda x: -x["qty"])[:5]
        ],
        "damaged": len(s["damaged"]),
        "wrong_print": len(s["wrong_print"]),
        "receipts": len(s["grns"]),
        "above": [
            {
                **x,
                "agreed": receipt_match._rate(x["agreed"]),
                "rate": None if x["rate"] is None else receipt_match._rate(x["rate"]),
                "value": _money(x["value"]),
            }
            for x in sorted(s["above_notes"], key=lambda x: -x["value"])[:5]
        ],
        "missing_2b": [
            {"id": b[0], "number": b[1], "bill_no": b[2], "date": b[3]} for b in s["missing_2b"]
        ],
    }


class SupplierPerformanceView(APIView):
    """GET companies/<id>/supplier-performance/?from=&to=&compare=previous|year|none
    &supplier=&group=&branch=&late=1&least=1&supplier_text=&page=&sort=. ?all=1: every
    row. ?detail=<supplier id>: that supplier's late deliveries and notes."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        a = performance_data(company, params)
        if (d := params.get("detail", "")).isdigit():
            s = next((x for x in a["rated"] if x["id"] == int(d)), None)
            return Response(detail(s) if s else {"late": [], "rejects": [], "above": [],
                                                 "missing_2b": [], "damaged": 0,
                                                 "wrong_print": 0, "receipts": 0})  # fmt: skip
        rows = a["rows"]
        head = {
            "company_name": company.name,
            **_pickers(company),
            "from": a["start"],
            "to": a["end"],
            "earlier": a["span"],
            "summary": summary(a),
        }
        count = len(rows)
        if params.get("all") == "1":
            return Response({**head, "count": count, "results": [out(s) for s in rows]})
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
                "results": [out(s) for s in rows[(page - 1) * size : page * size]],
            }
        )


def _pickers(company) -> dict:
    from core.models import Ledger

    used = PurchaseOrder.objects.filter(company=company).exclude(status__in=DONE)
    return {
        "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
        "groups": [
            {"id": g.pk, "name": g.name}
            for g in ItemGroup.objects.filter(is_active=True).order_by("name")
        ],
        "suppliers": [
            {"id": s.pk, "name": s.name}
            for s in Ledger.objects.filter(pk__in=used.values("supplier_id")).order_by("name")
        ],
    }


# The print -------------------------------------------------------------------------

COMPARE_NAMES = {"previous": "the previous period", "year": "the same dates last year"}


def performance_pdf(company, params) -> bytes:
    from reportlab.lib import colors
    from reportlab.platypus import Spacer, Table, TableStyle

    from buying.payables_pdf import (
        CARD,
        DEEP,
        INK,
        LEAF,
        RED,
        _build,
        _grid,
        _heading,
        _Kit,
        _width,
    )

    a = performance_data(company, params)
    rows = a["rows"]
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.6
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    story = [
        _heading(
            kit,
            _letterhead(company),
            "SUPPLIER PERFORMANCE",
            [f"Orders {period}", f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}
    shown_lines = [f"Orders placed {period}"]
    if a["span"]:
        shown_lines.append(
            f"Compared with {COMPARE_NAMES[a['how']]} ({_dmy(a['span'][0])} to "
            f"{_dmy(a['span'][1])})"
        )
    shown_lines.append(f"Late after {_int(params, 'late', 1, 0, 60)} day(s)")
    shown = [kit.p("SHOWN", **cap)] + [kit.p(kit.t(x), size=S.BODY) for x in shown_lines]

    def pairs_table(pairs):
        body = [
            [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
            for k, v in pairs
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

    g = s["grades"]
    totals = [
        kit.p("TOTALS", **cap),
        pairs_table(
            [
                ("Suppliers rated", str(s["rated"])),
                ("Orders · lines", f"{s['orders']} · {s['lines']}"),
                ("On time", f"{_plain(s['on_time'])}%" if s["on_time"] else "—"),
                ("Rejected or returned", f"{_plain(s['bad'])}%" if s["bad"] else "—"),
                ("Billed above order", printout.indian(s["above"])),
                ("Grade A · B · C", f"{g['A']} · {g['B']} · {g['C']}"),
            ]
        ),
    ]
    how = [
        kit.p("HOW THE SCORE IS MADE", **cap),
        pairs_table(
            [
                ("On time", "35"),
                ("Quality (rejected, returned, complaints)", "25"),
                ("Qty filled", "15"),
                ("Price (lines above order)", "15"),
                ("Paperwork (matched, GSTR-2B)", "10"),
                ("Grade A 85+ · B 70+ · C below", ""),
            ]
        ),
    ]
    third = (width - 20) / 3
    boxes = Table([[shown, "", totals, "", how]], colWidths=[third, 10, third, 10, third])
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

    def cell(main, note="", right=False, ink=INK, bold=False):
        text = kit.t(main)
        if bold:
            text = f"<b>{text}</b>"
        if note:
            text += f'<br/><font size="{S.NOTE}" color="#6B7A72">{kit.t(note)}</font>'
        return kit.p(
            text,
            size=kit.size,
            lead=kit.size * 1.25,
            colour=ink,
            align="right" if right else "left",
        )

    def pc(v) -> str:
        return "" if v is None else f"{_plain(v)}%"

    heads = [("Supplier", False), ("On Time", True), ("Qty Filled", True), ("Lead Time", True)]
    heads += [("Rejected", True), ("Returned", True), ("Complaints", True)]
    heads += [("Billed Above Order ₹", True)]
    heads += [("Bills Matched", True), ("In GSTR-2B", True), ("Score", True)]
    body = []
    for x in rows:
        late = (
            "on time"
            if not x["late_order_count"]
            else f"avg {_plain(x['avg_late'])} days late"
            if x["avg_late"] is not None
            else ""
        )
        change = ""
        if x["change"] is not None:
            change = f"{'+' if x['change'] > 0 else ''}{x['change']} vs {x['was']}"
        body.append(
            [
                cell(
                    x["name"],
                    f"{x['order_count']} order{'s' if x['order_count'] != 1 else ''} · "
                    f"{x['lines']} line{'s' if x['lines'] != 1 else ''} · "
                    f"₹{printout.indian(_money(x['value']))}",
                    bold=True,
                ),
                cell(pc(x["on_time_pct"]), late, right=True),
                cell(pc(x["filled_pct"]), right=True),
                cell("" if x["lead"] is None else f"{_plain(x['lead'])} days", right=True),
                cell(pc(x["rejected_pct"]), right=True),
                cell(pc(x["returned_pct"]) if x["returned_pct"] else "", right=True),
                cell(
                    str(x["complaints"]) if x["complaints"] else "",
                    f"{_plain(x['complaint_pct'])}% of billed"
                    if x["complaints"] and x["complaint_pct"] is not None
                    else "",
                    right=True,
                    ink=RED if x["complaint_pct"] else INK,
                ),
                cell(
                    printout.indian(_money(x["above"])) if x["above"] else "",
                    f"{_plain(x['above_pct'])}% of lines" if x["above"] else "",
                    right=True,
                    ink=RED,
                ),
                cell(pc(x["matched_pct"]), right=True),
                cell(pc(x["gst_pct"]), right=True),
                cell(
                    "" if x["score"] is None else f"{x['grade']} {x['score']}",
                    change,
                    right=True,
                    ink=DEEP if x["grade"] == "A" else RED if x["grade"] == "C" else INK,
                    bold=True,
                ),
            ]
        )
    if not body:
        body.append([cell("No orders in these dates.")] + [cell("") for _ in range(10)])
    shares = [0.22, 0.09, 0.07, 0.07, 0.07, 0.07, 0.08, 0.10, 0.07, 0.07]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    footer = f"Supplier Performance · {company.name} · {period}"
    return _build(
        story,
        landscape=True,
        footer_text=footer,
        mark=print_mark.mark(company),
        title="Supplier Performance",
    )


class SupplierPerformancePdfView(APIView):
    """GET companies/<id>/supplier-performance/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = performance_pdf(company, params)
        stem = printout._slug(
            f"supplier-performance-{params.get('from', '')}-to-{params.get('to', '')}"
        )
        response = HttpResponse(data, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
