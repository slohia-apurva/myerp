"""Reports › Sales › GST and E-invoice › E-invoice and E-way Bill Status (Sidharth,
2026-12-16, preview mockups/einvoice-eway-status/1).

Every submitted sales invoice and credit note dated in the period with its
e-invoice (IRN) and e-way bill: what is missing, expiring or needs Part B.

* E-invoice: needed for a registered business customer, an SEZ or an export
  (invoices.einvoice_party); "IRN ✓" once the IRN is on the document.
* E-way bill (invoices only): needed for goods worth more than the dated limit
  (tenancy.GstRule "eway_limit", ₹50,000); not for services alone, except
  job work (a service that keeps stock, with a Delivery HSN): its goods get an
  e-way bill on the challan (selling/job_work_eway.py). Once made it
  is "Part B missing" without a vehicle number, "Expiring" within 24 hours of
  its Valid Until while the goods may still be on the road, "Expired" after,
  else "Valid".
* "Needs action": IRN missing, e-way bill needed, Part B missing or expiring.
  "Cancelled" lists cancelled documents and portal cancellations.

The buttons open the document, where "Make e-invoice", Part B and "Extend" work
through the Sandbox connection while its switch is on; until then the document's
"Download JSON" gives the file for the portal and the numbers are typed in.
"""

from __future__ import annotations

import datetime
from collections import Counter
from decimal import Decimal

from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from buying import item_analysis as ia
from buying.api import _letterhead
from core import gst_portal, paging, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import Item, Party
from selling.api import VIEW, _check, _company
from selling.item_analysis import _branch_q
from selling.models import CreditNote, SalesInvoice, SalesInvoiceLine
from tenancy.models import GstRule

ZERO = Decimal("0")
DOCS = ("all", "invoices", "notes")
TABS = ("action", "all", "cancelled")
B2B, SEZ, EXPORT, B2C, NOTE = "B2B", "SEZ", "Export", "B2C", "Credit Note"
# E-invoice states
MADE, MISSING, NOT_NEEDED, CANCELLED = "made", "missing", "not_needed", "cancelled"
# E-way states
VALID, NEEDED, PART_B, EXPIRING, EXPIRED, UNDER, NONE = (
    "valid",
    "needed",
    "part_b",
    "expiring",
    "expired",
    "under",
    "none",
)
EINV_LABELS = {
    MADE: "IRN ✓",
    MISSING: "No IRN",
    NOT_NEEDED: "Not needed",
    CANCELLED: "IRN cancelled",
}
EWAY_LABELS = {
    VALID: "Valid",
    NEEDED: "Needed",
    PART_B: "Part B missing",
    EXPIRING: "Expiring",
    EXPIRED: "Expired",
    UNDER: "Under limit",
    NONE: "Not needed",
    CANCELLED: "Cancelled",
}
SEARCHES = {
    "number": ["number", "date_text"],
    "customer_text": ["customer"],
    "type_text": ["type"],
}
SORTS = {
    "number": "date",
    "customer": "customer",
    "type": "type",
    "value": "value",
    "einvoice": "einv_label",
    "eway": "eway_label",
    "valid": "valid_until",
}
_money = ia._money
_dmy = ia._dmy


def _type(gst_type: str | None) -> str:
    if gst_type == Party.OVERSEAS:
        return EXPORT
    if gst_type == Party.SEZ:
        return SEZ
    if gst_type in Party.NEEDS_GSTIN:
        return B2B
    return B2C


def _needs_irn(gst_type: str | None) -> bool:
    return gst_type in Party.NEEDS_GSTIN or gst_type == Party.OVERSEAS


