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

from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _branch_address
from core import gst_portal
from core.api import Signed
from core.models import Attachment
from selling.invoices import (
    MODE_CODES,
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


def _keep_pdf(
    inv: SalesInvoice, kind: str, filename: str, data: bytes, replace: bool = True
) -> None:
    """Keeps a portal PDF. A fetch replaces the newest copy; a change on the
    portal (new vehicle, more days) adds a copy, so the earlier ones stay."""
    if replace:
        newest = (
            Attachment.objects.filter(
                record_type=KIND, record_id=inv.pk, kind=kind, source=gst_portal.PROVIDER
            )
            .order_by("-id")
            .first()
        )
        if newest:
            newest.delete()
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


def _pdfs(inv: SalesInvoice, login, einvoice: bool = True, changed: bool = False) -> str:
    """Fetches the e-way bill and e-invoice PDFs; what could not be had, as a note.
    `changed`: the e-way bill was changed on the portal, so its new PDF is added."""
    missed = []
    if inv.eway_bill_no:
        try:
            pdf = gst_portal.eway_pdf(login, inv.eway_bill_no)
            name = f"EWB-{inv.eway_bill_no}.pdf"
            if changed:
                name = f"EWB-{inv.eway_bill_no}-{timezone.localtime():%Y%m%d-%H%M}.pdf"
            _keep_pdf(inv, "eway", name, pdf, replace=not changed)
        except gst_portal.PortalError as exc:
            log.info("No e-way bill PDF for %s: %s", inv.number, exc)
            missed.append("e-way bill")
    if einvoice and inv.irn and inv.signed_invoice and inv.signed_qr:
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


# Changing and cancelling on the portal (PR 2) ----------------------------------


def _live_eway(inv: SalesInvoice) -> None:
    if not inv.eway_bill_no:
        raise ValidationError({"detail": "This invoice has no e-way bill."})
    if inv.eway_cancelled_at:
        raise ValidationError({"detail": "This e-way bill is cancelled."})


def _text(request, key: str, label: str, size: int) -> str:
    value = str(request.data.get(key) or "").strip()
    if not value:
        raise ValidationError({key: [f"Give the {label}."]})
    return value[:size]


def _lr(inv: SalesInvoice) -> dict:
    out = {}
    if inv.lr_no:
        out["transDocNo"] = inv.lr_no[:15]
    if inv.lr_date:
        out["transDocDate"] = inv.lr_date.strftime("%d/%m/%Y")
    return out


class InvoicePortalVehicleView(APIView):
    """POST {vehicle, reason_code, remark, from_place, transporter}: sends what
    "Update Shipment" saved to the e-way bill: with `vehicle`, the vehicle and LR
    as its new Part B; with `transporter`, the transporter's GSTIN as its
    Transporter ID (Sidharth, 2026-12-01). Part B goes first: once a transporter
    is assigned, only that transporter may change Part B. One new PDF after."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        inv = _submitted(request, pk)
        _live_eway(inv)
        send_vehicle = bool(request.data.get("vehicle", True))
        send_transporter = bool(request.data.get("transporter", False))
        if not send_vehicle and not send_transporter:
            raise ValidationError({"detail": "Nothing to send."})
        body = None
        if send_vehicle:
            reason = str(request.data.get("reason_code") or "")
            if reason not in gst_portal.VEHICLE_REASONS:
                raise ValidationError({"reason_code": ["Pick the reason."]})
            if inv.mode == "road" and not inv.vehicle_no:
                raise ValidationError({"detail": "Give the vehicle number first."})
            if inv.mode != "road" and not inv.lr_no:
                raise ValidationError({"detail": "Give the LR / docket number first."})
            body = {
                "fromPlace": _text(request, "from_place", "place the goods are at", 50),
                "fromState": int(inv.branch.state_code or "0"),
                "reasonCode": reason,
                "reasonRem": _text(request, "remark", "remark", 50),
                "transMode": MODE_CODES.get(inv.mode, "1"),
                **_lr(inv),
            }
            if inv.vehicle_no:
                body["vehicleNo"] = inv.vehicle_no
                body["vehicleType"] = "R"
        transporter_id = ""
        if send_transporter:
            transporter_id = (inv.transporter.gstin if inv.transporter else "").strip().upper()
            if not transporter_id:
                raise ValidationError(
                    {
                        "detail": "The e-way bill needs the transporter's GSTIN or Transporter ID; "
                        "add it to the transporter first."
                    }
                )
        login = _login(inv)
        gst_portal.for_record(inv.number)
        try:
            if body is not None:
                _take(inv, gst_portal.update_vehicle(login, inv.eway_bill_no, body))
            if transporter_id:
                gst_portal.update_transporter(login, inv.eway_bill_no, transporter_id)
        except gst_portal.PortalError as exc:
            inv.save()  # a Part B already sent stays recorded
            return Response({"detail": str(exc)}, status=400)
        inv.save()
        note = _pdfs(inv, login, einvoice=False, changed=True)
        return Response({**_fresh(inv), "portal_note": note})


class InvoicePortalExtendView(APIView):
    """POST {reason_code, remark, from_place, from_pincode, remaining_km, in_transit}:
    more days for the e-way bill (the portal allows it 8 hours either side of
    its expiry). The state comes from the PIN code."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        from tenancy.models import PinCode

        inv = _submitted(request, pk)
        _live_eway(inv)
        try:
            reason = int(request.data.get("reason_code") or 0)
        except (TypeError, ValueError):
            reason = 0
        if reason not in gst_portal.EXTEND_REASONS:
            raise ValidationError({"reason_code": ["Pick the reason."]})
        pin = str(request.data.get("from_pincode") or "").strip()
        place = PinCode.objects.filter(pin=pin).select_related("state").first()
        if place is None or place.state is None:
            raise ValidationError(
                {"from_pincode": ["Give the 6-digit PIN code where the goods are."]}
            )
        try:
            remaining = int(request.data.get("remaining_km") or 0)
        except (TypeError, ValueError):
            remaining = 0
        if remaining <= 0:
            raise ValidationError({"remaining_km": ["Give the distance still to go, in km."]})
        in_transit = bool(request.data.get("in_transit"))
        from_place = _text(request, "from_place", "place the goods are at", 50)
        body = {
            "fromPlace": from_place,
            "fromState": int(place.state.code),
            "fromPincode": int(pin),
            "remainingDistance": remaining,
            "transMode": "5" if in_transit else MODE_CODES.get(inv.mode, "1"),
            "extnRsnCode": reason,
            "extnRemarks": _text(request, "remark", "remark", 50),
            "consignmentStatus": "T" if in_transit else "M",
            **_lr(inv),
        }
        if in_transit:
            body.update(
                {
                    "transitType": "W",
                    "addressLine1": from_place,
                    "addressLine2": place.city or from_place,
                    "addressLine3": place.state.name,
                }
            )
        elif inv.vehicle_no:
            body["vehicleNo"] = inv.vehicle_no
        login = _login(inv)
        gst_portal.for_record(inv.number)
        try:
            facts = gst_portal.extend_eway(login, inv.eway_bill_no, body)
        except gst_portal.PortalError as exc:
            return Response({"detail": str(exc)}, status=400)
        _take(inv, facts)
        inv.save()
        note = _pdfs(inv, login, einvoice=False, changed=True)
        return Response({**_fresh(inv), "portal_note": note})


class InvoicePortalCancelView(APIView):
    """POST {what: "eway" | "einvoice", reason_code, remark}: cancels the e-way
    bill or the e-invoice on the portal (within 24 hours of making it; the
    e-way bill first). The invoice itself stays until "Cancel Invoice"."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        inv = _submitted(request, pk)
        what = request.data.get("what")
        remark = _text(request, "remark", "remark", 100)
        reason = str(request.data.get("reason_code") or "")
        login = _login(inv)
        gst_portal.for_record(inv.number)
        try:
            if what == "eway":
                _live_eway(inv)
                if not reason.isdigit() or int(reason) not in gst_portal.EWAY_CANCEL_REASONS:
                    raise ValidationError({"reason_code": ["Pick the reason."]})
                inv.eway_cancelled_at = gst_portal.cancel_eway(
                    login, inv.eway_bill_no, int(reason), remark
                )
            elif what == "einvoice":
                if not inv.irn or inv.irn_cancelled_at:
                    raise ValidationError({"detail": "This invoice has no live e-invoice."})
                if reason not in gst_portal.EINVOICE_CANCEL_REASONS:
                    raise ValidationError({"reason_code": ["Pick the reason."]})
                inv.irn_cancelled_at = gst_portal.cancel_einvoice(login, inv.irn, reason, remark)
            else:
                raise ValidationError({"detail": "Say what to cancel."})
        except gst_portal.PortalError as exc:
            return Response({"detail": str(exc)}, status=400)
        inv.save()
        return Response({**_fresh(inv), "portal_note": ""})
