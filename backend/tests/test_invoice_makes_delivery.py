"""Pick List straight to Sales Invoice (Sidharth, 2026-12-17, previews in
mockups/invoice-makes-delivery): "Create ▾ › Sales Invoice" on a picked list
makes a draft invoice with a draft delivery note behind it. The invoice's
"Goods Going Out" box changes the note's bins and "Why Not Sent"; its Submit
submits the note first (same date and transport) and its Cancel cancels the
note too. The delivery note cannot be changed or submitted on its own."""

from decimal import Decimal

import pytest

from posting.models import GLEntry, StockMove
from selling.models import DeliveryNote, PickList, SalesInvoice
from tenancy.context import use_tenant
from tests.test_delivery_notes import LATER, books, picked_list  # noqa: F401
from tests.test_pick_lists import receive
from tests.test_sales_invoices import body, entries, sales_ledger
from tests.test_sales_orders import (  # noqa: F401  (fixtures)
    TODAY,
    call,
    owner,
    seller,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def new_invoice(client, pl):
    made = call(client, "post", f"pick-lists/{pl['id']}/sales-invoice/", {})
    assert made.status_code in (200, 201), made.json()
    return made.json()


def goods(inv, qty=None, reason=None):
    """The "Goods Going Out" rows of the invoice's one note, as the screen sends them."""
    [note] = inv["goods"]
    line = note["lines"][0]
    bins = [
        {
            "line": ln["id"],
            "location": b["location"],
            "batch": b["batch"],
            "package": b["package"],
            "qty": qty if qty is not None else b["qty"],
        }
        for ln in note["lines"]
        for b in ln["bins"]
    ]
    reasons = [{"line": line["id"], "reason": reason}] if reason else []
    return [{"note": note["id"], "bins": bins, "reasons": reasons}]


def test_pick_list_to_invoice_in_one_submit(seller, owner, books):  # noqa: F811
    w = books
    sales_ledger(w)
    receive(w, w["bin"], "300", "A-LATE", LATER)  # at 10 a packet
    so, pl = picked_list(seller, w, cases="10")  # 240 packets
    inv = new_invoice(seller, pl)
    assert inv["status"] == "draft" and inv["made_by_invoice"] is True
    assert inv["pick_list_number"] == pl["number"]
    [note] = inv["goods"]
    assert note["status"] == "draft" and note["made_by_invoice"] is True
    assert note["lines"][0]["bins"][0]["batch_number"] == "A-LATE"
    assert [(ln["qty"], ln["rate"]) for ln in inv["lines"]] == [("10", "2280")]
    # The same list gives the same draft.
    assert new_invoice(seller, pl)["id"] == inv["id"]
    # The note is changed and submitted only through its invoice.
    alone = call(seller, "post", f"delivery-notes/{note['id']}/submit/", {})
    assert alone.status_code == 400 and "Sales Invoice" in str(alone.json())
    # The draft's posting shows the cost straight from stock, by FIFO now.
    preview = call(seller, "get", f"sales-invoices/{inv['id']}/ledger-posting/").json()
    rows = {(r["ledger_name"], r["debit"], r["credit"]) for r in preview["rows"]}
    assert ("Cost of Tea", "2400.00", "0.00") in rows and ("Stock", "0.00", "2400.00") in rows

    done = call(
        seller,
        "patch",
        f"sales-invoices/{inv['id']}/",
        body(inv, vehicle_no="WB11D2290", goods=goods(inv), submit=True),
    )
    assert done.status_code == 200, done.json()
    billed = done.json()
    assert billed["status"] == "submitted" and billed["cost_total"] == "2400.00"
    with use_tenant(w["tenant"]):
        n = DeliveryNote.objects.get(pk=note["id"])
        assert n.status == "submitted" and "/DC/" in n.number
        assert n.note_date == TODAY and n.vehicle_no == "WB11D2290"
        assert PickList.objects.get(pk=pl["id"]).status == PickList.DELIVERED
        moves = StockMove.objects.filter(voucher_type="delivery_note", voucher_id=n.pk)
        assert [m.qty for m in moves] == [Decimal("-240")]
        # Goods Delivered but Bills not Made nets to zero the same day.
        both = GLEntry.objects.filter(
            voucher_type__in=["delivery_note", "sales_invoice"],
            voucher_id__in=[n.pk, inv["id"]],
            ledger__name="Goods Delivered but Bills not Made",
        )
        assert sum(e.debit - e.credit for e in both) == 0
    assert ("Cost of Tea", Decimal("2400.00"), Decimal("0.00")) in entries(w, inv["id"])
    order = call(seller, "get", f"sales-orders/{so['id']}/").json()
    assert order["status"] == "delivered"

    # Cancel takes the note with it: goods back, list picked again.
    back = call(owner, "post", f"sales-invoices/{inv['id']}/cancel/", {"reason": "Wrong"})
    assert back.status_code == 200, back.json()
    with use_tenant(w["tenant"]):
        assert DeliveryNote.objects.get(pk=note["id"]).status == "cancelled"
        assert PickList.objects.get(pk=pl["id"]).status == PickList.PICKED
    again = new_invoice(seller, pl)
    assert again["id"] != inv["id"] and again["goods"][0]["id"] != note["id"]


def test_sending_less_needs_a_reason_on_the_invoice(seller, books):  # noqa: F811
    w = books
    sales_ledger(w)
    receive(w, w["bin"], "300", "A-LATE", LATER)
    so, pl = picked_list(seller, w, cases="10")
    inv = new_invoice(seller, pl)
    saved = call(
        seller, "patch", f"sales-invoices/{inv['id']}/", body(inv, goods=goods(inv, "120"))
    )
    assert saved.status_code == 200, saved.json()
    inv = saved.json()
    assert [ln["qty"] for ln in inv["lines"]] == ["5"]
    assert inv["goods"][0]["lines"][0]["picked"] == "10"
    refused = call(seller, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert refused.status_code == 400
    assert 'Choose "Why Not Sent"' in refused.json()["problems"][0]["text"]
    with use_tenant(w["tenant"]):
        assert SalesInvoice.objects.get(pk=inv["id"]).status == "draft"
    done = call(
        seller,
        "patch",
        f"sales-invoices/{inv['id']}/",
        body(inv, goods=goods(inv, "120", "Truck Full"), submit=True),
    )
    assert done.status_code == 200, done.json()
    order = call(seller, "get", f"sales-orders/{so['id']}/").json()
    assert order["status"] == "part_delivered" and order["lines"][0]["pending_qty"] == "5"
    with use_tenant(w["tenant"]):
        balance = PickList.objects.get(balance_of__invoices=inv["id"])
        assert balance.status == PickList.PICKED
    # The balance gets its own invoice from its picked list.
    second = new_invoice(seller, {"id": balance.pk})
    assert [ln["qty"] for ln in second["lines"]] == ["5"]


def test_add_pick_lists_puts_two_on_one_invoice(seller, books):  # noqa: F811
    w = books
    receive(w, w["bin"], "600", "A-LATE", LATER)
    _so1, pl1 = picked_list(seller, w, cases="5")
    _so2, pl2 = picked_list(seller, w, cases="5")
    inv = new_invoice(seller, pl1)
    more = call(seller, "get", f"sales-invoices/{inv['id']}/more-notes/").json()
    assert [(m["kind"], m["id"]) for m in more] == [("pick_list", pl2["id"])]
    saved = call(seller, "patch", f"sales-invoices/{inv['id']}/", body(inv, pick_lists=[pl2["id"]]))
    assert saved.status_code == 200, saved.json()
    both = saved.json()
    assert len(both["goods"]) == 2 and [ln["qty"] for ln in both["lines"]] == ["5", "5"]
    # Taking one off frees its list for another invoice.
    keep = [both["goods"][0]["id"]]
    saved = call(seller, "patch", f"sales-invoices/{inv['id']}/", body(both, delivery_notes=keep))
    assert saved.status_code == 200, saved.json()
    assert len(saved.json()["goods"]) == 1
    assert new_invoice(seller, pl2)["id"] != inv["id"]
