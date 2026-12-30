# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Customer advances against sales orders (Sidharth, 2026-12-26, preview
mockups/order-advances/2): received against an order on the Receipt, adjusted
on the sales invoice of that order's goods on Submit (all that is left, up to
the invoice, can be lowered), released when the order is closed."""

from decimal import Decimal as D

import pytest

from core.models import Ledger, LedgerGroup
from posting import accounts
from posting.service import gl_balance
from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_purchase_orders import client_for
from tests.test_receipts import _ar_row, _owed, _receive, _url
from tests.test_sales_invoices import body, sales_ledger, sent_note
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def accountant(alpha):
    return client_for(alpha, "accounts@x.in", "accountant")


@pytest.fixture
def sent(seller, books):
    """10 cartons sent against a submitted order (not billed yet) and a bank ledger."""
    w = books
    sales_ledger(w)
    note = sent_note(seller, w)
    with use_tenant(w["tenant"]):
        from selling.models import DeliveryNote

        n = DeliveryNote.objects.select_related("order").get(pk=note["id"])
        bank = Ledger.objects.create(
            company_id=w["company"],
            group=LedgerGroup.objects.get(company_id=w["company"], code="bank_accounts"),
            name="HDFC Bank CA 5020",
        )
    return {
        **w, "note": note["id"], "so": n.order_id, "so_number": n.order.number,
        "customer": n.customer_id, "bank": bank.pk,
    }  # fmt: skip


def _draft_invoice(client, w):
    made = call(client, "post", f"delivery-notes/{w['note']}/invoice/", {})
    assert made.status_code == 201, made.json()
    return made.json()


def test_an_advance_against_the_order_is_adjusted_on_its_invoice(sent, seller, owner, accountant):
    w = sent
    form = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    assert [o["number"] for o in form["orders"]] == [w["so_number"]]

    # 10,000 received against the order.
    adv = _receive(accountant, w, [], submit=True, orders=[{"order": w["so"], "amount": "10000"}])
    assert adv.status_code == 201, adv.json()
    adv = adv.json()
    assert (adv["on_account"], adv["untagged"]) == ("10000.00", "0.00")
    assert [(t["number"], t["amount"]) for t in adv["orders"]] == [(w["so_number"], "10000.00")]
    assert _owed(w) == D("-10000")  # we owe the customer the advance
    # Kept for the order: not offered to set off other invoices.
    form = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    assert form["advances"] == []
    assert form["orders"][0]["advance_earlier"] == "10000.00"
    ar = _ar_row(accountant, w, f"rv-{adv['id']}")
    assert ar["balance"] == "-10000.00" and w["so_number"] in ar["po"]
    so = call(seller, "get", f"sales-orders/{w['so']}/").json()
    assert (so["advances"]["received"], so["advances"]["left"]) == ("10000.00", "10000.00")

    # The invoice of the order's goods offers all of it; lowered to 4,000.
    inv = _draft_invoice(seller, w)
    got = call(seller, "get", f"sales-invoices/{inv['id']}/").json()
    box = got["order_advances"]
    assert [(r["number"], r["left"], r["amount"]) for r in box["rows"]] == [
        (adv["number"], "10000.00", "10000.00")
    ]
    lower = [{"advance": adv["id"], "order": w["so"], "amount": "4000"}]
    done = call(
        seller, "patch", f"sales-invoices/{inv['id']}/", body(got, advances=lower, submit=True)
    )
    assert done.status_code == 200, done.json()
    inv = done.json()
    assert inv["status"] == "submitted"
    assert [(r["number"], r["amount"]) for r in inv["order_advances"]["rows"]] == [
        (adv["number"], "4000.00")
    ]
    total = D(inv["total"])
    pdf = call(seller, "get", f"sales-invoices/{inv['id']}/pdf/")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    # Nothing more posts: the customer owes the invoice less the whole advance.
    assert _owed(w) == total - D("10000")
    row = _ar_row(accountant, w, f"si-{inv['id']}")
    assert row["received"] == "4000.00" and adv["number"] in row["received_note"]
    assert D(row["balance"]) == total - D("4000")
    assert _ar_row(accountant, w, f"rv-{adv['id']}")["balance"] == "-6000.00"
    so = call(seller, "get", f"sales-orders/{w['so']}/").json()
    r = so["advances"]["rows"][0]
    assert (r["adjusted"], r["left"], r["invoices"]) == ("4000.00", "6000.00", [inv["number"]])
    conn = call(accountant, "get", f"companies/{w['company']}/connections/receipt/{adv['id']}/")
    kinds = {k["type"]: k["count"] for grp in conn.json()["groups"] for k in grp["kinds"]}
    assert kinds["sales_order"] == 1 and kinds["sales_invoice"] == 1

    # The receipt for the rest sees only what is left of the invoice.
    form = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    bill = next(b for b in form["bills"] if b["key"] == f"si-{inv['id']}")
    assert D(bill["balance"]) == total - D("4000")

    # Owner's "Cancel adjustment": the invoice is due in full again, the advance free on its order.
    no = call(seller, "post", f"sales-invoices/{inv['id']}/advances/cancel/",
              {"advance": adv["id"], "order": w["so"]})  # fmt: skip
    assert no.status_code == 403
    undo = call(owner, "post", f"sales-invoices/{inv['id']}/advances/cancel/",
                {"advance": adv["id"], "order": w["so"]})  # fmt: skip
    assert undo.status_code == 200, undo.json()
    assert D(_ar_row(accountant, w, f"si-{inv['id']}")["balance"]) == total
    assert _ar_row(accountant, w, f"rv-{adv['id']}")["balance"] == "-10000.00"
    assert _owed(w) == total - D("10000")  # the books never moved


def test_an_invoice_takes_no_more_than_its_total_and_a_closed_order_frees_the_rest(
    sent, seller, owner, accountant
):
    w = sent
    adv = _receive(accountant, w, [], submit=True, orders=[{"order": w["so"], "amount": "50000"}])
    assert adv.status_code == 201, adv.json()
    adv = adv.json()
    inv = _draft_invoice(seller, w)
    done = call(seller, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    inv = done.json()
    total = D(inv["total"])
    box = inv["order_advances"]
    assert D(box["adjusted"]) == total and D(box["still_to_pay"]) == 0
    assert _ar_row(accountant, w, f"si-{inv['id']}") is None  # settled by the advance
    left = D("50000") - total
    assert D(_ar_row(accountant, w, f"rv-{adv['id']}")["balance"]) == -left
    # While the order is open the rest stays with it; it cannot be cancelled.
    form = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    assert form["advances"] == []
    gone = call(owner, "post", f"receipts/{adv['id']}/cancel/", {"reason": "x"})
    assert gone.status_code == 400 and inv["number"] in str(gone.json())
    # Closed, what is left is a plain advance for any invoice.
    with use_tenant(w["tenant"]):
        from selling.models import SalesOrder

        SalesOrder.objects.filter(pk=w["so"]).update(status=SalesOrder.CLOSED)
    form = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    assert [(a["number"], a["left"]) for a in form["advances"]] == [(adv["number"], f"{left}")]


def test_tag_to_order_on_a_submitted_receipt(sent, owner, accountant):
    w = sent
    adv = _receive(accountant, w, [], submit=True, on_account="8000").json()
    url = f"receipts/{adv['id']}/orders/"
    no = call(accountant, "post", url, {"orders": [{"order": w["so"], "amount": "5000"}]})
    assert no.status_code == 403
    too_much = call(owner, "post", url, {"orders": [{"order": w["so"], "amount": "9000"}]})
    assert too_much.status_code == 400 and "left of this advance" in str(too_much.json())
    ok = call(owner, "post", url, {"orders": [{"order": w["so"], "amount": "5000"}]})
    assert ok.status_code == 200, ok.json()
    r = ok.json()
    assert (r["untagged"], [t["amount"] for t in r["orders"]]) == ("3000.00", ["5000.00"])
    form = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    assert [a["left"] for a in form["advances"]] == ["3000.00"]


def test_a_euro_advance_is_adjusted_at_its_own_rate(sent, seller, accountant):
    """Received at 92, the invoice booked at 90: the 200 between is exchange gain,
    posted with the invoice (Dr the customer, Cr Exchange Gain or Loss)."""
    from core.models import Currency
    from selling import order_advances
    from selling.models import SalesInvoice

    w = sent
    with use_tenant(w["tenant"]):
        eur, _ = Currency.objects.get_or_create(code="EUR", defaults={"name": "Euro"})
        Ledger.objects.filter(pk=w["customer"]).update(currency=eur)
    swift = {"mode": "swift", "reference": "HDFCI2612180044"}
    adv = _receive(accountant, w, [], submit=True, exchange_rate="92",
                   orders=[{"order": w["so"], "amount": "100"}], **swift)  # fmt: skip
    assert adv.status_code == 201, adv.json()
    adv = adv.json()
    assert (adv["fc_on_account"], adv["on_account"]) == ("100.00", "9200.00")
    inv = _draft_invoice(seller, w)
    with use_tenant(w["tenant"]):
        SalesInvoice.objects.filter(pk=inv["id"]).update(export_currency="EUR", export_rate=D("90"))
        si = SalesInvoice.objects.get(pk=inv["id"])
        rows = order_advances.plan(si)
        assert [(r["amount"], r["bill_inr"], r["advance_inr"]) for r in rows] == [
            (D("100.00"), D("9000.00"), D("9200"))
        ]
        lines = order_advances.gl_lines(si)
        fx = accounts.system_ledger(si.company, accounts.EXCHANGE_DIFFERENCE)
        assert [(g.ledger.pk, g.debit, g.credit) for g in lines] == [
            (w["customer"], D("200"), D("0")),
            (fx.pk, D("0"), D("200")),
        ]
        assert gl_balance(fx) == 0


def test_a_fully_invoiced_order_takes_no_advance(sent, seller, accountant):
    """Sidharth, 2026-12-30: money is taken either against the order or against
    its invoice. Once invoices cover the whole order it is not offered on the
    Receipt (and cannot be tagged), and "100%" reads as such, never "1E+2%"."""
    from selling.order_advances import percent

    assert (percent(D("100.000000")), percent(D("12.50")), percent(D("0"))) == ("100", "12.5", None)
    w = sent
    inv = _draft_invoice(seller, w)
    done = call(seller, "post", f"sales-invoices/{inv['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    with use_tenant(w["tenant"]):
        from selling.models import SalesInvoiceLine, SalesOrder

        billed = sum(
            SalesInvoiceLine.objects.filter(invoice_id=inv["id"]).values_list("amount", flat=True)
        )
        SalesOrder.objects.filter(pk=w["so"]).update(total=billed + 1)
    form = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    assert [o["number"] for o in form["orders"]] == [w["so_number"]]  # 1 rupee still to bill
    with use_tenant(w["tenant"]):
        SalesOrder.objects.filter(pk=w["so"]).update(total=billed)
    form = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    assert form["orders"] == []
    no = _receive(accountant, w, [], orders=[{"order": w["so"], "amount": "1000"}])
    assert no.status_code == 400 and "fully invoiced" in str(no.json())


def test_cash_inflow_takes_off_advances_already_received(sent, seller, accountant):
    """Sidharth 2026-12-30: an order whose advance came in still showed in full
    on Payment Due and Cash Inflow."""
    w = sent

    def mine():
        got = call(seller, "get", f"companies/{w['company']}/payment-due-cash-inflow/")
        assert got.status_code == 200, got.json()
        [row] = got.json()["results"]
        lines = call(
            seller, "get", f"companies/{w['company']}/payment-due-cash-inflow/?lines={row['id']}"
        ).json()["results"]
        return D(row["total"]), lines

    before, lines = mine()
    assert before > D("15000")
    # Against the order: off the order's goods delivered, not billed.
    adv = _receive(accountant, w, [], submit=True, orders=[{"order": w["so"], "amount": "10000"}])
    assert adv.status_code == 201, adv.json()
    total, lines = mine()
    assert total == before - D("10000")
    note = next(x for x in lines if x["kind"] == "unbilled")
    assert "less advance" in note["how"] and adv.json()["number"] in note["how"]
    # A plain On Account advance comes off the same customer too.
    free = _receive(accountant, w, [], submit=True, on_account="5000")
    assert free.status_code == 201, free.json()
    assert free.json()["on_account"] == "5000.00"
    assert mine()[0] == before - D("15000")
    # A draft is not money in.
    draft = _receive(accountant, w, [], submit=False, on_account="1000")
    assert draft.status_code == 201, draft.json()
    assert mine()[0] == before - D("15000")
