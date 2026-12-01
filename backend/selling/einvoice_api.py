"""The Sales Invoice's e-invoice and e-way bill through the GST portal's API
(Sidharth, 2026-12-01, preview mockups/eway-einvoice-api/1), by our GSP
(core/gst_portal.py).

* "Make e-Invoice and e-Way Bill" (or "Make e-Invoice Only") sends the
  invoice's e-invoice JSON, the transport going in with it, and keeps what the
  portal gives back: IRN, acknowledgement, signed invoice and QR, e-way bill
  number and validity.
* "Fetch from Portal" reads back an e-invoice or e-way bill made on the portal
  itself (the e-invoice by invoice number and date, which the portal allows
  for about 2 days; the e-way bill by its number at any time) and, once made,
  refreshes the e-way bill's validity and its PDF.

Both keep the portal's e-invoice and e-way bill PDFs with the invoice as
attachments added by "GST Portal", one of each, replaced on each fetch. A
PDF that cannot be had is not an error: the numbers are kept and the screen
says to fetch again. The JSON download and "Enter Portal Numbers" stay for
when the portal or the GSP is down.
"""

from __future__ import annotations

import logging

from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _branch_address
from core import gst_portal
from core.api import Signed
from core.models import Attachment
from selling.invoices import (
    _check,
    _fresh,
    _invoice,
    einvoice_json,
    einvoice_party,
    eway_with_einvoice,
)
from selling.models import SalesInvoice
from tenancy.context import tenant_atomic

log = logging.getLogger(__name__)

KIND = "sales_invoice"
FIELDS = (
    "irn",
    "ack_no",
    "ack_date",
    "signed_invoice",
    "signed_qr",
    "eway_bill_no",
    "eway_bill_date",
    "eway_valid_until",
)


def seller_gstin(inv: SalesInvoice) -> str:
    return _branch_address(inv.bill_from or inv.branch)["gstin"]


def _login(inv: SalesInvoice):
    gstin = seller_gstin(inv)
    if not gstin:
        raise ValidationError({"detail": "The billing branch has no GSTIN."})
    try:
        return gst_portal.login_for(gstin)
    except gst_portal.PortalError as exc:
        raise ValidationError({"detail": str(exc)}) from exc


def _take(inv: SalesInvoice, facts: dict) -> None:
    """Keeps what the portal gave; a blank answer never wipes a kept value."""
    for field in FIELDS:
        value = facts.get(field)
        if value:
            setattr(inv, field, value)


def _keep_pdf(inv: SalesInvoice, kind: str, filename: str, data: bytes) -> None:
    Attachment.objects.filter(
        record_type=KIND, record_id=inv.pk, kind=kind, source=gst_portal.PROVIDER
    ).delete()
    Attachment.objects.create(
        company_id=inv.company_id,
        record_type=KIND,
        record_id=inv.pk,
        kind=kind,
        filename=filename,
        content_type="application/pdf",
        size=len(data),
        data=data,
        source=gst_portal.PROVIDER,
    )


def _pdfs(inv: SalesInvoice, login) -> str:
    """Fetches the e-way bill and e-invoice PDFs; what could not be had, as a note."""
    missed = []
    if inv.eway_bill_no:
        try:
            pdf = gst_portal.eway_pdf(login, inv.eway_bill_no)
            _keep_pdf(inv, "eway", f"EWB-{inv.eway_bill_no}.pdf", pdf)
        except gst_portal.PortalError as exc:
            log.info("No e-way bill PDF for %s: %s", inv.number, exc)
            missed.append("e-way bill")
    if inv.irn and inv.signed_invoice and inv.signed_qr:
        try:
            pdf = gst_portal.einvoice_pdf(login, inv.irn, inv.signed_invoice, inv.signed_qr)
            _keep_pdf(inv, "einvoice", f"e-Invoice-{inv.number.replace('/', '-')}.pdf", pdf)
        except gst_portal.PortalError as exc:
            log.info("No e-invoice PDF for %s: %s", inv.number, exc)
            missed.append("e-invoice")
    if not missed:
        return ""
    return (
        f"The {' and '.join(missed)} PDF could not be had just now; "
        'press "Refresh from Portal" in a little while.'
    )


def _submitted(request, pk: int) -> SalesInvoice:
    _check(request, "submit")
    inv = _invoice(request, pk, lock=True)
    if inv.status != SalesInvoice.SUBMITTED:
        raise ValidationError({"detail": "Submit the invoice first."})
    return inv


class InvoicePortalMakeView(APIView):
    """POST {with_eway: bool}: makes the e-invoice (and the e-way bill) on the portal."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        inv = _submitted(request, pk)
        if not einvoice_party(inv.customer.party):
            raise ValidationError(
                {
                    "detail": f"{inv.customer.name} is not a registered business, so this "
                    "invoice needs no e-invoice."
                }
            )
        if inv.irn:
            raise ValidationError(
                {"detail": 'The e-invoice is made already; "Refresh from Portal" reads it again.'}
            )
        login = _login(inv)
        doc = einvoice_json(inv)[0]
        with_eway = bool(request.data.get("with_eway", True))
        if not with_eway:
            doc.pop("EwbDtls", None)
        elif eway_with_einvoice(inv) and "EwbDtls" not in doc:
            raise ValidationError(
                {
                    "detail": "The e-way bill needs the transporter or the vehicle number. "
                    'Add them with "Update Shipment" first, or make the e-invoice only.'
                }
            )
        gst_portal.for_record(inv.number)
        try:
            facts = gst_portal.make_einvoice(login, doc)
        except gst_portal.PortalError as exc:
            # Answered, not raised, so the counted calls are kept.
            return Response({"detail": str(exc)}, status=400)
        _take(inv, facts)
        inv.save()
        note = _pdfs(inv, login)
        return Response({**_fresh(inv), "portal_note": note})


class InvoicePortalFetchView(APIView):
    """POST: reads the invoice's e-invoice and e-way bill back from the portal."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        inv = _submitted(request, pk)
        login = _login(inv)
        gst_portal.for_record(inv.number)
        refused = ""
        try:
            if not inv.irn and einvoice_party(inv.customer.party):
                try:
                    _take(inv, gst_portal.einvoice_by_document(login, inv.number, inv.invoice_date))
                except gst_portal.PortalError as exc:
                    refused = str(exc)
            elif inv.irn and not inv.signed_invoice:
                try:
                    _take(inv, gst_portal.einvoice_by_irn(login, inv.irn))
                except gst_portal.PortalError:
                    pass  # older than 2 days: the numbers typed in stay
            if inv.irn and not inv.eway_bill_no and eway_with_einvoice(inv):
                try:
                    _take(inv, gst_portal.eway_by_irn(login, inv.irn))
                except gst_portal.PortalError:
                    pass  # made without an e-way bill
            if inv.eway_bill_no:
                _take(inv, gst_portal.eway_bill(login, inv.eway_bill_no))
        except gst_portal.PortalError as exc:
            return Response({"detail": str(exc)}, status=400)
        if not inv.irn and not inv.eway_bill_no:
            return Response(
                {
                    "detail": refused
                    or "The portal has nothing for this invoice yet. Type the "
                    'e-way bill number with "Enter Portal Numbers" to fetch it.'
                },
                status=400,
            )
        inv.save()
        note = _pdfs(inv, login)
        return Response({**_fresh(inv), "portal_note": note})
