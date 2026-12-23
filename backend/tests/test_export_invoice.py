# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""The Export Invoice and the buyer's Commercial Invoice (Sidharth, 2026-12-17,
previews mockups/export-docs/3 v2 and 7), and the invoice's Shipment box."""

import pytest

from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_order_currency import _in_usd, _usd_order
from tests.test_purchase_orders import TODAY
from tests.test_sales_orders import call, owner, seller, url, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def usd_invoice(seller, w):
    from tests.test_delivery_notes import LATER, new_note
    from tests.test_delivery_notes import body as note_body
    from tests.test_pick_lists import picked, receive

    _in_usd(w)
    receive(w, w["bin"], "300", "A-LATE", LATER)
    so = call(seller, "post", url(w), _usd_order(w, area=w["fg"], customer_po_no="HTI-2611"))
    so = call(seller, "post", f"sales-orders/{so.json()['id']}/submit/", {}).json()
    if not so["pick_lists"]:
        call(seller, "post", f"sales-orders/{so['id']}/pick-list/", {})
        so = call(seller, "get", f"sales-orders/{so['id']}/").json()
    pl = picked(seller, so)
    assert call(seller, "post", f"pick-lists/{pl['id']}/submit/", {}).status_code == 200
    note = new_note(seller, pl)
    sent = call(seller, "patch", f"delivery-notes/{note['id']}/", note_body(note, submit=True))
    assert sent.status_code == 200, sent.json()
    return call(seller, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()


def test_shipment_box_and_both_prints(seller, books):
    w = books
    inv = usd_invoice(seller, w)
    export = f"sales-invoices/{inv['id']}/export/"
    base = {"currency": "USD", "rate": "84.50", "port_of_loading": "INCCU1", "freight": "2.40"}
    early = {"bl_no": "MEDU1", "bl_date": "2001-01-01"}
    assert "shipment" in call(seller, "post", export, {**base, "shipment": early}).json()
    ship = {"pre_carriage": "Road", "vessel": "MSC Kalina", "voyage": "247W",
            "container_no": "mskU 4417820", "container_size": "40hc", "seal_no": "2281734",
            "bl_no": "MEDUKO118842", "bl_date": TODAY.isoformat()}  # fmt: skip
    got = call(seller, "post", export, {**base, "shipment": ship})
    assert got.status_code == 200, got.json()
    s = got.json()["export"]["shipment"]
    assert (s["container_no"], s["vessel"]) == ("MSKU4417820", "MSC Kalina")
    # Saved again without the box: kept.
    again = call(seller, "post", export, base).json()
    assert again["export"]["shipment"]["seal_no"] == "2281734"
    from selling.export_invoice import export_data
    from selling.models import SalesInvoice

    with use_tenant(w["tenant"]):
        one = SalesInvoice.objects.get(pk=inv["id"])
        d = export_data(one)
        c = export_data(one, commercial=True)
    [ln] = d["lines"]
    # 10 Cartons = 240 packets; USD 25.80 at the customs rate ₹84.50 = ₹2,180.10.
    assert (ln["pkgs"], ln["cno"], ln["qty"]) == ("10 ctn", "C/No 1–10", "240 pkt")
    assert str(ln["amount"]) == "25.80" and str(ln["taxable"]) == "2180.10"
    assert "A-LATE" in ln["notes"][0][1]
    assert (str(d["total_fc"]), str(d["fob"])) == ("25.80", "23.40")
    assert d["container"] == ["Container", "MSKU4417820", "40' HC", "Seal 2281734"]
    assert any("Exchange rate 1 USD" in r for r in d["boxes"]["other_refs"])
    assert any("Bill of Lading MEDUKO118842" in r for r in c["boxes"]["other_refs"])
    assert not any("Exchange rate" in r for r in c["boxes"]["other_refs"])
    for kind in ("", "?kind=commercial"):
        pdf = call(seller, "get", f"sales-invoices/{inv['id']}/export-print/{kind}")
        assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"


def test_the_notify_party_is_picked_on_the_order(seller, books):
    """An export order takes the customer's address ticked "Notify", may pick
    another or none, and the export documents print the order's choice
    (Sidharth 2026-12-23)."""
    from core.models import Ledger, PartyAddress
    from selling.export_invoice import export_data
    from selling.models import SalesInvoice, SalesOrder

    w = books
    with use_tenant(w["tenant"]):
        party = Ledger.objects.get(pk=w["abroad"]).party
        PartyAddress.objects.create(party=party, label="Elbe Customs Brokers GmbH",
                                    address="Bei St. Annen 2", city="Hamburg", pincode="20457",
                                    country="Germany", is_notify=True)  # fmt: skip
        PartyAddress.objects.create(party=party, label="Nord Agents", address="Kai 4",
                                    city="Bremen", country="Germany")  # fmt: skip
    inv = usd_invoice(seller, w)
    base = {"currency": "USD", "rate": "84.50", "port_of_loading": "INCCU1", "freight": "2.40"}
    assert call(seller, "post", f"sales-invoices/{inv['id']}/export/", base).status_code == 200
    with use_tenant(w["tenant"]):
        one = SalesInvoice.objects.get(pk=inv["id"])
        order = SalesOrder.objects.get(delivery_notes__invoices=one)
        assert order.notify_address["label"] == "Elbe Customs Brokers GmbH"
        assert export_data(one)["boxes"]["notify"] == (
            "Elbe Customs Brokers GmbH",
            ["Bei St. Annen 2", "20457 Hamburg, Germany"],
        )
    so = call(seller, "post", url(w), _usd_order(w, notify_address="nord agents")).json()
    assert so["notify_address"]["label"] == "Nord Agents"
    none = call(seller, "post", url(w), _usd_order(w, notify_address="")).json()
    assert none["notify_address"] == {}
    bad = call(seller, "post", url(w), _usd_order(w, notify_address="Nobody"))
    assert bad.status_code == 400 and "notify_address" in bad.json()
