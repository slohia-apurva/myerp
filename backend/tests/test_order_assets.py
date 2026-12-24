# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Fixed assets bought on a purchase order (Sidharth, 2026-12-24, preview
mockups/fixed-assets/3-asset-on-purchase-order-preview): an order line picks
a fixed asset (HSN or SAC and GST typed); "Create ▾ › Purchase Invoice" bills
it from the order, never through a goods receipt; the bill posts to the
asset's group ledger; the order is received once its asset lines are billed;
ordered amounts show on the asset in grey, never as cost."""

from decimal import Decimal as D

import pytest

from buying.models import PurchaseOrder
from tenancy.context import use_tenant
from tests.test_fixed_assets import add, plant, usd_supplier  # noqa: F401
from tests.test_purchase_orders import buyer, call, order, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def machine(asset_id, unit, **more):
    return {"asset": asset_id, "description": "Tea Bag Machine PT 221B\n2 heads, with tooling",
            "hsn": "84223000", "unit": unit, "qty": "1", "rate": "4250000",
            "gst_rate": "18"} | more  # fmt: skip


def erection(asset_id, unit, **more):
    return {"asset": asset_id, "description": "Erection and Commissioning", "hsn": "998719",
            "unit": unit, "qty": "1", "rate": "120000", "gst_rate": "18"} | more  # fmt: skip


def _order(client, world, asset_lines, **more):
    url = f"companies/{world['company']}/purchase-orders/"
    return call(client, "post", url, order(world, lines=[], asset_lines=asset_lines, **more))


def _bill_body(bill, lines, bill_no="KE/889", submit=True):
    return {
        "supplier": bill["supplier"],
        "branch": bill["branch"],
        "bill_no": bill_no,
        "bill_date": "2026-12-26",
        "bill_total": str(sum((D(x["amount"]) for x in lines), D(0)).quantize(D("1"))),
        "lines": [
            {
                "asset": x["asset"],
                "description": x["description"],
                "hsn": x["hsn"],
                "unit": x["unit"],
                "qty": x["qty"],
                "rate": x["rate"],
                "gst_rate": x["gst_rate"],
                "order_asset_line": x["order_asset_line"],
            }
            for x in lines
        ],  # fmt: skip
        "submit": submit,
    }


def test_an_asset_is_ordered_then_billed_from_the_order(owner, buyer, world, plant, alpha):
    from core.models import Ledger
    from posting.service import gl_balance

    a = add(owner, world, plant, name="Tea Bag Machine PT 221B #1").json()
    setup = call(buyer, "get", f"companies/{world['company']}/purchase-orders/setup/").json()
    assert [x["number"] for x in setup["assets"]] == [a["number"]]
    assert setup["can_add_assets"] is False
    pack = world["pack"]
    made = _order(buyer, world, [machine(a["id"], pack), erection(a["id"], pack)], submit=True)
    assert made.status_code == 201, made.json()
    po = made.json()
    # GST as typed, CGST + SGST within the state; the lines numbered as on screen.
    assert (po["taxable_total"], po["cgst_total"], po["sgst_total"], po["total"]) == (
        "4370000.00", "393300.00", "393300.00", "5156600.00",
    )  # fmt: skip
    assert [x["position"] for x in po["asset_lines"]] == [1, 2]
    assert po["asset_lines"][0]["group_name"] == "Plant & Machinery"
    # Nothing to receive: the bill is made from the order.
    assert (po["status"], po["receivable"], po["bill_not_received"]) == ("ordered", False, True)
    # On the asset: on order, in grey, never cost.
    got = call(owner, "get", f"fixed-assets/{a['id']}/").json()
    assert [(x["number"], x["ordered"]) for x in got["on_order"]] == [
        (po["number"], "4250000.00"),
        (po["number"], "120000.00"),
    ]
    assert got["cost"] == "0.00"
    # The asset's key fields lock once an order names it.
    assert "1 purchase order" in str(got["lock"])

    path = f"purchase-orders/{po['id']}/bill-not-received/"
    first = call(buyer, "post", path, {})
    assert first.status_code == 200, first.json()
    bill_id = first.json()["invoice"]
    assert call(buyer, "post", path, {}).json()["invoice"] == bill_id  # the same draft
    bill = call(buyer, "get", f"purchase-invoices/{bill_id}/").json()
    lines = bill["expense_lines"]
    assert [(x["what"], x["hsn"], x["qty"], x["order_number"]) for x in lines] == [
        ("Fixed asset", "84223000", "1", po["number"]),
        ("Fixed asset", "998719", "1", po["number"]),
    ]
    # The machine is billed now, the erection later.
    done = call(buyer, "patch", f"direct-bills/{bill_id}/", _bill_body(bill, lines[:1]))
    assert done.status_code == 200, done.json()
    with use_tenant(alpha):
        o = PurchaseOrder.objects.get(pk=po["id"])
        assert o.status == PurchaseOrder.PART_RECEIVED
        assert [al.billed_qty for al in o.asset_lines.all()] == [1, 0]
        assert gl_balance(Ledger.objects.get(pk=plant)) == D("4250000")
    got = call(owner, "get", f"fixed-assets/{a['id']}/").json()
    assert got["cost"] == "4250000.00"
    assert [x["ordered"] for x in got["on_order"]] == ["120000.00"]
    # A second bill takes only what is left; the machine cannot be billed twice.
    again = call(buyer, "post", path, {}).json()["invoice"]
    twice = call(buyer, "get", f"purchase-invoices/{again}/").json()
    assert [x["hsn"] for x in twice["expense_lines"]] == ["998719"]
    over = _bill_body(twice, lines[:1], bill_no="KE/890")
    refused = call(buyer, "patch", f"direct-bills/{again}/", over)
    assert refused.status_code == 400 and "still to be billed" in str(refused.json())
    # A line on a draft bill cannot be closed.
    close = f"purchase-orders/{po['id']}/asset-lines/{po['asset_lines'][1]['id']}/close/"
    held = call(owner, "post", close, {"reason": "Our own fitters erect it"})
    assert held.status_code == 400 and "draft purchase invoice" in str(held.json())
    emptied = {**_bill_body(twice, [], bill_no="KE/890", submit=False), "bill_total": None}
    assert call(buyer, "patch", f"direct-bills/{again}/", emptied).status_code == 200
    # Closing the erection line closes the order; reopening it opens it again.
    shut = call(owner, "post", close, {"reason": "Our own fitters erect it"})
    assert shut.status_code == 200, shut.json()
    assert shut.json()["status"] == "closed"
    opened = call(owner, "post", close, {"reopen": True})
    assert opened.json()["status"] == "part_received"
    # Cancelling the bill puts the machine back on order.
    cancelled = call(owner, "post", f"purchase-invoices/{bill_id}/cancel/", {"reason": "Wrong"})
    assert cancelled.status_code == 200, cancelled.json()
    with use_tenant(alpha):
        o = PurchaseOrder.objects.get(pk=po["id"])
        assert o.status == PurchaseOrder.ORDERED
        assert [al.billed_qty for al in o.asset_lines.all()] == [0, 0]


def test_an_asset_line_needs_its_hsn_gst_and_an_asset_of_this_company(buyer, owner, world, plant):
    a = add(owner, world, plant).json()
    pack = world["pack"]
    res = _order(buyer, world, [machine(a["id"], pack, hsn="", gst_rate=None)])
    assert res.status_code == 400
    text = str(res.json())
    assert "Type the HSN or SAC" in text and "Pick the GST rate" in text
    res = _order(buyer, world, [machine(a["id"], pack, gst_rate="7")])
    assert "7% is not a GST rate" in str(res.json())
    res = _order(buyer, world, [machine(a["id"] + 999, pack)])
    assert "pick a fixed asset of this company" in str(res.json())
    call(owner, "patch", f"fixed-assets/{a['id']}/", {"is_active": False})
    res = _order(buyer, world, [machine(a["id"], pack)])
    assert "is disabled" in str(res.json())


def test_an_item_line_and_an_asset_line_on_one_order(buyer, owner, world, plant, alpha):
    """Items and assets mix; the assets print after the items, with their
    description and HSN, never the FA number."""
    import pypdfium2

    from buying.api import _fresh
    from buying.po_pdf import order_pdf

    a = add(owner, world, plant).json()
    items = [{"item": world["tea"], "unit": world["kg"], "qty": "10", "rate": "180"}]
    url = f"companies/{world['company']}/purchase-orders/"
    body = order(world, lines=items, asset_lines=[machine(a["id"], world["pack"])])
    made = call(buyer, "post", url, body)
    assert made.status_code == 201, made.json()
    po = made.json()
    assert [x["position"] for x in po["asset_lines"]] == [2]
    assert po["taxable_total"] == "4251800.00"
    # Saving without "asset_lines" leaves them as they are.
    kept = call(buyer, "patch", f"purchase-orders/{po['id']}/", order(world, lines=items))
    assert kept.status_code == 200, kept.json()
    assert len(kept.json()["asset_lines"]) == 1
    # Taken off when sent empty.
    gone = call(buyer, "patch", f"purchase-orders/{po['id']}/",
                order(world, lines=items, asset_lines=[]))  # fmt: skip
    assert gone.json()["asset_lines"] == [] and gone.json()["taxable_total"] == "1800.00"
    back = call(buyer, "patch", f"purchase-orders/{po['id']}/", body).json()
    with use_tenant(alpha):
        data = _fresh(PurchaseOrder.objects.get(pk=back["id"]))
        doc = pypdfium2.PdfDocument(order_pdf(data))
    text = "\n".join(p.get_textpage().get_text_range() for p in doc)
    doc.close()
    assert "Tea Bag Machine PT 221B" in text and "84223000" in text
    assert a["number"] not in text


def test_an_imported_machine_ordered_under_epcg(owner, buyer, world, plant, alpha):
    """An order in USD: no GST on the asset line; its EPCG S.No goes to the
    bill of entry made from the import bill, not to the bill itself; the
    licence page shows the machine on order until it is billed."""
    from tests.test_epcg_licences import _lines, _url, licence

    lic = call(owner, "post", _url(world), licence(world)).json()
    sno = _lines(buyer, world)[0]["id"]
    ima = usd_supplier(owner, world, alpha)
    a = add(owner, world, plant, supplier=ima).json()
    line = machine(a["id"], world["pack"], rate="275000", gst_rate=None, epcg_line=sno)
    url = f"companies/{world['company']}/purchase-orders/"
    body = {**order(world, lines=[], asset_lines=[line], submit=True), "supplier": ima}
    made = call(buyer, "post", url, body)
    assert made.status_code == 201, made.json()
    po = made.json()
    assert (po["currency"], po["total"], po["asset_lines"][0]["gst_rate"]) == (
        "USD", "275000.00", "0.00",
    )  # fmt: skip
    assert po["asset_lines"][0]["epcg_label"].startswith("0231010599 · S.No 1")
    got = call(owner, "get", f"epcg-licences/{lic['id']}/").json()
    assert [(m["number"], m["serial"]) for m in got["on_order"]] == [(po["number"], 1)]
    assert got["machines"] == []  # a note only: nothing counted yet

    made_bill = call(buyer, "post", f"purchase-orders/{po['id']}/bill-not-received/", {})
    assert made_bill.status_code == 200, made_bill.json()
    bill_id = made_bill.json()["invoice"]
    bill = call(buyer, "get", f"purchase-invoices/{bill_id}/").json()
    [bl] = bill["expense_lines"]
    assert (bill["currency"], bl["epcg_line"], bl["fc_rate"]) == ("USD", None, "275000")
    body = {"supplier": ima, "branch": world["branch"], "bill_no": "IMA/2026/88",
            "bill_date": "2026-12-26", "exchange_rate": "88.5", "bill_total": "275000",
            "lines": [{"asset": a["id"], "description": "PT 221B", "hsn": "84223000",
                       "unit": world["pack"], "qty": "1", "rate": "275000", "gst_rate": "0",
                       "order_asset_line": bl["order_asset_line"]}],
            "submit": True}  # fmt: skip
    done = call(buyer, "patch", f"direct-bills/{bill_id}/", body)
    assert done.status_code == 200, done.json()
    assert call(buyer, "get", f"purchase-orders/{po['id']}/").json()["status"] == "received"
    # The bill of entry made from the bill brings the S.No picked on the order.
    base = f"companies/{world['company']}/bills-of-entry/"
    row = call(buyer, "get", f"{base}draft-from/?bill={bill_id}").json()["lines"][0]
    assert row["epcg_line"] == sno and row["epcg_label"].startswith("0231010599 · S.No 1")
    assert call(owner, "get", f"epcg-licences/{lic['id']}/").json()["on_order"] == []
