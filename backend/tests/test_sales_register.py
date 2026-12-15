"""Reports › Sales › Registers › Sales Register (Sidharth, 2026-12-15, preview
mockups/sales-register/1): every submitted sales invoice in the period with its GST,
place of supply and e-invoice, credit notes as minus when ticked, the invoice type
from the customer's GST type, and the totals by GST rate and by invoice type."""

import datetime
from decimal import Decimal as D

import pytest

from core.models import Company, Item, Ledger
from selling.models import SalesInvoice, SalesInvoiceCharge
from tenancy.context import use_tenant
from tests.test_credit_notes import body as note_body
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_sales_invoices import sales_ledger, sent_note
from tests.test_sales_orders import (  # noqa: F401  (fixtures)
    TODAY,
    add_party,
    call,
    owner,
    seller,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/sales-register/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def billed(client, w, **order):
    """10 cartons at 2,280 + 5% GST to the same-state customer, submitted."""
    sales_ledger(w)
    note = sent_note(client, w, **order)
    inv = call(client, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    done = call(client, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    return done.json()


def made(w, customer, number, parts, interstate=True, irn=""):
    """A submitted invoice of charges only, one per (rate, taxable)."""
    with use_tenant(w["tenant"]):
        inv = SalesInvoice.objects.create(
            company=Company.objects.get(pk=w["company"]),
            customer=Ledger.objects.get(pk=customer),
            branch_id=w["branch"],
            number=number,
            invoice_date=TODAY,
            place_of_supply="19",
            interstate=interstate,
            status=SalesInvoice.SUBMITTED,
            irn=irn,
        )
        t = c = i = D(0)
        for n, (rate, taxable) in enumerate(parts, 1):
            amount = D(taxable)
            gst = (amount * D(rate) / 100).quantize(D("0.01"))
            SalesInvoiceCharge.objects.create(
                invoice=inv, position=n, item=Item.objects.get(pk=w["freight"]), rate=amount,
                amount=amount, gst_rate=D(rate), igst=gst if interstate else 0,
                cgst=0 if interstate else gst / 2, sgst=0 if interstate else gst / 2,
            )  # fmt: skip
            t += amount
            c += 0 if interstate else gst
            i += gst if interstate else 0
        SalesInvoice.objects.filter(pk=inv.pk).update(
            taxable_total=t, cgst_total=c / 2, sgst_total=c / 2, igst_total=i, total=t + c + i
        )
        return inv.pk


def test_every_submitted_invoice_with_its_gst_and_credit_notes(seller, owner, books):  # noqa: F811
    w = books
    inv = billed(seller, w, salesman=w["ravi"])
    got = report(seller, w)
    [row] = got["results"]
    assert (row["number"], row["doc"], row["type"]) == (inv["number"], "invoice", "B2B")
    assert row["customer"] == "Organic Harvest Foods" and row["pos"] == "Maharashtra"
    assert row["gstin"].startswith("27") and row["irn"] is False and row["salesman"] == "Ravi"
    assert (row["taxable"], row["cgst"], row["sgst"], row["igst"]) == (
        "22800.00",
        "570.00",
        "570.00",
        "0.00",
    )
    assert row["total"] == "23940.00"
    t = got["totals"]
    assert (t["invoices"], t["credit_notes"], t["no_irn"], t["total"]) == (1, 0, 1, "23940.00")
    assert got["by_rate"] == [
        {"rate": "5", "taxable": "22800.00", "cgst": "570.00", "sgst": "570.00", "igst": "0.00"}
    ]
    assert got["by_type"][0]["type"] == "B2B" and got["by_type"][0]["count"] == 1

    # A credit note for 1 carton comes in as minus only when ticked.
    note = call(
        seller, "post", f"sales-invoices/{inv['id']}/credit-note/", {"kind": "goods_kept"}
    ).json()
    line = note["lines"][0]
    kept = note_body(note, reason="destroyed", lines=[{"id": line["id"], "qty": "1"}], submit=True)
    assert call(seller, "patch", f"credit-notes/{note['id']}/", kept).status_code == 200
    assert report(seller, w)["totals"]["credit_notes"] == 0
    both = report(seller, w, credit_notes="1")
    cn = next(r for r in both["results"] if r["doc"] == "credit_note")
    assert cn["type"] == "Credit Note" and cn["against"] == inv["number"]
    assert (cn["taxable"], cn["total"]) == ("-2280.00", "-2394.00")
    assert both["totals"]["total"] == "21546.00" and both["totals"]["credit_notes"] == 1
    assert both["by_rate"][0]["taxable"] == "20520.00"
    assert [b["type"] for b in both["by_type"]] == ["B2B", "Credit Note"]

    # Filters: invoice type, salesman, a column search, dates.
    assert report(seller, w, kind="b2c", credit_notes="1")["totals"]["invoices"] == 0
    assert report(seller, w, salesman=w["ravi"], credit_notes="1")["totals"]["credit_notes"] == 1
    assert report(seller, w, salesman="999999")["totals"]["invoices"] == 0
    assert report(seller, w, pos="mahar")["totals"]["invoices"] == 1
    assert report(seller, w, customer="nobody")["totals"]["invoices"] == 0
    later = (TODAY + datetime.timedelta(days=1)).isoformat()
    assert report(seller, w, **{"from": later})["totals"]["invoices"] == 0

    # The coloured print and the mailed schedule.
    pdf = call(seller, "get", f"companies/{w['company']}/sales-register/pdf/?credit_notes=1")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    from accounts.models import User
    from core import report_kinds

    with use_tenant(w["tenant"]):
        run = report_kinds.Run(
            User.objects.get(email="owner@x.in"),
            Company.objects.get(pk=w["company"]),
            {"credit_notes": "1"},
            None,
            TODAY,
        )
        built = report_kinds.get("sales-register").build(run)
    assert built.rows == 2 and built.pdf
    assert inv["number"] in {r[0] for r in built.sheets[0]["rows"]}


def test_invoice_types_split_by_rate_and_sort(seller, owner, world):  # noqa: F811
    w = world
    walk_in = add_party(owner, w["company"], "Walk In", gst_type="unregistered", state="19")
    made(w, w["far"], "SI-2", [("5", "1000.00"), ("18", "500.00")], irn="X" * 64)
    made(w, w["abroad"], "SI-3", [("0", "3000.00")])
    made(w, walk_in, "SI-4", [("5", "200.00")], interstate=False)
    got = report(seller, w, sort="-taxable")
    assert [r["number"] for r in got["results"]] == ["SI-3", "SI-2", "SI-4"]
    types = {r["number"]: (r["type"], r["pos"], r["irn"]) for r in got["results"]}
    assert types == {
        "SI-2": ("B2B", "West Bengal", True),
        "SI-3": ("Export", "Export", False),
        "SI-4": ("B2C", "West Bengal", False),
    }
    # An IRN is needed on B2B only here, and SI-2 has it.
    assert got["totals"]["no_irn"] == 0
    assert report(seller, w, kind="export")["totals"]["invoices"] == 1
    assert report(seller, w, kind="b2c")["results"][0]["number"] == "SI-4"
    assert report(seller, w, type="b2b")["totals"]["invoices"] == 1
    assert (
        call(seller, "get", f"companies/{w['company']}/sales-register/?kind=bad").status_code == 400
    )

    split = report(seller, w, split="1")
    two = [r for r in split["results"] if r["number"] == "SI-2"]
    lines = [(r["number"], r["rate"], r["total"]) for r in two]
    assert lines == [("SI-2", "5", "1050.00"), ("SI-2", "18", "590.00")]
    assert split["totals"]["invoices"] == 3 and split["totals"]["total"] == got["totals"]["total"]
    assert [r["rate"] for r in split["by_rate"]] == ["0", "5", "18"]


def test_a_buyer_cannot_see_the_register(alpha, world):  # noqa: F811
    from tests.test_sales_orders import client_for

    buyer = client_for(alpha, "buyer-only@x.in", "purchase")
    got = call(buyer, "get", f"companies/{world['company']}/sales-register/")
    assert got.status_code == 403
