# ruff: noqa: F811  (the fixtures imported below are used by name)
"""Reports › Purchase › Purchase Register (Sidharth, 2026-11-30, previews
mockups/purchase-register/1 and 2)."""

import datetime
from decimal import Decimal as D

import pytest

from buying.models import (
    DebitNote,
    DebitNoteCharge,
    PurchaseInvoice,
    PurchaseInvoiceCharge,
    PurchaseInvoiceDue,
    PurchaseInvoiceExpenseLine,
)
from core.models import Company, Item, Ledger
from tenancy.context import use_tenant
from tests.test_purchase_orders import (  # noqa: F401  (fixtures)
    TODAY,
    buyer,
    call,
    client_for,
    owner,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

DAY = TODAY.replace(day=1)


def bill(w, supplier="local", kind=PurchaseInvoice.REGULAR, status="submitted", day=DAY, **more):
    """A submitted bill with one expense line per (rate, taxable) in `parts`."""
    parts = more.pop("parts", [("5", "1000.00")])
    interstate = supplier == "far"
    company = Company.objects.get(pk=w["company"])
    inv = PurchaseInvoice.objects.create(
        company=company,
        kind=kind,
        supplier=Ledger.objects.get(pk=w[supplier]),
        branch_id=w["branch"],
        number=more.pop("number", ""),
        bill_no=more.pop("bill_no", "B-1"),
        bill_date=day,
        posting_date=day,
        interstate=interstate,
        status=status,
        **more,
    )
    totals = {"taxable": D(0), "c": D(0), "s": D(0), "i": D(0)}
    for n, (rate, taxable) in enumerate(parts, 1):
        t = D(taxable)
        gst = (t * D(rate) / 100).quantize(D("0.01"))
        c = s = D(0) if interstate else gst / 2
        i = gst if interstate else D(0)
        tea = Item.objects.get(pk=w["tea"])
        if n == 1:
            PurchaseInvoiceExpenseLine.objects.create(
                invoice=inv, position=n, item=tea, qty=1, rate=t, taxable=t, gst_rate=D(rate),
                cgst=c, sgst=s, igst=i, amount=t + gst,
            )  # fmt: skip
        else:
            PurchaseInvoiceCharge.objects.create(
                invoice=inv, position=n, item=tea, amount=t, gst_rate=D(rate),
                cgst=c, sgst=s, igst=i,
            )  # fmt: skip
        totals["taxable"] += t
        totals["c"] += c
        totals["s"] += s
        totals["i"] += i
    gst = totals["c"] + totals["s"] + totals["i"]
    exact = totals["taxable"] + gst
    rounded = exact.quantize(D("1"))
    PurchaseInvoice.objects.filter(pk=inv.pk).update(
        taxable_total=totals["taxable"],
        cgst_total=totals["c"],
        sgst_total=totals["s"],
        igst_total=totals["i"],
        round_off=rounded - exact,
        total=rounded,
        tds_total=(totals["taxable"] / 1000).quantize(D("0.01")),
    )
    inv.refresh_from_db()
    return inv


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/purchase-register/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_every_submitted_bill_with_its_gst_and_tds(buyer, world, alpha):
    with use_tenant(alpha):
        a = bill(world, number="PI-1", bill_no="DT/11", parts=[("5", "1000.00")])
        b = bill(world, supplier="far", number="PI-2", kind=PurchaseInvoice.DIRECT)
        bill(world, number="", status="draft")  # drafts and cancelled bills are left out
        bill(world, number="PI-3", status="cancelled")
        PurchaseInvoiceDue.objects.create(invoice=a, position=1, due_date=DAY, amount=a.total)
    got = report(buyer, world)
    assert got["count"] == 2
    one = next(r for r in got["results"] if r["number"] == "PI-1")
    assert one["supplier"] == "Darjeeling Tea Traders"
    assert one["gstin"].startswith("27AAPFD1234F")
    assert (one["bill_no"], one["type"]) == ("DT/11", "Against GRN")
    assert (one["taxable"], one["cgst"], one["sgst"], one["igst"]) == (
        "1000.00",
        "25.00",
        "25.00",
        "0.00",
    )
    assert (one["total"], one["tds"], one["due"]) == ("1050.00", "1.00", DAY.isoformat())
    two = next(r for r in got["results"] if r["number"] == "PI-2")
    assert (two["type"], two["igst"], two["cgst"]) == ("Without GRN", "50.00", "0.00")
    t = got["totals"]
    assert (t["bills"], t["debit_notes"], t["taxable"], t["total"], t["tds"]) == (
        2,
        0,
        "2000.00",
        "2100.00",
        "2.00",
    )
    assert got["by_rate"] == [
        {"rate": "5", "taxable": "2000.00", "cgst": "25.00", "sgst": "25.00", "igst": "50.00"}
    ]
    assert b.pk in {r["id"] for r in got["results"]}


def test_debit_notes_come_in_as_minus_when_ticked(buyer, world, alpha):
    with use_tenant(alpha):
        inv = bill(world, number="PI-1", bill_no="DT/11")
        note = DebitNote.objects.create(
            company_id=world["company"],
            supplier_id=world["local"],
            branch_id=world["branch"],
            invoice=inv,
            number="DN-1",
            note_date=DAY,
            status=DebitNote.SUBMITTED,
            taxable_total=D("200"),
            cgst_total=D("5"),
            sgst_total=D("5"),
            total=D("210"),
            tds_total=D("0.20"),
        )
        DebitNoteCharge.objects.create(
            note=note, position=1, item_id=world["tea"], amount=D("200"), gst_rate=D("5"),
            cgst=D("5"), sgst=D("5"),
        )  # fmt: skip
    assert report(buyer, world)["count"] == 1
    got = report(buyer, world, debit_notes=1)
    dn = next(r for r in got["results"] if r["doc"] == "debit_note")
    assert (dn["number"], dn["type"], dn["bill_no"]) == ("DN-1", "Debit Note", "Against DT/11")
    assert (dn["taxable"], dn["total"], dn["tds"]) == ("-200.00", "-210.00", "-0.20")
    t = got["totals"]
    assert (t["bills"], t["debit_notes"], t["taxable"], t["total"]) == (1, 1, "800.00", "840.00")
    assert got["by_rate"][0]["taxable"] == "800.00"
    # A debit note goes with the type of its bill.
    assert report(buyer, world, debit_notes=1, kind="direct")["count"] == 0
    wrong = call(buyer, "get", f"companies/{world['company']}/purchase-register/?kind=debit")
    assert wrong.status_code == 400


def test_one_line_per_gst_rate_keeps_the_totals(buyer, world, alpha):
    with use_tenant(alpha):
        bill(world, number="PI-1", parts=[("5", "1000.00"), ("18", "100.00")])
    plain = report(buyer, world)
    assert plain["count"] == 1
    got = report(buyer, world, split=1)
    assert [(r["rate"], r["taxable"]) for r in got["results"]] == [
        ("5", "1000.00"),
        ("18", "100.00"),
    ]
    assert got["results"][1]["tds"] == "0.00"  # the TDS stays on the first line
    assert got["totals"]["total"] == plain["totals"]["total"] == "1168.00"
    assert got["totals"]["bills"] == 1
    assert [r["rate"] for r in got["by_rate"]] == ["5", "18"]


def test_search_sort_dates_and_pages_on_the_server(buyer, world, alpha):
    with use_tenant(alpha):
        bill(world, number="PI-1", bill_no="DT/11")
        bill(world, supplier="far", number="PI-2", bill_no="AS/7", kind=PurchaseInvoice.DIRECT)
        old = DAY - datetime.timedelta(days=40)
        bill(world, number="PI-0", day=old)
    assert [r["number"] for r in report(buyer, world, supplier="assam")["results"]] == ["PI-2"]
    # The Branch column search is text, apart from the Branch filter (an id).
    assert report(buyer, world, branch_name="nothing-like-this")["count"] == 0
    assert report(buyer, world, bill_no="dt")["count"] == 1
    assert report(buyer, world, kind="direct")["count"] == 1
    assert [r["number"] for r in report(buyer, world, sort="-number")["results"]][0] == "PI-2"
    assert report(buyer, world, **{"from": DAY.isoformat()})["count"] == 2
    assert report(buyer, world, date=old.strftime("%d-%m-%Y"))["count"] == 1
    got = report(buyer, world, page=1)
    assert (got["page"], got["pages"], got["page_size"]) == (1, 1, 25)
    assert len(report(buyer, world, all=1)["results"]) == 3


def test_the_print_is_a_pdf(buyer, world, alpha):
    with use_tenant(alpha):
        bill(world, number="PI-1", parts=[("5", "1000.00"), ("18", "100.00")])
    for extra in ("", "&split=1&debit_notes=1"):
        got = call(buyer, "get", f"companies/{world['company']}/purchase-register/pdf/?x=1{extra}")
        assert got.status_code == 200
        assert got["Content-Type"] == "application/pdf"
        assert got.content.startswith(b"%PDF")


def test_a_salesperson_cannot_see_the_register(alpha, world):
    store = client_for(alpha, "sales@x.in", "sales")
    got = call(store, "get", f"companies/{world['company']}/purchase-register/")
    assert got.status_code == 403


def test_a_bill_of_services_only_is_a_service_invoice(buyer, world, alpha):
    """Sidharth, 2026-12-01: "Service Invoice" only for bills of services."""
    with use_tenant(alpha):
        bill(world, number="PI-1", kind=PurchaseInvoice.DIRECT)  # CTC Tea: goods
        svc = bill(world, number="PI-2", kind=PurchaseInvoice.DIRECT)
        freight = Item.objects.get(pk=world["tea"])
        freight.pk = None
        freight.item_number, freight.name, freight.item_type = "SRV-1", "Freight", Item.SERVICE
        freight.save()
        PurchaseInvoiceExpenseLine.objects.filter(invoice=svc).update(item=freight)
        by_ledger = bill(world, number="PI-3", kind=PurchaseInvoice.DIRECT)
        PurchaseInvoiceExpenseLine.objects.filter(invoice=by_ledger).update(
            item=None, ledger_id=world["local"], hsn="998314"
        )
    rows = {r["number"]: r["type"] for r in report(buyer, world)["results"]}
    assert rows == {"PI-1": "Without GRN", "PI-2": "Service Invoice", "PI-3": "Service Invoice"}
    assert {r["number"] for r in report(buyer, world, kind="service")["results"]} == {
        "PI-2",
        "PI-3",
    }
    assert [r["number"] for r in report(buyer, world, kind="direct")["results"]] == ["PI-1"]
    assert report(buyer, world, type="service")["count"] == 2
