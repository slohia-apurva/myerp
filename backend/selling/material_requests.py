"""Material Request to Customer (Entry > Sales > Material Requests; Sidharth,
2026-12-09, previews mockups/customer-material-request/1-5, "Build it").

A sales order for an item we make as job work needs the customer's own goods
(Customer Provided items: their tea, their printed tins). When Submit of the
order makes draft manufacturing orders and some of those goods are short, a
DRAFT request is made for that customer (buying/planning.py), one per
customer per order; a material needed by several orders is one line with the
total, its "For" showing the split. Sidharth chose (2026-12-09 card) a draft a
person checks: they change quantities if needed, Submit it (numbered, series
"material_request") and send it with "Email Customer", which says where the
goods go (the order's Despatch From branch: address, GSTIN, receiving person)
and carries the request as a PDF with both item codes. Nothing is ever mailed
by itself.

Draft      made on Submit of the order, or by hand; changed freely.
Submitted  numbered and fixed; mailed (and mailed again) with "Email Customer".
Received   (part 2) every line came in on the customer's Stock Receipts.
Cancelled  with a reason; a draft is deleted instead.

Quantity only: nothing in the books. Who may do what: sales.view sees,
sales.create drafts, sales.submit submits, mails and cancels."""

from __future__ import annotations

import html
from datetime import timedelta
from decimal import Decimal

from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import AuditEntry
from buying.supplier_mail import _emails, _people
from core import attachments, india, mail, numbering, paging, print_mark, printout
from core.api import Signed
from core.companies import visible_companies
from core.models import Branch, Item, Ledger, PartyContact, PartyItemName
from selling.api import CREATE, SUBMIT, VIEW, _check, _company
from selling.models import MaterialRequest, MaterialRequestLine, SalesOrder
from tenancy.context import tenant_atomic

KIND = "material_request"  # the series, the attachments' record type, connections
ZERO = Decimal("0")
R = MaterialRequest
FIELD = "material_request_mail"


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def _plain(value) -> str:
    if value is None:
        return ""
    v = Decimal(value)
    return f"{v.normalize():f}" if v else "0"


def _unit(item: Item) -> str:
    u = item.stock_unit
    return (u.short_name or u.name) if u else ""


def _ledger(company, party) -> Ledger:
    led = (
        Ledger.objects.filter(company=company, party_side="customer", party=party, is_active=True)
        .order_by("pk")
        .first()
    )
    if led is None:
        raise ValidationError(
            {"customer": [f"{party.name} has no customer ledger in this company."]}
        )
    return led


def _theirs(item: Item, customer: Ledger) -> bool:
    return (
        item.default_request_type == Item.CUSTOMER_PROVIDED
        and item.customer_id is not None
        and item.customer_id == customer.party_id
    )


# Made on Submit of the sales order ---------------------------------------------------


def make_draft(so: SalesOrder, party, rows: list[dict], user, today) -> MaterialRequest:
    """The draft request for `party`'s short goods: rows are {item, qty, uses}
    with uses [{mo, item_name, qty, due}]. Needed By is the day before the
    earliest manufacturing order is due, never before today."""
    customer = so.customer if so.customer.party_id == party.pk else _ledger(so.company, party)
    dues = [u["due"] for r in rows for u in r["uses"] if u.get("due")]
    needed = max(min(dues) - timedelta(days=1), today) if dues else None
    req = R.objects.create(
        company=so.company,
        customer=customer,
        branch=so.branch,
        sales_order=so,
        request_date=today,
        needed_by=needed,
        notes=f"Made on Submit of Sales Order {so.number} for its manufacturing orders.",
        created_by=user,
    )
    MaterialRequestLine.objects.bulk_create(
        [
            MaterialRequestLine(
                request=req,
                position=n,
                item=r["item"],
                qty=r["qty"],
                uses=[{k: str(v) if k == "due" else v for k, v in u.items()} for u in r["uses"]],
            )
            for n, r in enumerate(sorted(rows, key=lambda r: r["item"].name.lower()), 1)
        ]
    )
    return req


# Reading ------------------------------------------------------------------------------


