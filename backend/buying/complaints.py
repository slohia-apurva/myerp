"""Supplier Complaints (Entry > Purchase > Supplier Complaints; Sidharth,
2026-12-06, previews mockups/supplier-complaints/1-3, approved "Ok proceed").

A complaint is made against one submitted purchase bill: the lines with a
problem (how much was affected, the batch, what was wrong; the value is the
affected qty at the bill's rate, before GST), a complaint type the person types
(Sidharth: "should not be fixed"; types used before are offered), the action
wanted and a reply-by date. It is not an accounting entry: nothing is posted.

Draft     saved and changed freely.
Sent      "Send to Supplier" mails it from the company's mailbox with its PDF
          and the files picked from its Attachments box, and gives it its
          number (series "supplier_complaint"); or "Mark as Sent" when it was
          raised another way (phone, WhatsApp). Its contents are then fixed.
Replied   the supplier's reply is recorded ("Add Supplier Reply").
Resolved  settled: replaced, debit note made, goods returned or rate reduced,
          with the amount recovered and the debit note or return that did it.
Closed    ended without settlement: explanation accepted, rejected by the
          supplier, written off. "Reopen" takes it back to Sent or Replied.

Every step is written to its Follow-up box (SupplierComplaintEvent).
Who may do what: purchase.view sees, purchase.create drafts and records
replies, purchase.submit sends, resolves and reopens."""

from __future__ import annotations

import html
from decimal import Decimal

from django.db.models import Count, Q
from django.db.models.functions import Lower, Trim
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import CREATE, SUBMIT, VIEW, _check, _company, _plain
from buying.models import (
    DebitNote,
    PurchaseInvoice,
    PurchaseInvoiceLine,
    PurchaseReturn,
    SupplierComplaint,
    SupplierComplaintEvent,
    SupplierComplaintLine,
)
from buying.supplier_mail import _emails, _people
from core import attachments, mail, numbering, paging, print_mark, printout
from core.api import Signed
from core.companies import visible_companies
from core.models import Batch, PartyContact
from tenancy.context import tenant_atomic

KIND = "supplier_complaint"  # the series, the attachments' record type, connections
ZERO = Decimal("0")
PAISE = Decimal("0.01")
C = SupplierComplaint
OPEN = (C.SENT, C.REPLIED)
SETTLED = dict(C.SETTLED)


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def _batches(il: PurchaseInvoiceLine) -> list[dict]:
    """The batches the billed goods went into on the receipt, each once."""
    seen: dict[int, dict] = {}
    for p in il.receipt_line.putaways.all():
        if p.batch_id and p.batch_id not in seen:
            seen[p.batch_id] = {"id": p.batch_id, "number": p.batch.number}
    return list(seen.values())


def _bill_line(il: PurchaseInvoiceLine) -> dict:
    return {
        "invoice_line": il.pk,
        "item": il.item_id,
        "item_name": il.item.name,
        "item_number": il.item.item_number,
        "hsn": il.item.hsn,
        "unit": il.unit_id,
        "unit_name": il.unit.short_name,
        "billed_qty": _plain(il.qty),
        "rate": _plain(il.rate),
        "batches": _batches(il),
    }


def _bill_lines(inv: PurchaseInvoice) -> list[dict]:
    rows = inv.lines.select_related("item", "unit", "receipt_line").prefetch_related(
        "receipt_line__putaways__batch"
    )
    return [_bill_line(il) for il in rows]


def _invoice_out(inv: PurchaseInvoice) -> dict:
    receipts = list(inv.receipts.all())
    orders = {}
    for r in receipts:
        for o in r.orders.all():
            orders[o.pk] = o.number
    return {
        "invoice": inv.pk,
        "invoice_number": inv.number,
        "bill_no": inv.bill_no,
        "bill_date": inv.bill_date,
        "supplier": inv.supplier_id,
        "supplier_name": inv.supplier.name,
        "receipts": [{"id": r.pk, "number": r.number} for r in receipts],
        "orders": [{"id": k, "number": v} for k, v in orders.items()],
    }


