# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Supplier advances against purchase orders (Sidharth, 2026-12-26, preview
mockups/order-advances/1): paid against an order on the Payment, adjusted on
the purchase invoice of that order's goods on Submit (all that is left, up to
the bill, can be lowered), released when the order is closed."""

from decimal import Decimal as D

import pytest

from buying.models import PurchaseOrder
from core.models import Ledger, LedgerGroup, PartyBankAccount
from posting.service import gl_balance
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_payments import _ap_bill, _owed, _pay, _url, accountant  # noqa: F401
from tests.test_purchase_invoices import _body, _inv_url, g_company, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def ready(received, alpha):
    """Goods received against the order (not billed yet), a bank ledger and the
    supplier's account."""
    g = received
    with use_tenant(alpha):
        company = g_company(g)
        group = LedgerGroup.objects.get(company=company, code="bank_accounts")
        bank = Ledger.objects.create(company=company, group=group, name="HDFC Bank CA 5020")
        supplier = Ledger.objects.get(pk=g["local"])
        account = PartyBankAccount.objects.create(
            party=supplier.party, holder_name="Darjeeling Tea Traders",
            account_number="320100994417", ifsc="SBIN0000154", bank_name="State Bank of India",
            is_main=True,
        )  # fmt: skip
    return {**g, "bank": bank.pk, "account": account.pk}


def _draft_bill(client, g):
    draft = call(client, "get", f"{_inv_url(g)}draft-from/?receipt={g['receipt']}").json()
    inv = call(client, "post", _inv_url(g), _body(g, draft))
    assert inv.status_code == 201, inv.json()
    return draft, inv.json()


def _box(inv):
    return inv["order_advances"]


def test_an_advance_against_the_order_is_adjusted_on_its_bill(
    ready, owner, buyer, accountant, alpha
):
    g = ready
    form = call(accountant, "get", f"{_url(g)}bills/?supplier={g['local']}").json()
    assert [o["number"] for o in form["orders"]] == [g["po_number"]]

    # 50,000 paid against the order.
    adv = _pay(owner, g, [], submit=True, orders=[{"order": g["po"], "amount": "50000.00"}])
    assert adv.status_code == 201, adv.json()
    adv = adv.json()
    assert adv["on_account"] == "50000.00" and adv["untagged"] == "0.00"
    assert [(t["number"], t["amount"]) for t in adv["orders"]] == [(g["po_number"], "50000.00")]
    assert _owed(alpha, g) == D("-50000")  # the supplier owes us the advance
    # Kept for the order: not offered to set off other bills.
    form = call(accountant, "get", f"{_url(g)}bills/?supplier={g['local']}").json()
    assert form["advances"] == []
    assert form["orders"][0]["advance_earlier"] == "50000.00"
    ap = _ap_bill(accountant, g, f"pv-{adv['id']}")
    assert ap["balance"] == "-50000.00" and g["po_number"] in ap["our_no"]
    po = call(buyer, "get", f"purchase-orders/{g['po']}/").json()
    assert (po["advances"]["paid"], po["advances"]["left"]) == ("50000.00", "50000.00")

    # The bill of the order's goods offers all of it; the person lowers it to 20,000.
    draft, inv = _draft_bill(buyer, g)
    box = _box(inv)
    assert [(r["number"], r["left"], r["amount"]) for r in box["rows"]] == [
        (adv["number"], "50000.00", "50000.00")
    ]
    lower = [{"advance": adv["id"], "order": g["po"], "amount": "20000.00"}]
    too_much = [{"advance": adv["id"], "order": g["po"], "amount": "60000.00"}]
    body = _body(g, draft, bill_total=inv["total"])
    over = call(buyer, "patch", f"purchase-invoices/{inv['id']}/", {**body, "advances": too_much})
    assert over.status_code == 200, over.json()  # a draft keeps it; only what is left counts
    assert _box(over.json())["rows"][0]["amount"] == "50000.00"
    done = call(
        owner,
        "patch",
        f"purchase-invoices/{inv['id']}/",
        {**body, "advances": lower, "submit": True},
    )
    assert done.status_code == 200, done.json()
    inv = done.json()
    assert inv["status"] == "submitted"
    assert [(r["number"], r["amount"]) for r in _box(inv)["rows"]] == [(adv["number"], "20000.00")]
    net = D(inv["total"]) - D(inv["tds_total"])
    pdf = call(buyer, "get", f"purchase-invoices/{inv['id']}/pdf/")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    # Nothing more posts: the supplier is owed the bill less the whole advance.
    assert _owed(alpha, g) == net - D("50000")
    bill = _ap_bill(accountant, g, f"pi-{inv['id']}")
    assert bill["paid"] == "20000.00" and adv["number"] in bill["paid_note"]
    assert D(bill["balance"]) == net - D("20000")
    assert _ap_bill(accountant, g, f"pv-{adv['id']}")["balance"] == "-30000.00"
    po = call(buyer, "get", f"purchase-orders/{g['po']}/").json()
    row = po["advances"]["rows"][0]
    assert (row["adjusted"], row["left"], row["bills"]) == ("20000.00", "30000.00", [inv["number"]])
    conn = call(accountant, "get", f"companies/{g['company']}/connections/payment/{adv['id']}/")
    kinds = {k["type"]: k["count"] for grp in conn.json()["groups"] for k in grp["kinds"]}
    assert kinds["purchase_order"] == 1 and kinds["purchase_invoice"] == 1

    # The advance cannot be cancelled while the bill adjusts it; cancelling the bill frees it.
    gone = call(owner, "post", f"payments/{adv['id']}/cancel/", {"reason": "x"})
    assert gone.status_code == 400 and inv["number"] in str(gone.json())
    back = call(owner, "post", f"purchase-invoices/{inv['id']}/cancel/", {"reason": "x"})
    assert back.status_code == 200, back.json()
    assert _ap_bill(accountant, g, f"pv-{adv['id']}")["balance"] == "-50000.00"


