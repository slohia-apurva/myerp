"""Bill and Hold (Sidharth, 2026-12-01, previews mockups/bill-and-hold): goods bought
for one customer are billed to them and kept at our factory as their own
"Customer Provided" item. The sales order buys what free stock cannot give; the goods
receipt's Submit makes and submits the delivery note and the customer's stock
receipt (same bins, same bag numbers) and leaves a draft invoice."""

from decimal import Decimal

import pytest

from buying.models import PurchaseOrder
from core.models import Item, ItemUnit, Ledger, Package, Party
from posting.models import StockMove
from selling.models import DeliveryNote, PickList, SalesInvoice
from stock.models import CustomerStock
from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_sales_orders import (  # noqa: F401  (fixtures)
    TODAY,
    call,
    order,
    owner,
    url,
    world,
)
from tests.test_stock_check import planned  # noqa: F401  (fixture)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def held(planned, books):  # noqa: F811
    """Green Tea bought for Organic Harvest Foods, held as their own item."""
    w = planned
    with use_tenant(w["tenant"]):
        tea = Item.objects.get(pk=w["tea"])
        party = Ledger.objects.get(pk=w["local"]).party
        twin = Item.objects.create(
            item_number="IT-009001",
            name="OHF Green Tea (customer's)",
            hsn="0902",
            item_group=tea.item_group,
            brand=tea.brand,
            stock_unit=tea.stock_unit,
            default_request_type=Item.CUSTOMER_PROVIDED,
            customer=party,
        )
        ItemUnit.objects.create(item=twin, unit=tea.stock_unit, factor=1, whole_numbers=True)
        tea.default_request_type = Item.PURCHASE_FOR_CUSTOMER
        tea.customer_item = twin
        tea.min_order_qty = None
        tea.save()
    return {**w, "twin": twin.pk, "party": party.pk}


def receive_po(client, w, po_id):
    """The supplier's goods for the order: 2 bags of 120 packets in the bin."""
    po = call(client, "get", f"purchase-orders/{po_id}/").json()
    [line] = po["lines"]
    body = {
        "supplier": po["supplier"],
        "branch": w["branch"],
        "receipt_date": TODAY.isoformat(),
        "orders": [po_id],
        "challan_no": "LS/77",
        "lines": [
            {
                "order_line": line["id"],
                "received_qty": line["qty"],
                "putaways": [
                    {
                        "location": w["bin"],
                        "qty": "0",
                        "packages": 2,
                        "package_type": "bag",
                        "package_qty": "5",
                    },
                ],  # fmt: skip
            }
        ],
        "submit": True,
    }
    done = call(client, "post", f"companies/{w['company']}/goods-receipts/", body)
    assert done.status_code == 201, done.json()
    return done.json()


