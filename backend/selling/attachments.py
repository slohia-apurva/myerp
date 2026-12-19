"""Sales orders keep files in the Attachments box (the customer's PO, for one)."""

from core import attachments
from selling.api import _order


def _sales_order(request, pk: int) -> attachments.Found:
    if not request.user.can("sales.view"):
        raise attachments.NotFound("No such sales order.")
    return attachments.Found(_order(request, pk), request.user.can("sales.create"))


attachments.register("sales_order", _sales_order, "Sales Order")


def _pick_list(request, pk: int) -> attachments.Found:
    from selling.pick_lists import _pick, may

    if not may(request.user, "view"):
        raise attachments.NotFound("No such pick list.")
    return attachments.Found(_pick(request, pk), may(request.user, "create"))


attachments.register("pick_list", _pick_list, "Pick List")


def _delivery_note(request, pk: int) -> attachments.Found:
    from selling.delivery import _note
    from selling.pick_lists import may

    if not may(request.user, "view"):
        raise attachments.NotFound("No such delivery note.")
    return attachments.Found(_note(request, pk), may(request.user, "create"))


attachments.register("delivery_note", _delivery_note, "Delivery Note")


def _sales_invoice(request, pk: int) -> attachments.Found:
    from selling.invoices import _invoice, may

    if not may(request.user, "view"):
        raise attachments.NotFound("No such sales invoice.")
    return attachments.Found(_invoice(request, pk), may(request.user, "create"))


attachments.register("sales_invoice", _sales_invoice, "Sales Invoice")


def _credit_note(request, pk: int) -> attachments.Found:
    from selling.credit_notes import _note, may

    if not may(request.user, "view"):
        raise attachments.NotFound("No such credit note.")
    return attachments.Found(_note(request, pk), may(request.user, "create"))


attachments.register("credit_note", _credit_note, "Credit Note")


def _material_request(request, pk: int) -> attachments.Found:
    from selling.material_requests import _request

    if not request.user.can("sales.view"):
        raise attachments.NotFound("No such material request.")
    return attachments.Found(_request(request, pk), request.user.can("sales.create"))


# The customer's reply, their challan copy.
attachments.register("material_request", _material_request, "Material Request")


def _receipt(request, pk: int) -> attachments.Found:
    from selling.receipts import _receipt as found

    user = request.user
    if not (user.is_owner or user.can("accounts.view")):
        raise attachments.NotFound("No such receipt.")
    return attachments.Found(found(request, pk), user.is_owner or user.can("accounts.create"))


attachments.register("receipt", _receipt, "Receipt")


def _form_16a(request, pk: int) -> attachments.Found:
    from core.companies import visible_companies
    from selling.models import Form16a

    user = request.user
    if not (user.is_owner or user.can("accounts.view")):
        raise attachments.NotFound("No such Form 16A.")
    found = Form16a.objects.filter(pk=pk, company__in=visible_companies(user)).first()
    if found is None:
        raise attachments.NotFound("No such Form 16A.")
    return attachments.Found(found, user.is_owner or user.can("accounts.submit"))


# The customer's TDS certificate (Reports › Sales › TDS Deducted by Customers).
attachments.register("form_16a", _form_16a, "Form 16A", entry=False)