def complaint_out(c: SupplierComplaint, lines: bool = True) -> dict:
    data = {
        "id": c.pk,
        "company": c.company_id,
        "number": c.number,
        "status": c.status,
        "status_label": c.get_status_display(),
        "complaint_date": c.complaint_date,
        "complaint_type": c.complaint_type,
        "priority": c.priority,
        "priority_label": c.get_priority_display(),
        "action_wanted": c.action_wanted,
        "action_wanted_label": c.get_action_wanted_display(),
        "reply_by": c.reply_by,
        "description": c.description,
        "value_affected": c.value_affected,
        "outcome": c.outcome,
        "outcome_label": c.get_outcome_display() if c.outcome else "",
        "amount_recovered": c.amount_recovered,
        "debit_note": c.debit_note_id,
        "debit_note_number": c.debit_note.number if c.debit_note_id else "",
        "purchase_return": c.purchase_return_id,
        "purchase_return_number": c.purchase_return.number if c.purchase_return_id else "",
        "settled_note": c.settled_note,
        "resolved_at": c.resolved_at,
        "resolved_by_name": c.resolved_by.display_name if c.resolved_by_id else "",
        "created_by_name": c.created_by.display_name if c.created_by_id else "",
        "created_at": c.created_at,
        "sent_at": c.sent_at,
        "sent_by_name": c.sent_by.display_name if c.sent_by_id else "",
        "days_open": _days_open(c),
        "auto_remind": c.auto_remind,
        "reminded_on": c.reminded_on,
        **_invoice_out(c.invoice),
        "items": "",
    }
    rows = list(c.lines.all())
    if rows:
        first = rows[0].item.name
        data["items"] = first + (f" +{len(rows) - 1}" if len(rows) > 1 else "")
    if lines:
        bill = {b["invoice_line"]: b for b in _bill_lines(c.invoice)}
        data["lines"] = [
            {
                **bill.get(ln.invoice_line_id, {}),
                "id": ln.pk,
                "invoice_line": ln.invoice_line_id,
                "item": ln.item_id,
                "item_name": ln.item.name,
                "item_number": ln.item.item_number,
                "unit_name": ln.unit.short_name,
                "batch": ln.batch_id,
                "batch_number": ln.batch.number if ln.batch_id else "",
                "qty": _plain(ln.qty),
                "rate": _plain(ln.rate),
                "value": ln.value,
                "problem": ln.problem,
            }
            for ln in rows
        ]
        data["events"] = [
            {
                "id": e.pk,
                "kind": e.kind,
                "kind_label": e.get_kind_display(),
                "day": e.day,
                "text": e.text,
                "who": e.who,
                "answer_label": e.get_answer_display() if e.answer else "",
                "by_name": e.by.display_name if e.by_id else "",
                "at": e.at,
            }
            for e in c.events.select_related("by")
        ]
        if c.status != C.DRAFT:
            data["settle_options"] = _settle_options(c)
    return _plain_all(data)


def _days_open(c: SupplierComplaint):
    if c.status not in OPEN or not c.sent_at:
        return None
    return (timezone.localdate() - timezone.localtime(c.sent_at).date()).days


def _settle_options(c: SupplierComplaint) -> dict:
    """The submitted debit notes and returns against the complaint's bill."""
    inv = c.invoice
    notes = DebitNote.objects.filter(invoice=inv, status=DebitNote.SUBMITTED)
    returns = PurchaseReturn.objects.filter(
        receipt__in=inv.receipts.all(), status=PurchaseReturn.SUBMITTED
    )
    return {
        "debit_notes": [
            {"id": n.pk, "number": n.number, "taxable": n.taxable_total, "total": n.total}
            for n in notes.order_by("-pk")
        ],
        "returns": [{"id": r.pk, "number": r.number} for r in returns.order_by("-pk")],
    }


def _rows(company):
    return (
        C.objects.filter(company=company)
        .select_related(
            "invoice__supplier",
            "debit_note",
            "purchase_return",
            "created_by",
            "sent_by",
            "resolved_by",
        )  # fmt: skip
        .prefetch_related("lines__item", "lines__unit", "lines__batch", "invoice__receipts__orders")
    )


def _fresh(c: SupplierComplaint) -> dict:
    return complaint_out(_rows(c.company).get(pk=c.pk))


def _complaint(request, pk: int, lock: bool = False) -> SupplierComplaint:
    rows = C.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    c = rows.select_related("company", "invoice").first()
    if c is None or "purchase" not in c.company.modules:
        raise NotFound("No such supplier complaint.")
    return c


def _bill(company, pk) -> PurchaseInvoice:
    inv = (
        PurchaseInvoice.objects.filter(pk=pk, company=company, status=PurchaseInvoice.SUBMITTED)
        .select_related("supplier")
        .first()
    )
    if inv is None:
        raise ValidationError({"invoice": ["Pick a submitted purchase invoice."]})
    return inv


# Saving -------------------------------------------------------------------------------


class LineSerializer(serializers.Serializer):
    invoice_line = serializers.IntegerField()
    batch = serializers.IntegerField(required=False, allow_null=True)
    qty = serializers.DecimalField(max_digits=18, decimal_places=6)
    problem = serializers.CharField(required=False, allow_blank=True, max_length=300)