def test_a_receipt_bills_and_holds_the_goods_for_the_customer(owner, held):  # noqa: F811
    w = held
    lines = [{"item": w["tea"], "unit": w["case"], "qty": "10", "rate": "2280"}]
    so = call(owner, "post", url(w), order(w, lines=lines, submit=True))
    assert so.status_code == 201, so.json()
    so = so.json()
    assert so["bill_and_hold"] is True and so["status"] == "ordered"
    # No pick list for the stores; a draft PO for the full 10 cartons, tied to the order.
    [po] = so["purchase_orders"]
    with use_tenant(w["tenant"]):
        assert not PickList.objects.filter(order_id=so["id"]).exists()
        made = PurchaseOrder.objects.get(pk=po["id"])
        assert made.sales_order_id == so["id"]
        assert [ln.qty for ln in made.lines.all()] == [Decimal("10")]
    sent = call(owner, "post", f"purchase-orders/{po['id']}/submit/")
    assert sent.status_code == 200, sent.json()

    grn = receive_po(owner, w, po["id"])
    [done] = grn["bill_and_hold"]
    assert done["error"] == "", done
    bags = [b["number"] for b in grn["packages"]]
    # The receipt still shows the bags as they came in, with the customer's code.
    assert {(b["item_number"], b["customer_item_number"], b["held"]) for b in grn["packages"]} == {
        ("ITEM-81", "IT-009001", True)
    }
    with use_tenant(w["tenant"]):
        note = DeliveryNote.objects.get(pk=done["delivery_note"])
        assert (note.status, note.bill_and_hold, note.transporter_id) == ("submitted", True, None)
        receipt = CustomerStock.objects.get(pk=done["stock_receipt"])
        assert (receipt.status, receipt.delivery_note_id) == ("submitted", note.pk)
        assert [(ln.item_id, ln.qty) for ln in receipt.lines.all()] == [
            (w["twin"], Decimal("120")),
            (w["twin"], Decimal("120")),
        ]
        # Our stock went out; the customer holds their own item in the same bin.
        ours = StockMove.objects.filter(item_id=w["tea"], location_id=w["bin"], owner=None)
        assert sum(m.qty for m in ours) == 0
        theirs = StockMove.objects.filter(item_id=w["twin"], owner_id=w["party"])
        assert sum(m.qty for m in theirs) == 240
        # The same bags, same numbers, are now the customer's item.
        moved = Package.objects.filter(number__in=bags).order_by("seq")
        assert [(k.item_id, k.status, k.left_qty) for k in moved] == [
            (w["twin"], "in_stock", Decimal("120")),
            (w["twin"], "in_stock", Decimal("120")),
        ]
        inv = SalesInvoice.objects.get(pk=done["invoice"])
        assert inv.status == "draft" and list(inv.delivery_notes.all()) == [note]
    assert call(owner, "get", f"sales-orders/{so['id']}/").json()["status"] == "delivered"
    seen = call(owner, "get", f"delivery-notes/{note.pk}/").json()
    assert seen["stock_receipts"][0]["number"] == receipt.number

    # The receipt goes back only with its note; the note only after its invoice.
    refused = call(owner, "post", f"customer-stock/{receipt.pk}/cancel/", {"reason": "x"})
    assert "Delivery Note" in refused.json()["detail"]
    gone = call(owner, "post", f"sales-invoices/{inv.pk}/cancel/", {"reason": "Redo"})
    assert gone.status_code == 200, gone.json()
    back = call(owner, "post", f"delivery-notes/{note.pk}/cancel/", {"reason": "Redo"})
    assert back.status_code == 200, back.json()
    with use_tenant(w["tenant"]):
        receipt.refresh_from_db()
        assert receipt.status == "cancelled"
        again = Package.objects.filter(number__in=bags)
        assert {(k.item_id, k.status) for k in again} == {(w["tea"], "in_stock")}
        ours = StockMove.objects.filter(item_id=w["tea"], location_id=w["bin"], owner=None)
        assert sum(m.qty for m in ours) == 240
        assert PickList.objects.get(delivery_notes=note).status == "cancelled"


def test_bill_and_hold_needs_items_bought_for_that_customer(owner, held):  # noqa: F811
    """Sidharth, 2026-12-10 (preview mockups/bill-and-hold/4): the items alone make an
    order Bill and Hold; a "bill_and_hold" sent by the form is ignored."""
    w = held
    lines = [{"item": w["loose"], "unit": w["kg"], "qty": "5", "rate": "400"}]
    plain = call(owner, "post", url(w), {**order(w, lines=lines), "bill_and_hold": True})
    assert plain.status_code == 201, plain.json()
    assert plain.json()["bill_and_hold"] is False
    with use_tenant(w["tenant"]):
        other = Party.objects.create(name="Someone Else", customer_number="CUST-0777")
        Item.objects.filter(pk=w["twin"]).update(customer=other)
    tea = [{"item": w["tea"], "unit": w["case"], "qty": "1", "rate": "2280"}]
    refused = call(owner, "post", url(w), order(w, lines=tea))
    assert "belongs to Someone Else" in str(refused.json()["lines"])