def test_a_bill_takes_no_more_than_it_leaves_to_pay_and_a_closed_order_frees_the_rest(
    ready, owner, alpha
):
    g = ready
    adv = _pay(owner, g, [], submit=True, orders=[{"order": g["po"], "amount": "500000.00"}])
    assert adv.status_code == 201, adv.json()
    adv = adv.json()
    draft, inv = _draft_bill(owner, g)
    body = _body(g, draft, bill_total=inv["total"], submit=True)
    done = call(owner, "patch", f"purchase-invoices/{inv['id']}/", body)
    assert done.status_code == 200, done.json()
    inv = done.json()
    net = D(inv["total"]) - D(inv["tds_total"])
    assert D(_box(inv)["adjusted"]) == net and D(_box(inv)["still_to_pay"]) == 0
    assert _ap_bill(owner, g, f"pi-{inv['id']}") is None  # settled by the advance
    left = D("500000") - net
    assert D(_ap_bill(owner, g, f"pv-{adv['id']}")["balance"]) == -left

    # While the order is open, the rest stays with it; closed, it is free for other bills.
    form = call(owner, "get", f"{_url(g)}bills/?supplier={g['local']}").json()
    assert form["advances"] == []
    with use_tenant(alpha):
        PurchaseOrder.objects.filter(pk=g["po"]).update(status=PurchaseOrder.CLOSED)
    form = call(owner, "get", f"{_url(g)}bills/?supplier={g['local']}").json()
    assert [(a["number"], D(a["left"])) for a in form["advances"]] == [(adv["number"], left)]


def test_tag_to_order_on_a_submitted_advance(ready, owner, buyer, accountant, alpha):
    g = ready
    adv = _pay(owner, g, [], submit=True, on_account="30000.00").json()
    tag = [{"order": g["po"], "amount": "25000.00"}]
    no = call(accountant, "post", f"payments/{adv['id']}/orders/", {"orders": tag})
    assert no.status_code == 403
    over = [{"order": g["po"], "amount": "35000.00"}]
    refused = call(owner, "post", f"payments/{adv['id']}/orders/", {"orders": over})
    assert refused.status_code == 400 and "left of this advance" in str(refused.json())
    done = call(owner, "post", f"payments/{adv['id']}/orders/", {"orders": tag})
    assert done.status_code == 200, done.json()
    assert done.json()["untagged"] == "5000.00"
    # Only the untagged 5,000 can be set off against other bills.
    form = call(owner, "get", f"{_url(g)}bills/?supplier={g['local']}").json()
    assert [a["left"] for a in form["advances"]] == ["5000.00"]
    with use_tenant(alpha):
        assert gl_balance(Ledger.objects.get(pk=g["bank"])) == D("-30000")  # posts nothing more

    # Once a bill adjusts it, the tag cannot go below that.
    draft, inv = _draft_bill(owner, g)
    use = [{"advance": adv["id"], "order": g["po"], "amount": "10000.00"}]
    body = _body(g, draft, bill_total=inv["total"], submit=True, advances=use)
    assert call(owner, "patch", f"purchase-invoices/{inv['id']}/", body).status_code == 200
    less = [{"order": g["po"], "amount": "5000.00"}]
    refused = call(owner, "post", f"payments/{adv['id']}/orders/", {"orders": less})
    assert refused.status_code == 400 and "cannot be less" in str(refused.json())

    # The Owner's "Cancel adjustment": the advance is free again, the bill due again.
    pick = {"advance": adv["id"], "order": g["po"]}
    no = call(buyer, "post", f"purchase-invoices/{inv['id']}/advances/cancel/", pick)
    assert no.status_code == 403
    owed = _owed(alpha, g)
    undone = call(owner, "post", f"purchase-invoices/{inv['id']}/advances/cancel/", pick)
    assert undone.status_code == 200, undone.json()
    assert undone.json()["order_advances"] is None or not undone.json()["order_advances"]["rows"]
    assert _owed(alpha, g) == owed  # nothing posted
    bill = _ap_bill(owner, g, f"pi-{inv['id']}")
    assert bill["paid"] == "0.00"
    assert call(owner, "post", f"payments/{adv['id']}/orders/", {"orders": less}).status_code == 200


