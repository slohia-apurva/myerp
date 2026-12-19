"""The e-way bill for job-work goods (Sidharth, 2026-12-19, preview
mockups/job-work-eway/1).

We pack a customer's own tea: the item is a Service that keeps stock, with its
SAC as the HSN/SAC Code and the goods code as "Delivery HSN". The invoice and
e-invoice carry the SAC and our charge; the portal makes no e-way bill for a
service, so the goods get an e-way bill of their own under their goods code.
They travel with the Delivery Challan (the delivery note the invoice's Submit
made), which shows the Delivery HSN with no tax.

* The e-way bill: Outward, HSN from "Delivery HSN", goods named by the item's
  "Delivery Description" (blank: its name), with the sub-type picked while
  making the invoice, blank to start and needed for Submit, fixed after it
  (Sidharth, 2026-12-19, preview mockups/job-work-eway/2 v2): "Supply" on the
  Tax Invoice (the invoice's number and date; what his team does on the portal
  today), or "Job Work" / "Others" (described "Job Work Returns") on the
  Delivery Challan (the challan's number and date). The portal's code table
  lists "Job Work Returns" itself only under Inward.
* "Tax Invoice" prints with the delivery challan after it (selling/invoices.py).
* Value: our charge only (decided 2026-12-19): the invoice lines' taxable
  value with their GST, as on the invoice.
* "Download e-Way Bill JSON" gives the e-way bill portal's bulk upload file;
  "Make e-Way Bill" sends the same through the Sandbox connection. The number
  is kept on the invoice like any e-way bill, so Part B, Extend, Cancel and
  the status report work as for goods.
"""

from __future__ import annotations

import json
from decimal import Decimal

from django.http import HttpResponse
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _branch_address
from core.api import Signed
from core.models import Item
from selling.models import SalesInvoice
from tenancy.context import tenant_atomic

# The portal's codes (docs.ewaybillgst.gov.in master codes).
SUPPLY_TYPE = "O"  # Outward
# key: (sub-type code, its description, document type, label, document label)
SUB_TYPES = {
    "supply": (1, "", "INV", "Supply", "Tax Invoice"),
    "job_work": (4, "", "CHL", "Job Work", "Delivery Challan"),
    "others": (8, "Job Work Returns", "CHL", "Others (Job Work Returns)", "Delivery Challan"),
}


def _sub_type(inv: SalesInvoice) -> tuple | None:
    return SUB_TYPES.get(inv.eway_sub_type)


def goods_name(item: Item) -> str:
    """The goods' name on the challan and e-way bill: the Delivery Description,
    else the item name."""
    return (item.delivery_description or "").strip() or item.name


def missing(inv: SalesInvoice) -> str:
    """Why Submit must wait: a job work invoice needs its e-way bill sub-type."""
    if needed(inv) and inv.eway_sub_type not in SUB_TYPES:
        return (
            'Pick the "e-Way Bill Sub-type" in "Job Work Goods and e-Way Bill": this '
            "invoice has job work items (service with stock)."
        )
    return ""


def is_job_work(item: Item) -> bool:
    """A job-work item: a service that keeps stock and has a goods code."""
    return item.item_type == Item.SERVICE and item.maintain_stock and bool(item.delivery_hsn)


def lines(inv: SalesInvoice) -> list:
    return [
        ln
        for ln in inv.lines.select_related("item", "unit").order_by("position", "pk")
        if is_job_work(ln.item) and ln.qty
    ]


def needed(inv: SalesInvoice) -> bool:
    """Whether the goods need an e-way bill of their own: job work only, no
    goods line (goods get theirs with the e-invoice)."""
    from selling.invoices import eway_with_einvoice

    return not eway_with_einvoice(inv) and bool(lines(inv))


def _challan(inv: SalesInvoice):
    from selling.invoices import notes_of

    notes = [n for n in notes_of(inv) if n.status != "cancelled"]
    if not notes:
        raise ValidationError({"detail": "This invoice has no delivery challan yet."})
    if len(notes) > 1:
        raise ValidationError(
            {
                "detail": f"This invoice went on {len(notes)} delivery challans "
                f"({', '.join(n.number for n in notes)}); an e-way bill names one. "
                'Pick "Supply" to make it on the Tax Invoice.'
            }
        )
    return notes[0]


def _money(value) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01")))


def _lines_out(rows) -> list[dict]:
    from selling.invoices import _plain

    return [
        {
            "position": ln.position,
            "item": ln.item_id,
            "item_name": goods_name(ln.item),
            "item_number": ln.item.item_number,
            "hsn": ln.item.delivery_hsn,
            "qty": _plain(ln.qty),
            "unit_name": ln.unit.short_name or ln.unit.name,
            "value": str(ln.taxable),
        }
        for ln in rows
    ]


