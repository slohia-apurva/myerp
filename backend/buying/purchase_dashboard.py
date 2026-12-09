"""The purchase home page (Sidharth, 2026-12-06, preview mockups/purchase-mis/2): the
first page after sign-in for anyone whose role works in purchase; an Owner sees it
as the "Purchase" tab beside "Overview".

Six figures for today, a To Do list (each line opens the list or report that holds
the work), goods due late, today and in the next 7 days, payments due this week,
price moves, purchases of the last four months, the person's latest notices and the
biggest suppliers this month. Goods receipt is not here: it belongs to the stock
keeper at the warehouse.

Only the person's own orders count (Sidharth, 2026-12-08): those whose Purchaser
(Masters › People) is linked to them, that they made or that were shared with them
(core/sharing.py). An Owner sees everyone's. Every figure comes from the same place
as its own report.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying import cash_outflow as co
from buying import goods_due as gd
from buying import item_analysis as ia
from buying import note_register as nr
from buying import purchase_mis as mis
from buying import rate_variance as rv
from buying import supplier_performance as sp
from buying import supplier_summary
from buying.api import VIEW, _check, _company
from buying.models import GoodsReceipt, GoodsReceiptLine, PurchaseInvoice, PurchaseOrder
from core import sharing
from core.api import Signed
from core.models import (
    Ledger,
    Notification,
    PartyDocument,
    PartyVerification,
    SalesPerson,
)

ZERO = Decimal("0")
AHEAD = 7  # goods due: late, today and the next 7 days
NOT_BILLED_DAYS = 7
REMINDED_DAYS = 7
DOC_DAYS = 30
GOODS_ROWS = 8
PAY_ROWS = 5
_money = ia._money


def _n(n: int, word: str) -> str:
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def _branches(company, params):
    branches = list(company.branches.order_by("name"))
    raw = params.get("branch", "")
    if not raw:
        return branches, None
    if raw.isdigit():
        for b in branches:
            if b.pk == int(raw):
                return [b], b.pk
    raise ValidationError({"branch": ["Pick a branch of this company."]})


def _mine(request, company) -> tuple[set[int] | None, bool]:
    """The orders of the signed-in person: as purchaser, made by them, or shared with
    them (a goods receipt or purchase invoice shared brings its orders in, a supplier
    shared brings all of its orders), and whether
    the person is linked to a purchaser at all. None (everyone's) for an Owner."""
    if request.user.is_owner:
        return None, True
    user = request.user
    people = list(SalesPerson.objects.filter(user=user).values_list("pk", flat=True))
    shared = (
        sharing.shared_ids(user, "purchase_order")
        | set(
            GoodsReceiptLine.objects.filter(
                receipt_id__in=sharing.shared_ids(user, "goods_receipt")
            ).values_list("order_line__order_id", flat=True)
        )
        | set(
            PurchaseInvoice.objects.filter(
                pk__in=sharing.shared_ids(user, "purchase_invoice")
            ).values_list("lines__receipt_line__order_line__order_id", flat=True)
        )
    )
    ids = set(
        PurchaseOrder.objects.filter(company=company)
        .filter(
            Q(purchaser_id__in=people)
            | Q(created_by=user)
            | Q(pk__in=shared)
            # A supplier shared with the person brings its orders in.
            | Q(supplier_id__in=sharing.shared_ids(user, "ledger"))
        )
        .values_list("pk", flat=True)
    )
    return ids, bool(people)


def _goods(company, branches, today, mine) -> tuple[list[dict], list[dict]]:
    due, reorder = [], []
    for b in branches:
        due += gd.due_facts(company, b, today, 90, {})
        reorder += gd.reorder_facts(company, b, today, 90, {})
    if mine is not None:
        due = [r for r in due if r["order_id"] in mine]
    return due, reorder


def _unbilled(company, branch, today, mine) -> dict:
    rows = GoodsReceiptLine.objects.filter(
        receipt__company=company,
        receipt__status=GoodsReceipt.SUBMITTED,
        accepted_qty__gt=F("billed_qty") + F("returned_qty"),
    ).select_related("order_line", "receipt")
    if branch:
        rows = rows.filter(receipt__branch_id=branch)
    if mine is not None:
        rows = rows.filter(order_line__order_id__in=mine)
    receipts, old, value = set(), set(), ZERO
    for rl in rows:
        ol = rl.order_line
        gross = (ol.taxable + ol.cgst + ol.sgst + ol.igst) / ol.qty if ol.qty else ZERO
        value += (rl.accepted_qty - rl.billed_qty - rl.returned_qty) * gross
        receipts.add(rl.receipt_id)
        if (today - rl.receipt.receipt_date).days > NOT_BILLED_DAYS:
            old.add(rl.receipt_id)
    return {"receipts": len(receipts), "old": len(old), "value": value}


def _payments(company, branch, today) -> dict:
    params = {"branch": str(branch) if branch else ""}
    lines, _info = co.all_lines(company, today, 4, params)
    week = [x for x in lines if x["band"] <= 0]
    total = sum((x["amount"] for x in week), ZERO)
    overdue = sum((x["amount"] for x in week if x["band"] < 0), ZERO)
    msme = {x["supplier_id"] for x in week if x["msme"] and x["band"] < 0}
    payees: dict = {}
    for x in week:
        p = payees.setdefault(
            (x["supplier_id"], x["pay_to"]),
            {"name": x["pay_to"], "msme": x["msme"], "amount": ZERO, "lines": []},
        )
        p["amount"] += x["amount"]
        p["lines"].append(x)
    rows = []
    for p in sorted(payees.values(), key=lambda p: (-p["amount"], p["name"].lower()))[:PAY_ROWS]:
        first = min(p["lines"], key=lambda x: x["due"])
        if first["late"]:
            note = f"{first['kind_label']} {_n(first['late'], 'day')}"
        else:
            note = f"{first['kind_label']} due {first['due']:%d-%m}"
        if len(p["lines"]) > 1:
            note += f" · {len(p['lines'])} lines"
        rows.append(
            {"name": p["name"], "msme": p["msme"], "note": note, "amount": _money(p["amount"])}
        )
    return {
        "total": total,
        "overdue": overdue,
        "msme": len(msme),
        "count": len(week),
        "rows": rows,
    }


def _price_watch(company, branch, today) -> list[dict]:
    params = {
        "from": (today - datetime.timedelta(days=29)).isoformat(),
        "to": today.isoformat(),
        "compare": "previous",
        "by": "item",
        **({"branch": str(branch)} if branch else {}),
    }
    s = ia.summary(ia.analysis(company, params))
    return [
        {"name": w["name"], "change": w["change"], "note": w["note"]}
        for w in s["watch"]
        if w["kind"] in ("up", "down")
    ][:3]


def _months(company, branch, today) -> list[dict]:
    start = (today.replace(day=1) - datetime.timedelta(days=95)).replace(day=1)
    start = mis.months(start, today)[-4]
    got = mis._purchases(company, start, today, branch)["months"]
    return [
        {
            "short": f"{m:%b}",
            "value": _money(got[m]["bills"] - got[m]["notes"] if m in got else ZERO),
            "part": m == today.replace(day=1),
        }
        for m in mis.months(start, today)
    ]


def _suppliers(company, branch, today) -> list[dict]:
    start = today.replace(day=1)
    figs = supplier_summary.figures(
        company, start, today, {"branch": str(branch) if branch else ""}
    )
    net = {pk: f["taxable"] - f["notes"] for pk, f in figs.items()}
    top = sorted((kv for kv in net.items() if kv[1] > 0), key=lambda kv: -kv[1])[:3]
    if not top:
        return []
    perf = sp.performance_data(
        company,
        {
            "from": (today - datetime.timedelta(days=89)).isoformat(),
            "to": today.isoformat(),
            "compare": "none",
            **({"branch": str(branch)} if branch else {}),
        },
    )
    rated = {s["id"]: s for s in perf["rated"]}
    names = dict(Ledger.objects.filter(pk__in=[pk for pk, _ in top]).values_list("pk", "name"))
    out = []
    for pk, v in top:
        s = rated.get(pk)
        out.append(
            {
                "id": pk,
                "name": names.get(pk, ""),
                "value": _money(v),
                "on_time": str(s["on_time_pct"]) if s and s["on_time_pct"] is not None else None,
                "grade": sp.grade(s["score"]) if s and s["score"] is not None else "",
            }
        )
    return out


def _supplier_parties(company) -> set[int]:
    return set(
        Ledger.objects.filter(company=company, party__isnull=False)
        .filter(pk__in=PurchaseInvoice.objects.filter(company=company).values("supplier_id"))
        .values_list("party_id", flat=True)
    ) | set(
        PurchaseOrder.objects.filter(company=company, supplier__party__isnull=False)
        .values_list("supplier__party_id", flat=True)
        .distinct()
    )


def _documents(parties, today) -> int:
    latest: dict[tuple, PartyDocument] = {}
    docs = PartyDocument.objects.filter(
        is_active=True, valid_until__isnull=False, party_id__in=parties
    ).order_by("valid_until")
    for d in docs:
        latest[(d.party_id, d.kind, d.name.lower(), d.address_label.lower())] = d
    soon = today + datetime.timedelta(days=DOC_DAYS)
    return sum(1 for d in latest.values() if d.valid_until <= soon)


def dashboard(request, company, params) -> dict:
    today = timezone.localdate()
    branches, branch = _branches(company, params)
    mine, linked = _mine(request, company)
    due, reorder = _goods(company, branches, today, mine)
    unbilled = _unbilled(company, branch, today, mine)
    fy = mis.fy_start(today)
    fy_params = {
        "from": fy.isoformat(),
        "to": today.isoformat(),
        **({"branch": str(branch)} if branch else {}),
    }
    variance = rv.summary(
        rv.variance_data(company, {**fy_params, "compare": "order", "show": "all", "by": "line"})
    )
    returns = [r for r in nr.return_facts(company, fy, today, fy_params) if r["due"] > 0]
    bills = mis._purchases(company, fy, today, branch)
    gst = mis._gst(company, bills["bills_qs"], today)["missing"]
    pay = _payments(company, branch, today)
    month_start = today.replace(day=1)
    last_start = (month_start - datetime.timedelta(days=1)).replace(day=1)
    now = mis._purchases(company, month_start, today, branch)["months"]
    last = mis._purchases(company, last_start, month_start - datetime.timedelta(days=1), branch)
    bought = sum((v["bills"] - v["notes"] for v in now.values()), ZERO)
    bought_last = sum((v["bills"] - v["notes"] for v in last["months"].values()), ZERO)

    drafts = PurchaseOrder.objects.filter(company=company, status=PurchaseOrder.DRAFT)
    if branch:
        drafts = drafts.filter(branch_id=branch)
    if mine is not None:
        drafts = drafts.filter(pk__in=mine)
    since = timezone.now() - datetime.timedelta(days=1)
    checked = drafts.filter(stock_check_run__isnull=False, created_at__gte=since).count()

    today_lines = [r for r in due if r["expected"] == today]
    late = [r for r in due if r["late"]]
    late_orders = {r["order_id"] for r in late}
    risk = {r["item_id"] for r in late if r["status"] == "risk"}
    unreminded = {
        r["order_id"]
        for r in late
        if r["reminded_days"] is None or r["reminded_days"] > REMINDED_DAYS
    }
    reorder_now = [r for r in reorder if r["short"] or r["order_by_past"]]
    parties = _supplier_parties(company)
    held = PartyVerification.objects.filter(
        party_id__in=parties,
        status__in=[PartyVerification.ON_HOLD, PartyVerification.TO_CALL],
    ).count()
    todo = [
        (
            "drafts",
            drafts.count(),
            "Draft purchase orders to check and submit",
            "purchase-orders?show=draft",
            "Open",
        ),
        (
            "stock_check",
            checked,
            "Draft orders made by Stock Check in the last day",
            "stock-check",
            "Stock Check",
        ),
        (
            "reorder",
            len(reorder_now),
            "Items to reorder now (short after goods due)",
            "goods-due-reorder",
            "Goods Due and Reorder",
        ),
        (
            "remind",
            len(unreminded),
            f"Orders late, no reminder sent in {REMINDED_DAYS} days",
            "goods-due-reorder",
            "Goods Due and Reorder",
        ),
        (
            "unbilled",
            unbilled["old"],
            f"Goods received, no bill yet (over {NOT_BILLED_DAYS} days)",
            "order-receipt-bill-match",
            "Order, Receipt and Bill Match",
        ),
        (
            "recover",
            variance["left_lines"],
            "Bill lines above the order rate: debit note to make",
            "rate-variance",
            "Rate Variance",
        ),
        (
            "returns",
            len(returns),
            "Goods sent back, no debit note yet",
            "purchase-returns-debit-notes",
            "Purchase Returns and Debit Notes",
        ),
        (
            "gstr2b",
            gst["bills"],
            "Bills not in GSTR-2B (supplier to file)",
            "gstr-2b",
            "GSTR-2B Reconciliation",
        ),
        (
            "held",
            held,
            "Suppliers on hold or to call (party verification)",
            "party-verification",
            "Party Verification",
        ),
        (
            "documents",
            _documents(parties, today),
            f"Supplier documents lapsed or lapsing in {DOC_DAYS} days",
            "",
            "",
        ),
    ]
    ahead = today + datetime.timedelta(days=AHEAD)
    goods = sorted(
        (r for r in due if r["late"] or (r["expected"] and r["expected"] <= ahead)),
        key=lambda r: (r["status"] != "risk", r["expected"] or today, r["number"]),
    )
    notices = Notification.objects.filter(user=request.user).filter(
        Q(company=company) | Q(company__isnull=True)
    )[:3]
    return {
        "today": today,
        "everyone": mine is None,
        "linked": linked,
        "figures": {
            "today_lines": len(today_lines),
            "today_value": _money(sum((r["value"] for r in today_lines), ZERO)),
            "late_lines": len(late),
            "late_orders": len(late_orders),
            "run_out": len(risk),
            "receipts": unbilled["receipts"],
            "unbilled": _money(unbilled["value"]),
            "recover": variance["left"],
            "recover_lines": variance["left_lines"],
            "pay_week": _money(pay["total"]),
            "pay_overdue": _money(pay["overdue"]),
            "pay_msme": pay["msme"],
            "bought": _money(bought),
            "bought_last": _money(bought_last),
            "last_month": f"{last_start:%b}",
        },
        "todo": [
            {"key": k, "count": n, "text": t, "link": link, "button": b}
            for k, n, t, link, b in todo
        ],
        "goods": [
            {
                "order_id": r["order_id"],
                "number": r["number"],
                "supplier": r["supplier"],
                "item": r["item"],
                "pending": str(r["pending"].normalize()),
                "unit": r["unit"],
                "expected": r["expected"],
                "late": r["late"],
                "days": (r["expected"] - today).days if r["expected"] else None,
                "status": "risk"
                if r["status"] == "risk"
                else "late"
                if r["late"]
                else "today"
                if r["expected"] == today
                else "",
            }
            for r in goods[:GOODS_ROWS]
        ],
        "goods_more": max(0, len(goods) - GOODS_ROWS),
        "payments": {**pay, "total": _money(pay["total"]), "overdue": _money(pay["overdue"])},
        "price_watch": _price_watch(company, branch, today),
        "months": _months(company, branch, today),
        "notices": [
            {"id": x.pk, "at": x.created_at, "title": x.title, "link": x.link} for x in notices
        ],
        "suppliers": _suppliers(company, branch, today),
    }


class PurchaseDashboardView(APIView):
    """GET companies/<id>/purchase-dashboard/?branch="""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        data = dashboard(request, company, request.query_params)
        data["company_name"] = company.name
        data["branches"] = [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")]
        return Response(data)