class ComplaintSerializer(serializers.Serializer):
    invoice = serializers.IntegerField()
    complaint_date = serializers.DateField()
    complaint_type = serializers.CharField(max_length=80)
    priority = serializers.ChoiceField(choices=C.PRIORITIES, default="normal")
    action_wanted = serializers.ChoiceField(choices=C.ACTIONS)
    reply_by = serializers.DateField(required=False, allow_null=True)
    description = serializers.CharField()
    lines = LineSerializer(many=True, required=False)


def _tidy(text: str) -> str:
    return " ".join(str(text).split())


def _save(c: SupplierComplaint, data: dict) -> None:
    inv = _bill(c.company, data["invoice"])
    c.invoice = inv
    c.supplier_id = inv.supplier_id
    c.branch_id = inv.branch_id
    c.complaint_date = data["complaint_date"]
    c.complaint_type = _tidy(data["complaint_type"])
    if not c.complaint_type:
        raise ValidationError({"complaint_type": ["Type the complaint type."]})
    # The same words as an earlier type are kept as written there.
    same = (
        C.objects.annotate(t=Lower("complaint_type"))
        .filter(t=c.complaint_type.lower())
        .exclude(pk=c.pk)
        .values_list("complaint_type", flat=True)
        .first()
    )
    if same:
        c.complaint_type = same
    c.priority = data.get("priority") or "normal"
    c.action_wanted = data["action_wanted"]
    c.reply_by = data.get("reply_by")
    if c.reply_by and c.reply_by < c.complaint_date:
        raise ValidationError({"reply_by": ["The reply date cannot be before the complaint."]})
    c.description = data["description"].strip()
    if not c.description:
        raise ValidationError({"description": ["Describe the problem."]})
    bill = {il.pk: il for il in inv.lines.select_related("item", "unit")}
    lines, seen = [], set()
    for n, raw in enumerate(data.get("lines") or [], 1):
        il = bill.get(raw["invoice_line"])
        if il is None:
            raise ValidationError({"lines": [f"Line {n} is not on bill {inv.number}."]})
        if il.pk in seen:
            raise ValidationError({"lines": [f"{il.item.name} is listed twice."]})
        seen.add(il.pk)
        qty = raw["qty"]
        if qty <= 0:
            raise ValidationError({"lines": [f"{il.item.name}: give the affected qty."]})
        if qty > il.qty:
            raise ValidationError({"lines": [f"{il.item.name}: only {_plain(il.qty)} was billed."]})
        batch = raw.get("batch")
        if batch and not Batch.objects.filter(pk=batch, item_id=il.item_id).exists():
            raise ValidationError({"lines": [f"{il.item.name}: pick one of its batches."]})
        value = (qty * il.rate).quantize(PAISE)
        lines.append(
            SupplierComplaintLine(
                position=len(lines) + 1,
                invoice_line=il,
                item_id=il.item_id,
                unit_id=il.unit_id,
                batch_id=batch or None,
                qty=qty,
                rate=il.rate,
                value=value,
                problem=raw.get("problem", "").strip(),
            )
        )
    c.value_affected = sum((ln.value for ln in lines), ZERO)
    c.save()
    c.lines.all().delete()
    for ln in lines:
        ln.complaint = c
    SupplierComplaintLine.objects.bulk_create(lines)


def _event(c, kind: str, user, text: str = "", day=None, who: str = "") -> None:
    SupplierComplaintEvent.objects.create(
        complaint=c,
        kind=kind,
        day=day or timezone.localdate(),
        text=text,
        who=who[:120],
        by=user,
    )


def _numbered(c: SupplierComplaint, user) -> None:
    """Sent: given its number; its contents are fixed from now on."""
    # A company may want a file (a photo of the damage) before it goes out.
    attachments.require_file(c, KIND)
    if not c.number:
        c.number = numbering.next_document_number(
            c.company, KIND, c.complaint_date, c.branch, doc=c
        )
    c.status = C.SENT
    c.sent_at = timezone.now()
    c.sent_by = user
    c.save()


# The list -----------------------------------------------------------------------------

VIEWS = {
    "open": "Open",
    "draft": "Drafts",
    "sent": "Sent",
    "replied": "Supplier Replied",
    "resolved": "Resolved",
    "closed": "Closed",
    "all": "All",
}
SEARCHES = {
    "number": ["number", paging.draft_number],
    "date": [paging.date_search("complaint_date")],
    "supplier": ["supplier__name"],
    "bill_no": ["invoice__bill_no", "invoice__number"],
    "type": ["complaint_type"],
    "items": ["lines__item__name", "lines__item__code"],
    "value": [paging.amount_search("value_affected")],
    "recovered": [paging.amount_search("amount_recovered")],
    "status": [paging.choice_search("status", C.STATUSES), "outcome"],
    "raised_by": ["created_by__full_name", "created_by__email"],
}
SORTS = {
    "number": "number",
    "date": "complaint_date",
    "supplier": "supplier__name",
    "bill_no": "invoice__bill_no",
    "type": "complaint_type",
    "value": "value_affected",
    "recovered": "amount_recovered",
    "status": "status",
    "days": "-sent_at",
}