def out(inv: SalesInvoice) -> dict | None:
    """The invoice's "Goods Sent on Delivery Challan" box, or None."""
    from selling.invoices import notes_of

    rows = lines(inv)
    if not rows:
        return None
    notes = notes_of(inv)
    picked = _sub_type(inv)
    return {
        "needed": needed(inv),
        "sub_type": inv.eway_sub_type if inv.eway_sub_type in SUB_TYPES else "",
        "sub_type_label": picked[3] if picked else "",
        "doc_type": picked[4] if picked else "",
        "sub_types": [
            {"value": k, "label": f"{v[3]} · on the {v[4]}"} for k, v in SUB_TYPES.items()
        ],
        "challans": [{"id": n.pk, "number": n.number, "status": n.status} for n in notes],
        "lines": _lines_out(rows),
        "total": str(sum((ln.taxable for ln in rows), Decimal("0"))),
    }


def _pin(value) -> int:
    from selling.invoices import _pin as pin

    return pin(value) or 0


def _state(code) -> int:
    return int(code) if str(code or "").isdigit() else 0


def _rate(ln, part: str, interstate: bool) -> float:
    """The line's GST rate under one head: all of it as IGST, half each as
    CGST and SGST."""
    if part == "igst":
        return float(ln.gst_rate) if interstate else 0
    return 0 if interstate else float(ln.gst_rate / 2)


def data(inv: SalesInvoice) -> dict:
    """The e-way bill in the portal's API names (as Sandbox takes it)."""
    from selling.invoices import MODE_CODES, _address_lines

    if not needed(inv):
        raise ValidationError(
            {"detail": "Only a job work invoice gets an e-way bill of its own here."}
        )
    rows = lines(inv)
    if not (picked := _sub_type(inv)):
        raise ValidationError({"eway_sub_type": ['Pick the "e-Way Bill Sub-type" first.']})
    code, desc, doc_type, _label, _doc = picked
    if doc_type == "CHL":
        note = _challan(inv)
        doc_no, doc_date = note.number, note.note_date
    else:
        doc_no, doc_date = inv.number, inv.invoice_date
    party = inv.customer.party
    seller = _branch_address(inv.bill_from or inv.branch)
    despatch = _branch_address(inv.branch)
    bill = inv.bill_address or {}
    ship = inv.ship_address or bill
    ship_apart = bool(inv.ship_address) and ship.get("label") != bill.get("label")
    despatch_apart = inv.branch_id != (inv.bill_from_id or inv.branch_id)
    kind = {(False, False): 1, (True, False): 2, (False, True): 3, (True, True): 4}[
        (ship_apart, despatch_apart)
    ]
    from_1, from_2 = _address_lines(despatch.get("address", ""))
    to_1, to_2 = _address_lines(ship.get("address", ""))
    total = sum((ln.taxable for ln in rows), Decimal("0"))
    cgst = sum((ln.cgst for ln in rows), Decimal("0"))
    sgst = sum((ln.sgst for ln in rows), Decimal("0"))
    igst = sum((ln.igst for ln in rows), Decimal("0"))
    body = {
        "supplyType": SUPPLY_TYPE,
        "subSupplyType": code,
        "subSupplyDesc": desc,
        "docType": doc_type,
        "docNo": doc_no,
        "docDate": doc_date.strftime("%d/%m/%Y"),
        "transactionType": kind,
        "fromGstin": seller["gstin"],
        "fromTrdName": inv.company.name[:100],
        "fromAddr1": from_1,
        "fromAddr2": from_2,
        "fromPlace": (despatch.get("city") or "-")[:50],
        "fromPincode": _pin(despatch.get("pincode")),
        "fromStateCode": _state(seller.get("state_code")),
        "actFromStateCode": _state(despatch.get("state_code")),
        "toGstin": bill.get("gstin") or (party.gstin if party else "") or "URP",
        "toTrdName": inv.customer.name[:100],
        "toAddr1": to_1,
        "toAddr2": to_2,
        "toPlace": (ship.get("city") or "-")[:50],
        "toPincode": _pin(ship.get("pincode")),
        "toStateCode": _state(inv.place_of_supply or bill.get("state_code")),
        "actToStateCode": _state(ship.get("state_code")),
        "totalValue": _money(total),
        "cgstValue": _money(cgst),
        "sgstValue": _money(sgst),
        "igstValue": _money(igst),
        "cessValue": 0,
        "cessNonAdvolValue": 0,
        "otherValue": 0,
        "totInvValue": _money(total + cgst + sgst + igst),
        "transDistance": inv.distance_km or 0,
        "transporterId": inv.transporter.gstin if inv.transporter else "",
        "transporterName": inv.transporter.name[:100] if inv.transporter else "",
        "transDocNo": (inv.lr_no or "")[:15],
        "transDocDate": inv.lr_date.strftime("%d/%m/%Y") if inv.lr_date else "",
        "transMode": MODE_CODES.get(inv.mode, "1") if inv.vehicle_no else "",
        "vehicleNo": inv.vehicle_no or "",
        "vehicleType": "R" if inv.vehicle_no else "",
        "mainHsnCode": rows[0].item.delivery_hsn,
        "itemList": [
            {
                "itemNo": k,
                "productName": goods_name(ln.item)[:100],
                "productDesc": goods_name(ln.item)[:100],
                "hsnCode": ln.item.delivery_hsn,
                "quantity": float(ln.qty),
                "qtyUnit": ln.unit.gst_code or "OTH",
                "taxableAmount": _money(ln.taxable),
                "cgstRate": _rate(ln, "cgst", inv.interstate),
                "sgstRate": _rate(ln, "sgst", inv.interstate),
                "igstRate": _rate(ln, "igst", inv.interstate),
                "cessRate": 0,
                "cessNonadvol": 0,
            }
            for k, ln in enumerate(rows, start=1)
        ],
    }
    return body


