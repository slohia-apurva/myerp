# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Expense bills tracked against a purchase or sales bill (Sidharth, 2026-12-01,
previews mockups/expense-tracking/1-3): tracking only, split allowed, tags may
be changed after Submit, shown in the bill's Connections and in a report."""

from decimal import Decimal as D

import pytest

from audit.models import AuditEntry
from core.models import Ledger
from posting.models import GLEntry
from selling.models import SalesInvoice
from tenancy.context import use_tenant
from tests.test_direct_bills import _body, _url, office  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401

pytestmark = pytest.mark.django_db(databases="__all__")


def _line(o, ledger, rate):
    return {"ledger": o[ledger], "hsn": "996511", "qty": "1", "rate": rate, "gst_rate": "12"}


def _submit(client, o, bill_no, lines, **more):
    total = sum(D(ln["rate"]) for ln in lines) * D("1.12")
    made = call(
        client,
        "post",
        _url(o),
        {
            **_body(o, bill_no=bill_no, lines=lines),
            "bill_total": str(total),
            "submit": True,
            **more,
        },  # fmt: skip
    )
    assert made.status_code == 201, made.json()
    return made.json()


@pytest.fixture
def bills(alpha, buyer, office):
    """A submitted purchase bill (the "tea" bill) and a submitted sales invoice."""
    tea = _submit(buyer, office, "DTT/0912", [_line(office, "office", "100000")])
    with use_tenant(alpha):
        sale = SalesInvoice.objects.create(
            company_id=office["company"],
            customer=Ledger.objects.get(pk=office["local"]),
            branch_id=office["branch"],
            invoice_date=TODAY,
            number="AOL/SI/0012",
            status="submitted",
            taxable_total=D("50000"),
            total=D("56000"),
        )
    return {**office, "tea": tea["id"], "tea_number": tea["number"], "sale": sale.pk}


def _freight(o):
    return [_line(o, "courier", "12000"), _line(o, "courier", "6500")]


def test_a_freight_bill_is_split_over_a_purchase_and_a_sale(owner, buyer, bills, alpha):
    o = bills
    against = [
        {"kind": "purchase_invoice", "bill": o["tea"], "amount": "12000"},
        {"kind": "sales_invoice", "bill": o["sale"], "amount": "6500"},
    ]
    bill = _submit(buyer, o, "SGR/1187", _freight(o), against=against)
    assert [(a["number"], a["amount"]) for a in bill["against"]] == [
        (o["tea_number"], "12000.00"),
        ("AOL/SI/0012", "6500.00"),
    ]
    # Tracking only: the entries are those of any bill without goods receipt.
    with use_tenant(alpha):
        assert GLEntry.objects.filter(voucher_id=bill["id"]).count() == 5  # 2 lines, GST, supplier

    # The tea bill's Connections lists it, with the total and share of the bill.
    conn = call(buyer, "get", f"companies/{o['company']}/connections/purchase_invoice/{o['tea']}/")
    group = next(g for g in conn.json()["groups"] if g["title"] == "Expenses Against It")
    kind = group["kinds"][0]
    assert kind["count"] == 1 and kind["total"] == "total ₹ 12,000.00 · 12.0% of bill"
    assert kind["docs"][0]["amount"] == "₹ 12,000.00"
    assert kind["docs"][0]["amount_note"] == "of ₹ 18,500.00"
    # And the freight bill names what it was spent for (sales bills for those who may see them).
    mine = call(
        owner,
        "get",
        f"companies/{o['company']}/connections/purchase_invoice/{bill['id']}/",
    )
    spent = next(g for g in mine.json()["groups"] if g["title"] == "Expense Against")
    assert {k["type"]: k["count"] for k in spent["kinds"]} == {
        "purchase_invoice": 1,
        "sales_invoice": 1,
    }

    # The report: one row per bill, the expense bills under it, totals.
    rep = call(buyer, "get", f"companies/{o['company']}/expenses-against-bills/?unlinked=1").json()
    by = {r["number"]: r for r in rep["results"]}
    assert by[o["tea_number"]]["expenses"] == "12000.00"
    assert by[o["tea_number"]]["with_expenses"] == "112000.00"
    assert by[o["tea_number"]]["share"] == "12.00"
    assert by["AOL/SI/0012"]["with_expenses"] == ""
    assert rep["totals"]["expenses"] == "18500.00" and rep["totals"]["expense_bills"] == 1
    # The tea bill itself is not against anything.
    assert rep["unlinked"]["count"] == 1 and rep["unlinked"]["amount"] == "100000.00"
    only_sales = call(buyer, "get", f"companies/{o['company']}/expenses-against-bills/?kind=sales")
    assert [r["number"] for r in only_sales.json()["results"]] == ["AOL/SI/0012"]