def facts(company, start, end, params, now) -> list[dict]:
    which = params.get("doc", "all") or "all"
    if which not in DOCS:
        raise ValidationError({"doc": ["Pick all, invoices or notes."]})
    branch = params.get("branch", "")
    limit = GstRule.on(GstRule.EWAY_LIMIT, end)
    soon = now + datetime.timedelta(hours=24)
    rows = []
    if which in ("all", "invoices"):
        q = SalesInvoice.objects.filter(
            company=company,
            status__in=(SalesInvoice.SUBMITTED, SalesInvoice.CANCELLED),
            invoice_date__gte=start,
            invoice_date__lte=end,
        )
        if branch.isdigit():
            q = q.filter(_branch_q(branch, ""))
        # Goods travel on goods lines, and on job work lines (a service that keeps
        # stock and has a Delivery HSN), whose e-way bill goes on the challan.
        goods = set(
            SalesInvoiceLine.objects.filter(invoice__in=q)
            .filter(
                ~Q(item__item_type=Item.SERVICE)
                | (Q(item__maintain_stock=True) & ~Q(item__delivery_hsn=""))
            )
            .values_list("invoice_id", flat=True)
        )
        for inv in q.select_related("customer__party"):
            gst_type = inv.customer.party.gst_type if inv.customer.party_id else None
            cancelled = inv.status == SalesInvoice.CANCELLED
            if inv.irn_cancelled_at or (cancelled and inv.irn):
                einv = CANCELLED
            elif inv.irn:
                einv = MADE
            elif _needs_irn(gst_type):
                einv = MISSING
            else:
                einv = NOT_NEEDED
            has_goods = inv.pk in goods
            if inv.eway_cancelled_at or (cancelled and inv.eway_bill_no):
                eway = CANCELLED
            elif inv.eway_bill_no:
                until = inv.eway_valid_until
                if not inv.vehicle_no:
                    eway = PART_B
                elif until and until < now:
                    eway = EXPIRED
                elif until and until <= soon:
                    eway = EXPIRING
                else:
                    eway = VALID
            elif not has_goods:
                eway = NONE
            elif limit is not None and inv.total > limit:
                eway = NEEDED
            else:
                eway = UNDER
            rows.append(
                {
                    "kind": "invoice",
                    "page": "sales-invoices",
                    "id": inv.pk,
                    "number": inv.number,
                    "date": inv.invoice_date,
                    "customer": inv.customer.name,
                    "type": _type(gst_type),
                    "value": inv.total,
                    "cancelled": cancelled,
                    "einv": einv,
                    "irn_on": inv.ack_date,
                    "eway": eway,
                    "eway_no": inv.eway_bill_no,
                    "valid_until": inv.eway_valid_until,
                }
            )
    if which in ("all", "notes"):
        q = CreditNote.objects.filter(
            company=company,
            status__in=(CreditNote.SUBMITTED, CreditNote.CANCELLED),
            note_date__gte=start,
            note_date__lte=end,
        )
        if branch.isdigit():
            q = q.filter(_branch_q(branch, ""))
        for n in q.select_related("customer__party"):
            gst_type = n.customer.party.gst_type if n.customer.party_id else None
            cancelled = n.status == CreditNote.CANCELLED
            if cancelled and n.irn:
                einv = CANCELLED
            elif n.irn:
                einv = MADE
            elif _needs_irn(gst_type):
                einv = MISSING
            else:
                einv = NOT_NEEDED
            rows.append(
                {
                    "kind": "note",
                    "page": "credit-notes",
                    "id": n.pk,
                    "number": n.number,
                    "date": n.note_date,
                    "customer": n.customer.name,
                    "type": NOTE,
                    "value": n.total,
                    "cancelled": cancelled,
                    "einv": einv,
                    "irn_on": n.ack_date,
                    "eway": NONE,
                    "eway_no": "",
                    "valid_until": None,
                }
            )
    api = gst_portal.einvoice_on()
    for r in rows:
        r["key"] = f"{r['kind']}-{r['id']}"
        r["date_text"] = _dmy(r["date"])
        r["einv_label"] = EINV_LABELS[r["einv"]]
        r["eway_label"] = EWAY_LABELS[r["eway"]]
        if r["eway"] == UNDER and limit is not None:
            r["eway_label"] = f"Under ₹{printout.indian(_money(limit)).removesuffix('.00')}"
        r["needs"] = not r["cancelled"] and (
            r["einv"] == MISSING or r["eway"] in (NEEDED, PART_B, EXPIRING)
        )
        r["action"] = _action(r, api)
    rows.sort(key=lambda r: (r["date"], r["number"]), reverse=True)
    return rows


def _action(r: dict, api: bool) -> str:
    if not r["needs"]:
        return ""
    if r["einv"] == MISSING:
        return "Make e-invoice" if api else "Download JSON"
    if r["eway"] == NEEDED:
        return "Make e-way bill" if api else "Download JSON"
    if r["eway"] == PART_B:
        return "Add Vehicle"
    if r["eway"] == EXPIRING:
        return "Extend"
    return ""


