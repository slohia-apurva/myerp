"""Reports › Sales › Receivables › Payment Due and Cash Inflow (Sidharth, 2026-12-16,
preview mockups/payment-due-cash-inflow/1): the money customers should pay, week by
week: invoices due, goods delivered not billed and open orders."""

import pytest

from tests.test_delivery_notes import books  # noqa: F401
from tests.test_pick_lists import submit
from tests.test_sales_invoices import sales_ledger, sent_note
from tests.test_sales_orders import call, owner, seller, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/payment-due-cash-inflow/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def kinds(got) -> dict:
    return {k["kind"]: k["amount"] for k in got["summary"]["by_kind"]}


def test_kinds_move_from_order_to_invoice(owner, seller, books):  # noqa: F811
    w = books
    submit(seller, w, cases="5", manual=False)  # 5 ctn at 2,280 + 5% GST, still to send
    got = report(seller, w)
    assert kinds(got)["order"] == "11970.00" and kinds(got)["invoice"] == "0.00"
    [row] = got["results"]
    assert row["total"] == "11970.00"
    assert len(got["week_heads"]) == 6

    sales_ledger(w)
    note = sent_note(seller, w)  # 10 ctn delivered, not yet billed
    got = report(seller, w)
    assert kinds(got)["unbilled"] == "23940.00"
    # Without open orders only the note is left.
    assert kinds(report(seller, w, orders="0"))["order"] == "0.00"

    inv = call(seller, "post", f"delivery-notes/{note['id']}/invoice/", {}).json()
    done = call(seller, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    got = report(seller, w)
    assert kinds(got)["unbilled"] == "0.00" and kinds(got)["invoice"] == "23940.00"
    s = got["summary"]
    assert s["total"] == "35910.00" and s["payables"] is None  # a seller sees no payables

    # The fold-out: the customer's lines.
    [row] = got["results"]
    lines = report(seller, w, lines=row["id"])["results"]
    assert sorted(x["kind"] for x in lines) == ["invoice", "order"]
    assert report(seller, w, name_text="nothing-like-it")["count"] == 0
    # The Owner also sees what goes out to suppliers in the same weeks.
    assert report(owner, w)["summary"]["payables"]["net"] == "35910.00"

    bad = call(seller, "get", f"companies/{w['company']}/payment-due-cash-inflow/?weeks=5")
    assert bad.status_code == 400
    pdf = call(seller, "get", f"companies/{w['company']}/payment-due-cash-inflow/pdf/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"


def test_a_buyer_cannot_see_cash_inflow(alpha, world):  # noqa: F811
    from tests.test_sales_orders import client_for

    buyer = client_for(alpha, "buyer-only@x.in", "purchase")
    got = call(buyer, "get", f"companies/{world['company']}/payment-due-cash-inflow/")
    assert got.status_code == 403
