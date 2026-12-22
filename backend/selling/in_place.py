"""Goods Stay in Place (Sidharth, 2026-12-04, previews mockups/inter-company/1-3).

One company of the group sells stock to another whose branch shares the same
premises (Admin › Group Companies, core/group_companies.py), and nothing moves:

    Sales Order     "Goods Stay in Place" ticked; an Owner submits it. The
                    customer must be one of the group's companies with a
                    branch paired to the order's branch; no charges. Submit
                    picks the goods by the rule (earliest expiry first) on a
                    picked list nobody has to walk, and makes the DRAFT
                    Delivery Note (no transporter, no e-way bill), whose bins,
                    batches and bags a person checks and changes if need be.
    Delivery Note   its Submit takes the goods out of our books as for any
                    sale and makes the DRAFT Sales Invoice.
    Sales Invoice   an Owner submits it (the e-invoice is made as usual). With
                    it, in the buying company, and submitted (Sidharth chose
                    "Submit it automatically", 2026-12-04):
                    * a Purchase Order for what the invoice bills, at its rates;
                    * a Goods Receipt into the same bins of the paired branch
                      (a bin missing there is added with the same area, rack
                      and bin names), the same batches, and the same bag numbers
                      so the labels stay right;
                    * a Purchase Invoice whose bill number, date and total are
                      the invoice's, with its PDF attached.

Undo: cancelling the invoice cancels those three first; refused once the buying
company has used, moved or sold any of the goods (the goods receipt's own cancel
check) or settled the bill. They cannot be cancelled by themselves."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from core import group_companies, numbering
from core.models import Attachment, Package
from selling.models import (
    DeliveryNote,
    InPlaceTransfer,
    PickList,
    SalesInvoice,
    SalesOrder,
)

ZERO = Decimal("0")
OWNER_ONLY = 'Only an Owner can submit a "Goods Stay in Place" entry.'
# Set while an invoice's cancel takes its purchase entries with it.
_undoing: ContextVar[bool] = ContextVar("in_place_undoing", default=False)


@contextmanager
def _undo():
    token = _undoing.set(True)
    try:
        yield
    finally:
        _undoing.reset(token)


# The order --------------------------------------------------------------------------


def buyer_of(o) -> tuple:
    """The group company the order's customer is, and its branch at the order's
    branch, or a ValidationError saying what to set up."""
    other = group_companies.group_company_of(o.customer)
    if other is None:
        raise ValidationError(
            {
                "in_place": [
                    f"{o.customer.name} is not one of our group companies (found by GSTIN "
                    'under Admin › "Group Companies").'
                ]
            }
        )
    partner = group_companies.partner_branch(o.branch, other)
    if partner is None:
        raise ValidationError(
            {
                "in_place": [
                    f"{o.branch.name} has no partner branch of {other.name}. Pair them under "
                    'Admin › "Group Companies", "Shared Premises".'
                ]
            }
        )
    return other, partner


def order_problems(o: SalesOrder, has_charges: bool) -> None:
    """Checked when a Goods Stay in Place order is saved."""
    if o.bill_and_hold:
        raise ValidationError(
            {
                "in_place": [
                    "Bill and Hold items are kept for the customer, so their order cannot be "
                    '"Goods Stay in Place".'
                ]
            }
        )
    if has_charges:
        raise ValidationError({"charges": ["Goods that stay in place carry no charges."]})
    buyer_of(o)


def check_submit(o: SalesOrder, user) -> None:
    if not user.is_owner:
        raise PermissionDenied(OWNER_ONLY)
    buyer_of(o)


def go_ahead(o: SalesOrder, user) -> None:
    """Pick the whole order now by the rule and make the draft delivery note;
    refused when the branch does not have all of it free."""
    from selling import delivery, picking

    p = picking.make(o, user)
    picked: dict[int, Decimal] = {}
    if p is not None:
        for r in p.lines.all():
            picked[r.order_line_id] = picked.get(r.order_line_id, ZERO) + r.qty
    short = []
    for ln in o.lines.select_related("item", "unit"):
        if not ln.item.maintain_stock:
            continue
        want = picking.pending(ln) * picking.factor(ln)
        if picked.get(ln.pk, ZERO) < want:
            have = picked.get(ln.pk, ZERO) / picking.factor(ln)
            short.append(
                f"Line {ln.position}, {ln.item.name}: {have.normalize():f} of "
                f"{ln.qty.normalize():f} {ln.unit.short_name} is free at {o.branch.name}."
            )
    if short:
        raise ValidationError({"lines": short})
    p.status = PickList.PICKED
    p.notes = "Goods Stay in Place: picked by MyERP, nothing is sent."
    p.submitted_at, p.submitted_by = timezone.now(), user
    p.save()
    n = delivery.make(p, user)
    n.in_place = True
    n.transporter = None
    n.notes = p.notes
    # The draft invoice holds the note and submits it (2026-12-17).
    n.made_by_invoice = True
    n.save()
    from selling import invoices

    invoices.make(n, user)


# The delivery note and the invoice ------------------------------------------------


def after_note(n: DeliveryNote, user) -> None:
    """A Goods Stay in Place note's Submit: its draft invoice."""
    from selling import invoices

    if invoices.live_invoice(n) is None:
        invoices.make(n, user)


