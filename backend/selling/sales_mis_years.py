"""Sales MIS over 2 to 5 years (Sidharth, 2026-12-16, preview mockups/sales-mis/1:
"'Compare With' also gives the last 2-5 years, as on Purchase MIS").

The same page as Purchase MIS's years view (buying/purchase_mis_years.py), fed with
invoices and credit notes: each year is the same days as the period picked; net sales,
credit notes, output GST, invoices, customers, items sold and the average invoice, by
year and by month, and the biggest customers by year. Gross margin, receivables, orders
and salesmen stay on the normal MIS.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, F, Sum
from django.db.models.functions import TruncMonth

from selling.item_analysis import _branch_q
from selling.models import CreditNote, SalesInvoice, SalesInvoiceLine

ZERO = Decimal("0")
WORDS = {
    "title": "Sales MIS",
    "money": "Sales",
    "notes": "Credit Notes",
    "gst": "Output GST",
    "docs": "Invoices",
    "parties": "Customers",
    "party": "Customer",
    "avg": "Avg Invoice",
    "none": "No invoices in these dates",
    "up_is_good": True,
}


def _day(m):
    return m.date() if isinstance(m, datetime.datetime) else m


def year(company, start, end, branch) -> dict:
    """One company's invoices and credit notes in the dates, under the keys the years
    view reads (bills = invoices, notes = credit notes, suppliers = customers)."""
    invoices = SalesInvoice.objects.filter(
        company=company,
        status=SalesInvoice.SUBMITTED,
        invoice_date__gte=start,
        invoice_date__lte=end,
    )
    notes = CreditNote.objects.filter(
        company=company, status=CreditNote.SUBMITTED, note_date__gte=start, note_date__lte=end
    )
    if branch:
        invoices = invoices.filter(_branch_q(str(branch), ""))
        notes = notes.filter(_branch_q(str(branch), ""))
    by_month: dict = defaultdict(lambda: {"bills": ZERO, "notes": ZERO, "count": 0})
    for r in (
        invoices.annotate(m=TruncMonth("invoice_date"))
        .values("m")
        .annotate(v=Sum("taxable_total"), n=Count("id"))
    ):
        by_month[_day(r["m"])]["bills"] += r["v"] or ZERO
        by_month[_day(r["m"])]["count"] += r["n"]
    for r in notes.annotate(m=TruncMonth("note_date")).values("m").annotate(v=Sum("taxable_total")):
        by_month[_day(r["m"])]["notes"] += r["v"] or ZERO
    gst = invoices.aggregate(g=Sum(F("cgst_total") + F("sgst_total") + F("igst_total")))["g"]
    customers: dict = defaultdict(lambda: ZERO)
    for name, v in invoices.values_list("customer__name").annotate(v=Sum("taxable_total")):
        customers[name] += v or ZERO
    for name, v in notes.values_list("customer__name").annotate(v=Sum("taxable_total")):
        customers[name] -= v or ZERO
    items = set(
        SalesInvoiceLine.objects.filter(invoice__in=invoices)
        .values_list("item_id", flat=True)
        .distinct()
    )
    return {
        "months": by_month,
        "gst": gst or ZERO,
        "supplier_ids": set(invoices.values_list("customer_id", flat=True).distinct()),
        "suppliers": customers,
        "items": items,
    }