def report_data(company, params) -> dict:
    now = timezone.now()
    today = timezone.localdate()
    start = ia._day(params, "from") or today.replace(day=1)
    end = ia._day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    tab = params.get("tab", "action") or "action"
    if tab not in TABS:
        raise ValidationError({"tab": ["Pick action, all or cancelled."]})
    every = facts(company, start, end, params, now)
    live = [r for r in every if not r["cancelled"]]
    cancelled = [r for r in every if r["cancelled"] or CANCELLED in (r["einv"], r["eway"])]
    rows = {"action": [r for r in live if r["needs"]], "all": live, "cancelled": cancelled}[tab]
    for field, keys in SEARCHES.items():
        for word in paging.words(params.get(field, "")):
            w = word.lower()
            rows = [x for x in rows if any(w in str(x[k] or "").lower() for k in keys)]
    sort = params.get("sort", "")
    if f := SORTS.get(sort.removeprefix("-")):

        def value(x):
            v = x[f]
            return v.lower() if isinstance(v, str) else v

        have = [x for x in rows if x[f] not in (None, "")]
        empty = [x for x in rows if x[f] in (None, "")]
        have.sort(key=value, reverse=sort.startswith("-"))
        rows = have + empty
    return {
        "start": start,
        "end": end,
        "today": today,
        "now": now,
        "tab": tab,
        "every": every,
        "live": live,
        "cancelled": cancelled,
        "rows": rows,
    }


def summary(a: dict) -> dict:
    live, today, now = a["live"], a["today"], a["now"]
    einv = Counter(r["einv"] for r in live)
    eway = Counter(r["eway"] for r in live)
    invoices = sum(1 for r in live if r["kind"] == "invoice")
    watch = []
    days = GstRule.on(GstRule.IRN_DAYS, today)
    if days:
        late = [r for r in live if r["einv"] == MISSING and (today - r["date"]).days > 2]
        for r in sorted(late, key=lambda r: r["date"])[:3]:
            age = (today - r["date"]).days
            watch.append(
                {
                    "kind": "late",
                    "label": "Late IRN",
                    "note": f"{r['number']}: {age} days old; the IRN must be made within "
                    f"{int(days)} days (turnover ₹10 crore or more)",
                }
            )
    if eway[EXPIRING]:
        n = eway[EXPIRING]
        watch.append(
            {
                "kind": "expiring",
                "label": "Expiring",
                "note": f"{n} e-way bill{'s' if n != 1 else ''} end within 24 hours: "
                "extend if the goods are still on the road",
            }
        )
    if eway[EXPIRED]:
        n = eway[EXPIRED]
        watch.append(
            {
                "kind": "expired",
                "label": "Expired",
                "note": f"{n} e-way bill{'s' if n != 1 else ''} past Valid Until",
            }
        )
    hours = GstRule.on(GstRule.IRN_CANCEL_HOURS, today)
    if hours:
        fresh = sum(
            1
            for r in live
            if r["irn_on"] and now - r["irn_on"] < datetime.timedelta(hours=float(hours))
        )
        note = f"An IRN can be cancelled only within {int(hours)} hours"
        if fresh:
            note += f": {fresh} made in that time"
        watch.append({"kind": "window", "label": "Cancel window", "note": note})
    done = sum(1 for r in live if not r["needs"])
    return {
        "documents": len(live),
        "invoices": invoices,
        "notes": len(live) - invoices,
        "irn_missing": einv[MISSING],
        "eway_missing": eway[NEEDED],
        "part_b": eway[PART_B],
        "expiring": eway[EXPIRING],
        "done": done,
        "counts": {
            "action": sum(1 for r in live if r["needs"]),
            "all": len(live),
            "cancelled": len(a["cancelled"]),
        },
        "eway_limit": _money(GstRule.on(GstRule.EWAY_LIMIT, a["end"]) or ZERO),
        "api": gst_portal.einvoice_on(),
        "by_status": [
            {
                "label": "Made",
                "einvoice": einv[MADE],
                "eway": eway[VALID] + eway[EXPIRING] + eway[EXPIRED],
            },
            {"label": "Missing", "einvoice": einv[MISSING], "eway": eway[NEEDED]},
            {"label": "Part B missing", "einvoice": None, "eway": eway[PART_B]},
            {"label": "Expiring in 24 h", "einvoice": None, "eway": eway[EXPIRING]},
            {"label": "Not needed", "einvoice": einv[NOT_NEEDED], "eway": eway[NONE] + eway[UNDER]},
        ],
        "watch": watch,
    }