def is_in_place(inv: SalesInvoice) -> bool:
    return inv.delivery_notes.filter(in_place=True).exists()


def check_invoice(inv: SalesInvoice, user) -> None:
    """Before a Goods Stay in Place invoice is submitted."""
    if not user.is_owner:
        raise PermissionDenied(OWNER_ONLY)
    if inv.delivery_notes.filter(in_place=False).exists():
        raise ValidationError(
            {"detail": "Bill goods that stay in place on an invoice of their own."}
        )
    if inv.charges.exists():
        raise ValidationError({"detail": "Goods that stay in place carry no charges."})


def _setup(inv: SalesInvoice):
    """The buying company, its branch here and its supplier ledger for us."""
    first = inv.delivery_notes.first()
    other, partner = buyer_of(first.order)
    supplier = group_companies.ledger_of(group_companies.party_of(inv.company), other, "supplier")
    if supplier is None:
        raise ValidationError(
            {
                "detail": f"{other.name} has no supplier ledger for {inv.company.name}. Click "
                '"Make Missing Parties" under Admin › "Group Companies".'
            }
        )
    return other, partner, supplier


def after_invoice(inv: SalesInvoice, user) -> InPlaceTransfer:
    """The invoice was just submitted: make and submit the buying company's
    order, receipt and bill. Any refusal undoes the invoice too."""
    from buying import invoices as bills
    from buying import receipts
    from buying.models import (
        GoodsReceipt,
        GoodsReceiptLine,
        GoodsReceiptPutaway,
        PurchaseInvoice,
        PurchaseOrder,
        PurchaseOrderLine,
    )

    other, partner, supplier = _setup(inv)
    why = f"Goods Stay in Place: Sales Invoice {inv.number} of {inv.company.name}"
    day = inv.invoice_date
    lines = list(
        inv.lines.select_related("item", "unit", "note_line").prefetch_related(
            "note_line__bins__location", "note_line__bins__batch", "note_line__bins__package"
        )
    )

    o = PurchaseOrder.objects.create(
        company=other,
        supplier=supplier,
        branch=partner,
        order_date=day,
        expected_date=day,
        credit_term=inv.credit_term,
        bill_to=partner,
        supplier_ref=inv.number,
        notes=why,
        interstate=inv.interstate,
        taxable_total=inv.taxable_total,
        cgst_total=inv.cgst_total,
        sgst_total=inv.sgst_total,
        igst_total=inv.igst_total,
        round_off=inv.round_off,
        total=inv.total,
        created_by=user,
    )
    order_lines = {}
    for ln in lines:
        order_lines[ln.pk] = PurchaseOrderLine.objects.create(
            order=o,
            position=ln.position,
            item=ln.item,
            unit=ln.unit,
            qty=ln.qty,
            # Bought at what was billed: the rate after any Invoice Discount.
            rate=ln.rate
            if not ln.discount
            else (ln.taxable / ln.qty).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP),
            rate_source=f"Sales Invoice {inv.number}"[:80],
            taxable=ln.taxable,
            gst_rate=ln.gst_rate,
            cgst=ln.cgst,
            sgst=ln.sgst,
            igst=ln.igst,
            amount=ln.amount,
        )
    o.number = numbering.next_document_number(other, "purchase_order", day, partner)
    o.status = PurchaseOrder.ORDERED
    o.submitted_at, o.submitted_by = timezone.now(), user
    o.save()

    r = GoodsReceipt.objects.create(
        company=other,
        supplier=supplier,
        branch=partner,
        receipt_date=day,
        challan_no=inv.number,
        challan_date=day,
        notes=why,
        created_by=user,
    )
    r.orders.set([o])
    bags: list[tuple[GoodsReceiptPutaway, Package]] = []
    for ln in lines:
        rl = GoodsReceiptLine.objects.create(
            receipt=r,
            position=ln.position,
            order_line=order_lines[ln.pk],
            item=ln.item,
            unit=ln.unit,
            received_qty=ln.qty,
            accepted_qty=ln.qty,
        )
        factor = receipts._factor(ln.item, ln.unit_id)
        k = 0
        for b in ln.note_line.bins.all():
            if not b.qty:
                continue
            k += 1
            put = GoodsReceiptPutaway.objects.create(
                line=rl,
                position=k,
                location=group_companies.match_location(b.location, partner, create=True),
                batch=b.batch,
                qty=b.qty / factor,
            )
            if b.package_id:
                bags.append((put, b.package))
    _attach(inv, other, "goods_receipt", r.pk, user)
    receipts._submit(r, user)
    _same_bags(r, bags)

    pi = PurchaseInvoice.objects.create(
        company=other, supplier=supplier, branch=partner, created_by=user
    )
    data = {
        "supplier": supplier.pk,
        "branch": partner.pk,
        "credit_term": inv.credit_term_id,
        "bill_no": inv.number,
        "bill_date": day,
        "posting_date": day,
        "bill_total": inv.total,
        "notes": why,
        "lines": [
            {
                "receipt_line": rl.pk,
                "qty": rl.accepted_qty,
                "rate": ol.rate,
                "gst_rate": ol.gst_rate,
            }
            for rl in r.lines.select_related("order_line")
            for ol in [rl.order_line]
        ],
        "charges": [],
    }
    bills._save(pi, data)
    _attach(inv, other, "purchase_invoice", pi.pk, user)
    bills._submit(pi, user)
    return InPlaceTransfer.objects.create(
        invoice=inv, company=other, purchase_order=o, goods_receipt=r, purchase_invoice=pi
    )