def _drill(rows, params):
    """The complaints behind a number in Supplier Complaints Analysis
    (complaint_analysis.py), asked as ?of_from=&of_to=&of_supplier=&of_type=
    &of_item=&of_group=: sent ones in the dates, of a supplier, type
    (capitals and spaces ignored), item, item group or month."""
    from buying.complaint_analysis import _day as day
    from buying.complaint_analysis import type_key

    keys = ("from", "to", "supplier", "type", "item", "group")
    if not any(params.get(f"of_{k}") for k in keys):
        return rows
    rows = rows.exclude(status=C.DRAFT)
    if start := day(params, "of_from"):
        rows = rows.filter(complaint_date__gte=start)
    if end := day(params, "of_to"):
        rows = rows.filter(complaint_date__lte=end)
    if (x := params.get("of_supplier", "")).isdigit():
        rows = rows.filter(supplier_id=int(x))
    if (x := params.get("of_item", "")).isdigit():
        rows = rows.filter(lines__item_id=int(x)).distinct()
    if (x := params.get("of_group", "")).isdigit():
        rows = rows.filter(lines__item__item_group_id=int(x)).distinct()
    if wanted := type_key(params.get("of_type", "")):
        first = wanted.split(" ")[0]
        ids = [
            pk
            for pk, t in rows.filter(complaint_type__icontains=first).values_list(
                "pk", "complaint_type"
            )
            if type_key(t) == wanted
        ]
        rows = rows.filter(pk__in=ids)
    return rows


class ListView(APIView):
    """GET ?view=open|draft|sent|replied|resolved|closed|all&page=N (and
    ?invoice=ID). POST: a new draft."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = _rows(company)
        view = request.query_params.get("view", "all")
        if view == "open":
            rows = rows.filter(status__in=OPEN)
        elif view in dict(C.STATUSES):
            rows = rows.filter(status=view)
        if (inv := request.query_params.get("invoice", "")).isdigit():
            rows = rows.filter(invoice=inv)
        rows = _drill(rows, request.query_params)
        return Response(
            paging.entry_page(
                rows,
                request.query_params,
                lambda shown: [complaint_out(c, lines=False) for c in shown],
                searches=SEARCHES,
                sorts=SORTS,
                then=("-complaint_date", "-pk"),
                totals={"value": "value_affected", "recovered": "amount_recovered"},
                searched_many=bool(request.query_params.get("items")),
            )
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        serializer = ComplaintSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        c = C(company=company, created_by=request.user)
        _save(c, dict(serializer.validated_data))
        return Response(_fresh(c), status=status.HTTP_201_CREATED)


class DetailView(APIView):
    """GET one complaint; PATCH a draft; DELETE a draft."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(_fresh(_complaint(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        c = _complaint(request, pk, lock=True)
        if c.status != C.DRAFT:
            raise ValidationError(
                {"detail": "A complaint already sent cannot be changed; add a note instead."}
            )
        serializer = ComplaintSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _save(c, dict(serializer.validated_data))
        return Response(_fresh(c))

    @tenant_atomic()
    def delete(self, request, pk: int):
        _check(request, CREATE)
        c = _complaint(request, pk, lock=True)
        if c.status != C.DRAFT:
            raise ValidationError({"detail": "Only a draft can be deleted."})
        attachments.files_of(KIND, c.pk).delete()
        c.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class DraftFromView(APIView):
    """GET ?invoice=ID or ?receipt=ID: the form of a new complaint, with the
    bill's lines to pick from."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        raw = request.query_params.get("invoice", "")
        receipt = request.query_params.get("receipt", "")
        inv = None
        if raw.isdigit():
            inv = _bill(company, int(raw))
        elif receipt.isdigit():
            inv = (
                PurchaseInvoice.objects.filter(
                    company=company, receipts=receipt, status=PurchaseInvoice.SUBMITTED
                )
                .order_by("-pk")
                .first()
            )
            if inv is None:
                raise ValidationError(
                    {"detail": "This receipt is not billed yet: complain against its bill."}
                )
        if inv is None:
            raise ValidationError({"invoice": ["Pick a purchase invoice."]})
        return Response(_plain_all({**_invoice_out(inv), "bill_lines": _bill_lines(inv)}))


def _plain_all(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {k: _plain_all(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain_all(v) for v in value]
    return value


class BillsView(APIView):
    """GET ?q=: submitted purchase bills to complain about (30 at most), by our
    number, the supplier's bill number or the supplier."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = PurchaseInvoice.objects.filter(
            company=company, status=PurchaseInvoice.SUBMITTED
        ).select_related("supplier")
        for w in paging.words(request.query_params.get("q", "")):
            rows = rows.filter(
                Q(number__icontains=w) | Q(bill_no__icontains=w) | Q(supplier__name__icontains=w)
            )
        return Response(
            [
                {
                    "id": inv.pk,
                    "label": f"{inv.number} · {inv.bill_no} · {_dmy(inv.bill_date)}",
                    "supplier_name": inv.supplier.name,
                }
                for inv in rows.order_by("-bill_date", "-pk")[:30]
            ]
        )