def test_bill_and_hold_now_takes_what_we_hold(owner, held):  # noqa: F811
    """When a receipt could not do it (or the goods were already here), the order's
    "Bill and Hold Now" holds our stock of its items."""
    from tests.test_sales_orders import stock_in

    w = held
    lines = [{"item": w["tea"], "unit": w["case"], "qty": "5", "rate": "2280"}]
    so = call(owner, "post", url(w), order(w, lines=lines, submit=True))
    so = so.json()
    stock_in(w, "bin", "120")
    done = call(owner, "post", f"sales-orders/{so['id']}/bill-and-hold/", {})
    assert done.status_code == 200, done.json()
    held_now = done.json()["held"]
    with use_tenant(w["tenant"]):
        receipt = CustomerStock.objects.get(pk=held_now["stock_receipt"])
        assert sum(ln.qty for ln in receipt.lines.all()) == 120
    assert done.json()["status"] == "delivered"
    none_left = call(owner, "post", f"sales-orders/{so['id']}/bill-and-hold/", {})
    assert none_left.status_code == 400


def test_bill_and_hold_buys_only_what_stock_cannot_give(owner, held):  # noqa: F811
    """Sidharth, 2026-12-08: free stock is used first; the tied PO is only for the
    shortage, and none is made when stock covers the order."""
    from tests.test_sales_orders import stock_in

    w = held
    stock_in(w, "bin", "120")  # 5 cartons of 24 packets
    lines = [{"item": w["tea"], "unit": w["case"], "qty": "10", "rate": "2280"}]
    so = call(owner, "post", url(w), order(w, lines=lines, submit=True))
    assert so.status_code == 201, so.json()
    so = so.json()
    [po] = so["purchase_orders"]
    with use_tenant(w["tenant"]):
        made = PurchaseOrder.objects.get(pk=po["id"])
        assert [ln.qty for ln in made.lines.all()] == [Decimal("5")]
    [note] = so["shortages"]
    assert (note["action"], note["short"], note["from_stock"]) == ("po", "120", "120")

    # A second order of 1 carton: the stock is spoken for, so it is bought too.
    one = [{"item": w["tea"], "unit": w["case"], "qty": "1", "rate": "2280"}]
    again = call(owner, "post", url(w), order(w, lines=one, submit=True))
    [po2] = again.json()["purchase_orders"]
    with use_tenant(w["tenant"]):
        assert [ln.qty for ln in PurchaseOrder.objects.get(pk=po2["id"]).lines.all()] == [
            Decimal("1")
        ]


def test_bill_and_hold_covered_by_stock_buys_nothing(owner, held):  # noqa: F811
    from tests.test_sales_orders import stock_in

    w = held
    stock_in(w, "bin", "240")
    lines = [{"item": w["tea"], "unit": w["case"], "qty": "5", "rate": "2280"}]
    so = call(owner, "post", url(w), order(w, lines=lines, submit=True))
    so = so.json()
    assert so["purchase_orders"] == []
    [note] = so["shortages"]
    assert (note["action"], note["from_stock"]) == ("ok", "120")
    done = call(owner, "post", f"sales-orders/{so['id']}/bill-and-hold/", {})
    assert done.status_code == 200, done.json()
    assert done.json()["status"] == "delivered"


def test_a_receipt_still_goes_in_when_the_goods_cannot_be_held(owner, held):  # noqa: F811
    """Here the company wants a file on every delivery note: the receipt is kept,
    the reason is on it, and the Sales people get a bell notice."""
    from core.models import Company, Notification

    w = held
    with use_tenant(w["tenant"]):
        Company.objects.filter(pk=w["company"]).update(attachments_required=["delivery_note"])
    lines = [{"item": w["tea"], "unit": w["case"], "qty": "10", "rate": "2280"}]
    so = call(owner, "post", url(w), order(w, lines=lines, submit=True))
    [po] = so.json()["purchase_orders"]
    call(owner, "post", f"purchase-orders/{po['id']}/submit/")
    grn = receive_po(owner, w, po["id"])
    assert grn["status"] == "submitted"
    [failed] = grn["bill_and_hold"]
    assert failed["error"] and not failed.get("delivery_note")
    with use_tenant(w["tenant"]):
        assert not DeliveryNote.objects.filter(order_id=so.json()["id"]).exists()
        assert Notification.objects.filter(title__startswith="Bill and Hold not done").exists()