def _attach(inv: SalesInvoice, company, record_type: str, record_id: int, user) -> None:
    """The invoice's PDF on the buying company's entry, as the supplier's bill."""
    from selling.invoices import invoice_pdf

    data = invoice_pdf(inv, ["Original for Recipient"])
    Attachment.objects.create(
        company=company,
        record_type=record_type,
        record_id=record_id,
        kind="invoice",
        filename=f"{inv.number.replace('/', '-')}.pdf",
        content_type="application/pdf",
        size=len(data),
        data=data,
        added_by=user,
        source=inv.company.name[:30],
    )


def _same_bags(r, bags) -> None:
    """The bags the note sent keep their numbers in the buying company, so their
    labels stay right and a bag is traced by one number wherever it goes
    (Sidharth, 2026-12-05); each is now that company's, in the same bin."""
    from buying.receipts import KIND

    made = []
    for n, (put, k) in enumerate(bags, start=1):
        made.append(
            Package(
                company=r.company,
                seq=k.seq,
                number=k.number,
                kind=k.kind,
                item=k.item,
                batch=put.batch,
                location=put.location,
                qty=k.qty,
                left_qty=k.qty,
                voucher_type=KIND,
                voucher_id=r.pk,
                voucher_number=r.number,
                position=n,
                of_count=len(bags),
            )
        )
    Package.objects.bulk_create(made)