class TypesView(APIView):
    """GET: the complaint types used before, the most used first."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        _company(request, pk)
        rows = (
            C.objects.annotate(t=Lower(Trim("complaint_type")))
            .values("t")
            .annotate(n=Count("pk"))
            .order_by("-n", "t")[:100]
        )
        shown = {}
        for r in rows:
            first = C.objects.annotate(t=Lower(Trim("complaint_type"))).filter(t=r["t"]).first()
            shown[r["t"]] = first.complaint_type
        return Response(list(shown.values()))


# Sending ------------------------------------------------------------------------------


def _contacts(c: SupplierComplaint) -> list[PartyContact]:
    if not c.supplier.party_id:
        return []
    return list(
        PartyContact.objects.filter(party_id=c.supplier.party_id)
        .exclude(email="")
        .order_by("-is_primary", "name")
    )


def _subject(c: SupplierComplaint) -> str:
    inv = c.invoice
    number = c.number or "(number given when sent)"
    return (
        f"{c.complaint_type} Complaint {number} against your Invoice {inv.bill_no} "
        f"dt {_dmy(inv.bill_date)}"
    )


def _message(c: SupplierComplaint) -> str:
    inv = c.invoice
    receipts = ", ".join(r.number for r in inv.receipts.all())
    ours = f" (our {receipts})" if receipts else ""
    text = (
        f"We found the following problems in the goods received against your invoice "
        f"{inv.bill_no} dated {_dmy(inv.bill_date)}{ours}.\n\n{c.description}"
    )
    if c.reply_by:
        text += f"\n\nPlease reply by {_dmy(c.reply_by)}."
    return text


def _signature(user, c: SupplierComplaint) -> str:
    bits = [c.company.name]
    if user is None:
        return c.company.name
    if user.phone:
        bits.append(user.phone)
    return f"{user.display_name}\n{' · '.join(bits)}"


def complaint_pdf(c: SupplierComplaint) -> bytes:
    inv = c.invoice
    rows = []
    for ln in c.lines.select_related("item", "unit", "batch", "invoice_line"):
        u = ln.unit.short_name
        rows.append(
            [
                str(ln.position),
                f"{ln.item.item_number} · {ln.item.name}",
                ln.batch.number if ln.batch_id else "",
                f"{_plain(ln.invoice_line.qty)} {u}",
                f"{_plain(ln.qty)} {u}",
                printout.indian(str(ln.rate.quantize(PAISE))),
                printout.indian(str(ln.value)),
                ln.problem,
            ]
        )
    facts = [
        ["Supplier", c.supplier.name],
        ["Their Invoice", f"{inv.bill_no} dated {_dmy(inv.bill_date)} (our {inv.number})"],
        ["Goods Receipt", ", ".join(r.number for r in inv.receipts.all())],
        ["Complaint Type", c.complaint_type],
        ["Action Wanted", c.get_action_wanted_display()],
        ["Reply Wanted By", _dmy(c.reply_by)],
        ["Description", c.description],
    ]
    sheets = [{"title": "Complaint", "columns": ["", ""], "rows": [f for f in facts if f[1]]}]
    if rows:
        sheets.append(
            {
                "title": "Items Complained About",
                "columns": [
                    "#",
                    "Item",
                    "Batch",
                    "Billed",
                    "Affected",
                    "Bill Rate",
                    "Value Affected",
                    "Problem Found",
                ],
                "rows": rows,
            }
        )
    title = f"Supplier Complaint {c.number}" if c.number else "Supplier Complaint (draft)"
    scope = f"{c.company.name} · {_dmy(c.complaint_date)}"
    return printout.pdf(title, scope, sheets, print_mark.mark(c.company))


def _pdf_file(c: SupplierComplaint) -> tuple[str, bytes, str]:
    name = (c.number or f"complaint-draft-{c.pk}").replace("/", "-")
    return f"{name}.pdf", complaint_pdf(c), "application/pdf"


class PdfView(APIView):
    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        c = _complaint(request, pk)
        name, data, kind = _pdf_file(c)
        response = HttpResponse(data, content_type=kind)
        how = "attachment" if request.query_params.get("download") else "inline"
        response["Content-Disposition"] = f'{how}; filename="{name}"'
        return response


class MailView(APIView):
    """ "Send to Supplier": GET the draft mail; POST {to, cc, subject, message,
    files: [attachment ids]} sends it, numbers the complaint and marks it Sent.
    A complaint already sent can be mailed again (a reminder, by hand)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, SUBMIT)
        c = _complaint(request, pk)
        contacts = _contacts(c)
        acct = mail.account_of(c.company)
        return Response(
            {
                "number": c.number,
                "mail_ready": bool(acct and acct.password),
                "from": acct.address if acct else "",
                "to": [{"name": p.name, "email": p.email} for p in contacts[:1]],
                "to_options": [
                    {"name": p.name, "email": p.email, "of": "Supplier"} for p in contacts
                ],
                "cc": [{"name": request.user.display_name, "email": request.user.email}]
                if request.user.email
                else [],
                "cc_options": [
                    {"name": u.display_name, "email": u.email, "of": "Our team"} for u in _people(c)
                ],
                "subject": _subject(c),
                "message": _message(c),
                "signature": _signature(request.user, c),
                "files": [
                    {"id": a.pk, "name": a.filename, "kind": a.get_kind_display()}
                    for a in attachments.files_of(KIND, c.pk)
                ],
                "lines": [
                    {
                        "item_name": ln.item.name,
                        "batch": ln.batch.number if ln.batch_id else "",
                        "billed": f"{_plain(ln.invoice_line.qty)} {ln.unit.short_name}",
                        "affected": f"{_plain(ln.qty)} {ln.unit.short_name}",
                        "problem": ln.problem,
                    }
                    for ln in c.lines.select_related("item", "unit", "batch", "invoice_line")
                ],
                "action_wanted": c.get_action_wanted_display(),
                "reply_by": c.reply_by,
                "first": c.status == C.DRAFT,
            }
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, SUBMIT)
        c = _complaint(request, pk, lock=True)
        if c.status in (C.RESOLVED, C.CLOSED):
            raise ValidationError({"detail": "This complaint is settled; reopen it first."})
        data = request.data
        to = _emails(data.get("to"), "to")
        if not to:
            raise ValidationError({"to": ["Give at least one address to send to."]})
        cc = [e for e in _emails(data.get("cc"), "cc") if e not in to]
        first = c.status == C.DRAFT
        if first:
            _numbered(c, request.user)
        subject = str(data.get("subject") or "").strip()[:200]
        if not subject:
            raise ValidationError({"subject": ["Give the subject."]})
        # The number is only known now: the draft's subject said where it goes.
        subject = subject.replace("(number given when sent)", c.number)
        message = str(data.get("message") or "").strip()
        wanted = {int(x) for x in data.get("files") or [] if str(x).isdigit()}
        if first:
            c.auto_remind = bool(data.get("auto_remind")) and c.reply_by is not None
            c.save(update_fields=["auto_remind"])
        send_mail(
            c,
            request.user,
            to,
            cc,
            subject,
            message,
            wanted,
            request.build_absolute_uri("/"),
            SupplierComplaintEvent.SENT if first else SupplierComplaintEvent.REMINDER,
        )
        return Response(_fresh(c))


