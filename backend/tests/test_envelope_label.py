"""Envelope label from the Sales Invoice (Sidharth, 2026-12-29, previews
mockups/envelope-label/1-2): a 100 × 50 mm sticker with the billing or the
despatch address, "Kind Attn:" the Accounting or Shipping contact."""

import pytest

from core.models import PartyContact
from selling.envelope_label import label_data
from selling.models import SalesInvoice
from tenancy.context import use_tenant
from tests.test_books_reports import _pdf_text
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_sales_invoices import sent_note
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

BILL = {
    "label": "Head office",
    "address": "4th Floor, Unit 402, Merlin Infinite\nDN-51, Sector V, Salt Lake City",
    "city": "Kolkata",
    "pincode": "700091",
    "state_code": "19",
    "state": "West Bengal",
    "country": "India",
}
SHIP = {
    "label": "Domjur godown",
    "address": "Plot 17, Ankurhati Industrial Park, NH-16",
    "city": "Howrah",
    "pincode": "711409",
    "state_code": "19",
    "state": "West Bengal",
    "country": "India",
}


def _invoice(seller, w, ship=True):  # noqa: F811
    note = sent_note(seller, w)
    inv = call(seller, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    with use_tenant(w["tenant"]):
        SalesInvoice.objects.filter(pk=inv["id"]).update(
            bill_address=BILL, ship_address=SHIP if ship else {}
        )
    return inv


def test_billing_and_despatch_labels(owner, seller, books):  # noqa: F811
    w = books
    inv = _invoice(seller, w)
    with use_tenant(w["tenant"]):
        obj = SalesInvoice.objects.get(pk=inv["id"])
        party = obj.customer.party
        party.contacts.all().delete()
        PartyContact.objects.create(
            party=party,
            name="Rakesh Agarwal",
            designation="Accounts",
            phone="9831045672",
            kinds=["accounts"],
        )
        PartyContact.objects.create(
            party=party, name="Sanjay Das", phone="9007022318", kinds=["shipping"]
        )
        bill = label_data(obj, "billing")
        ship = label_data(obj, "despatch")
        customer, company = obj.customer.name, obj.company.name
    assert bill["name"] == customer
    assert bill["attn"] == "Rakesh Agarwal (Accounts) · 9831045672"
    assert bill["lines"] == [
        ("4th Floor, Unit 402, Merlin Infinite", False),
        ("DN-51, Sector V, Salt Lake City", False),
        ("Kolkata – 700091, West Bengal", True),
    ]
    assert ship["attn"] == "Sanjay Das · 9007022318"
    assert ship["lines"][-1] == ("Howrah – 711409, West Bengal", True)
    assert bill["from"].startswith(company)

    res = call(seller, "get", f"sales-invoices/{inv['id']}/envelope-label/?address=despatch")
    assert res.status_code == 200
    assert res["Content-Type"] == "application/pdf"
    text = _pdf_text(res.content)
    assert "Kind Attn: Sanjay Das" in text
    assert "Howrah – 711409" in text
    assert "Ankurhati" in text
    bad = call(seller, "get", f"sales-invoices/{inv['id']}/envelope-label/?address=other")
    assert bad.status_code == 400


def test_fallbacks_and_abroad(owner, seller, books):  # noqa: F811
    w = books
    inv = _invoice(seller, w, ship=False)
    with use_tenant(w["tenant"]):
        obj = SalesInvoice.objects.get(pk=inv["id"])
        party = obj.customer.party
        party.contacts.all().delete()
        PartyContact.objects.create(party=party, name="Main Person", is_primary=True)
        # No Ship To: the despatch label goes to the billing address, primary contact.
        ship = label_data(obj, "despatch")
        party.contacts.all().delete()
        none = label_data(obj, "billing")
        obj.bill_address = {
            "address": "12 Dock Road",
            "city": "Hamburg",
            "pincode": "20457",
            "country": "Germany",
        }
        abroad = label_data(obj, "billing")
    assert ship["lines"][-1] == ("Kolkata – 700091, West Bengal", True)
    assert ship["attn"] == "Main Person"
    assert none["attn"] == ""
    assert abroad["lines"][-2:] == [("Hamburg – 20457", True), ("GERMANY", True)]
