"""A submitted receipt against one sales invoice, for the reports that read
receipts (Salesman-wise Collected, Payment Due and Cash Inflow Pays In)."""

from core.models import Ledger, LedgerGroup
from selling.models import SalesInvoice
from tenancy.context import use_tenant
from tests.test_sales_orders import call


def received(client, w, inv, amount, tds="0", day=None):
    with use_tenant(w["tenant"]):
        bank, _ = Ledger.objects.get_or_create(
            company_id=w["company"],
            name="HDFC Bank CA 5020",
            defaults={
                "group": LedgerGroup.objects.get(company_id=w["company"], code="bank_accounts")
            },
        )
        customer = SalesInvoice.objects.get(pk=inv["id"]).customer_id
    line = {"key": f"si-{inv['id']}", "amount": amount, "tds": tds}
    if tds != "0":
        line["tds_section"] = "194Q"
    body = {
        "customer": customer,
        "received_in": bank.pk,
        "receipt_date": (day or inv["invoice_date"]),
        "mode": "neft",
        "reference": "SBIN426352187340",
        "lines": [line],
        "submit": True,
    }
    got = call(client, "post", f"companies/{w['company']}/receipts/", body)
    assert got.status_code == 201, got.json()
    return got.json()