def send_mail(c, user, to, cc, subject, message, wanted, base_url, kind, automatic=False):
    """Mail the complaint with its PDF, the picked files and a new reply link
    (buying/complaint_link.py), and write it to the Follow-up box. Raises
    ValidationError when the company's mailbox is not set up."""
    from buying.complaint_link import make_link

    names = {p.email.lower(): p.name for p in _contacts(c)}
    greeting = names.get(to[0].lower(), "Sir/Madam")
    signature = _signature(user, c)
    files = [_pdf_file(c)]
    for a in attachments.files_of(KIND, c.pk).filter(pk__in=wanted):
        files.append((a.filename, bytes(a.data), a.content_type or "application/octet-stream"))
    url = make_link(c, user, to, base_url)
    text, body = _bodies(c, greeting, message, signature, url)
    try:
        mail.send(
            c.company,
            to=to,
            cc=cc,
            subject=subject,
            text=text,
            html=body,
            reply_to=[user.email] if user and user.email else [],
            files=files,
        )
    except mail.NotSetUp as exc:
        raise ValidationError({"detail": str(exc)}) from exc
    c.mailed_to = ", ".join(to)[:500]
    c.mailed_cc = ", ".join(cc)[:500]
    c.save(update_fields=["mailed_to", "mailed_cc"])
    sent = f"to {', '.join(to)}" + (f"; CC {', '.join(cc)}" if cc else "")
    what = f"{len(files)} file{'s' if len(files) != 1 else ''} attached"
    auto = " · automatic, no reply by the date asked" if automatic else ""
    _event(c, kind, None if automatic else user, f'"{subject}" {sent} · {what}{auto}')