@pytest.fixture
def _secrets_key(settings):
    from cryptography.fernet import Fernet

    settings.MYERP_SECRETS_KEY = Fernet.generate_key().decode()


def test_the_submitted_invoice_offers_the_held_goods_mail(owner, held, _secrets_key):  # noqa: F811
    """After Submit the invoice shows "Not mailed yet"; the draft mail lists the
    goods with both codes and the statement; it goes only when sent."""
    from django.core import mail as outbox

    from core import secrets
    from core.models import MailAccount, PartyContact
    from tests.test_sales_invoices import sales_ledger

    w = held
    sales_ledger(w)
    lines = [{"item": w["tea"], "unit": w["case"], "qty": "10", "rate": "2280"}]
    so = call(owner, "post", url(w), order(w, lines=lines, submit=True))
    [po] = so.json()["purchase_orders"]
    call(owner, "post", f"purchase-orders/{po['id']}/submit/")
    [done] = receive_po(owner, w, po["id"])["bill_and_hold"]
    inv = done["invoice"]
    link = f"sales-invoices/{inv}/held-mail/"
    assert call(owner, "get", link).status_code == 400  # still a draft
    sent = call(owner, "post", f"sales-invoices/{inv}/submit/")
    assert sent.status_code == 200, sent.json()
    seen = sent.json()
    assert seen["bill_and_hold"] is True and seen["hold_mail"] is None

    with use_tenant(w["tenant"]):
        PartyContact.objects.create(party_id=w["party"], name="OHF Purchase", email="p@ohf.in")
        MailAccount.objects.create(
            company_id=w["company"], address="accounts@x.in", from_name="Accounts",
            password=secrets.lock("app-password"),
        )  # fmt: skip
    draft = call(owner, "get", link).json()
    assert draft["mail_ready"] is True
    assert draft["to"] == [{"name": "OHF Purchase", "email": "p@ohf.in"}]
    assert seen["number"] in draft["subject"] and seen["number"] in draft["message"]
    [row] = draft["rows"]
    assert (row["their_item"], row["bags"]) == ("OHF Green Tea (customer's) IT-009001", 2)
    assert row["our_item"].endswith("ITEM-81") and row["qty"].startswith("240 ")
    assert "Your total held with us now: OHF Green Tea (customer's) 240" in draft["closing"]
    pdf = call(owner, "get", f"sales-invoices/{inv}/held-stock/")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    # One line per item of theirs with us above the lots (mockups/held-stock-totals/2).
    from selling.held_mail import statement_sheets

    with use_tenant(w["tenant"]):
        goods, lots = statement_sheets(SalesInvoice.objects.get(pk=inv))
    assert goods["title"] == "All Your Goods With Us" and lots["title"] == "Lots Held"
    [item] = goods["rows"]
    assert item[0].startswith("OHF Green Tea (customer's) IT-009001 (our ")
    assert item[1:3] == ["Bill and Hold", "1"] and item[4].startswith("240 ")
    assert lots["text"] == [4] and not any(r[3].startswith("Total") for r in lots["rows"])

    body = {
        "to": ["p@ohf.in"],
        "cc": [],
        "subject": draft["subject"],
        "message": draft["message"],
        "closing": draft["closing"],
        "attach": ["invoice", "statement"],
    }
    mailed = call(owner, "post", link, body)
    assert mailed.status_code == 200, mailed.json()
    m = outbox.outbox[-1]
    assert m.to == ["p@ohf.in"] and len(m.attachments) == 2
    assert "IT-009001" in m.body and "Dear OHF Purchase" in m.body
    again = call(owner, "get", f"sales-invoices/{inv}/").json()
    assert "p@ohf.in" in again["hold_mail"]["text"]


