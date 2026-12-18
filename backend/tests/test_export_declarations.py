# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Export Declarations: the master and the print from an export invoice
(Sidharth, 2026-12-17, previews mockups/export-docs/8-9)."""

import pytest

from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_export_invoice import usd_invoice
from tests.test_sales_orders import call, owner, seller, url, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

TEXT = """To,
The Assistant Commissioner of Customs (Export), {port_of_loading}

We, {exporter}, IEC {iec}, declare that the goods covered by our invoice
{invoice_no} dated {invoice_date} for {consignee},
{country_of_destination}, were made and packed by us at {factory_address}.

{items_table}

The goods are of Indian origin."""


def test_declarations_master_and_print(owner, seller, books):
    from core.models import Ledger, Party

    w = books
    base = {
        "name": "Manufacturer's  Declaration",
        "addressed_to": "customs",
        "print_with": "always",
        "text": TEXT,
        "items_table": "batches",
        "copies": 2,
    }
    bad = call(owner, "post", "export-declarations/", {**base, "text": "Hi {nobody}"})
    assert bad.status_code == 400 and "{nobody}" in bad.json()["text"][0]
    made = call(owner, "post", "export-declarations/", base)
    assert made.status_code == 201, made.json()
    assert made.json()["name"] == "Manufacturer's Declaration"
    again = call(
        owner, "post", "export-declarations/", {**base, "name": "manufacturer's declaration"}
    )
    assert again.status_code == 400
    countries = {**base, "name": "EU Residue", "print_with": "countries", "countries": ""}
    assert call(owner, "post", "export-declarations/", countries).status_code == 400
    eu = call(owner, "post", "export-declarations/", {**countries, "countries": "France, Italy"})
    wood = {**base, "name": "No Wood Packing", "print_with": "asked", "items_table": "none"}
    asked = call(owner, "post", "export-declarations/", wood)
    listed = call(owner, "get", "export-declarations/").json()
    assert {b["name"] for b in listed["blanks"]} >= {"invoice_no", "items_table"}
    assert eu.json()["countries"] == "France\nItaly"
    inv = usd_invoice(seller, w)
    with use_tenant(w["tenant"]):
        party = Ledger.objects.get(pk=w["abroad"]).party
        Party.objects.filter(pk=party.pk).update(export_declarations=[asked.json()["id"]])
    export = f"sales-invoices/{inv['id']}/export/"
    got = call(
        seller, "post", export, {"currency": "USD", "rate": "84.50", "port_of_loading": "INCCU1"}
    )
    names = [d["name"] for d in got.json()["export"]["declarations"]]
    # "Every export invoice" and the customer's tick; not the EU one (customer not in France/Italy).
    assert names == ["Manufacturer's Declaration", "No Wood Packing"]
    from selling.declarations import values
    from selling.models import SalesInvoice

    with use_tenant(w["tenant"]):
        v = values(SalesInvoice.objects.get(pk=inv["id"]))
    assert v["invoice_no"] and v["iec"] is not None and v["_rows"][0][4] == "A-LATE"
    pdf = call(seller, "get", f"sales-invoices/{inv['id']}/declarations/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    one = call(seller, "get", f"sales-invoices/{inv['id']}/declarations/?only={eu.json()['id']}")
    assert one.status_code == 200
    # Disabled ones no longer print.
    call(owner, "patch", f"export-declarations/{made.json()['id']}/", {"is_active": False})
    after = call(
        seller, "post", export, {"currency": "USD", "rate": "84.50", "port_of_loading": "INCCU1"}
    )
    assert [d["name"] for d in after.json()["export"]["declarations"]] == ["No Wood Packing"]
