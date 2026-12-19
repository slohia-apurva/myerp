"""Sales orders count as entries for the Owner's "Reset data" tool."""

from core.data_reset import register_entries
from selling.models import (
    CreditNote,
    DeliveryNote,
    MaterialRequest,
    PickList,
    SalesInvoice,
    SalesOrder,
)


def _orders(company):
    rows = SalesOrder.objects.all()
    return rows.filter(company=company) if company else rows


def _picks(company):
    rows = PickList.objects.all()
    return rows.filter(company=company) if company else rows


def _notes(company):
    rows = DeliveryNote.objects.all()
    return rows.filter(company=company) if company else rows


def _invoices(company):
    rows = SalesInvoice.objects.all()
    return rows.filter(company=company) if company else rows


def _credit_notes(company):
    rows = CreditNote.objects.all()
    return rows.filter(company=company) if company else rows


def _receipts(company):
    from selling.models import Receipt

    rows = Receipt.objects.all()
    return rows.filter(company=company) if company else rows


def _material_requests(company):
    rows = MaterialRequest.objects.all()
    return rows.filter(company=company) if company else rows


# Material requests point at sales orders.
register_entries(
    "Material requests to customers",
    lambda c: _material_requests(c).count(),
    lambda c: _material_requests(c).delete(),
)


def _drop_receipts(company):
    from selling.models import ReceiptAdvanceUse

    # Advances used point at other receipts: those links go first.
    ReceiptAdvanceUse.objects.filter(receipt__in=_receipts(company)).delete()
    return _receipts(company).delete()


# Receipts point at invoices, so they go before them.
register_entries("Receipts", lambda c: _receipts(c).count(), _drop_receipts)
# Credit notes point at invoices, invoices at delivery notes, notes at pick lists,
# and those at sales orders,
# so they go first.
register_entries(
    "Credit notes", lambda c: _credit_notes(c).count(), lambda c: _credit_notes(c).delete()
)
register_entries("Sales invoices", lambda c: _invoices(c).count(), lambda c: _invoices(c).delete())
register_entries("Delivery notes", lambda c: _notes(c).count(), lambda c: _notes(c).delete())
register_entries("Pick lists", lambda c: _picks(c).count(), lambda c: _picks(c).delete())
register_entries("Sales orders", lambda c: _orders(c).count(), lambda c: _orders(c).delete())