def out(x: dict) -> dict:
    return {
        "key": x["key"],
        "kind": x["kind"],
        "page": x["page"],
        "id": x["id"],
        "number": x["number"],
        "date": x["date"],
        "customer": x["customer"],
        "type": x["type"],
        "value": _money(x["value"]),
        "cancelled": x["cancelled"],
        "einv": x["einv"],
        "einv_label": x["einv_label"],
        "irn_on": x["irn_on"],
        "eway": x["eway"],
        "eway_label": x["eway_label"],
        "eway_no": x["eway_no"],
        "valid_until": x["valid_until"],
        "action": x["action"],
    }


class EinvoiceStatusView(APIView):
    """GET companies/<id>/einvoice-eway-status/?from=&to=&doc=all|invoices|notes
    &tab=action|all|cancelled&branch=&page=&sort= and the searches. ?all=1: every row."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        a = report_data(company, params)
        head = {
            "company_name": company.name,
            "branches": [{"id": b.pk, "name": b.name} for b in company.branches.order_by("name")],
            "from": a["start"],
            "to": a["end"],
            "tab": a["tab"],
            "summary": summary(a),
        }
        return ia.paging_response(params, head, a["rows"], out)


# The print -------------------------------------------------------------------------


def status_pdf(company, params) -> bytes:
    from reportlab.platypus import Spacer

    from buying.payables_pdf import INK, RED, _build, _grid, _heading, _Kit, _width

    a = report_data(company, params)
    rows = a["rows"]
    if len(rows) > ia.ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} documents is too many to print."})
    s = summary(a)
    kit = _Kit()
    kit.size, kit.pad = S.BODY, 4
    width = _width(True)
    period = f"{_dmy(a['start'])} to {_dmy(a['end'])}"
    shown = {"action": "Needs action", "all": "All documents", "cancelled": "Cancelled"}[a["tab"]]
    story = [
        _heading(
            kit,
            _letterhead(company),
            "E-INVOICE AND E-WAY BILL STATUS",
            [
                period,
                f"Show: {shown}",
                f"IRN missing {s['irn_missing']} · E-way missing {s['eway_missing']}",
            ],
            width,
        ),
        Spacer(1, S.GAP),
    ]

    def cell(main, note="", right=False, ink=INK):
        if ink is INK:
            return kit.cell(main or "", note, right=right)
        return kit.p(
            kit.t(main or ""),
            size=kit.size,
            lead=kit.size * 1.25,
            colour=ink,
            align="right" if right else "left",
        )

    def when(d):
        return timezone.localtime(d).strftime("%d-%m %H:%M") if d else ""

    heads = [("Document · Date", False), ("Customer", False), ("Type", False), ("Value ₹", True)]
    heads += [
        ("E-invoice", False),
        ("IRN On", False),
        ("E-way Bill", False),
        ("Valid Till", False),
        ("Action", False),
    ]
    body = []
    for x in rows:
        o = out(x)
        body.append(
            [
                cell(o["number"], _dmy(o["date"])),
                cell(o["customer"]),
                cell(o["type"]),
                cell(printout.indian(o["value"]), right=True),
                cell(o["einv_label"], ink=RED if o["einv"] == MISSING else INK),
                cell(when(o["irn_on"])),
                cell(
                    o["eway_label"], o["eway_no"], ink=RED if o["eway"] in (NEEDED, PART_B) else INK
                ),
                cell(when(o["valid_until"])),
                cell(o["action"]),
            ]
        )
    body.append(
        [kit.cell(f"Total: {len(rows)} document{'s' if len(rows) != 1 else ''}", bold=True)]
        + [kit.cell("")] * 8
    )
    shares = [0.14, 0.18, 0.08, 0.1, 0.1, 0.1, 0.11, 0.1]
    shares.append(1 - sum(shares))
    story.append(_grid(kit, heads, body, [width * x for x in shares]))
    return _build(
        story,
        landscape=True,
        footer_text=f"E-invoice and E-way Bill Status · {company.name} · {period}",
        mark=print_mark.mark(company),
        title="E-invoice and E-way Bill Status",
    )


class EinvoiceStatusPdfView(APIView):
    """GET companies/<id>/einvoice-eway-status/pdf/ with the screen's choices."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        pdf = status_pdf(company, params)
        stem = printout._slug(
            f"einvoice-eway-status-{params.get('from', '')}-to-{params.get('to', '')}"
        )
        response = HttpResponse(pdf, content_type="application/pdf")
        how = "attachment" if params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
