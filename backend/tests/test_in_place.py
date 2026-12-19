"""Goods Stay in Place (Sidharth, 2026-12-04, previews mockups/inter-company/1-3): one
group company sells stock to another at shared premises. The order picks at once and
makes the delivery note; its Submit makes the draft invoice; the invoice's Submit (an
Owner) makes and submits the buying company's purchase order, goods receipt (same
bins, batches and bag numbers) and bill; cancelling the invoice takes them back."""

from decimal import Decimal

import pytest

from buying.models import GoodsReceipt, PurchaseInvoice, PurchaseOrder
from core.companies import create_company
from core.models import (
    Attachment,
    Branch,
    Company,
    Item,
    ItemGroupAccount,
    Ledger,
    LedgerGroup,
    Package,
    WarehouseLocation,
)
from posting.models import StockMove
from selling.models import DeliveryNote, SalesInvoice
from tenancy.context import use_tenant
from tests.test_delivery_notes import LATER, books  # noqa: F401  (fixture)
from tests.test_delivery_notes import body as note_body
from tests.test_pick_lists import receive
from tests.test_sales_invoices import sales_ledger
from tests.test_sales_orders import (  # noqa: F401  (fixtures)
    TODAY,
    call,
    gstin,
    order,
    owner,
    seller,
    url,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def group(books, owner):  # noqa: F811
    """The LLP (world's company) and Apurva Organics Ltd at the same premises."""
    w = books
    with use_tenant(w["tenant"]):
        llp = Company.objects.get(pk=w["company"])
        llp.gstin = gstin("27", "AAWFA1234K")
        llp.save(update_fields=["gstin"])
        ltd = create_company(
            name="Apurva Organics Ltd", state_code="27", gstin=gstin("27", "AACCA7502N")
        )
        tea = Item.objects.get(pk=w["tea"])
        stock = Ledger.objects.create(
            company=ltd,
            group=LedgerGroup.objects.get(company=ltd, code="stock_in_hand"),
            name="Stock",
        )
        cogs = Ledger.objects.create(
            company=ltd,
            group=LedgerGroup.objects.get(company=ltd, code="direct_expenses"),
            name="Cost of Tea",
        )
        ItemGroupAccount.objects.create(
            group=tea.item_group, company=ltd, stock_ledger=stock, cogs_ledger=cogs
        )
        ltd_branch = ltd.branches.get(is_head_office=True)
    sales_ledger(w)
    path = f"companies/{w['company']}/group-companies/"
    made = call(owner, "post", path, {"action": "make_parties", "company": ltd.pk})
    assert made.status_code == 200, made.json()
    other = next(o for o in made.json()["others"] if o["id"] == ltd.pk)
    paired = call(
        owner, "post", path, {"action": "pair", "branch": w["branch"], "partner": ltd_branch.pk}
    )
    assert paired.status_code == 200, paired.json()
    receive(w, w["bin"], "300", "A-LATE", LATER)  # 300 packets at 10
    return {
        **w,
        "ltd": ltd.pk,
        "ltd_branch": ltd_branch.pk,
        "buyer": other["customer_here"]["id"],
        "supplier_there": other["supplier_there"]["id"],
    }


def in_place_order(client, g, cases="10", **more):
    lines = [{"item": g["tea"], "unit": g["case"], "qty": cases, "rate": "2280"}]
    return call(
        client,
        "post",
        url(g),
        {**order(g, customer="buyer", lines=lines), "in_place": True, "submit": True, **more},
    )


def test_only_a_group_company_at_shared_premises(owner, group):  # noqa: F811
    g = group
    lines = [{"item": g["tea"], "unit": g["case"], "qty": "1", "rate": "2280"}]
    res = call(owner, "post", url(g), {**order(g, customer="local", lines=lines), "in_place": True})
    assert res.status_code == 400
    assert "not one of our group companies" in str(res.json())
    # The whole order must be free at the branch.
    res = in_place_order(owner, g, cases="20")  # 480 packets, 300 there
    assert res.status_code == 400
    assert "free at" in str(res.json())


def test_the_form_offers_the_tick_only_for_group_companies(owner, group):  # noqa: F811
    """Sidharth, 2026-12-19: an outside customer's order never shows the tick."""
    g = group
    res = call(owner, "get", f"companies/{g['company']}/sales-orders/setup/")
    assert res.status_code == 200, res.json()
    flags = {c["id"]: c["group_company"] for c in res.json()["customers"]}
    assert flags[g["buyer"]] is True
    assert flags[g["local"]] is False


def test_an_owner_submits_it(seller, group):  # noqa: F811
    res = in_place_order(seller, group)
    assert res.status_code == 403


def test_sale_makes_the_buyers_order_receipt_and_bill(owner, group):  # noqa: F811
    g = group
    res = in_place_order(owner, g)
    assert res.status_code == 201, res.json()
    so = res.json()
    assert so["in_place"] is True and so["status"] == "ordered"
    with use_tenant(g["tenant"]):
        n = DeliveryNote.objects.get(order_id=so["id"])
        assert n.in_place and n.status == "draft" and n.transporter_id is None
    note = call(owner, "get", f"delivery-notes/{n.pk}/").json()
    assert note["in_place"] is True and note["made_by_invoice"] is True
    # The draft invoice is made with the order (2026-12-17): the note is behind it.
    with use_tenant(g["tenant"]):
        inv = SalesInvoice.objects.get(delivery_notes=n)
        assert inv.status == "draft"
    alone = call(owner, "patch", f"delivery-notes/{n.pk}/", note_body(note, submit=True))
    assert alone.status_code == 400 and "Sales Invoice" in str(alone.json())
    done = call(owner, "post", f"sales-invoices/{inv.pk}/submit/", {})
    assert done.status_code == 200, done.json()
    si = done.json()
    made = si["in_place_made"]
    assert si["in_place"] is True and made["company_name"] == "Apurva Organics Ltd"

    with use_tenant(g["tenant"]):
        po = PurchaseOrder.objects.get(pk=made["purchase_order"])
        r = GoodsReceipt.objects.get(pk=made["goods_receipt"])
        pi = PurchaseInvoice.objects.get(pk=made["purchase_invoice"])
        assert po.company_id == g["ltd"] and po.status == "received"
        assert r.status == "submitted" and r.branch_id == g["ltd_branch"]
        assert pi.status == "submitted" and pi.bill_no == si["number"]
        assert pi.total == Decimal(si["total"]) == Decimal("23940.00")
        assert pi.supplier_id == g["supplier_there"]
        # The goods went into the same bin, by name, in the Ltd's branch.
        moves = StockMove.objects.filter(voucher_type="goods_receipt", voucher_id=r.pk)
        [move] = moves
        assert move.qty == 240 and move.batch.number == "A-LATE"
        assert move.location.name == "FG-R1-B1" and move.location.branch_id == g["ltd_branch"]
        assert move.location.parent.name == "FG-R1"
        assert move.value == Decimal("22800.00")  # at the transfer rate
        # The invoice's PDF is on the bill and the receipt.
        files = Attachment.objects.filter(company_id=g["ltd"], kind="invoice")
        assert {f.record_type for f in files} == {"goods_receipt", "purchase_invoice"}
        # The LLP has 60 packets left.
        left = sum(
            m.qty for m in StockMove.objects.filter(company_id=g["company"], item_id=g["tea"])
        )
        assert left == 60

    # The Ltd's entries cannot be cancelled on their own.
    alone = call(owner, "post", f"goods-receipts/{r.pk}/cancel/", {"reason": "x"})
    assert alone.status_code == 400 and "Sales Invoice" in str(alone.json())
    alone = call(owner, "post", f"purchase-invoices/{pi.pk}/cancel/", {"reason": "x"})
    assert alone.status_code == 400

    view = call(owner, "get", f"purchase-invoices/{pi.pk}/").json()
    assert view["made_by"]["invoice_number"] == si["number"]

    # Cancelling the invoice takes them back, and its note with it.
    back = call(owner, "post", f"sales-invoices/{inv.pk}/cancel/", {"reason": "Wrong rate"})
    assert back.status_code == 200, back.json()
    with use_tenant(g["tenant"]):
        assert PurchaseInvoice.objects.get(pk=pi.pk).status == "cancelled"
        assert GoodsReceipt.objects.get(pk=r.pk).status == "cancelled"
        assert PurchaseOrder.objects.get(pk=po.pk).status == "cancelled"
    with use_tenant(g["tenant"]):
        assert DeliveryNote.objects.get(pk=n.pk).status == "cancelled"


def test_bags_keep_their_numbers(owner, group):  # noqa: F811
    g = group
    with use_tenant(g["tenant"]):
        tea = Item.objects.get(pk=g["tea"])
        lot = tea.batches.get(number="A-LATE")
        loc = WarehouseLocation.objects.get(pk=g["bin"])
        for seq, qty in ((41, 120), (42, 120)):
            Package.objects.create(
                company_id=g["company"], seq=seq, number=f"PK-{seq:06d}", kind="bag", item=tea,
                batch=lot, location=loc, qty=qty, left_qty=qty, voucher_type="goods_receipt",
                voucher_id=0, voucher_number="T", position=seq - 40, of_count=2,
            )  # fmt: skip
    so = in_place_order(owner, g).json()
    with use_tenant(g["tenant"]):
        n = DeliveryNote.objects.get(order_id=so["id"])
    with use_tenant(g["tenant"]):
        inv = SalesInvoice.objects.get(delivery_notes=n)
    done = call(owner, "post", f"sales-invoices/{inv.pk}/submit/", {})
    assert done.status_code == 200, done.json()
    with use_tenant(g["tenant"]):
        theirs = Package.objects.filter(company_id=g["ltd"]).order_by("number")
        assert [(k.number, k.qty, k.status) for k in theirs] == [
            ("PK-000041", 120, "in_stock"),
            ("PK-000042", 120, "in_stock"),
        ]
        assert all(k.location.branch_id == g["ltd_branch"] for k in theirs)
        assert [k.seq for k in theirs] == [41, 42]  # the same bags, one number each
        ours = Package.objects.filter(company_id=g["company"])
        assert {k.status for k in ours} == {"used_up"}
        assert Branch.objects.get(pk=g["ltd_branch"]).locations.filter(name="FG-R1-B1").exists()