def _codes(req: MaterialRequest) -> dict[int, str]:
    """The customer's own code for each item (their item code with us)."""
    return {
        n.item_id: n.code
        for n in PartyItemName.objects.filter(
            party_id=req.customer.party_id, item__in=[ln.item_id for ln in req.lines.all()]
        ).exclude(code="")
    }


def _address(b: Branch) -> list[str]:
    """The branch as the goods' destination, line by line."""
    place = ", ".join(x for x in (b.city, india.STATES.get(b.state_code, "")) if x)
    if b.pincode:
        place = f"{place} {b.pincode}".strip()
    out = [f"{b.company.name}, {b.name}"]
    out += [ln.strip() for ln in b.address.splitlines() if ln.strip()]
    if place:
        out.append(place)
    if b.gstin:
        out.append(f"GSTIN {b.gstin}")
    who = " · ".join(x for x in (b.contact_person, b.phone) if x)
    if who:
        out.append(f"Receiving: {who}")
    return out


def request_out(req: MaterialRequest, lines: bool = True) -> dict:
    rows = list(req.lines.all())
    pending = sum((max(ln.qty - ln.received, ZERO) for ln in rows), ZERO)
    done = sum(1 for ln in rows if ln.received >= ln.qty)
    so = req.sales_order
    data = {
        "id": req.pk,
        "company": req.company_id,
        "number": req.number,
        "status": req.status,
        "status_label": req.get_status_display(),
        "request_date": req.request_date,
        "needed_by": req.needed_by,
        "customer": req.customer_id,
        "customer_name": req.customer.name,
        "branch": req.branch_id,
        "branch_name": req.branch.name,
        "sales_order": req.sales_order_id,
        "sales_order_number": so.number if so else "",
        "customer_po_no": so.customer_po_no if so else "",
        "notes": req.notes,
        "cancel_reason": req.cancel_reason,
        "created_by_name": req.created_by.display_name if req.created_by_id else "",
        "submitted_at": req.submitted_at,
        "submitted_by_name": req.submitted_by.display_name if req.submitted_by_id else "",
        "items": (rows[0].item.name + (f" +{len(rows) - 1}" if len(rows) > 1 else ""))
        if rows
        else "",
        "lines_count": len(rows),
        "lines_received": done,
        "pending": pending > 0,
    }
    if lines:
        codes = _codes(req)
        data["lines"] = [
            {
                "id": ln.pk,
                "item": ln.item_id,
                "item_name": ln.item.name,
                "item_number": ln.item.item_number,
                "customer_code": codes.get(ln.item_id, ""),
                "unit_name": _unit(ln.item),
                "qty": _plain(ln.qty),
                "received": _plain(ln.received),
                "pending": _plain(max(ln.qty - ln.received, ZERO)),
                "uses": ln.uses,
            }
            for ln in rows
        ]
        data["deliver_to"] = _address(req.branch)
        data["mailed"] = mailed(req)
    return data


def _rows(company):
    return (
        R.objects.filter(company=company)
        .select_related(
            "customer", "branch__company", "sales_order", "created_by", "submitted_by"
        )  # fmt: skip
        .prefetch_related("lines__item__stock_unit")
    )


def _fresh(req: MaterialRequest) -> dict:
    return request_out(_rows(req.company).get(pk=req.pk))


def _request(request, pk: int, lock: bool = False) -> MaterialRequest:
    rows = R.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    req = rows.select_related("company", "customer", "branch__company", "sales_order").first()
    if req is None or "sales" not in req.company.modules:
        raise NotFound("No such material request.")
    return req


# Saving -------------------------------------------------------------------------------


class LineSerializer(serializers.Serializer):
    item = serializers.IntegerField()
    qty = serializers.DecimalField(max_digits=18, decimal_places=6)


class RequestSerializer(serializers.Serializer):
    customer = serializers.IntegerField()
    branch = serializers.IntegerField()
    request_date = serializers.DateField()
    needed_by = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    lines = LineSerializer(many=True)