# Cancel ---------------------------------------------------------------------------


def undo(inv: SalesInvoice, user, reason: str) -> None:
    """The invoice is being cancelled: its bill, receipt and order in the buying
    company go first."""
    from buying import invoices as bills
    from buying import receipts
    from buying.models import GoodsReceipt, PurchaseInvoice, PurchaseOrder

    t = InPlaceTransfer.objects.filter(invoice=inv).first()
    if t is None:
        return
    why = f"Sales Invoice {inv.number} of {inv.company.name} cancelled: {reason}"
    with _undo():
        pi = PurchaseInvoice.objects.select_for_update().get(pk=t.purchase_invoice_id)
        if pi.status != PurchaseInvoice.CANCELLED:
            try:
                bills._cancel(pi, user, why)
            except ValidationError as exc:
                raise ValidationError(
                    {
                        "detail": f"{t.company.name}'s bill {pi.number} cannot be cancelled: "
                        f"{_said(exc)}"
                    }
                ) from exc
        r = GoodsReceipt.objects.select_for_update().get(pk=t.goods_receipt_id)
        if r.status != GoodsReceipt.CANCELLED:
            try:
                receipts._cancel(r, user, why)
            except ValidationError as exc:
                raise ValidationError(
                    {
                        "detail": f"{t.company.name} has used, moved or sold some of these goods "
                        f"(Goods Receipt {r.number}), so this invoice cannot be cancelled. "
                        f"{_said(exc)}"
                    }
                ) from exc
        o = PurchaseOrder.objects.select_for_update().get(pk=t.purchase_order_id)
        o.status = PurchaseOrder.CANCELLED
        o.cancel_reason = why[:200]
        o.save(update_fields=["status", "cancel_reason"])
        for ln in o.lines.all():
            if ln.received_qty:
                ln.received_qty = ZERO
                ln.save(update_fields=["received_qty"])


def _said(exc: ValidationError) -> str:
    from selling.bill_and_hold import _said as said

    return said(exc)


def guard(kind: str, record) -> None:
    """Called by the buying company's own Cancel: entries made by a Goods Stay
    in Place invoice go back only with it."""
    if _undoing.get():
        return
    field = {
        "purchase_order": "purchase_order",
        "goods_receipt": "goods_receipt",
        "purchase_invoice": "purchase_invoice",
    }[kind]
    t = InPlaceTransfer.objects.filter(**{field: record}).select_related("invoice").first()
    if t is not None:
        raise ValidationError(
            {
                "detail": f"Made by Sales Invoice {t.invoice.number} of {t.invoice.company.name} "
                "(Goods Stay in Place): it is cancelled only by cancelling that invoice."
            }
        )


def made_by(kind: str, record) -> dict | None:
    """For the buying company's screens: the invoice that made this entry."""
    field = {
        "purchase_order": "purchase_order",
        "goods_receipt": "goods_receipt",
        "purchase_invoice": "purchase_invoice",
    }[kind]
    t = InPlaceTransfer.objects.filter(**{field: record}).select_related("invoice__company").first()
    if t is None:
        return None
    return {
        "invoice": t.invoice_id,
        "invoice_number": t.invoice.number,
        "company": t.invoice.company_id,
        "company_name": t.invoice.company.name,
    }


def made(inv: SalesInvoice) -> dict | None:
    """For the invoice's screen: what it made in the buying company."""
    t = (
        InPlaceTransfer.objects.filter(invoice=inv)
        .select_related("company", "purchase_order", "goods_receipt", "purchase_invoice")
        .first()
    )
    if t is None:
        return None
    return {
        "company": t.company_id,
        "company_name": t.company.name,
        "purchase_order": t.purchase_order_id,
        "purchase_order_number": t.purchase_order.number,
        "goods_receipt": t.goods_receipt_id,
        "goods_receipt_number": t.goods_receipt.number,
        "purchase_invoice": t.purchase_invoice_id,
        "purchase_invoice_number": t.purchase_invoice.number,
        "cancelled": t.purchase_invoice.status == "cancelled",
    }
