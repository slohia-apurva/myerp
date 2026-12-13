"""Purchase orders and goods receipts keep files in the Attachments box."""

from buying import debit_notes, inspections, invoices, receipts, returns, tds_check
from buying.api import _order
from core import attachments


def _purchase_order(request, pk: int) -> attachments.Found:
    if not request.user.can("purchase.view"):
        raise attachments.NotFound("No such purchase order.")
    return attachments.Found(_order(request, pk), request.user.can("purchase.create"))


def _goods_receipt(request, pk: int) -> attachments.Found:
    if not receipts.can(request.user, "view"):
        raise attachments.NotFound("No such goods receipt.")
    return attachments.Found(receipts._receipt(request, pk), receipts.can(request.user, "create"))


def _purchase_invoice(request, pk: int) -> attachments.Found:
    if not request.user.can("purchase.view"):
        raise attachments.NotFound("No such purchase invoice.")
    return attachments.Found(invoices._invoice(request, pk), request.user.can("purchase.create"))


def _purchase_return(request, pk: int) -> attachments.Found:
    if not receipts.can(request.user, "view"):
        raise attachments.NotFound("No such purchase return.")
    return attachments.Found(returns._return(request, pk), receipts.can(request.user, "create"))


def _debit_note(request, pk: int) -> attachments.Found:
    if not request.user.can("purchase.view"):
        raise attachments.NotFound("No such debit note.")
    return attachments.Found(debit_notes._note(request, pk), request.user.can("purchase.create"))


attachments.register("purchase_order", _purchase_order, "Purchase Order")
attachments.register("goods_receipt", _goods_receipt, "Goods Receipt")
attachments.register(inspections.KIND, inspections._find, "Quality Inspection")
attachments.register("purchase_invoice", _purchase_invoice, "Purchase Invoice")
attachments.register("purchase_return", _purchase_return, "Purchase Return")
attachments.register("debit_note", _debit_note, "Debit Note")


def _tds_adjustment(request, pk: int) -> attachments.Found:
    if not request.user.can("accounts.view"):
        raise attachments.NotFound("No such TDS adjustment.")
    found = tds_check._adjustment(request, pk)
    return attachments.Found(found, request.user.can("accounts.create"))


attachments.register("tds_adjustment", _tds_adjustment, "TDS Adjustment")


def _payment(request, pk: int) -> attachments.Found:
    from buying.payments import _payment as found

    user = request.user
    if not (user.is_owner or user.can("accounts.view")):
        raise attachments.NotFound("No such payment.")
    # Files (the bank's slip) may be added after Submit too.
    return attachments.Found(found(request, pk), user.is_owner or user.can("accounts.create"))


attachments.register("payment", _payment, "Payment")


def _tds_payment(request, pk: int) -> attachments.Found:
    from buying.tds_payments import _payment as found

    user = request.user
    if not (user.is_owner or user.can("accounts.view")):
        raise attachments.NotFound("No such TDS payment.")
    # The paid challan may be added after Submit too.
    return attachments.Found(found(request, pk), user.is_owner or user.can("accounts.create"))


attachments.register("tds_payment", _tds_payment, "TDS Payment")


def _bill_of_entry(request, pk: int) -> attachments.Found:
    from buying.bills_of_entry import _entry

    if not request.user.can("purchase.view"):
        raise attachments.NotFound("No such bill of entry.")
    return attachments.Found(_entry(request, pk), request.user.can("purchase.create"))


# The bill of entry from ICEGATE, the duty challan, the CHA's checklist.
attachments.register("bill_of_entry", _bill_of_entry, "Bill of Entry")


def _supplier_complaint(request, pk: int) -> attachments.Found:
    from buying.complaints import _complaint

    if not request.user.can("purchase.view"):
        raise attachments.NotFound("No such supplier complaint.")
    return attachments.Found(_complaint(request, pk), request.user.can("purchase.create"))


# Photos of the damage, the lab report, the supplier's own reply.
attachments.register("supplier_complaint", _supplier_complaint, "Supplier Complaint")