def _save(req: MaterialRequest, data: dict) -> None:
    company = req.company
    customer = Ledger.objects.filter(
        pk=data["customer"], company=company, party_side="customer", party__isnull=False
    ).first()
    if customer is None:
        raise ValidationError({"customer": ["Pick a customer from the list."]})
    if req.sales_order_id and customer.pk != req.customer_id:
        raise ValidationError({"customer": ["A request made for an order keeps its customer."]})
    branch = Branch.objects.filter(
        pk=data["branch"], company=company, is_active=True, no_stock=False
    ).first()
    if branch is None:
        raise ValidationError({"branch": ["Pick the branch the goods are to come to."]})
    req.customer, req.branch = customer, branch
    req.request_date = data["request_date"]
    req.needed_by = data.get("needed_by")
    if req.needed_by and req.needed_by < req.request_date:
        raise ValidationError({"needed_by": ["Needed By cannot be before the request date."]})
    req.notes = (data.get("notes") or "").strip()
    before = {ln.item_id: ln.uses for ln in req.lines.all()} if req.pk else {}
    lines, seen = [], set()
    for n, raw in enumerate(data["lines"], 1):
        item = Item.objects.filter(pk=raw["item"], is_active=True).select_related("stock_unit")
        item = item.first()
        if item is None or not _theirs(item, customer):
            raise ValidationError(
                {
                    "lines": [
                        f"Line {n}: pick one of {customer.name}'s own (Customer Provided) items."
                    ]
                }
            )
        if item.pk in seen:
            raise ValidationError({"lines": [f"{item.name} is listed twice: one line each."]})
        seen.add(item.pk)
        if raw["qty"] <= 0:
            raise ValidationError({"lines": [f"{item.name}: give the quantity needed."]})
        lines.append(
            MaterialRequestLine(
                position=len(lines) + 1, item=item, qty=raw["qty"], uses=before.get(item.pk, [])
            )
        )
    if not lines:
        raise ValidationError({"lines": ["Add at least one item."]})
    req.save()
    req.lines.all().delete()
    for ln in lines:
        ln.request = req
    MaterialRequestLine.objects.bulk_create(lines)


# The list -----------------------------------------------------------------------------

VIEWS = {
    "open": "Open",
    "draft": "Drafts",
    "submitted": "Submitted",
    "received": "Received",
    "cancelled": "Cancelled",
    "all": "All",
}
SEARCHES = {
    "number": ["number", paging.draft_number],
    "date": [paging.date_search("request_date")],
    "needed_by": [paging.date_search("needed_by")],
    "customer": ["customer__name"],
    "order": ["sales_order__number"],
    "items": ["lines__item__name", "lines__item__item_number"],
    "status": [paging.choice_search("status", R.STATUSES)],
}
SORTS = {
    "number": "number",
    "date": "request_date",
    "needed_by": "needed_by",
    "customer": "customer__name",
    "order": "sales_order__number",
    "status": "status",
}


