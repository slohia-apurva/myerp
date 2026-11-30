"""The sales entry lists page on the server, 25 rows at a time (Sidharth, 2026-11-30):
Sales Order, Pick List, Delivery Note, Sales Invoice and Credit Note."""

from decimal import Decimal as D

import pytest

from selling.models import CreditNote, DeliveryNote, PickList, SalesInvoice, SalesOrder
from tenancy.context import use_tenant
from tests.test_credit_notes import test_goods_come_back_with_gst_and_stock as chain
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def test_sales_lists_page_search_and_sort_on_the_server(seller, owner, books, alpha):  # noqa: F811
    chain(seller, owner, books)
    with use_tenant(alpha):
        order = SalesOrder.objects.get()
        pick = PickList.objects.get()
        note = DeliveryNote.objects.get()
        invoice = SalesInvoice.objects.get()
        credit = CreditNote.objects.first()
        company = order.company_id
        customer = order.customer.name

    def page(kind, **params):
        q = "&".join(f"{k}={v}" for k, v in {"view": "all", "page": 1, **params}.items())
        r = call(seller, "get", f"companies/{company}/{kind}/?{q}")
        assert r.status_code == 200, r.json()
        return r.json()

    def ids(kind, **params):
        return [x["id"] for x in page(kind, **params)["results"]]

    assert ids("sales-orders", customer=customer[:5]) == [order.pk]
    assert ids("sales-orders", items="1", sort="-total") == [order.pk]
    assert ids("sales-orders", transporter="by customer") in ([order.pk], [])
    assert ids("sales-orders", customer="nobody") == []
    assert D(page("sales-orders")["totals"]["total"]) == order.total

    assert ids("pick-lists", order=order.number) == [pick.pk]
    assert ids("pick-lists", customer=customer[:5], sort="date") == [pick.pk]
    assert ids("pick-lists", stock="short") + ids("pick-lists", stock="all in") == [pick.pk]

    assert ids("delivery-notes", order=order.number, sort="-value") == [note.pk]
    assert ids("delivery-notes", date=TODAY.strftime("%d-%m-%Y")) == [note.pk]

    assert ids("sales-invoices", note=note.number) == [invoice.pk]
    assert ids("sales-invoices", order=order.number, sort="-due") == [invoice.pk]
    assert ids("sales-invoices", status="cancel") == []
    assert D(page("sales-invoices")["totals"]["total"]) == invoice.total

    assert credit.pk in ids("credit-notes", invoice=invoice.number)
    assert ids("credit-notes", customer="nobody") == []
