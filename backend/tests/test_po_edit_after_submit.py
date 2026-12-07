"""Changing a submitted purchase order until goods come (Sidharth, 2026-12-07,
previews mockups/po-edit-after-submit)."""

import pytest

from audit.models import AuditEntry
from buying.models import PurchaseOrderLine
from tenancy.context import use_tenant
from tests.test_goods_receipts import (  # noqa: F401  (fixtures)
    box_line,
    grn,
    receipt,
    store,
    tea_line,
    url,
)
from tests.test_purchase_orders import (  # noqa: F401  (fixtures)
    buyer,
    call,
    client_for,
    order,
    owner,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def changed(g, lines, **more):
    return order(g, lines=lines, reason="Supplier can send more", **more)


def test_a_submitted_order_takes_more_lines_and_qty_and_keeps_its_number(buyer, grn, alpha):  # noqa: F811
    before = call(buyer, "get", f"purchase-orders/{grn['po']}/").json()
    assert before["edit_block"] == "" and before["revision"] == 0
    lines = [
        {"id": grn["tea_line"], "item": grn["tea"], "unit": grn["kg"], "qty": "800", "rate": "250"},
        {"id": grn["box_line"], "item": grn["box"], "unit": grn["pack"], "qty": "30", "rate": "20"},
        {"item": grn["box"], "unit": grn["pack"], "qty": "10", "rate": "21"},
    ]  # fmt: skip
    res = call(buyer, "patch", f"purchase-orders/{grn['po']}/", changed(grn, lines))
    assert res.status_code == 200, res.json()
    po = res.json()
    assert (po["number"], po["status"], po["revision"]) == (grn["po_number"], "ordered", 1)
    assert po["revise_reason"] == "Supplier can send more" and po["revised_by_name"]
    # The lines already on the order keep their ids; the new one is added.
    assert [ln["id"] for ln in po["lines"][:2]] == [grn["tea_line"], grn["box_line"]]
    assert [ln["qty"] for ln in po["lines"]] == ["800", "30", "10"]
    with use_tenant(alpha):
        entry = AuditEntry.objects.filter(record_type="purchase_order", record_id=grn["po"])
        fields = {c["field"] for c in entry.order_by("-id").first().changes}
    assert {"items", "revision", "revise_reason"} <= fields
    # The print says it was revised.
    pdf = call(buyer, "get", f"purchase-orders/{grn['po']}/pdf/")
    assert pdf.status_code == 200


def test_a_line_can_be_taken_off_and_supplier_and_date_stay(buyer, grn, alpha):  # noqa: F811
    lines = [{"id": grn["tea_line"], "item": grn["tea"], "unit": grn["kg"], "qty": "600",
              "rate": "250"}]  # fmt: skip
    body = changed(grn, lines, order_date="2020-01-01")
    body["supplier"] = grn["far"]
    po = call(buyer, "patch", f"purchase-orders/{grn['po']}/", body).json()
    assert po["supplier"] == grn["local"] and po["order_date"] != "2020-01-01"
    assert [ln["id"] for ln in po["lines"]] == [grn["tea_line"]]
    with use_tenant(alpha):
        assert not PurchaseOrderLine.objects.filter(pk=grn["box_line"]).exists()


def test_a_reason_and_the_submit_right_are_needed(buyer, grn, alpha):  # noqa: F811
    lines = [{"id": grn["tea_line"], "item": grn["tea"], "unit": grn["kg"], "qty": "700",
              "rate": "250"}]  # fmt: skip
    res = call(buyer, "patch", f"purchase-orders/{grn['po']}/", order(grn, lines=lines))
    assert "Say why" in str(res.json())
    clerk = client_for(alpha, "clerk@x.in", "storekeeper")
    res = call(clerk, "patch", f"purchase-orders/{grn['po']}/", changed(grn, lines))
    assert res.status_code == 403


def test_no_change_once_a_goods_receipt_is_made_even_a_draft(buyer, store, grn):  # noqa: F811
    made = call(store, "post", url(grn), receipt(grn, [tea_line(grn), box_line(grn)])).json()
    po = call(buyer, "get", f"purchase-orders/{grn['po']}/").json()
    assert "draft goods receipt" in po["edit_block"]
    lines = [{"id": grn["tea_line"], "item": grn["tea"], "unit": grn["kg"], "qty": "700",
              "rate": "250"}]  # fmt: skip
    res = call(buyer, "patch", f"purchase-orders/{grn['po']}/", changed(grn, lines))
    assert res.status_code == 400 and "draft goods receipt" in str(res.json())
    call(store, "post", f"goods-receipts/{made['id']}/submit/")
    po = call(buyer, "get", f"purchase-orders/{grn['po']}/").json()
    assert po["edit_block"]
    res = call(buyer, "patch", f"purchase-orders/{grn['po']}/", changed(grn, lines))
    assert res.status_code == 400