class ListView(APIView):
    """GET ?view=open|draft|submitted|received|cancelled|all&page=N (and
    ?sales_order=ID). POST: a new draft by hand."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = _rows(company)
        view = request.query_params.get("view", "all")
        if view == "open":
            rows = rows.filter(status__in=(R.DRAFT, R.SUBMITTED))
        elif view in dict(R.STATUSES):
            rows = rows.filter(status=view)
        if (so := request.query_params.get("sales_order", "")).isdigit():
            rows = rows.filter(sales_order=so)
        return Response(
            paging.entry_page(
                rows,
                request.query_params,
                lambda shown: [request_out(r, lines=False) for r in shown],
                searches=SEARCHES,
                sorts=SORTS,
                then=("-request_date", "-pk"),
                searched_many=bool(request.query_params.get("items")),
            )
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        serializer = RequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        req = R(company=company, created_by=request.user)
        _save(req, dict(serializer.validated_data))
        return Response(_fresh(req), status=status.HTTP_201_CREATED)


class DetailView(APIView):
    """GET one request; PATCH a draft; DELETE a draft."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(_fresh(_request(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        req = _request(request, pk, lock=True)
        if req.status != R.DRAFT:
            raise ValidationError({"detail": "A submitted request cannot be changed."})
        serializer = RequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _save(req, dict(serializer.validated_data))
        return Response(_fresh(req))

    @tenant_atomic()
    def delete(self, request, pk: int):
        _check(request, CREATE)
        req = _request(request, pk, lock=True)
        if req.status != R.DRAFT:
            raise ValidationError({"detail": "Only a draft can be deleted; cancel it instead."})
        attachments.files_of(KIND, req.pk).delete()
        req.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class SubmitView(APIView):
    """POST: number and fix the request; the screen then opens "Email Customer"."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, SUBMIT)
        req = _request(request, pk, lock=True)
        if req.status != R.DRAFT:
            raise ValidationError({"detail": "This request is already submitted."})
        if not req.lines.exists():
            raise ValidationError({"lines": ["Add at least one item."]})
        attachments.require_file(req, KIND)
        req.number = numbering.next_document_number(
            req.company, KIND, req.request_date, req.branch, doc=req
        )
        req.status = R.SUBMITTED
        req.submitted_at = timezone.now()
        req.submitted_by = request.user
        req.save()
        return Response(_fresh(req))


class CancelView(APIView):
    """POST {reason}: a submitted request nothing has come in against."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, SUBMIT)
        req = _request(request, pk, lock=True)
        if req.status != R.SUBMITTED:
            raise ValidationError({"detail": "Only a submitted request can be cancelled."})
        if req.lines.filter(received__gt=0).exists():
            raise ValidationError({"detail": "Goods have come in against this request."})
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ValidationError({"reason": ["Say why it is cancelled."]})
        req.status = R.CANCELLED
        req.cancel_reason = reason[:200]
        req.save()
        return Response(_fresh(req))


