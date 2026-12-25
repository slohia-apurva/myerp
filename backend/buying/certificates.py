"""Transaction Certificates (Entry > Purchase > Transaction Certificates;
Sidharth, 2026-12-24, previews mockups/transaction-certificates/1-2, approved
"Seems ok").

For certified goods (organic NPOP / EU / NOP) the seller's certification body
issues a Transaction Certificate after the sale, with its own number and date.
One certificate can cover many of the supplier's bills and many batches. It is
recorded here against those bills: its "Batches Covered" are the batches the
bills' goods went into on their goods receipts (or the bill line, for an item
without batches), each with how much the certificate names (never more than
billed). Only lines of items ticked with the certificate's standard on the item
master are offered: the item's own settings decide (Sidharth, 2026-12-11).

Not an accounting entry: nothing is posted, so a certificate is saved, changed
or deleted at any time. The certification body is picked on each certificate,
since one supplier may use several (Sidharth, 2026-12-24).

"Bills Waiting for TC" lists the submitted bills with a line of an item ticked
with a certification that needs one (Masters > Certifications, "Needs
Transaction Certificate") and no certificate covering that line.

Who may do what: purchase.view sees, purchase.create saves and deletes."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import CREATE, VIEW, _check, _company, _plain
from buying.models import (
    PurchaseInvoice,
    PurchaseInvoiceLine,
    TransactionCertificate,
    TransactionCertificateLine,
)
from core import attachments, duplicates, paging
from core.api import Signed
from core.companies import visible_companies
from core.models import Batch, Certification, CertificationBody, Ledger
from core.parties import picked_ledgers
from tenancy.context import tenant_atomic

KIND = "transaction_certificate"  # attachments' record type, connections
TC = TransactionCertificate
ZERO = Decimal("0")


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


# The bills' lines a certificate may cover ----------------------------------------------


def _covers(il: PurchaseInvoiceLine) -> list[dict]:
    """The batches the billed goods went into, each with the qty billed in it:
    the receipt's put-away qty of the batch, never more than the bill line.
    An item without batches is one row of the whole line."""
    per_batch: dict[int, dict] = {}
    for p in il.receipt_line.putaways.all():
        if not p.batch_id:
            continue
        row = per_batch.setdefault(p.batch_id, {"batch": p.batch, "qty": ZERO})
        row["qty"] += p.qty
    if not per_batch:
        return [{"batch": None, "qty": il.qty}]
    if len(per_batch) == 1:
        only = next(iter(per_batch.values()))
        return [{"batch": only["batch"], "qty": il.qty}]
    return [{"batch": r["batch"], "qty": min(r["qty"], il.qty)} for r in per_batch.values()]


def _lines_of(invoices, standard: Certification) -> list[tuple[PurchaseInvoiceLine, dict]]:
    """Every (bill line, batch row) of these bills whose item carries the standard."""
    rows = (
        PurchaseInvoiceLine.objects.filter(invoice__in=invoices, item__certifications=standard)
        .select_related("invoice", "item", "unit", "receipt_line")
        .prefetch_related("receipt_line__putaways__batch")
        .order_by("invoice__bill_date", "invoice_id", "position")
    )
    return [(il, c) for il in rows for c in _covers(il)]


def _line_out(il: PurchaseInvoiceLine, batch, billed, qty=None) -> dict:
    return {
        "invoice_line": il.pk,
        "invoice": il.invoice_id,
        "invoice_number": il.invoice.number,
        "bill_no": il.invoice.bill_no,
        "item": il.item_id,
        "item_name": il.item.name,
        "item_number": il.item.item_number,
        "hsn": il.item.hsn,
        "unit_name": il.unit.short_name,
        "batch": batch.pk if batch else None,
        "batch_number": batch.number if batch else "",
        "billed_qty": _plain(billed),
        "qty": _plain(billed if qty is None else qty),
    }


def _bill_out(inv: PurchaseInvoice) -> dict:
    return {
        "id": inv.pk,
        "number": inv.number,
        "bill_no": inv.bill_no,
        "bill_date": inv.bill_date,
        "total": str(inv.total),
        "receipts": [{"id": r.pk, "number": r.number} for r in inv.receipts.all()],
    }


# One certificate -----------------------------------------------------------------------


def _who(user) -> str:
    return (user.full_name or user.email) if user else ""


def certificate_out(tc: TC, lines: bool = True) -> dict:
    all_lines = list(tc.lines.all())
    data = {
        "id": tc.pk,
        "company": tc.company_id,
        "number": tc.number,
        "tc_date": tc.tc_date,
        "supplier": tc.supplier_id,
        "supplier_name": tc.supplier.name,
        "standard": tc.standard_id,
        "standard_name": tc.standard.name,
        "body": tc.body_id,
        "body_name": tc.body.name if tc.body_id else "",
        "notes": tc.notes,
        "bills": [_bill_out(inv) for inv in tc.invoices.all()],
        "batch_count": len(all_lines),
        "items": sorted({ln.item.name for ln in all_lines}),
        "batches": [
            {"id": ln.batch_id, "number": ln.batch.number} for ln in all_lines if ln.batch_id
        ],
        "has_file": attachments.files_of(KIND, tc.pk).exists(),
        "created_by_name": _who(tc.created_by),
        "created_at": tc.created_at,
        "updated_by_name": _who(tc.updated_by),
        "updated_at": tc.updated_at,
    }
    if lines:
        data["lines"] = [
            _line_out(ln.invoice_line, ln.batch, ln.billed_qty, ln.qty) for ln in all_lines
        ]
    return data


def _rows(company):
    return (
        TC.objects.filter(company=company)
        .select_related("supplier", "standard", "body", "created_by", "updated_by")
        .prefetch_related(
            "invoices__receipts",
            "lines__item",
            "lines__unit",
            "lines__batch",
            "lines__invoice_line__invoice",
            "lines__invoice_line__item",
            "lines__invoice_line__unit",
        )
    )


def _fresh(tc: TC) -> dict:
    return certificate_out(_rows(tc.company).get(pk=tc.pk))


def _certificate(request, pk: int, lock: bool = False) -> TC:
    rows = TC.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update(of=("self",))
    tc = rows.select_related("company").first()
    if tc is None or "purchase" not in tc.company.modules:
        raise NotFound("No such transaction certificate.")
    return tc


class LineSerializer(serializers.Serializer):
    invoice_line = serializers.IntegerField()
    batch = serializers.IntegerField(required=False, allow_null=True)
    qty = serializers.DecimalField(max_digits=18, decimal_places=6)


class CertificateSerializer(serializers.Serializer):
    number = serializers.CharField(max_length=60)
    tc_date = serializers.DateField()
    supplier = serializers.IntegerField()
    standard = serializers.IntegerField()
    body = serializers.IntegerField(required=False, allow_null=True)
    invoices = serializers.ListField(child=serializers.IntegerField(), required=False)
    lines = LineSerializer(many=True, required=False)
    notes = serializers.CharField(required=False, allow_blank=True)


def _check_heading(tc: TC, data: dict) -> None:
    """Number, date, supplier, standard and body."""
    company = tc.company
    tc.number = duplicates.tidy(data["number"])
    if not tc.number:
        raise ValidationError({"number": ["Type the certificate's number."]})
    tc.tc_date = data["tc_date"]
    if tc.tc_date > timezone.localdate():
        raise ValidationError({"tc_date": ["The certificate's date cannot be in the future."]})
    supplier = Ledger.objects.filter(pk=data["supplier"], company=company).first()
    if supplier is None or not supplier.party_id:
        raise ValidationError({"supplier": ["Pick the supplier who sold the goods."]})
    tc.supplier = supplier
    standard = Certification.objects.filter(pk=data["standard"]).first()
    if standard is None:
        raise ValidationError({"standard": ["Pick the standard the certificate is under."]})
    if not standard.needs_tc and standard.pk != tc.standard_id:
        raise ValidationError(
            {
                "standard": [
                    f'"{standard.name}" does not need Transaction Certificates: tick '
                    '"Needs Transaction Certificate" on it in Masters › Certifications first.'
                ]
            }
        )
    tc.standard = standard
    tc.body = None
    if body := data.get("body"):
        tc.body = CertificationBody.objects.filter(pk=body).first()
        if tc.body is None:
            raise ValidationError({"body": ["Pick one of the certification bodies."]})
    clash = (
        TC.objects.filter(company=company, supplier=supplier, number__iexact=tc.number)
        .exclude(pk=tc.pk)
        .first()
    )
    if clash:
        duplicates.refuse(
            "number",
            f"Certificate {clash.number} of {supplier.name} is already entered.",
            clash,
            KIND,
        )
    tc.notes = (data.get("notes") or "").strip()


def _bills(tc: TC, data: dict) -> list[PurchaseInvoice]:
    wanted = list(dict.fromkeys(data.get("invoices") or []))
    invoices = list(
        PurchaseInvoice.objects.filter(
            pk__in=wanted, company=tc.company, status=PurchaseInvoice.SUBMITTED
        )
    )
    if len(invoices) != len(wanted):
        raise ValidationError({"invoices": ["Pick submitted purchase bills only."]})
    for inv in invoices:
        if inv.supplier_id != tc.supplier_id:
            raise ValidationError(
                {"invoices": [f"Bill {inv.number} is not from {tc.supplier.name}."]}
            )
    if not invoices:
        raise ValidationError({"invoices": ["Add the bills the certificate covers."]})
    return invoices


def _lines(tc: TC, invoices, raw_lines) -> list[TransactionCertificateLine]:
    offered = {}
    for il, cover in _lines_of(invoices, tc.standard):
        offered[(il.pk, cover["batch"].pk if cover["batch"] else None)] = (il, cover)
    if not offered:
        raise ValidationError(
            {
                "invoices": [
                    f"These bills have no item ticked {tc.standard.name}: tick it in the "
                    "item's Certifications section first."
                ]
            }
        )
    lines, seen = [], set()
    for n, raw in enumerate(raw_lines, 1):
        key = (raw["invoice_line"], raw.get("batch") or None)
        found = offered.get(key)
        if found is None:
            raise ValidationError({"lines": [f"Line {n} is not on these bills."]})
        if key in seen:
            raise ValidationError({"lines": [f"Line {n} is listed twice."]})
        seen.add(key)
        il, cover = found
        qty = raw["qty"]
        where = il.item.name + (f" batch {cover['batch'].number}" if cover["batch"] else "")
        if qty <= 0:
            raise ValidationError({"lines": [f"{where}: give the qty on the certificate."]})
        if qty > cover["qty"]:
            billed = f"{_plain(cover['qty'])} {il.unit.short_name}"
            raise ValidationError({"lines": [f"{where}: only {billed} was billed."]})
        lines.append(
            TransactionCertificateLine(
                position=len(lines) + 1,
                invoice_line=il,
                item_id=il.item_id,
                unit_id=il.unit_id,
                batch=cover["batch"],
                billed_qty=cover["qty"],
                qty=qty,
            )
        )
    if not lines:
        raise ValidationError({"lines": ["Keep at least one batch the certificate covers."]})
    return lines


def _save(tc: TC, data: dict, user) -> None:
    _check_heading(tc, data)
    invoices = _bills(tc, data)
    lines = _lines(tc, invoices, data.get("lines") or [])
    if tc.pk is None:
        tc.created_by = user
    else:
        tc.updated_by = user
    tc.save()
    tc.invoices.set(invoices)
    tc.lines.all().delete()
    for ln in lines:
        ln.certificate = tc
    TransactionCertificateLine.objects.bulk_create(lines)


# Lists ---------------------------------------------------------------------------------

SEARCHES = {
    "number": ["number"],
    "date": [paging.date_search("tc_date")],
    "supplier": ["supplier__name"],
    "standard": ["standard__name"],
    "body": ["body__name"],
    "bills": ["invoices__number", "invoices__bill_no"],
    "items": ["lines__item__name", "lines__item__item_number"],
    "batches": ["lines__batch__number"],
}
SORTS = {
    "number": "number",
    "date": "tc_date",
    "supplier": "supplier__name",
    "standard": "standard__name",
    "body": "body__name",
}


class ListView(APIView):
    """GET one page of certificates (?invoice=ID for one bill's); POST a new one."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        rows = _rows(company)
        if (inv := request.query_params.get("invoice", "")).isdigit():
            rows = rows.filter(invoices=inv)
        many = any(request.query_params.get(k) for k in ("bills", "items", "batches"))
        return Response(
            paging.entry_page(
                rows,
                request.query_params,
                lambda shown: [certificate_out(tc, lines=False) for tc in shown],
                searches=SEARCHES,
                sorts=SORTS,
                then=("-tc_date", "-pk"),
                searched_many=many,
            )
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        serializer = CertificateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tc = TC(company=company)
        _save(tc, dict(serializer.validated_data), request.user)
        return Response(_fresh(tc), status=status.HTTP_201_CREATED)


class DetailView(APIView):
    """GET, PATCH (any time: nothing is posted) or DELETE one certificate."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(_fresh(_certificate(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, CREATE)
        tc = _certificate(request, pk, lock=True)
        serializer = CertificateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _save(tc, dict(serializer.validated_data), request.user)
        return Response(_fresh(tc))

    @tenant_atomic()
    def delete(self, request, pk: int):
        _check(request, CREATE)
        tc = _certificate(request, pk, lock=True)
        attachments.files_of(KIND, tc.pk).delete()
        tc.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


def needing(company):
    """Submitted bill lines of items ticked with a certification that needs a
    certificate, which no certificate covers yet."""
    covered = TransactionCertificateLine.objects.filter(invoice_line=OuterRef("pk"))
    return (
        PurchaseInvoiceLine.objects.filter(
            invoice__company=company,
            invoice__status=PurchaseInvoice.SUBMITTED,
            item__certifications__needs_tc=True,
        )
        .exclude(Exists(covered))
        .distinct()
    )


class SuppliersView(APIView):
    """GET ?search=1&q=&ids=: the company's suppliers, as the person types."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params.copy()
        params["search"] = "1"
        rows = Ledger.objects.filter(company=company, party_side="supplier", party__isnull=False)
        return Response(
            [
                {"id": s.pk, "name": s.name, "is_active": s.is_active}
                for s in picked_ledgers(rows, params).order_by("name")
            ]
        )


class BillsView(APIView):
    """GET ?supplier=&standard=&q=: the supplier's submitted bills with an item
    ticked with the standard (30 at most, newest first), the ones still waiting
    for a certificate marked."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        p = request.query_params
        if not (p.get("supplier", "").isdigit() and p.get("standard", "").isdigit()):
            return Response([])
        rows = (
            PurchaseInvoice.objects.filter(
                company=company,
                status=PurchaseInvoice.SUBMITTED,
                supplier_id=int(p["supplier"]),
                lines__item__certifications=int(p["standard"]),
            )
            .distinct()
            .prefetch_related("receipts")
        )
        for w in paging.words(p.get("q", "")):
            rows = rows.filter(Q(number__icontains=w) | Q(bill_no__icontains=w))
        waiting = set(needing(company).values_list("invoice_id", flat=True))
        return Response(
            [
                {
                    **_bill_out(inv),
                    "label": f"{inv.number} · {inv.bill_no} · {_dmy(inv.bill_date)}",
                    "waiting": inv.pk in waiting,
                }
                for inv in rows.order_by("-bill_date", "-pk")[:30]
            ]
        )


class LinesView(APIView):
    """GET ?standard=&invoices=1,2: the bills and the batches they cover, to
    fill "Batches Covered" (each at its full billed qty)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        p = request.query_params
        ids = [int(x) for x in p.get("invoices", "").split(",") if x.strip().isdigit()]
        raw = p.get("standard", "")
        standard = Certification.objects.filter(pk=int(raw)).first() if raw.isdigit() else None
        invoices = PurchaseInvoice.objects.filter(
            company=company, pk__in=ids, status=PurchaseInvoice.SUBMITTED
        ).prefetch_related("receipts")
        lines = _lines_of(invoices, standard) if standard else []
        return Response(
            {
                "bills": [_bill_out(inv) for inv in invoices.order_by("bill_date", "pk")],
                "lines": [_line_out(il, c["batch"], c["qty"]) for il, c in lines],
            }
        )


WAITING_SEARCHES = {
    "number": ["number"],
    "date": [paging.date_search("bill_date")],
    "supplier": ["supplier__name"],
    "bill_no": ["bill_no"],
    "items": ["lines__item__name", "lines__item__item_number"],
}
WAITING_SORTS = {
    "number": "number",
    "date": "bill_date",
    "supplier": "supplier__name",
    "bill_no": "bill_no",
    "days": "-bill_date",
}


def _waiting_rows(lines, shown) -> list[dict]:
    """Each bill with its certified items and batches still uncovered."""
    today = timezone.localdate()
    shown = list(shown)
    open_lines = (
        lines.filter(invoice__in=[inv.pk for inv in shown])
        .select_related("item", "receipt_line")
        .prefetch_related("receipt_line__putaways__batch", "item__certifications")
    )
    per_bill: dict[int, dict] = {}
    for il in open_lines:
        row = per_bill.setdefault(il.invoice_id, {"items": {}, "batches": {}, "certs": set()})
        row["items"][il.item_id] = il.item.name
        row["certs"].update(c.name for c in il.item.certifications.all() if c.needs_tc)
        for c in _covers(il):
            if c["batch"]:
                row["batches"][c["batch"].pk] = c["batch"].number
    out = []
    for inv in shown:
        row = per_bill.get(inv.pk, {"items": {}, "batches": {}, "certs": set()})
        out.append(
            {
                "id": inv.pk,
                "number": inv.number,
                "bill_no": inv.bill_no,
                "bill_date": inv.bill_date,
                "supplier": inv.supplier_id,
                "supplier_name": inv.supplier.name,
                "items": list(row["items"].values()),
                "certifications": sorted(row["certs"]),
                "batches": [{"id": k, "number": v} for k, v in row["batches"].items()],
                "days": (today - inv.bill_date).days if inv.bill_date else None,
            }
        )
    return out


class WaitingView(APIView):
    """GET one page of "Bills Waiting for TC", the oldest first."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        lines = needing(company)
        rows = PurchaseInvoice.objects.filter(pk__in=lines.values("invoice_id")).select_related(
            "supplier"
        )
        return Response(
            paging.entry_page(
                rows,
                request.query_params,
                lambda shown: _waiting_rows(lines, shown),
                searches=WAITING_SEARCHES,
                sorts=WAITING_SORTS,
                then=("bill_date", "pk"),
                searched_many=bool(request.query_params.get("items")),
            )
        )


def certificate_ref(ln: TransactionCertificateLine) -> dict:
    """One certificate as shown beside a batch."""
    tc = ln.certificate
    return {
        "id": tc.pk,
        "company": tc.company_id,
        "number": tc.number,
        "tc_date": tc.tc_date,
        "standard_name": tc.standard.name,
        "body_name": tc.body.name if tc.body_id else "",
        "supplier_name": tc.supplier.name,
        "qty": _plain(ln.qty),
        "unit_name": ln.unit.short_name,
        "invoice": ln.invoice_line.invoice_id,
        "invoice_number": ln.invoice_line.invoice.number,
    }


def by_batch(batch_ids, companies) -> dict[int, list[dict]]:
    """The certificates covering each of these batches, in these companies."""
    out: dict[int, list[dict]] = defaultdict(list)
    lines = (
        TransactionCertificateLine.objects.filter(
            batch_id__in=batch_ids, certificate__company__in=companies
        )
        .select_related(
            "certificate__standard",
            "certificate__body",
            "certificate__supplier",
            "unit",
            "invoice_line__invoice",
        )
        .order_by("certificate__tc_date", "certificate_id", "id")
    )
    for ln in lines:
        out[ln.batch_id].append(certificate_ref(ln))
    return out


def needing_items(item_ids) -> set[int]:
    """Those of these items ticked for a certification that needs a TC."""
    from core.models import Item

    return set(
        Item.objects.filter(pk__in=item_ids, certifications__needs_tc=True).values_list(
            "pk", flat=True
        )
    )


def tc_lines(batch_ids, companies=None) -> dict[int, str]:
    """The line printed under a batch on shop-floor prints (Sidharth, 2026-12-24,
    preview mockups/transaction-certificates/2): "TC <number> dt <date>" for
    each certificate, or "TC pending" when its item needs one and has none.
    Batches of items that need no certificate are left out. Batches are shared
    by the group, so a print looks in every company unless told otherwise."""
    from core.models import Company

    ids = {b for b in batch_ids if b}
    if not ids:
        return {}
    if companies is None:
        companies = Company.objects.all()
    items = dict(Batch.objects.filter(pk__in=ids).values_list("pk", "item_id"))
    needs = needing_items(set(items.values()))
    certs = by_batch(ids, companies)
    out = {}
    for b in ids:
        seen, texts = set(), []
        for c in certs.get(b, []):
            if c["id"] not in seen:
                seen.add(c["id"])
                texts.append(f"TC {c['number']} dt {c['tc_date'].strftime('%d-%m-%Y')}")
        if texts:
            out[b] = "; ".join(texts)
        elif items.get(b) in needs:
            out[b] = "TC pending"
    return out


def of_batch(user, batch) -> list[dict]:
    """The certificates that cover a batch, in the companies the person may see."""
    if not user.can(VIEW):
        return []
    return by_batch([batch.pk], visible_companies(user)).get(batch.pk, [])


class BatchView(APIView):
    """GET v1/batches/<id>/transaction-certificates/."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        batch = Batch.objects.filter(pk=pk).first()
        if batch is None:
            raise NotFound("No such batch.")
        return Response(of_batch(request.user, batch))


def _find(request, pk: int) -> attachments.Found:
    if not request.user.can(VIEW):
        raise attachments.NotFound("No such transaction certificate.")
    return attachments.Found(_certificate(request, pk), request.user.can(CREATE))


attachments.register(KIND, _find, "Transaction Certificate", entry=False)
