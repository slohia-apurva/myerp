"""An optional Batch No on a purchase order line (Sidharth, 2026-12-01): kept on
the line, printed under the item, and the Goods Receipt starts its bins with it."""

# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
import pytest

from core.models import Batch
from tenancy.context import use_tenant
from tests.test_books_reports import _pdf_text
from tests.test_goods_receipts import grn, store, url  # noqa: F401
from tests.test_purchase_orders import buyer, call, order, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _lines(w, batch="  HM/26  0412 "):
    return [
        {"item": w["tea"], "unit": w["kg"], "qty": "500", "rate": "180", "batch_number": batch},
        {"item": w["box"], "unit": w["pack"], "qty": "33", "rate": "12"},
    ]


def test_the_batch_is_kept_tidied_and_left_blank_when_not_given(buyer, world):
    made = call(
        buyer,
        "post",
        f"companies/{world['company']}/purchase-orders/",
        order(world, lines=_lines(world)),
    )
    assert made.status_code == 201, made.json()
    tea, box = made.json()["lines"]
    assert (tea["batch_number"], box["batch_number"]) == ("HM/26 0412", "")


def test_a_batch_longer_than_60_is_refused(buyer, world):
    made = call(
        buyer,
        "post",
        f"companies/{world['company']}/purchase-orders/",
        order(world, lines=_lines(world, batch="B" * 61)),
    )
    assert made.status_code == 400


def test_the_print_shows_the_batch_under_the_item(buyer, world):
    made = call(
        buyer,
        "post",
        f"companies/{world['company']}/purchase-orders/",
        order(world, lines=_lines(world), submit=True),
    ).json()
    pdf = buyer.get(f"/api/v1/purchase-orders/{made['id']}/pdf/", HTTP_HOST="alpha.localhost")
    assert pdf.status_code == 200
    assert "Batch No HM/26 0412" in _pdf_text(pdf.content)


def test_the_receipt_starts_with_the_orders_batch(store, grn, buyer, alpha):
    with use_tenant(alpha):
        known = Batch.objects.create(item_id=grn["tea"], number="DTT-26-118")
    lines = [
        {
            "item": grn["tea"],
            "unit": grn["kg"],
            "qty": "10",
            "rate": "250",
            "batch_number": "dtt-26-118",
        },
        {"item": grn["tea"], "unit": grn["kg"], "qty": "5", "rate": "250", "batch_number": "NEW-7"},
    ]
    po = call(
        buyer,
        "post",
        f"companies/{grn['company']}/purchase-orders/",
        order(grn, lines=lines, submit=True),
    ).json()
    rows = call(store, "get", f"{url(grn)}pending/?supplier={grn['local']}").json()
    mine = next(o for o in rows if o["id"] == po["id"])
    got = [(x["batch_number"], x["batch"]) for x in mine["lines"]]
    assert got == [("dtt-26-118", known.pk), ("NEW-7", None)]