class OptionsView(APIView):
    """GET: customers who have Customer Provided items, the branches goods can
    come to, and with ?customer=ID that customer's items."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        parties = (
            Item.objects.filter(
                default_request_type=Item.CUSTOMER_PROVIDED, is_active=True, customer__isnull=False
            )
            .values_list("customer_id", flat=True)
            .distinct()
        )
        customers = Ledger.objects.filter(
            company=company, party_side="customer", party__in=parties, is_active=True
        ).order_by("name")
        out = {
            "customers": [{"id": c.pk, "name": c.name} for c in customers],
            "branches": [
                {"id": b.pk, "name": b.name}
                for b in Branch.objects.filter(
                    company=company, is_active=True, no_stock=False
                ).order_by("name")
            ],
            "items": [],
        }
        raw = request.query_params.get("customer", "")
        led = customers.filter(pk=raw).first() if raw.isdigit() else None
        if led is not None:
            q = request.query_params.get("q", "")
            items = Item.objects.filter(
                default_request_type=Item.CUSTOMER_PROVIDED,
                customer=led.party_id,
                is_active=True,
                maintain_stock=True,
            ).select_related("stock_unit")
            for w in paging.words(q):
                items = items.filter(Q(name__icontains=w) | Q(item_number__icontains=w))
            out["items"] = [
                {
                    "id": i.pk,
                    "name": i.name,
                    "item_number": i.item_number,
                    "unit_name": _unit(i),
                }
                for i in items.order_by("name")[:200]
            ]
        return Response(out)


# The PDF ------------------------------------------------------------------------------


def request_pdf(req: MaterialRequest) -> bytes:
    codes = _codes(req)
    so = req.sales_order
    party = req.customer.party
    to = [req.customer.name]
    if party is not None and party.gstin:
        to.append(f"GSTIN {party.gstin}")
    facts = [
        ["To", " · ".join(to)],
        ["Request No", req.number or "Draft"],
        ["Date", _dmy(req.request_date)],
        ["Your Order", (so.customer_po_no if so else "") or ""],
        ["Our Sales Order", so.number if so else ""],
        ["Needed By", _dmy(req.needed_by)],
        ["Deliver To", "\n".join(_address(req.branch))],
    ]
    rows = [
        [
            str(ln.position),
            codes.get(ln.item_id, ""),
            ln.item.item_number,
            ln.item.name,
            printout.indian(_plain(ln.qty)),
            _unit(ln.item),
        ]
        for ln in req.lines.select_related("item__stock_unit")
    ]
    sheets = [
        {"title": "Material Request", "columns": ["", ""], "rows": [f for f in facts if f[1]]},
        {
            "title": "Items Needed",
            "columns": ["#", "Your Item Code", "Our Item Code", "Item", "Qty", "Unit"],
            "rows": rows,
        },
    ]
    if req.number:
        sheets.append(
            {
                "title": "",
                "columns": [""],
                "rows": [
                    [f"Please quote {req.number} and our item codes on your delivery challan."]
                ],
            }
        )
    title = f"Material Request {req.number}" if req.number else "Material Request (draft)"
    scope = f"{req.company.name} · {_dmy(req.request_date)}"
    return printout.pdf(title, scope, sheets, print_mark.mark(req.company))


def _stem(req: MaterialRequest) -> str:
    return (req.number or f"material-request-draft-{req.pk}").replace("/", "-")


class PdfView(APIView):
    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        req = _request(request, pk)
        response = HttpResponse(request_pdf(req), content_type="application/pdf")
        how = "attachment" if request.query_params.get("download") else "inline"
        response["Content-Disposition"] = f'{how}; filename="{_stem(req)}.pdf"'
        return response


# The mail -----------------------------------------------------------------------------


def _contacts(req: MaterialRequest) -> list[PartyContact]:
    if not req.customer.party_id:
        return []
    return list(
        PartyContact.objects.filter(party_id=req.customer.party_id)
        .exclude(email="")
        .order_by("-is_primary", "name")
    )


def _to(req: MaterialRequest) -> list[dict]:
    """Those the order's mails go to, else the customer's main contact."""
    so = req.sales_order
    if so is not None and so.customer_id == req.customer_id:
        from selling.customer_mail import _to as order_to

        found = order_to(so)
        if found:
            return found
    return [{"name": c.name, "email": c.email} for c in _contacts(req)[:1]]


def _cc(req: MaterialRequest, user) -> list[dict]:
    out = []
    if req.branch.email:
        out.append({"name": f"{req.branch.name} store", "email": req.branch.email})
    so = req.sales_order
    man = (so.salesman or so.customer.salesman) if so is not None else None
    if man and man.email:
        out.append({"name": f"{man.name} (salesman)", "email": man.email})
    if user.email:
        out.append({"name": user.display_name, "email": user.email})
    seen, unique = set(), []
    for p in out:
        if p["email"].lower() not in seen:
            seen.add(p["email"].lower())
            unique.append(p)
    return unique


def subject(req: MaterialRequest) -> str:
    so = req.sales_order
    ask = (so.customer_po_no or so.number) if so else ""
    return (
        f"Material needed for your order {ask} · {req.number}"
        if ask
        else (f"Material needed from you · {req.number}")
    )


def message(req: MaterialRequest) -> str:
    so = req.sales_order
    if so is not None and so.customer_po_no:
        start = f"To make your order {so.customer_po_no} (our Sales Order {so.number})"
    elif so is not None:
        start = f"To make your order (our Sales Order {so.number})"
    else:
        start = "To make your goods"
    by = f" by {_dmy(req.needed_by)}" if req.needed_by else ""
    return f"{start}, please send these materials{by}:"


def closing(req: MaterialRequest) -> str:
    return (
        "Send to:\n"
        + "\n".join(_address(req.branch))
        + f"\n\nPlease send the goods with your delivery challan (job work, for processing) "
        f"quoting {req.number} and our item codes, and an e-way bill where needed.\n\n"
        "The request is attached as a PDF."
    )


def mail_rows(req: MaterialRequest) -> list[dict]:
    codes = _codes(req)
    return [
        {
            "their_code": codes.get(ln.item_id, ""),
            "our_code": ln.item.item_number,
            "item_name": ln.item.name,
            "qty": f"{printout.indian(_plain(ln.qty))} {_unit(ln.item)}",
        }
        for ln in req.lines.select_related("item__stock_unit")
    ]


def _signature(user, req: MaterialRequest) -> str:
    bits = [req.company.name]
    if user.phone:
        bits.append(user.phone)
    return f"{user.display_name}\n{' · '.join(bits)}"


def _line(r: dict) -> str:
    code = f"{r['their_code']} (our {r['our_code']})" if r["their_code"] else r["our_code"]
    return f"{code} {r['item_name']}: {r['qty']}"


def _bodies(greeting: str, intro: str, rows: list[dict], end: str, signature: str):
    text = (
        f"Dear {greeting},\n\n{intro}\n\n"
        + "\n".join(f"  • {_line(r)}" for r in rows)
        + f"\n\n{end}\n\nRegards,\n{signature}\n"
    )
    e = html.escape
    th = 'style="background:#155c39;color:#fff;text-align:left;padding:6px 10px;font-size:13px"'
    thr = th.replace("text-align:left", "text-align:right")
    td = 'style="padding:6px 10px;border-bottom:1px solid #dfe7e2;font-size:13px"'
    tdr = td.replace('style="', 'style="text-align:right;')
    grid = (
        '<table cellspacing="0" style="border-collapse:collapse;'
        'border:1px solid #cbd2d9;margin:8px 0 14px">'
        f"<tr><th {th}>Your Item Code</th><th {th}>Our Item Code</th><th {th}>Item</th>"
        f"<th {thr}>Qty</th></tr>"
        + "".join(
            f"<tr><td {td}><b>{e(r['their_code'])}</b></td><td {td}>{e(r['our_code'])}</td>"
            f"<td {td}>{e(r['item_name'])}</td><td {tdr}>{e(r['qty'])}</td></tr>"
            for r in rows
        )
        + "</table>"
    )

    def para(t: str) -> str:
        return "".join(
            f'<p style="margin:0 0 10px">{e(p).replace(chr(10), "<br>")}</p>'
            for p in t.split("\n\n")
            if p.strip()
        )

    body = (
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#1f2933">'
        f"{para('Dear ' + greeting + ',')}{para(intro)}{grid}{para(end)}"
        f"{para('Regards,' + chr(10) + signature)}</div>"
    )
    return text, body


def mailed(req: MaterialRequest) -> dict | None:
    """When and to whom the request was last mailed, from its activity."""
    if not req.pk:
        return None
    entry = (
        AuditEntry.objects.filter(
            record_type=KIND, record_id=req.pk, changes__contains=[{"field": FIELD}]
        )
        .order_by("-id")
        .first()
    )
    if entry is None:
        return None
    return {"at": entry.at, "by": entry.user_name, "text": entry.changes[0]["new"]}


def _submitted(request, pk: int) -> MaterialRequest:
    req = _request(request, pk)
    if req.status not in (R.SUBMITTED, R.RECEIVED):
        raise ValidationError({"detail": "Submit the request before mailing the customer."})
    return req


class MailView(APIView):
    """ "Email Customer": GET the draft mail; POST {to, cc, subject, message,
    closing, attach_pdf} sends it. It can be sent again (a reminder, by hand)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, SUBMIT)
        req = _submitted(request, pk)
        contacts = _contacts(req)
        acct = mail.account_of(req.company)
        to = _to(req)
        greeting = (to[0]["name"] if to else "") or req.customer.name
        team = _people(req)  # those who may see the company, as for purchase orders
        return Response(
            {
                "number": req.number,
                "party_name": req.customer.name,
                "mail_ready": bool(acct and acct.password),
                "from": acct.address if acct else "",
                "to": to,
                "to_options": [
                    {"name": c.name, "email": c.email, "of": "Customer"} for c in contacts
                ],
                "cc": _cc(req, request.user),
                "cc_options": [
                    {"name": u.display_name, "email": u.email, "of": "Our team"} for u in team
                ]
                + [{"name": c.name, "email": c.email, "of": "Customer"} for c in contacts],
                "greeting": greeting,
                "subject": subject(req),
                "message": message(req),
                "closing": closing(req),
                "rows": mail_rows(req),
                "signature": _signature(request.user, req),
                "file": f"{_stem(req)}.pdf",
                "mailed": mailed(req),
            }
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, SUBMIT)
        req = _submitted(request, pk)
        data = request.data
        to = _emails(data.get("to"), "to")
        if not to:
            raise ValidationError({"to": ["Give at least one address to send to."]})
        cc = [e for e in _emails(data.get("cc"), "cc") if e not in to]
        subj = str(data.get("subject") or "").strip()[:200]
        if not subj:
            raise ValidationError({"subject": ["Give the subject."]})
        intro = str(data.get("message") or "").strip()
        end = str(data.get("closing") or "").strip()
        names = {c.email.lower(): c.name for c in _contacts(req)}
        greeting = names.get(to[0].lower(), req.customer.name)
        signature = _signature(request.user, req)
        text, body = _bodies(greeting, intro, mail_rows(req), end, signature)
        files = []
        if data.get("attach_pdf", True):
            files.append((f"{_stem(req)}.pdf", request_pdf(req), "application/pdf"))
        try:
            mail.send(
                req.company,
                to=to,
                cc=cc,
                subject=subj,
                text=text,
                html=body,
                reply_to=[request.user.email] if request.user.email else [],
                files=files,
            )
        except mail.NotSetUp as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        record = f'Mailed: "{subj}" to {", ".join(to)}' + (
            f", copy to {', '.join(cc)}" if cc else ""
        )
        AuditEntry.objects.create(
            user=request.user,
            user_name=request.user.display_name[:150],
            company=req.company,
            record_type=KIND,
            record_id=req.pk,
            record_name=str(req)[:200],
            action=AuditEntry.UPDATE,
            changes=[{"field": FIELD, "label": "Mail", "old": None, "new": record}],
        )
        return Response({"sent_to": to, "cc": cc, "mailed": mailed(req)})


