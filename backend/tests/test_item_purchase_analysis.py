# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Purchase › Item-wise Purchase Analysis (Sidharth, 2026-12-02, preview
mockups/item-purchase-analysis/1)."""

import datetime
from decimal import Decimal as D

import pytest

from buying.models import (
    DebitNote,
    DebitNoteLine,
    PurchaseInvoice,
    PurchaseInvoiceExpenseLine,
    PurchaseInvoiceLine,
    PurchaseInvoiceRateLine,
)
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import _body, _inv_url, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

START = TODAY.replace(day=1)
END = (START + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1)
BEFORE = (START - datetime.timedelta(days=1)).replace(day=1)


def billed(buyer, g):
    """The received 600 Kg of tea at 250 and 30 boxes at 20, billed and submitted."""
    draft = call(buyer, "get", f"{_inv_url(g)}draft-from/?receipt={g['receipt']}").json()
    made = call(buyer, "post", _inv_url(g), _body(g, draft)).json()
    link = f"purchase-invoices/{made['id']}/"
    done = call(buyer, "patch", link, _body(g, draft, bill_total=made["total"], submit=True))
    assert done.status_code == 200, done.json()
    return done.json()


def report(client, g, **params):
    params.setdefault("from", START.isoformat())
    params.setdefault("to", END.isoformat())
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{g['company']}/item-purchase-analysis/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def by_code(data):
    return {r["name"]: r for r in data["results"]}


def test_one_line_per_item_with_rates_value_and_share(buyer, received):
    g = received
    bill = billed(buyer, g)
    data = report(buyer, g, compare="none")
    rows = by_code(data)
    tea, box = rows["CTC Tea"], rows["Tea Box"]
    assert (tea["unit"], tea["qty"], tea["avg"], tea["value"]) == (
        "kg",
        "600",
        "250.00",
        "150000.00",
    )
    assert (tea["bills"], tea["suppliers"], tea["last_rate"]) == (1, 1, "250.00")
    assert (box["qty"], box["value"]) == ("30", "600.00")
    assert data["results"][0]["name"] == "CTC Tea"  # biggest value first
    assert tea["share"] == "99.6"
    s = data["summary"]
    assert (s["items"], s["value"], s["change"]) == (2, "150600.00", None)
    assert s["by_group"][0]["value"] == "150600.00"
    # The bills behind a line.
    lines = report(buyer, g, lines=tea["key"])["results"]
    assert [(x["kind"], x["number"], x["qty"], x["rate"]) for x in lines] == [
        ("Bill", bill["number"], "600.000000", "250.00")
    ]
    # Searches and sort on the server.
    assert [r["name"] for r in report(buyer, g, item="box")["results"]] == ["Tea Box"]
    # The Item Group column search is text, apart from the Item Group filter (an id).
    assert report(buyer, g, group_text="nothing-like-this")["results"] == []
    assert [r["name"] for r in report(buyer, g, sort="value")["results"]] == ["Tea Box", "CTC Tea"]


def test_returns_rate_revisions_and_the_earlier_period(buyer, received, alpha):
    g = received
    bill = billed(buyer, g)
    with use_tenant(alpha):
        inv = PurchaseInvoice.objects.get(pk=bill["id"])
        tea_line = inv.lines.get(item__name="CTC Tea")
        # 50 Kg sent back.
        note = DebitNote.objects.create(
            company=inv.company, supplier=inv.supplier, branch=inv.branch, invoice=inv,
            number="DN-1", note_date=TODAY, status=DebitNote.SUBMITTED,
        )  # fmt: skip
        DebitNoteLine.objects.create(
            note=note, position=1, invoice_line=tea_line, item=tea_line.item, unit=tea_line.unit,
            qty=D("50"), rate=D("250"), taxable=D("12500"), amount=D("12500"),
        )  # fmt: skip
        # A supplementary bill: Rs 5 a Kg more on 100 Kg, value only.
        extra = PurchaseInvoice.objects.create(
            company=inv.company, supplier=inv.supplier, branch=inv.branch, number="SUP-1",
            kind=PurchaseInvoice.SUPPLEMENTARY, original=inv, posting_date=TODAY,
            bill_date=TODAY, status=PurchaseInvoice.SUBMITTED,
        )  # fmt: skip
        PurchaseInvoiceRateLine.objects.create(
            invoice=extra, position=1, original_line=tea_line, item=tea_line.item,
            unit=tea_line.unit, qty=D("100"), rate=D("250"), new_rate=D("255"),
            taxable=D("500"), amount=D("500"),
        )  # fmt: skip
        # Last month: 100 Kg at 240.
        old = PurchaseInvoice.objects.create(
            company=inv.company, supplier=inv.supplier, branch=inv.branch, number="OLD-1",
            posting_date=BEFORE, bill_date=BEFORE, bill_no="OLD", status=PurchaseInvoice.SUBMITTED,
        )  # fmt: skip
        PurchaseInvoiceLine.objects.create(
            invoice=old, position=1, receipt_line=tea_line.receipt_line, item=tea_line.item,
            unit=tea_line.unit, qty=D("100"), rate=D("240"), taxable=D("24000"),
            amount=D("24000"),
        )  # fmt: skip
        # A bill without a GRN for the same tea counts only when asked.
        direct = PurchaseInvoice.objects.create(
            company=inv.company, supplier=inv.supplier, branch=inv.branch, number="DIR-1",
            kind=PurchaseInvoice.DIRECT, posting_date=TODAY, bill_date=TODAY, bill_no="D",
            status=PurchaseInvoice.SUBMITTED,
        )  # fmt: skip
        PurchaseInvoiceExpenseLine.objects.create(
            invoice=direct, position=1, item=tea_line.item, unit=tea_line.unit, qty=D("10"),
            rate=D("300"), taxable=D("3000"), amount=D("3000"),
        )  # fmt: skip
    data = report(buyer, g, compare="previous")
    tea = by_code(data)["CTC Tea"]
    # 600 - 50 Kg; 150,000 - 12,500 + 500.
    assert (tea["qty"], tea["returned"], tea["value"]) == ("550", "50", "138000.00")
    assert tea["avg"] == "250.91"
    assert (tea["prev_avg"], tea["rate_change"], tea["qty_change"]) == ("240.00", "4.5", "450.0")
    s = data["summary"]
    assert s["up"] == 1 and s["new"] == 1  # the box was not bought last month
    # Debit notes left out.
    assert by_code(report(buyer, g, notes=0))["CTC Tea"]["qty"] == "600"
    # Bills without a GRN when asked: rate 300 widens the spread.
    tea = by_code(report(buyer, g, expense=1))["CTC Tea"]
    assert (tea["qty"], tea["low"], tea["high"], tea["bills"]) == ("560", "250.00", "300.00", 2)
    assert tea["last_rate"] in ("250.00", "300.00")
    # One line per item group.
    grouped = report(buyer, g, by="group")["results"]
    assert sum(D(r["value"]) for r in grouped) == D("138600.00")
    kinds = [x["kind"] for x in report(buyer, g, lines=by_code(data)["CTC Tea"]["key"])["results"]]
    assert sorted(kinds) == ["Bill", "Debit Note", "Supplementary"]


def test_the_print_and_who_may_see_it(buyer, received, alpha):
    g = received
    billed(buyer, g)
    for extra in ("", "&compare=none&by=group", "&compare=last_year"):
        got = call(buyer, "get", f"companies/{g['company']}/item-purchase-analysis/pdf/?x=1{extra}")
        assert got.status_code == 200
        assert got.content.startswith(b"%PDF")
    assert (
        call(buyer, "get", f"companies/{g['company']}/item-purchase-analysis/?by=x").status_code
        == 400
    )
    sales = client_for(alpha, "sales@x.in", "sales")
    assert (
        call(sales, "get", f"companies/{g['company']}/item-purchase-analysis/").status_code == 403
    )


def _copy_back(g, factor):
    """A copy of the bill a year back, its rates and values times `factor`."""
    import copy

    from buying.purchase_mis import _back

    src = PurchaseInvoice.objects.get(company_id=g["company"], posting_date=TODAY)
    c = copy.copy(src)
    c.pk = None
    c.number = f"{src.number}-OLD"
    c.posting_date = _back(TODAY)
    c.taxable_total = (src.taxable_total * factor).quantize(D("0.01"))
    c.save()
    for ln in PurchaseInvoiceLine.objects.filter(invoice=src):
        ln.pk = None
        ln.invoice = c
        ln.rate = ln.rate * factor
        ln.taxable = (ln.taxable * factor).quantize(D("0.01"))
        ln.save()
    return c


def test_years_side_by_side(buyer, received, alpha):
    """ "Compare With" "Last 3 years": a column per year (Sidharth, 2026-12-07)."""
    g = received
    billed(buyer, g)
    with use_tenant(alpha):
        _copy_back(g, D("0.8"))
    data = report(
        buyer, g, compare="years_3", **{"from": TODAY.isoformat(), "to": TODAY.isoformat()}
    )
    assert data["summary"] is None
    y = data["years"]
    assert len(y["labels"]) == 3 and y["first"] == 1
    assert y["values"] == [None, "120480.00", "150600.00"]
    assert y["counts"] == [0, 2, 2] and y["same_items"] == 0  # none in all 3 years
    tea = by_code(data)["CTC Tea"]
    before, last, now = tea["years"]
    assert before is None
    assert (last["value"], last["qty"], last["avg"]) == ("120000.00", "600", "200.00")
    assert (now["value"], now["avg"], now["bills"], now["suppliers"]) == (
        "150000.00",
        "250.00",
        1,
        1,
    )
    assert now["main"] and now["main_share"] == "100"
    assert (tea["growth"], tea["rate_growth"], tea["qty_growth"]) == ("25.0", "25.0", "0.0")
    assert data["totals"]["values"] == ["0.00", "120480.00", "150600.00"]
    # Sorted by a year's quantity; search still works.
    rows = report(
        buyer, g, compare="years_3", show="qty", sort="-y1", **{"from": TODAY.isoformat()}
    )
    assert [r["name"] for r in rows["results"]] == ["CTC Tea", "Tea Box"]
    assert [r["name"] for r in report(buyer, g, compare="years_2", item="box")["results"]] == [
        "Tea Box"
    ]
    pdf = call(
        buyer,
        "get",
        f"companies/{g['company']}/item-purchase-analysis/pdf/?compare=years_5&show=rate",
    )
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