def test_sale_and_ca_stock_items_make_the_order_bill_and_hold(owner, held):  # noqa: F811
    """Sidharth, 2026-12-08 (preview mockups/pick-when-in-stock/2-v2): an item of
    Main Fulfilment "Purchase for Customer (Bill and Hold)" is never sent, so its order
    is Bill and Hold by itself; goods to be sent go on an order of their own."""
    w = held
    tea = {"item": w["tea"], "unit": w["case"], "qty": "1", "rate": "2280"}
    made = call(owner, "post", url(w), order(w, lines=[tea]))
    assert made.status_code == 201, made.json()
    assert made.json()["bill_and_hold"] is True
    loose = {"item": w["loose"], "unit": w["kg"], "qty": "5", "rate": "400"}
    mixed = call(owner, "post", url(w), order(w, lines=[tea, loose]))
    assert mixed.status_code == 400
    assert "on a separate order: it is held for the customer, not sent" in str(
        mixed.json()["lines"]
    )


def test_a_po_line_with_no_rate_warns_on_the_order_and_stops_submit(owner, held):  # noqa: F811
    """Sidharth, 2026-12-30: a draft PO made for an item with no supplier price
    comes in at rate 0; the sales order says so and the PO cannot be submitted."""
    w = held
    lines = [{"item": w["tea"], "unit": w["case"], "qty": "10", "rate": "2280"}]
    so = call(owner, "post", url(w), order(w, lines=lines, submit=True)).json()
    [po] = so["purchase_orders"]
    assert po["no_rate"] == []
    with use_tenant(w["tenant"]):
        PurchaseOrder.objects.get(pk=po["id"]).lines.update(rate=0)
    seen = call(owner, "get", f"sales-orders/{so['id']}/").json()
    assert seen["purchase_orders"][0]["no_rate"] == ["Green Tea 100 g"]
    stopped = call(owner, "post", f"purchase-orders/{po['id']}/submit/")
    assert stopped.status_code == 400
    assert stopped.json()["lines"] == [
        "Line 1: Green Tea 100 g has no rate. Put in the rate, or set the supplier's price for it "
        "and pick the item again."
    ]


def test_sales_prints_show_name_code_and_sales_description(owner, held):  # noqa: F811
    """Sidharth, 2026-12-30: a sales print line reads as the item master has it,
    name and code, then the Sales Description, then the customer's own item code
    (Customer Names); the Bill and Hold "Customer Item …" line stays on our
    purchase papers only."""
    import os

    from buying.po_pdf import order_pdf
    from core.models import PartyItemName
    from selling import customer_mail, delivery
    from selling import invoices as inv_api

    w = held
    with use_tenant(w["tenant"]):
        Item.objects.filter(pk=w["tea"]).update(sales_description="Packed in 50 GSM paper")
        PartyItemName.objects.create(item_id=w["tea"], party_id=w["party"], code="OHF-GT-10")
    lines = [{"item": w["tea"], "unit": w["case"], "qty": "10", "rate": "2280"}]
    so = call(owner, "post", url(w), order(w, lines=lines, submit=True)).json()
    [po] = so["purchase_orders"]
    call(owner, "post", f"purchase-orders/{po['id']}/submit/")
    [done] = receive_po(owner, w, po["id"])["bill_and_hold"]
    with use_tenant(w["tenant"]):
        from selling.models import SalesOrder

        data = customer_mail.print_data(SalesOrder.objects.get(pk=so["id"]))
        [line] = data["lines"]
        assert "held_as" not in line and line["description"] == "Packed in 50 GSM paper"
        assert line["customer_code"] == "OHF-GT-10"
        if out := os.environ.get("MYERP_PREVIEW_PDF"):
            with open(out, "wb") as f:
                f.write(order_pdf(data))
        [line] = inv_api.print_data(SalesInvoice.objects.get(pk=done["invoice"]))["lines"]
        assert "held_as" not in line and line["customer_code"] == "OHF-GT-10"
        assert line["description"].startswith("Packed in 50 GSM paper")
        note = delivery.note_out(DeliveryNote.objects.get(pk=done["delivery_note"]))
        [line] = note["lines"]
        cell = delivery._item_cell({**line, "customer_code": "OHF-GT-10"})
        assert cell == (
            f"{line['item_name']} · {line['item_number']}\nPacked in 50 GSM paper\n"
            "Your Item Code OHF-GT-10"
        )
        pdf = delivery.note_pdf(DeliveryNote.objects.get(pk=done["delivery_note"]))
        assert pdf.content[:4] == b"%PDF"
        assert "Customer Item" not in cell
