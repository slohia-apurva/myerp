# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""GST reverse charge on bills without goods receipt (Sidharth, 2026-12-01,
previews mockups/reverse-charge/1-2): the supplier's bill has no GST; we owe it
to the government (Output GST (Reverse Charge)) and take it back as input credit."""

from decimal import Decimal as D

import pytest

from core.models import Item, ItemGroup, ItemGroupAccount, ItemGstRate, Ledger, LedgerGroup, Unit
from posting.service import gl_balance
from tenancy.context import use_tenant
from tests.test_purchase_orders import TODAY, add_supplier, buyer, call, owner, world  # noqa: F401

pytestmark = pytest.mark.django_db(databases="__all__")


@pytest.fixture
def rcm(alpha, owner, world):
    """Freight (GTA), legal fees and security services, with their suppliers."""
    with use_tenant(alpha):
        company = world["company"]
        expenses = LedgerGroup.objects.get(company_id=company, code="indirect_expenses")
        freight = Ledger.objects.create(company_id=company, group=expenses, name="Freight Inward")
        group = ItemGroup.objects.create(name="Services bought")
        ItemGroupAccount.objects.create(group=group, company_id=company, cogs_ledger=freight)
        nos = Unit.objects.first()
        more = {"item_group": group, "stock_unit": nos, "maintain_stock": False,
                "item_type": Item.SERVICE}  # fmt: skip
        gta = Item.objects.create(item_number="SRV-1", name="GTA Freight", hsn="996511",
                                  reverse_charge=Item.RCM_UNLESS_FORWARD, **more)  # fmt: skip
        legal = Item.objects.create(item_number="SRV-2", name="Legal Fees", hsn="998215",
                                    reverse_charge=Item.RCM_ALWAYS, **more)  # fmt: skip
        guard = Item.objects.create(item_number="SRV-3", name="Security", hsn="998525",
                                    reverse_charge=Item.RCM_NON_COMPANY,
                                    rcm_input_credit=False, **more)  # fmt: skip
        amc = Item.objects.create(item_number="SRV-4", name="Printer AMC", hsn="998713", **more)
        for item, rate in ((gta, "5"), (legal, "18"), (guard, "18"), (amc, "18")):
            ItemGstRate.objects.create(item=item, valid_from=TODAY.replace(day=1), rate=rate)
    company = world["company"]
    roadways = add_supplier(owner, company, "Ganesh Roadways", "AAQFS4412K", state="27")
    carriers = add_supplier(owner, company, "Big Carriers Ltd", "AABCB1234K", state="18")
    abroad = add_supplier(owner, company, "Cloud Pte", gst_type="unregistered")
    with use_tenant(alpha):
        party = Ledger.objects.get(pk=abroad).party
        party.gst_type, party.country, party.state_code = "overseas", "Singapore", ""
        party.save()
    return {**world, "gta": gta.pk, "legal": legal.pk, "guard": guard.pk, "amc": amc.pk,
            "freight": freight.pk, "roadways": roadways, "carriers": carriers,
            "abroad": abroad}  # fmt: skip


def _bill(o, supplier, item, rate="18500", gst="5", **more):
    return {
        "supplier": o[supplier],
        "branch": o["branch"],
        "bill_no": "SGR/1187",
        "bill_date": TODAY.isoformat(),
        "lines": [{"item": o[item], "qty": "1", "rate": rate, "gst_rate": gst}],
        **more,
    }


def _url(o):
    return f"companies/{o['company']}/direct-bills/"


def test_freight_from_a_transporter_is_reverse_charge_and_posts_both_sides(buyer, rcm, alpha):
    made = call(buyer, "post", _url(rcm), _bill(rcm, "roadways", "gta"))
    assert made.status_code == 201, made.json()
    bill = made.json()
    assert bill["reverse_charge"] is True and bill["rcm_input_credit"] is True
    # The supplier's bill has no GST; the 5% is ours to pay.
    assert (bill["taxable_total"], bill["total"]) == ("18500.00", "18500.00")
    assert (bill["cgst_total"], bill["sgst_total"]) == ("462.50", "462.50")
    assert bill["expense_lines"][0]["amount"] == "18500.00"

    body = {**_bill(rcm, "roadways", "gta"), "bill_total": "18500", "submit": True}
    done = call(buyer, "patch", f"direct-bills/{bill['id']}/", body)
    assert done.status_code == 200, done.json()
    rows = {e["ledger"]: e for e in done.json()["entries"]}
    assert D(rows["Freight Inward"]["debit"]) == D("18500")
    assert D(rows["Input CGST"]["debit"]) == D("462.50")
    assert D(rows["Output CGST (Reverse Charge)"]["credit"]) == D("462.50")
    assert D(rows["Output SGST (Reverse Charge)"]["credit"]) == D("462.50")
    with use_tenant(alpha):
        assert gl_balance(Ledger.objects.get(pk=rcm["roadways"])) == -D("18500")
    pdf = call(buyer, "get", f"purchase-invoices/{bill['id']}/pdf/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"


def test_a_transporter_charging_gst_itself_gives_a_normal_bill(buyer, rcm, alpha):
    with use_tenant(alpha):
        party = Ledger.objects.get(pk=rcm["roadways"]).party
        party.forward_charge = True
        party.save()
    bill = call(buyer, "post", _url(rcm), _bill(rcm, "roadways", "gta", gst="12")).json()
    assert bill["reverse_charge"] is False and bill["total"] == "20720.00"


def test_security_is_reverse_charge_only_from_a_non_company(buyer, rcm):
    firm = call(
        buyer, "post", _url(rcm), _bill(rcm, "local", "guard", rate="60000", gst="18")
    ).json()
    assert firm["reverse_charge"] is True
    company = call(
        buyer, "post", _url(rcm), _bill(rcm, "carriers", "guard", rate="60000", gst="18")
    )
    assert company.json()["reverse_charge"] is False


def test_input_credit_that_cannot_be_claimed_is_a_cost(buyer, rcm, alpha):
    body = {
        **_bill(rcm, "local", "guard", rate="10000", gst="18"),
        "bill_total": "10000",
        "submit": True,
    }
    done = call(buyer, "post", _url(rcm), body)
    assert done.status_code == 201, done.json()
    bill = done.json()
    assert bill["reverse_charge"] is True and bill["rcm_input_credit"] is False
    rows = {e["ledger"]: e for e in bill["entries"]}
    assert D(rows["Freight Inward"]["debit"]) == D("11800")
    assert "Input CGST" not in rows
    assert D(rows["Output CGST (Reverse Charge)"]["credit"]) == D("900")


def test_a_service_from_abroad_is_reverse_charge_igst(buyer, rcm):
    bill = call(buyer, "post", _url(rcm), _bill(rcm, "abroad", "amc", rate="8000", gst="18")).json()
    assert bill["reverse_charge"] is True and bill["interstate"] is True
    assert (bill["igst_total"], bill["total"]) == ("1440.00", "8000.00")


def test_switching_against_the_items_needs_a_reason(buyer, rcm):
    body = _bill(rcm, "roadways", "legal", rate="25000", gst="18", reverse_charge=False)
    bill = call(buyer, "post", _url(rcm), body).json()
    assert bill["reverse_charge"] is False and bill["total"] == "29500.00"
    refused = call(buyer, "patch", f"direct-bills/{bill['id']}/",
                   {**body, "bill_total": "29500", "submit": True})  # fmt: skip
    assert refused.status_code == 400 and "reverse_charge_reason" in refused.json()
    why = "Advocate firm charges GST under forward charge"
    done = call(buyer, "patch", f"direct-bills/{bill['id']}/",
                {**body, "bill_total": "29500", "submit": True,
                 "reverse_charge_reason": why})  # fmt: skip
    assert done.status_code == 200, done.json()
    assert done.json()["reverse_charge_reason"].startswith("Advocate")


def test_the_form_asks_whether_a_bill_is_reverse_charge(buyer, rcm):
    url = f"{_url(rcm)}reverse-charge/?supplier={rcm['roadways']}&items={rcm['gta']}"
    got = call(buyer, "get", url).json()
    assert got["reverse_charge"] is True and "GTA Freight" in got["why"]
    plain = call(buyer, "get", f"{_url(rcm)}reverse-charge/?supplier={rcm['roadways']}"
                 f"&items={rcm['amc']}").json()  # fmt: skip
    assert plain["reverse_charge"] is False


def test_only_a_service_item_takes_reverse_charge(owner, rcm):
    goods = call(owner, "get", f"items/{rcm['tea']}/").json()
    saved = call(owner, "patch", f"items/{rcm['tea']}/", {"reverse_charge": "always"})
    assert saved.status_code == 400 and "reverse_charge" in str(saved.json()), goods["name"]


def test_an_unregistered_supplier_gets_our_self_invoice(buyer, rcm, alpha):
    from buying import invoice_pdf
    from buying.models import PurchaseInvoice

    body = {**_bill(rcm, "small", "legal", rate="25000", gst="18"), "bill_total": "25000"}
    done = call(buyer, "post", _url(rcm), {**body, "submit": True})
    assert done.status_code == 201, done.json()
    bill = done.json()
    assert bill["needs_self_invoice"] is True and "/RCM/" in bill["self_invoice_no"]
    got = call(buyer, "get", f"purchase-invoices/{bill['id']}/self-invoice/pdf/")
    assert got.status_code == 200 and got.content.startswith(b"%PDF")
    with use_tenant(alpha):
        data = invoice_pdf.print_data(PurchaseInvoice.objects.get(pk=bill["id"]), True)
    meta = dict(data["print_meta"])
    assert (
        data["doc_title"] == "SELF INVOICE" and meta["Self Invoice No"] == bill["self_invoice_no"]
    )
    assert data["total"] == D("29500") and data["cgst_total"] == "2250.00"
    # A registered transporter's bill needs none, and has no Self Invoice print.
    gta = {**_bill(rcm, "roadways", "gta"), "bill_total": "18500", "submit": True}
    other = call(buyer, "post", _url(rcm), gta).json()
    assert other["self_invoice_no"] == "" and other["needs_self_invoice"] is False
    refused = call(buyer, "get", f"purchase-invoices/{other['id']}/self-invoice/pdf/")
    assert refused.status_code == 400


def test_the_bell_reminds_once_of_a_late_self_invoice(buyer, rcm, alpha):
    import datetime

    from django.utils import timezone

    from buying.reverse_charge import remind_late_self_invoices
    from core.models import Notification

    early = (TODAY - datetime.timedelta(days=25)).isoformat()
    body = {**_bill(rcm, "small", "legal", rate="25000", gst="18"), "bill_date": early}
    call(buyer, "post", _url(rcm), body)
    call(buyer, "post", _url(rcm), _bill(rcm, "small", "legal", rate="1000", gst="18"))
    with use_tenant(alpha):
        now = timezone.now()
        assert remind_late_self_invoices(now) == 1
        assert remind_late_self_invoices(now) == 0
        assert Notification.objects.filter(title__startswith="Self Invoice due").exists()