def _bodies(c: SupplierComplaint, greeting: str, message: str, signature: str, url: str = ""):
    lines = list(c.lines.select_related("item", "unit", "batch", "invoice_line"))
    e = html.escape
    grid = []
    for ln in lines:
        u = ln.unit.short_name
        grid.append(
            [
                str(ln.position),
                ln.item.name,
                ln.batch.number if ln.batch_id else "",
                f"{_plain(ln.invoice_line.qty)} {u}",
                f"{_plain(ln.qty)} {u}",
                ln.problem,
            ]
        )
    heads = ["#", "Item", "Batch", "Billed", "Affected", "Problem Found"]
    text = f"Dear {greeting},\n\n{message}\n\n"
    if grid:
        text += "\n".join(" | ".join(r) for r in [heads, *grid]) + "\n\n"
    text += f"Action wanted: {c.get_action_wanted_display()}\n\n"
    if url:
        text += (
            f"To reply to this complaint, open:\n{url}\n"
            "(this link is for your firm only and works without signing in)\n\n"
        )
    text += f"Regards,\n{signature}\n"
    para = '<p style="margin:0 0 10px">{}</p>'
    cell = 'style="border:1px solid #d6e2da;padding:6px 8px;text-align:left"'
    table = ""
    if grid:
        table = (
            '<table style="border-collapse:collapse;margin:6px 0 12px;font-size:13px">'
            + "<tr>"
            + "".join(f'<th {cell} bgcolor="#e4f2e8">{e(h)}</th>' for h in heads)
            + "</tr>"
            + "".join(
                "<tr>" + "".join(f"<td {cell}>{e(x)}</td>" for x in r) + "</tr>" for r in grid
            )
            + "</table>"
        )
    body = (
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#1f2933">'
        + "".join(
            para.format(e(p).replace("\n", "<br>"))
            for p in [f"Dear {greeting},", *message.split("\n\n")]
            if p.strip()
        )
        + table
        + para.format(f"<b>Action wanted:</b> {e(c.get_action_wanted_display())}")
        + (
            f'<p style="margin:14px 0"><a href="{e(url)}" style="background:#2f8f55;'
            "color:#ffffff;padding:10px 18px;border-radius:6px;text-decoration:none;"
            'font-weight:bold;display:inline-block">Reply to this Complaint</a></p>'
            f'<p style="margin:0 0 10px;font-size:12px;color:#56636e">Or open: {e(url)} '
            "(this link is for your firm only and works without signing in)</p>"
            if url
            else ""
        )
        + para.format(e(f"Regards,\n{signature}").replace("\n", "<br>"))
        + "</div>"
    )
    return text, body


# Follow-up and settling ---------------------------------------------------------------


class MarkSentView(APIView):
    """POST {note}: raised with the supplier another way (phone, WhatsApp)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, SUBMIT)
        c = _complaint(request, pk, lock=True)
        if c.status != C.DRAFT:
            raise ValidationError({"detail": "This complaint is already raised."})
        note = str(request.data.get("note") or "").strip()
        if not note:
            raise ValidationError({"note": ["Say how it was raised (e.g. phoned Mr Baruah)."]})
        _numbered(c, request.user)
        _event(c, SupplierComplaintEvent.MARKED, request.user, note[:500])
        return Response(_fresh(c))


class ReplyView(APIView):
    """POST {day, who, text}: what the supplier said, by mail or phone."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        c = _complaint(request, pk, lock=True)
        if c.status == C.DRAFT:
            raise ValidationError({"detail": "Send the complaint first."})
        text = str(request.data.get("text") or "").strip()
        if not text:
            raise ValidationError({"text": ["Write what the supplier said."]})
        day = serializers.DateField().to_internal_value(
            request.data.get("day") or timezone.localdate().isoformat()
        )
        _event(
            c,
            SupplierComplaintEvent.REPLY,
            request.user,
            text[:2000],
            day=day,
            who=str(request.data.get("who") or "").strip(),
        )
        if c.status == C.SENT:
            c.status = C.REPLIED
            c.save(update_fields=["status"])
        return Response(_fresh(c))


