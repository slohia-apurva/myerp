"""Manufacturing orders count as entries for the Owner's "Reset data" tool
(BOMs are masters and stay)."""

from core.data_reset import register_entries
from manufacturing.models import (
    ManufacturingOrder,
    MaterialIssue,
    MaterialReturn,
    ProductionEntry,
)


def _orders(company):
    rows = ManufacturingOrder.objects.all()
    return rows.filter(company=company) if company else rows


def _issues(company):
    rows = MaterialIssue.objects.all()
    return rows.filter(company=company) if company else rows


def _returns(company):
    rows = MaterialReturn.objects.all()
    return rows.filter(company=company) if company else rows


def _entries(company):
    rows = ProductionEntry.objects.all()
    return rows.filter(company=company) if company else rows


register_entries(
    "Production entries", lambda c: _entries(c).count(), lambda c: _entries(c).delete()
)
# Returns and issues go before the orders they point at.
register_entries("Material returns", lambda c: _returns(c).count(), lambda c: _returns(c).delete())
register_entries("Material issues", lambda c: _issues(c).count(), lambda c: _issues(c).delete())
register_entries(
    "Manufacturing orders", lambda c: _orders(c).count(), lambda c: _orders(c).delete()
)
