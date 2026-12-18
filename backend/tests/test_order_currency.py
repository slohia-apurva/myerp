# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Overseas sales orders in the customer's currency (Sidharth, 2026-12-17,
decision card "Price in customer's currency", preview mockups/export-docs/2):
rates typed in USD, rupees kept at the booking rate, the invoice priced again
at the customs rate."""

import datetime
from decimal import Decimal as D

import pytest

from core.models import Currency, Ledger, Party
from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_purchase_orders import TODAY
from tests.test_sales_orders import call, order, owner, seller, url, world  # noqa: F401

IN_20 = datetime.timedelta(days=20)
pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _in_usd(w):
    with use_tenant(w["tenant"]):
        usd = Currency.objects.get_or_create(code="USD", defaults={"name": "US Dollar"})[0]
        party = Ledger.objects.get(pk=w["abroad"]).party
        Party.objects.filter(pk=party.pk).update(
            export_currency=usd, incoterm="CIF", incoterm_place="Hamburg",
            port_of_discharge="DEHAM", final_destination="Hamburg, Germany",
            advance_percent=D("30"), export_payment=Party.DP,
        )  # fmt: skip


def _usd_order(w, **more):
    return order(
        w, "abroad",
        lines=[{"item": w["tea"], "unit": w["case"], "qty": "10", "rate": "2.58"}],
        exchange_rate="88.25",
        export_details={"incoterm": "CIF", "incoterm_place": "Hamburg",
                        "port_of_loading": "inccu1", "port_of_discharge": "DEHAM",
                        "freight": "2.40", "valid_till": (TODAY + IN_20).isoformat()},
        **more,
    )  # fmt: skip


def test_order_in_the_customers_currency(seller, world):
    _in_usd(world)
    start_url = f"companies/{world['company']}/sales-orders/export-start/"
    start = call(seller, "get", f"{start_url}?customer={world['abroad']}").json()
    assert start["currency"] == "USD"
    assert start["export_details"]["incoterm"] == "CIF"
    assert start["export_details"]["advance_percent"] == "30.00"
    # The booking rate is needed.
    no_rate = call(seller, "post", url(world), {**_usd_order(world), "exchange_rate": None})
    assert "exchange_rate" in no_rate.json()
    # No charges on a foreign currency order.
    freight = [{"item": world["freight"], "basis": "fixed", "rate": "10"}]
    charged = call(seller, "post", url(world), {**_usd_order(world), "charges": freight})
    assert "charges" in charged.json()
    bad_port = _usd_order(world)
    bad_port["export_details"]["port_of_loading"] = "DEHAM"
    assert "export_details" in call(seller, "post", url(world), bad_port).json()
    made = call(seller, "post", url(world), _usd_order(world))
    assert made.status_code == 201, made.json()
    so = made.json()
    [ln] = so["lines"]
    # 10 Cartons × USD 2.58 = USD 25.80 = ₹2,276.85 at 88.25.
    assert (ln["fc_rate"], ln["fc_amount"]) == ("2.58", "25.80")
    assert (ln["rate"], ln["taxable"]) == ("227.685", "2276.85")
    assert (so["order_currency"], so["fc_total"], so["total"]) == ("USD", "25.80", "2277.00")
    assert so["export_details"]["port_of_loading"] == "INCCU1"
    # A rupee customer is untouched.
    rupee = call(seller, "post", url(world), order(world, "local")).json()
    assert (rupee["order_currency"], rupee["lines"][0]["fc_rate"]) == ("INR", None)


def test_invoice_is_priced_at_the_customs_rate(seller, books):
    from tests.test_delivery_notes import LATER, new_note
    from tests.test_delivery_notes import body as note_body
    from tests.test_pick_lists import picked, receive

    w = books
    _in_usd(w)
    receive(w, w["bin"], "300", "A-LATE", LATER)
    so = call(seller, "post", url(w), _usd_order(w, area=w["fg"])).json()
    so = call(seller, "post", f"sales-orders/{so['id']}/submit/", {}).json()
    if not so["pick_lists"]:
        call(seller, "post", f"sales-orders/{so['id']}/pick-list/", {})
        so = call(seller, "get", f"sales-orders/{so['id']}/").json()
    pl = picked(seller, so)
    assert call(seller, "post", f"pick-lists/{pl['id']}/submit/", {}).status_code == 200
    note = new_note(seller, pl)
    sent = call(seller, "patch", f"delivery-notes/{note['id']}/", note_body(note, submit=True))
    assert sent.status_code == 200, sent.json()
    inv = call(seller, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    # The invoice is in the order's currency, ports and terms from the order.
    assert (inv["export"]["currency"], inv["export"]["port_of_loading"]) == ("USD", "INCCU1")
    assert inv["export"]["terms"] == "CIF"
    export = f"sales-invoices/{inv['id']}/export/"
    other = call(
        seller, "post", export, {"currency": "EUR", "rate": "90", "port_of_loading": "INCCU1"}
    )
    assert "currency" in other.json()
    got = call(
        seller, "post", export, {"currency": "USD", "rate": "84.50", "port_of_loading": "INCCU1"}
    )
    assert got.status_code == 200, got.json()
    got = got.json()
    # USD 25.80 at the customs rate 84.50 = ₹2,180.10.
    assert (got["lines"][0]["rate"], got["lines"][0]["taxable"]) == ("218.01", "2180.10")
    assert got["total"] == "2180.00"


def test_proforma_invoice_prints_in_the_currency(seller, world):
    from selling.models import SalesOrder
    from selling.proforma import payment_terms, proforma_data

    _in_usd(world)
    so = call(seller, "post", url(world), _usd_order(world, customer_po_no="HTI-2611")).json()
    got = call(seller, "get", f"sales-orders/{so['id']}/proforma/")
    assert got.status_code == 200 and got["Content-Type"] == "application/pdf"
    with use_tenant(world["tenant"]):
        d = proforma_data(SalesOrder.objects.get(pk=so["id"]))
    assert d["doc_title"] == "PROFORMA INVOICE" and d["total"] == "25.80"
    meta = dict(d["print_meta"])
    assert meta["Terms Of Delivery"] == "CIF Hamburg (Incoterms 2020)"
    assert meta["Port Of Loading"].startswith("INCCU1 · ")
    assert meta["Buyer's Order"] == "HTI-2611"
    # 10 Cartons of 24 = 240 packets at USD 2.58 a carton = 0.1075 a packet.
    [ln] = d["lines"]
    assert (ln["qty"], ln["unit_alt"], ln["taxable"]) == ("240", "ctn", "25.80")
    assert (
        payment_terms({"advance_percent": "30", "payment": "dp"})
        == "30% advance, balance D/P at sight"
    )
    assert payment_terms({"payment": "advance"}) == "100% advance"
    # A rupee order has no proforma.
    rupee = call(seller, "post", url(world), order(world, "local")).json()
    assert call(seller, "get", f"sales-orders/{rupee['id']}/proforma/").status_code == 400