# Goods in against a request (part 2) ---------------------------------------------------


def recount(req: MaterialRequest) -> None:
    """Received on each line: what the customer's submitted Stock Receipts
    against the request brought in of that item, in its stock unit. All in:
    Received; else back to Submitted (a receipt was cancelled)."""
    from core.models import ItemUnit
    from stock.models import CustomerStock, CustomerStockLine

    if req.status not in (R.SUBMITTED, R.RECEIVED):
        return
    came: dict[int, Decimal] = {}
    factors: dict[tuple[int, int], Decimal] = {}
    for ln in CustomerStockLine.objects.filter(
        entry__material_request=req, entry__status=CustomerStock.SUBMITTED
    ):
        key = (ln.item_id, ln.unit_id)
        if key not in factors:
            u = ItemUnit.objects.filter(item_id=ln.item_id, unit_id=ln.unit_id).first()
            factors[key] = u.factor if u is not None and u.factor else Decimal("1")
        came[ln.item_id] = came.get(ln.item_id, ZERO) + ln.qty * factors[key]
    lines = list(req.lines.all())
    for ln in lines:
        ln.received = came.get(ln.item_id, ZERO)
    MaterialRequestLine.objects.bulk_update(lines, ["received"])
    req.status = R.RECEIVED if all(ln.received >= ln.qty for ln in lines) else R.SUBMITTED
    req.save(update_fields=["status"])


def open_requests(company, customer: Ledger) -> list[dict]:
    """The customer's submitted requests with something still to come, for the
    Stock Receipt's "Against Request" picker: each line's item, stock unit and
    pending quantity."""
    rows = (
        R.objects.filter(company=company, customer__party=customer.party_id, status=R.SUBMITTED)
        .select_related("sales_order")
        .prefetch_related("lines__item__stock_unit")
        .order_by("request_date", "pk")
    )
    out = []
    for req in rows:
        pending = [
            {
                "item": ln.item_id,
                "item_name": ln.item.name,
                "unit": ln.item.stock_unit_id,
                "unit_name": _unit(ln.item),
                "pending": _plain(ln.qty - ln.received),
            }
            for ln in req.lines.all()
            if ln.qty > ln.received
        ]
        if pending:
            out.append(
                {
                    "id": req.pk,
                    "number": req.number,
                    "needed_by": req.needed_by,
                    "sales_order_number": req.sales_order.number if req.sales_order_id else "",
                    "lines": pending,
                }
            )
    return out