def test_make_payment_into_a_saved_draft_keeps_its_order_tags(ready, owner, accountant, alpha):
    import datetime

    from core.models import LedgerOpeningBill

    g = ready
    draft = _pay(
        accountant, g, [], on_account="5000", orders=[{"order": g["po"], "amount": "10000.00"}]
    )
    assert draft.status_code == 201, draft.json()
    draft = draft.json()
    with use_tenant(alpha):
        old = LedgerOpeningBill.objects.create(
            ledger_id=g["local"], ref="DT/77", bill_date=TODAY - datetime.timedelta(days=30),
            amount=D("8000"), side="cr",
        )  # fmt: skip
    body = {"pay_date": TODAY.isoformat(), "paid_from": g["bank"], "mode": "neft",
            "bills": [f"ob-{old.pk}"]}  # fmt: skip
    made = call(accountant, "post", f"{_url(g)}make/", body)
    assert made.status_code == 200, made.json()
    got = call(accountant, "get", f"payments/{draft['id']}/").json()
    assert [(t["number"], t["amount"]) for t in got["orders"]] == [(g["po_number"], "10000.00")]
    assert got["untagged"] == "5000.00" and got["on_account"] == "15000.00"
    assert [ln["bill_no"] for ln in got["lines"]] == ["DT/77"]


def test_a_fully_billed_order_takes_no_advance(ready, owner, buyer, accountant, alpha):
    """Sidharth, 2026-12-30: money goes either against the order or against its
    bill. Once bills cover the whole order it is not offered on the Payment and
    cannot be tagged; "100%" never reads "1E+2%"."""
    from buying.models import PurchaseInvoiceLine
    from buying.order_advances import percent

    assert percent(D("100.000000")) == "100"
    g = ready
    draft, inv = _draft_bill(buyer, g)
    body = _body(g, draft, bill_total=inv["total"], submit=True)
    done = call(buyer, "patch", f"purchase-invoices/{inv['id']}/", body)
    assert done.status_code == 200, done.json()
    assert done.json()["status"] == "submitted"
    with use_tenant(alpha):
        billed = sum(
            PurchaseInvoiceLine.objects.filter(invoice_id=inv["id"]).values_list(
                "amount", flat=True
            )
        )
        PurchaseOrder.objects.filter(pk=g["po"]).update(total=billed)
    form = call(accountant, "get", f"{_url(g)}bills/?supplier={g['local']}").json()
    assert form["orders"] == []
    no = _pay(owner, g, [], orders=[{"order": g["po"], "amount": "1000.00"}])
    assert no.status_code == 400 and "fully billed" in str(no.json())


def test_cash_outflow_takes_off_advances_already_paid(ready, owner, buyer):
    """Sidharth 2026-12-30: advances already paid no longer show as still to pay
    on Payment Due and Cash Outflow."""
    g = ready

    def lines():
        got = call(buyer, "get", f"companies/{g['company']}/payment-due-cash-outflow/?all=1")
        assert got.status_code == 200, got.json()
        return [x for x in got.json()["results"] if x["kind"] != "tds"]

    [x] = lines()
    assert (x["kind"], x["amount"]) == ("unbilled", "158208.00")
    adv = _pay(owner, g, [], submit=True, orders=[{"order": g["po"], "amount": "50000.00"}])
    assert adv.status_code == 201, adv.json()
    [x] = lines()
    assert x["amount"] == "108208.00"
    assert "less advance" in x["how"] and adv.json()["number"] in x["how"]
    # A plain On Account advance for the rest leaves nothing to pay.
    free = _pay(owner, g, [], submit=True, on_account="108208.00")
    assert free.status_code == 201, free.json()
    assert lines() == []
