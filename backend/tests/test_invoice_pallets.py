# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Pallet Load on the Sales Invoice and its prints (Sidharth, 2026-12-17,
previews mockups/export-docs/10, 11 v2 and 12)."""

import pytest

from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_export_invoice import usd_invoice
from tests.test_sales_orders import call, owner, seller, url, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def test_pallet_load_on_the_invoice(seller, books):
    w = books
    inv = usd_invoice(seller, w)
    load = inv["pallet_load"]
    [(line_id, line)] = load["lines"].items()
    assert (line["sent"], line["unit_name"], line["carton_name"]) == ("240", "pkt", "ctn")
    [batch] = line["batches"]
    assert batch["number"] == "A-LATE"
    put = f"sales-invoices/{inv['id']}/pallets/"
    row = {"line": int(line_id), "batch": batch["id"]}
    # More than goes out is refused, and so is a batch that does not go out.
    over = call(seller, "post", put, {"rows": [{**row, "pallet_no": 1, "qty": "241"}]})
    assert over.status_code == 400 and "240" in over.json()["rows"][0]
    wrong = call(
        seller, "post", put, {"rows": [{**row, "batch": 999999, "pallet_no": 1, "qty": "1"}]}
    )
    assert wrong.status_code == 400
    body = {
        "pallet_kg": "22",
        "sizes": {"5": "120x80x150"},
        "rows": [{**row, "pallet_no": 5, "qty": "144"}, {**row, "pallet_no": 9, "qty": "96"}],
    }
    got = call(seller, "post", put, body)
    assert got.status_code == 200, got.json()
    load = got.json()["pallet_load"]
    # Renumbered 1, 2 with no gaps; cartons numbered in pallet order.
    assert [(r["pallet"], r["carton_nos"], r["cartons"]) for r in load["rows"]] == [
        ("P-01", "1–6", "6"),
        ("P-02", "7–10", "4"),
    ]
    assert load["sizes"] == {"1": "120x80x150"} and load["cartons"] == "10"
    assert load["check"][0]["done"]
    assert load["batches"][0]["pallets"] == "P-01, P-02"
    from selling.export_invoice import export_data
    from selling.models import SalesInvoice

    export = f"sales-invoices/{inv['id']}/export/"
    base = {"currency": "USD", "rate": "84.50", "port_of_loading": "INCCU1"}
    assert call(seller, "post", export, base).status_code == 200
    with use_tenant(w["tenant"]):
        d = export_data(SalesInvoice.objects.get(pk=inv["id"]))
    assert d["lines"][0]["cno"] == "C/No 1–10"
    for kind in ("packing-list", "unloading-sheet", "pallet-labels"):
        pdf = call(seller, "get", f"sales-invoices/{inv['id']}/{kind}/")
        assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf", kind
    # Loose stuffing: loading lines L-01 …
    loose = call(seller, "post", put, {**body, "load_type": "loose"}).json()["pallet_load"]
    assert [r["pallet"] for r in loose["rows"]] == ["L-01", "L-02"]
    # Emptied: the prints say so.
    call(seller, "post", put, {"rows": []})
    assert call(seller, "get", f"sales-invoices/{inv['id']}/packing-list/").status_code == 400
