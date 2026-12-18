# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Shipping Instructions and the bank's Export Bill for Collection with its Bill
of Exchange (Sidharth, 2026-12-17, previews mockups/export-docs/5 and 6)."""

import pytest

from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_export_invoice import usd_invoice
from tests.test_sales_orders import call, owner, seller, url, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def test_shipping_instructions_and_bank_letter(seller, books):
    from core.models import Ledger, Party

    w = books
    inv = usd_invoice(seller, w)
    with use_tenant(w["tenant"]):
        agent = Party.objects.create(name="Speedway Clearing Agency", customs_agent=True)
        plain = Party.objects.create(name="Not An Agent")
        party = Ledger.objects.get(pk=w["abroad"]).party
        Party.objects.filter(pk=party.pk).update(
            bl_consignee="To Order of Deutsche Bank AG, Hamburg",
            buyer_bank="Deutsche Bank AG\nAdolphsplatz 7, Hamburg",
            buyer_bank_swift="DEUTDEHHXXX",
            export_documents=["origin"],
        )
    # Only a party ticked as customs agent can be picked, and the picker lists only those.
    found = call(seller, "get", "parties/?search=1&side=customs_agent&q=Speedway").json()
    assert [p["name"] for p in found] == ["Speedway Clearing Agency"]
    export = f"sales-invoices/{inv['id']}/export/"
    base = {"currency": "USD", "rate": "84.50", "port_of_loading": "INCCU1", "freight": "2.40"}
    wrong = call(seller, "post", export, {**base, "shipment": {"customs_agent": plain.pk}})
    assert wrong.status_code == 400
    ship = {"customs_agent": agent.pk, "cut_off": "13-01 18:00", "advance_received": "7.74",
            "advance_ref": "IRM ADV1", "container_size": "20", "container_no": "MSKU1"}  # fmt: skip
    got = call(seller, "post", export, {**base, "shipment": ship})
    assert got.status_code == 200, got.json()
    assert got.json()["export"]["collection"] is True
    assert got.json()["export"]["shipment"]["customs_agent_name"] == "Speedway Clearing Agency"
    from selling.export_letters import bank_data, instructions_data
    from selling.models import SalesInvoice

    with use_tenant(w["tenant"]):
        one = SalesInvoice.objects.get(pk=inv["id"])
        d = instructions_data(one)
        b = bank_data(one)
    assert d["agent"][0] == "Speedway Clearing Agency"
    [ln] = d["lines"]
    assert ln["schemes"] == [("Free shipping bill (no scheme)", "240 pkt")]
    assert d["bl"]["consignee"].startswith("To Order of Deutsche Bank")
    assert d["bl"]["freight"] == "Prepaid"  # CIF
    assert ("Certificate of origin request", True) in d["enclosed"]
    # USD 25.80 less the 7.74 advance.
    assert b["amount"] == "USD 18.06" and "Payment (D/P)" in b["terms"]
    assert b["buyer_bank"] == ("Deutsche Bank AG", "Adolphsplatz 7, Hamburg, SWIFT DEUTDEHHXXX")
    assert ("Certificate of origin", "1", "1") in b["docs"]
    assert any("IRM ADV1" in s for s in b["steps"])
    for kind in ("shipping-instructions", "bank-letter"):
        pdf = call(seller, "get", f"sales-invoices/{inv['id']}/{kind}/")
        assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf", kind
    # Full advance: no bank letter.
    with use_tenant(w["tenant"]):
        Party.objects.filter(pk=party.pk).update(export_payment=Party.ADVANCE)
    assert call(seller, "get", f"sales-invoices/{inv['id']}/bank-letter/").status_code == 400