def test_one_line_takes_the_whole_bill_and_never_more(buyer, bills):
    o = bills
    one = [{"kind": "purchase_invoice", "bill": o["tea"]}]
    bill = _submit(buyer, o, "KLC/0037", [_line(o, "courier", "2400")], against=one)
    assert bill["against"][0]["amount"] == "2400.00"

    def refused(against, words):
        res = call(buyer, "post", _url(o), {**_body(o, bill_no="X/1", lines=_freight(o)),
                                            "against": against})  # fmt: skip
        assert res.status_code == 400 and words in str(res.json()), res.json()

    over = [{"kind": "purchase_invoice", "bill": o["tea"], "amount": "18500.01"}]
    refused(over, "more than this bill")
    twice = [
        {"kind": "purchase_invoice", "bill": o["tea"], "amount": "1"},
        {"kind": "purchase_invoice", "bill": o["tea"], "amount": "1"},
    ]
    refused(twice, "picked twice")
    no_amount = [
        {"kind": "purchase_invoice", "bill": o["tea"]},
        {"kind": "sales_invoice", "bill": o["sale"]},
    ]
    refused(no_amount, "give the amount")


def test_tags_can_be_added_after_submit_and_show_in_activity(buyer, bills, alpha):
    o = bills
    bill = _submit(buyer, o, "HB/0040", [_line(o, "courier", "2500")])
    assert bill["against"] == []
    url = f"purchase-invoices/{bill['id']}/expense-against/"
    done = call(buyer, "put", url, {"against": [{"kind": "sales_invoice", "bill": o["sale"]}]})
    assert done.status_code == 200, done.json()
    assert done.json()["against"][0]["amount"] == "2500.00"
    with use_tenant(alpha):
        entry = AuditEntry.objects.filter(record_type="purchase_invoice", record_id=bill["id"])
        changes = entry.order_by("-id").first().changes
        assert any(c["label"] == "Expense against" and "AOL/SI/0012" in str(c["new"])
                   for c in changes), changes  # fmt: skip

    # A bill cannot be put against itself, nor against a draft.
    me = call(buyer, "put", url, {"against": [{"kind": "purchase_invoice", "bill": bill["id"]}]})
    assert me.status_code == 400 and "itself" in str(me.json())
    draft = call(buyer, "post", _url(o), _body(o, bill_no="D/1"))
    pick = {"against": [{"kind": "purchase_invoice", "bill": draft.json()["id"]}]}
    assert "submitted" in str(call(buyer, "put", url, pick).json())

    # The picker finds submitted bills by number or party, not this one.
    found = call(buyer, "get", f"companies/{o['company']}/expense-against/bills/"
                 f"?kind=purchase_invoice&not={bill['id']}").json()  # fmt: skip
    assert [b["bill"] for b in found] == [o["tea"]]

    # Cleared again; a cancelled expense bill cannot be changed.
    assert call(buyer, "put", url, {"against": []}).json()["against"] == []
    call(buyer, "post", f"purchase-invoices/{bill['id']}/cancel/", {"reason": "Wrong"})


def test_a_cancelled_bill_cannot_be_tagged(owner, buyer, bills):
    o = bills
    bill = _submit(buyer, o, "HB/0041", [_line(o, "courier", "2500")])
    call(owner, "post", f"purchase-invoices/{bill['id']}/cancel/", {"reason": "Wrong"})
    res = call(owner, "put", f"purchase-invoices/{bill['id']}/expense-against/",
               {"against": [{"kind": "sales_invoice", "bill": o["sale"]}]})  # fmt: skip
    assert res.status_code == 400 and "cancelled" in str(res.json())


def test_both_bills_print_the_link(buyer, bills, alpha):
    """Sidharth, 2026-12-03: the purchase invoice print shows the bills an
    expense bill was spent for, and on the bill, the expenses against it."""
    from buying.invoice_pdf import print_data
    from buying.models import PurchaseInvoice

    o = bills
    against = [
        {"kind": "purchase_invoice", "bill": o["tea"], "amount": "12000"},
        {"kind": "sales_invoice", "bill": o["sale"], "amount": "6500"},
    ]
    fr = _submit(buyer, o, "SGR/1188", _freight(o), against=against)
    assert call(buyer, "get", f"purchase-invoices/{fr['id']}/pdf/").status_code == 200
    with use_tenant(alpha):
        mine = print_data(PurchaseInvoice.objects.get(pk=fr["id"]))["linked_tables"]
        assert mine[0]["title"] == "Expense Against"
        assert [r[1] for r in mine[0]["rows"]] == [o["tea_number"], "AOL/SI/0012"]
        assert [r[2] for r in mine[0]["rows"]] == ["DTT/0912", ""]  # the party's invoice no
        assert mine[0]["total"][-1] == "18,500.00"
        tea = print_data(PurchaseInvoice.objects.get(pk=o["tea"]))["linked_tables"]
        assert [t["title"] for t in tea] == ["Expenses Against This Bill"]
        assert tea[0]["rows"][0][-1] == "12,000.00"  # this bill's share only
        assert tea[0]["rows"][0][1] == "SGR/1188"
        assert "12.0% of" in tea[0]["note"]