# The bulk upload file names a few keys apart from the API.
FILE_KEYS = {
    "transactionType": "transType",
    "actFromStateCode": "actualFromStateCode",
    "actToStateCode": "actualToStateCode",
    "otherValue": "OthValue",
    "cessNonAdvolValue": "TotNonAdvolVal",
}


def bulk_file(inv: SalesInvoice) -> dict:
    """The e-way bill portal's bulk upload file (Generate Bulk), one bill."""
    body = data(inv)
    bill = {"userGstin": body["fromGstin"]}
    for key, value in body.items():
        bill[FILE_KEYS.get(key, key)] = value
    for row in bill["itemList"]:
        row["cessNonAdvol"] = row.pop("cessNonadvol")
    return {"version": "1.0.0621", "billLists": [bill]}


def _submitted_invoice(request, pk: int, action: str, lock: bool = False) -> SalesInvoice:
    from selling.invoices import _check, _invoice

    _check(request, action)
    inv = _invoice(request, pk, lock=lock)
    if inv.status != SalesInvoice.SUBMITTED:
        raise ValidationError({"detail": "Submit the invoice first."})
    return inv


class EwayFileView(APIView):
    """GET: the job work e-way bill as the portal's bulk upload JSON."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        inv = _submitted_invoice(request, pk, "view")
        body = json.dumps(bulk_file(inv), indent=2, ensure_ascii=False)
        response = HttpResponse(body, content_type="application/json")
        name = f"e-way-bill-{inv.number.replace('/', '-')}.json"
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response


class EwayMakeView(APIView):
    """POST: makes the job work e-way bill on the portal (Sandbox)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        from core import gst_portal
        from selling.einvoice_api import _login, _pdfs, _take
        from selling.invoices import _fresh

        inv = _submitted_invoice(request, pk, "submit", lock=True)
        if inv.eway_bill_no and not inv.eway_cancelled_at:
            raise ValidationError(
                {"detail": 'The e-way bill is made already; "Refresh from Portal" reads it again.'}
            )
        body = data(inv)
        login = _login(inv)
        gst_portal.for_record(inv.number)
        try:
            facts = gst_portal.make_eway(login, body)
        except gst_portal.PortalError as exc:
            # Answered, not raised, so the counted calls are kept.
            return Response({"detail": str(exc)}, status=400)
        inv.eway_cancelled_at = None
        _take(inv, facts)
        inv.save()
        note = _pdfs(inv, login, einvoice=False)
        return Response({**_fresh(inv), "portal_note": note})


class EwaySubTypeView(APIView):
    """POST {sub_type}: the job work e-way bill's sub-type, picked on the draft;
    fixed after Submit (an invoice submitted before it was asked may pick it
    once, until its e-way bill is made)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        from selling.invoices import _check, _fresh, _invoice

        _check(request, "create")
        inv = _invoice(request, pk, lock=True)
        value = request.data.get("sub_type")
        if value not in SUB_TYPES:
            raise ValidationError({"sub_type": ["Pick a sub-type from the list."]})
        if inv.status == SalesInvoice.CANCELLED:
            raise ValidationError({"detail": "This invoice is cancelled."})
        if inv.status == SalesInvoice.SUBMITTED and inv.eway_sub_type in SUB_TYPES:
            raise ValidationError(
                {"detail": "The sub-type is fixed once the invoice is submitted."}
            )
        if inv.eway_bill_no and not inv.eway_cancelled_at:
            raise ValidationError(
                {"detail": "The e-way bill is made already; cancel it first to change this."}
            )
        inv.eway_sub_type = value
        inv.save(update_fields=["eway_sub_type"])
        return Response(_fresh(inv))