class NoteView(APIView):
    """POST {text}: a note in the Follow-up box (what was agreed on a call)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        c = _complaint(request, pk, lock=True)
        text = str(request.data.get("text") or "").strip()
        if not text:
            raise ValidationError({"text": ["Write the note."]})
        _event(c, SupplierComplaintEvent.NOTE, request.user, text[:2000])
        return Response(_fresh(c))


class ResolveView(APIView):
    """POST {outcome, amount_recovered, debit_note, purchase_return,
    settled_note}: settled (Resolved) or ended without settlement (Closed)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, SUBMIT)
        c = _complaint(request, pk, lock=True)
        if c.status not in OPEN:
            raise ValidationError({"detail": "Only a sent complaint can be resolved."})
        data = request.data
        outcome = str(data.get("outcome") or "")
        if outcome not in dict(C.OUTCOMES):
            raise ValidationError({"outcome": ["Pick the outcome."]})
        try:
            amount = Decimal(str(data.get("amount_recovered") or "0")).quantize(PAISE)
        except ArithmeticError as exc:
            raise ValidationError({"amount_recovered": ["Give an amount."]}) from exc
        if amount < 0:
            raise ValidationError({"amount_recovered": ["The amount cannot be below 0."]})
        options = _settle_options(c)
        note = data.get("debit_note")
        if note and int(note) not in {n["id"] for n in options["debit_notes"]}:
            raise ValidationError({"debit_note": ["Pick a debit note against this bill."]})
        ret = data.get("purchase_return")
        if ret and int(ret) not in {r["id"] for r in options["returns"]}:
            raise ValidationError({"purchase_return": ["Pick a return of this bill's goods."]})
        c.outcome = outcome
        c.amount_recovered = amount if outcome in SETTLED else ZERO
        c.debit_note_id = int(note) if note else None
        c.purchase_return_id = int(ret) if ret else None
        c.settled_note = str(data.get("settled_note") or "").strip()[:200]
        c.status = C.RESOLVED if outcome in SETTLED else C.CLOSED
        c.resolved_at = timezone.now()
        c.resolved_by = request.user
        c.save()
        return Response(_fresh(c))


class ReopenView(APIView):
    """POST: back to Sent (or Supplier Replied, when they had replied)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, SUBMIT)
        c = _complaint(request, pk, lock=True)
        if c.status not in (C.RESOLVED, C.CLOSED):
            raise ValidationError({"detail": "This complaint is not settled."})
        replied = c.events.filter(kind=SupplierComplaintEvent.REPLY).exists()
        c.status = C.REPLIED if replied else C.SENT
        c.outcome = ""
        c.amount_recovered = ZERO
        c.debit_note = None
        c.purchase_return = None
        c.settled_note = ""
        c.resolved_at = None
        c.resolved_by = None
        c.save()
        _event(c, SupplierComplaintEvent.NOTE, request.user, "Reopened")
        return Response(_fresh(c))


REMIND_FROM_HOUR = 9  # the automatic reminder goes from 9 am on the reply date


def remind_due(now) -> tuple[int, int]:
    """Mail the automatic reminder once, on the "Reply Wanted By" date, for each
    complaint sent with "Send a reminder if no reply" ticked and still with no
    reply: to the addresses it was last mailed to. Run every hour
    (run_scheduled). Returns (sent, not sent: mailbox not set up)."""
    from tenancy.context import tenant_atomic as atomic

    local = timezone.localtime(now)
    if local.hour < REMIND_FROM_HOUR:
        return 0, 0
    sent = missed = 0
    due = (
        C.objects.filter(
            status=C.SENT, auto_remind=True, reminded_on__isnull=True, reply_by__lte=local.date()
        )
        .exclude(mailed_to="")
        .select_related("company", "invoice", "supplier", "sent_by")
    )
    for c in due:
        to = [x.strip() for x in c.mailed_to.split(",") if x.strip()]
        cc = [x.strip() for x in c.mailed_cc.split(",") if x.strip()]
        try:
            with atomic():
                send_mail(
                    c,
                    c.sent_by,
                    to,
                    cc,
                    f"Reminder: {_subject(c)}",
                    "This is a reminder of our complaint below; we have not had your reply "
                    f"yet.\n\n{_message(c)}",
                    set(),
                    _site(c),
                    SupplierComplaintEvent.REMINDER,
                    automatic=True,
                )
                c.reminded_on = local.date()
                c.save(update_fields=["reminded_on"])
        except ValidationError:
            missed += 1
            continue
        sent += 1
    return sent, missed


def _site(c: SupplierComplaint) -> str:
    """The app's address, as the complaint's last mailed link had it."""
    last = c.links.first()
    return last.site if last else "/"
