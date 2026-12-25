"""Purchase orders count as entries for the Owner's "Reset data" tool."""

from buying.models import (
    DebitNote,
    GoodsReceipt,
    PurchaseInvoice,
    PurchaseOrder,
    PurchaseReturn,
    TdsAdjustment,
)
from core.data_reset import register_entries
from core.models import Package


def _orders(company):
    rows = PurchaseOrder.objects.all()
    return rows.filter(company=company) if company else rows


def _receipts(company):
    rows = GoodsReceipt.objects.all()
    return rows.filter(company=company) if company else rows


def _packages(company):
    rows = Package.objects.all()
    return rows.filter(company=company) if company else rows


def _invoices(company):
    rows = PurchaseInvoice.objects.all()
    return rows.filter(company=company) if company else rows


def _notes(company):
    rows = DebitNote.objects.all()
    return rows.filter(company=company) if company else rows


def _returns(company):
    rows = PurchaseReturn.objects.all()
    return rows.filter(company=company) if company else rows


def _tds_adjustments(company):
    rows = TdsAdjustment.objects.all()
    return rows.filter(company=company) if company else rows


def _bills_of_entry(company):
    from buying.models import BillOfEntry

    rows = BillOfEntry.objects.all()
    return rows.filter(company=company) if company else rows


def _inspections(company):
    from buying.models import QualityInspection

    rows = QualityInspection.objects.all()
    return rows.filter(company=company) if company else rows


def _complaints(company):
    from buying.models import SupplierComplaint

    rows = SupplierComplaint.objects.all()
    return rows.filter(company=company) if company else rows


def _certificates(company):
    from buying.models import TransactionCertificate

    rows = TransactionCertificate.objects.all()
    return rows.filter(company=company) if company else rows


def _journals(company):
    """Journal entries point at purchase and sales invoices, so they go first of
    all (buying registers before every other entry module)."""
    from posting.models import JournalEntry

    rows = JournalEntry.objects.all()
    return rows.filter(company=company) if company else rows


register_entries("Journal entries", lambda c: _journals(c).count(), lambda c: _journals(c).delete())

register_entries(
    "Transaction certificates",
    lambda c: _certificates(c).count(),
    lambda c: _certificates(c).delete(),
)
register_entries(
    "Supplier complaints",
    lambda c: _complaints(c).count(),
    lambda c: _complaints(c).delete(),
)
register_entries(
    "Bills of entry",
    lambda c: _bills_of_entry(c).count(),
    lambda c: _bills_of_entry(c).delete(),
)


def _payments(company):
    from buying.models import Payment

    rows = Payment.objects.all()
    return rows.filter(company=company) if company else rows


register_entries("Payments", lambda c: _payments(c).count(), lambda c: _payments(c).delete())


def _tds_payments(company):
    from buying.models import TdsPayment

    rows = TdsPayment.objects.all()
    return rows.filter(company=company) if company else rows


register_entries(
    "TDS payments", lambda c: _tds_payments(c).count(), lambda c: _tds_payments(c).delete()
)


def _tds_challans(company):
    from buying.models import TdsChallan, TdsChallanDownload

    rows = TdsChallan.objects.all()
    files = TdsChallanDownload.objects.all()
    if company:
        rows, files = rows.filter(company=company), files.filter(company=company)
    return rows, files


def _form131(company):
    from buying.models import CertificateJob, Form131

    rows, jobs = Form131.objects.all(), CertificateJob.objects.all()
    if company:
        rows, jobs = rows.filter(company=company), jobs.filter(company=company)
    return rows, jobs


register_entries(
    "Form 131 certificates",
    lambda c: _form131(c)[0].count(),
    lambda c: [q.delete() for q in _form131(c)],
)
register_entries(
    "Downloaded TDS challans",
    lambda c: _tds_challans(c)[0].count(),
    lambda c: [q.delete() for q in _tds_challans(c)],
)
register_entries(
    "TDS adjustments",
    lambda c: _tds_adjustments(c).count(),
    lambda c: _tds_adjustments(c).delete(),
)
register_entries("Debit notes", lambda c: _notes(c).count(), lambda c: _notes(c).delete())
register_entries("Purchase returns", lambda c: _returns(c).count(), lambda c: _returns(c).delete())


def _delete_invoices(company) -> None:
    # Supplementary bills point at their original bill: they go first.
    _invoices(company).exclude(original=None).delete()
    _invoices(company).delete()


register_entries("Purchase invoices", lambda c: _invoices(c).count(), _delete_invoices)
register_entries(
    "Quality inspections",
    lambda c: _inspections(c).count(),
    lambda c: _inspections(c).delete(),
)
register_entries("Packages", lambda c: _packages(c).count(), lambda c: _packages(c).delete())
register_entries("Goods receipts", lambda c: _receipts(c).count(), lambda c: _receipts(c).delete())
register_entries("Purchase orders", lambda c: _orders(c).count(), lambda c: _orders(c).delete())
