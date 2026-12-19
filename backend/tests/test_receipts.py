# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Receipt voucher (Sidharth, 2026-12-18, preview mockups/receipt-voucher/1):
money received from one customer against its open invoices, with the TDS the
customer deducted; Dr bank, Dr TDS Receivable, Cr customer."""

import datetime
from decimal import Decimal as D

import pytest

from core.models import DR, Ledger, LedgerGroup, LedgerOpeningBill
from posting import accounts
from posting.service import gl_balance
from tenancy.context import use_tenant
from tests.test_credit_notes import billed
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_purchase_orders import client_for
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def accountant(alpha):
    return client_for(alpha, "accounts@x.in", "accountant")


@pytest.fixture
def sold(seller, books):
    """A submitted invoice, a bank ledger and the Cash ledger."""
    w = books
    inv = billed(seller, w)
    with use_tenant(w["tenant"]):
        company = w["company"]
        bank = Ledger.objects.create(
            company_id=company,
            group=LedgerGroup.objects.get(company_id=company, code="bank_accounts"),
            name="HDFC Bank CA 5020",
        )
        cash, _ = Ledger.objects.get_or_create(
            company_id=company,
            name="Cash",
            defaults={"group": LedgerGroup.objects.get(company_id=company, code="cash_in_hand")},
        )
        from selling.models import SalesInvoice

        customer = SalesInvoice.objects.get(pk=inv["id"]).customer_id
    return {**w, "inv": inv, "bank": bank.pk, "cash": cash.pk, "customer": customer}


def _url(w):
    return f"companies/{w['company']}/receipts/"


def _owed(w) -> D:
    with use_tenant(w["tenant"]):
        return gl_balance(Ledger.objects.get(pk=w["customer"]))


def _receive(client, w, lines, submit=False, **more):
    body = {
        "customer": w["customer"],
        "received_in": w["bank"],
        "receipt_date": TODAY.isoformat(),
        "mode": "neft",
        "reference": "SBIN426352187340",
        "lines": lines,
        "submit": submit,
        **more,
    }
    return call(client, "post", _url(w), body)


def _ar_row(client, w, key):
    got = call(client, "get", f"companies/{w['company']}/accounts-receivable/?view=bills&all=1")
    assert got.status_code == 200, got.json()
    return next((r for r in got.json()["results"] if r["id"] == key), None)


def test_part_receipt_with_tds_posts_and_shows_on_accounts_receivable(
    sold, accountant, owner, seller
):
    w = sold
    inv = w["inv"]
    key = f"si-{inv['id']}"
    owed = _owed(w)
    bills = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    row = next(b for b in bills["bills"] if b["key"] == key)
    assert D(row["balance"]) == owed == D(inv["total"])
    assert row["taxable"] == inv["taxable_total"]
    setup = call(accountant, "get", f"{_url(w)}setup/").json()
    assert any(s["value"] == "194Q" for s in setup["sections"])
    assert setup["cash_limit"] == "200000.00"

    # TDS needs its section.
    no_section = _receive(accountant, w, [{"key": key, "amount": "1000.00", "tds": "22.80"}])
    assert no_section.status_code == 400 and "section" in str(no_section.json())
    # Received + TDS cannot pass the balance.
    over = _receive(accountant, w, [{"key": key, "amount": str(owed), "tds": "1.00",
                                      "tds_section": "194Q"}])  # fmt: skip
    assert over.status_code == 400 and "more than its balance" in str(over.json())

    draft = _receive(
        accountant,
        w,
        [{"key": key, "amount": "1000.00", "tds": "22.80", "tds_section": "194Q"}],
        on_account="500.00",
    )
    assert draft.status_code == 201, draft.json()
    r = draft.json()
    assert r["status"] == "draft" and r["number"] == ""
    assert (r["total"], r["tds_total"], r["settled"]) == ("1500.00", "22.80", "1522.80")
    preview = call(accountant, "get", f"receipts/{r['id']}/ledger-posting/").json()
    assert [(x["debit"], x["credit"]) for x in preview["rows"]] == [
        ("1500.00", "0.00"),
        ("22.80", "0.00"),
        ("0.00", "1522.80"),
    ]
    # In a draft the bill says so; nothing is received yet.
    again = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    assert next(b for b in again["bills"] if b["key"] == key)["in_draft"][0]["id"] == r["id"]
    assert _ar_row(accountant, w, key)["received"] == "0.00"

    # The Accounts role submits.
    done = call(accountant, "patch", f"receipts/{r['id']}/", {**_body_of(w, r), "submit": True})
    assert done.status_code == 200, done.json()
    r = done.json()
    assert r["status"] == "submitted" and r["number"]
    assert _owed(w) == owed - D("1522.80")
    with use_tenant(w["tenant"]):
        assert gl_balance(Ledger.objects.get(pk=w["bank"])) == D("1500")
        from core.models import Company

        tds = accounts.system_ledger(Company.objects.get(pk=w["company"]), accounts.TDS_RECEIVABLE)
        assert tds.name == "TDS Receivable" and gl_balance(tds) == D("22.80")

    ar = _ar_row(accountant, w, key)
    assert ar["received"] == "1022.80" and r["number"] in ar["received_note"]
    assert "194Q" in ar["received_note"]
    assert D(ar["balance"]) == owed - D("1022.80")
    advance = _ar_row(accountant, w, f"rv-{r['id']}")
    assert advance["balance"] == "-500.00"

    line = r["lines"][0]
    assert line["received_earlier"] == "0.00" and line["received_now"] == "1000.00"
    assert line["tds"] == "22.80" and line["tds_section"] == "194Q"
    assert D(line["still_due"]) == owed - D("1022.80")

    for layout in ("", "&layout=voucher"):
        pdf = call(accountant, "get", f"receipts/{r['id']}/pdf/?download=1{layout}")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    where = f"companies/{w['company']}/connections/sales_invoice/{inv['id']}/"
    conn = call(accountant, "get", where)
    kinds = [k for grp in conn.json()["groups"] for k in grp["kinds"]]
    assert any(k["type"] == "receipt" and k["count"] == 1 for k in kinds)

    # The invoice cannot be cancelled while a receipt is against it.
    gone = call(owner, "post", f"sales-invoices/{inv['id']}/cancel/", {"reason": "x"})
    assert gone.status_code == 400 and "Receipt" in str(gone.json())

    # Only the Owner cancels a submitted receipt; the bill opens again.
    refused = call(accountant, "post", f"receipts/{r['id']}/cancel/", {"reason": "wrong"})
    assert refused.status_code == 403
    back = call(owner, "post", f"receipts/{r['id']}/cancel/", {"reason": "wrong customer"})
    assert back.status_code == 200 and back.json()["status"] == "cancelled"
    assert _owed(w) == owed
    assert _ar_row(accountant, w, key)["received"] == "0.00"


def _body_of(w, r):
    return {
        "customer": w["customer"],
        "received_in": r["received_in"],
        "receipt_date": r["receipt_date"],
        "mode": r["mode"],
        "reference": r["reference"],
        "on_account": r["on_account"],
        "lines": [
            {
                "key": ln["key"],
                "amount": ln["received_now"],
                "tds": ln["tds"],
                "tds_section": ln["tds_section"],
            }
            for ln in r["lines"]
        ],  # fmt: skip
    }


def test_a_bill_is_never_settled_twice(sold, accountant):
    w = sold
    key = f"si-{w['inv']['id']}"
    full = str(_owed(w))
    one = _receive(accountant, w, [{"key": key, "amount": full}]).json()
    two = _receive(accountant, w, [{"key": key, "amount": full}], submit=True)
    assert two.status_code == 201 and two.json()["status"] == "submitted"
    # The advice still shows the bill it settled in full.
    [line] = two.json()["lines"]
    assert line["amount"] == full and line["balance"] == full and line["still_due"] == "0.00"
    # The first draft's Submit finds the bill already settled.
    late = call(accountant, "patch", f"receipts/{one['id']}/", {**_body_of(w, one), "submit": True})
    assert late.status_code == 400 and "not an open bill" in str(late.json())


def test_utr_is_needed_but_not_for_cash_and_cash_over_the_limit_is_refused(sold, accountant):
    w = sold
    key = f"si-{w['inv']['id']}"
    no_utr = _receive(accountant, w, [{"key": key, "amount": "100.00"}], submit=True, reference="")
    assert no_utr.status_code == 400 and "UTR" in str(no_utr.json())
    # Cash goes to a cash ledger.
    wrong = _receive(accountant, w, [{"key": key, "amount": "100.00"}], mode="cash")
    assert wrong.status_code == 400 and "cash ledger" in str(wrong.json())
    cash = _receive(
        accountant, w, [{"key": key, "amount": "100.00"}], mode="cash", received_in=w["cash"],
        reference="", submit=True,
    )  # fmt: skip
    assert cash.status_code == 201, cash.json()
    # ₹2,00,000 or more in cash from one customer in a day is refused.
    big = _receive(
        accountant, w, [], mode="cash", received_in=w["cash"], on_account="199900.00",
        submit=True,
    )  # fmt: skip
    assert big.status_code == 400 and "269ST" in str(big.json())


def test_opening_bill_and_make_receipt_from_accounts_receivable(sold, accountant):
    w = sold
    old = TODAY - datetime.timedelta(days=60)
    with use_tenant(w["tenant"]):
        ob = LedgerOpeningBill.objects.create(
            ledger_id=w["customer"], ref="SO/0412", bill_date=old, due_date=old,
            amount=D("56640"), side=DR,
        )  # fmt: skip
    keys = [f"ob-{ob.pk}", f"si-{w['inv']['id']}"]
    made = call(accountant, "post", f"{_url(w)}make/", {"bills": keys})
    assert made.status_code == 201, made.json()
    r = call(accountant, "get", f"receipts/{made.json()['id']}/").json()
    assert {ln["key"] for ln in r["lines"]} == set(keys)
    assert r["lines"][0]["bill_no"] in ("SO/0412", w["inv"]["number"])
    # Again: the saved draft is opened, never a second one.
    again = call(accountant, "post", f"{_url(w)}make/", {"bills": keys[:1]})
    assert again.status_code == 200 and again.json() == {"id": r["id"], "saved_draft": True}


def test_a_euro_customer_pays_in_euro_with_bank_charges_and_exchange_gain(sold, accountant, owner):
    """Sidharth, 2026-12-18 (preview mockups/receipt-voucher/2; any currency, not
    only USD): the bill at its booked rate, the bank at today's; foreign banks'
    charges settle the bill too; the difference is exchange gain or loss."""
    from core.models import Currency
    from selling.models import SalesInvoice

    w = sold
    with use_tenant(w["tenant"]):
        eur, _ = Currency.objects.get_or_create(code="EUR", defaults={"name": "Euro"})
        Ledger.objects.filter(pk=w["customer"]).update(currency=eur)
        inv = SalesInvoice.objects.get(pk=w["inv"]["id"])
        inv.export_currency, inv.export_rate = "EUR", D("90")
        inv.shipping_bill_no, inv.shipping_bill_date = "4471023", TODAY
        inv.save()
        booked = inv.total
        company = inv.company
        bank = Ledger.objects.get(pk=w["bank"])
    fc_bal = (booked / D("90")).quantize(D("0.01"))
    key = f"si-{w['inv']['id']}"
    form = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    row = next(b for b in form["bills"] if b["key"] == key)
    assert (row["currency"], row["fc_balance"]) == ("EUR", f"{fc_bal}")
    assert form["currency"] == "EUR" and form["fc_total_due"] == f"{fc_bal}"
    owed = _owed(w)

    line = [{"key": key, "amount": f"{fc_bal - 10}", "charges": "10"}]
    swift = {"mode": "swift", "reference": "HDFCI2612180044"}
    no_rate = _receive(accountant, w, line, submit=True, **swift)
    assert no_rate.status_code == 400 and "bank's rate" in str(no_rate.json())
    tds = _receive(accountant, w, [{**line[0], "tds": "50", "tds_section": "194Q"}], **swift)
    assert tds.status_code == 400 and "no Indian TDS" in str(tds.json())
    cash = _receive(accountant, w, line, received_in=w["cash"], mode="cash")
    assert cash.status_code == 400 and "through the bank" in str(cash.json())
    too_much = _receive(accountant, w, [{**line[0], "charges": "11"}], **swift)
    assert too_much.status_code == 400 and "more than its balance" in str(too_much.json())

    got = _receive(accountant, w, line, submit=True, exchange_rate="92", **swift)
    assert got.status_code == 201, got.json()
    r = got.json()
    into = ((fc_bal - 10) * 92).quantize(D("0.01"))
    assert (r["currency"], r["fc_total"], r["fc_bank_charges"], r["purpose_code"]) == (
        "EUR", f"{fc_bal - 10}", "10.00", "P0102",
    )  # fmt: skip
    assert (D(r["total"]), D(r["bank_charges"])) == (into, D("920"))
    gain = booked - into - D("920")  # minus: a gain, booked at 90, bank at 92
    assert D(r["exchange_difference"]) == gain and gain < 0
    ln = r["lines"][0]
    assert (ln["received_now"], ln["fc_received_now"], ln["fc_charges"]) == (
        f"{booked}", f"{fc_bal - 10}", "10.00",
    )  # fmt: skip
    assert ln["fc_still_due"] == "0.00" and ln["realisation"]["full"] is True
    assert ln["realisation"]["shipping_bill_no"] == "4471023"
    with use_tenant(w["tenant"]):
        assert _owed(w) == owed - booked
        assert gl_balance(bank) == into
        assert gl_balance(accounts.system_ledger(company, accounts.BANK_CHARGES)) == D("920")
        fx = accounts.system_ledger(company, accounts.EXCHANGE_DIFFERENCE)
        assert gl_balance(fx) == gain
    assert _ar_row(accountant, w, key) is None  # settled in full

    # The e-BRC comes days later: typed on the submitted receipt.
    firc = call(accountant, "post", f"receipts/{r['id']}/firc/", {"firc_no": "HDFC0E2612180031"})
    assert firc.status_code == 200 and firc.json()["firc_no"] == "HDFC0E2612180031"
    advice = call(accountant, "get", f"receipts/{r['id']}/pdf/")
    assert advice.status_code == 200 and advice["Content-Type"] == "application/pdf"
    mail = call(accountant, "get", f"receipts/{r['id']}/mail/").json()
    assert "EUR" in mail["subject"] and "kept by the banks" in mail["message"]

    # An advance before shipment: kept in euro at the bank rate, Purpose P0103.
    adv = _receive(accountant, w, [], submit=True, on_account="100", exchange_rate="92", **swift)
    assert adv.status_code == 201, adv.json()
    adv = adv.json()
    assert (adv["purpose_code"], adv["on_account"], adv["fc_on_account"]) == (
        "P0103", "9200.00", "100.00",
    )  # fmt: skip
    assert adv["exchange_difference"] == "0.00"
    assert _ar_row(accountant, w, f"rv-{adv['id']}")["balance"] == "-9200.00"


def test_an_earlier_advance_is_set_against_an_invoice_and_can_be_reversed(sold, accountant, owner):
    """Sidharth, 2026-12-19 (preview mockups/receipt-advances/1): an On Account
    advance settles later invoices with the money that comes in now; when it
    covers them the receipt is an Advance Set-Off; cancelling frees it again."""
    w = sold
    key = f"si-{w['inv']['id']}"
    adv = _receive(accountant, w, [], submit=True, on_account="1000")
    assert adv.status_code == 201, adv.json()
    adv = adv.json()
    owed = _owed(w)
    form = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    assert [(a["number"], a["left"]) for a in form["advances"]] == [(adv["number"], "1000.00")]

    # Rs 300 of it, with Rs 500 from the bank, on the invoice.
    use = [{"advance": adv["id"], "amount": "300"}]
    both = _receive(accountant, w, [{"key": key, "amount": "800"}], advances=use, on_account="5")
    assert both.status_code == 400 and "not both" in str(both.json())
    over = _receive(accountant, w, [{"key": key, "amount": "200"}], advances=use)
    assert over.status_code == 400 and "more than the invoices" in str(over.json())
    got = _receive(accountant, w, [{"key": key, "amount": "800"}], advances=use, submit=True)
    assert got.status_code == 201, got.json()
    r = got.json()
    assert (r["total"], r["advance_used"], r["set_off_only"]) == ("500.00", "300.00", False)
    assert _owed(w) == owed - D("500")  # the advance was credited when it came in
    assert _ar_row(accountant, w, f"rv-{adv['id']}")["balance"] == "-700.00"
    left = call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()
    assert left["advances"][0]["left"] == "700.00"

    # The rest of the advance alone: an Advance Set-Off, no UTR, nothing posted.
    off = _receive(
        accountant, w, [{"key": key, "amount": "700"}], submit=True, reference="",
        advances=[{"advance": adv["id"], "amount": "700"}],
    )  # fmt: skip
    assert off.status_code == 201, off.json()
    off = off.json()
    assert (off["total"], off["set_off_only"]) == ("0.00", True)
    assert _owed(w) == owed - D("500")
    assert _ar_row(accountant, w, f"rv-{adv['id']}") is None  # used up
    assert (
        call(accountant, "get", f"{_url(w)}bills/?customer={w['customer']}").json()["advances"]
        == []
    )
    mail = call(accountant, "get", f"receipts/{off['id']}/mail/").json()
    assert "advance" in mail["subject"] and adv["number"] in mail["message"]
    assert call(accountant, "get", f"receipts/{off['id']}/pdf/").status_code == 200

    # The advance cannot go while it is used; cancelling the set-off frees it.
    gone = call(owner, "post", f"receipts/{adv['id']}/cancel/", {"reason": "x"})
    assert gone.status_code == 400 and off["number"] in str(gone.json())
    back = call(owner, "post", f"receipts/{off['id']}/cancel/", {"reason": "set wrongly"})
    assert back.status_code == 200, back.json()
    assert _ar_row(accountant, w, f"rv-{adv['id']}")["balance"] == "-700.00"
    assert _owed(w) == owed - D("500")


def test_a_euro_advance_is_used_at_its_own_rate(sold, accountant):
    """A foreign currency advance settles an invoice in its currency; the rupees
    between its rate and the invoice's booked rate go to Exchange Gain or Loss."""
    from core.models import Currency
    from selling.models import SalesInvoice

    w = sold
    with use_tenant(w["tenant"]):
        eur, _ = Currency.objects.get_or_create(code="EUR", defaults={"name": "Euro"})
        Ledger.objects.filter(pk=w["customer"]).update(currency=eur)
        SalesInvoice.objects.filter(pk=w["inv"]["id"]).update(
            export_currency="EUR", export_rate=D("90")
        )
        company = SalesInvoice.objects.get(pk=w["inv"]["id"]).company
    swift = {"mode": "swift", "reference": "HDFCI2612180044"}
    adv = _receive(accountant, w, [], submit=True, on_account="100", exchange_rate="92", **swift)
    assert adv.status_code == 201, adv.json()
    adv = adv.json()
    owed = _owed(w)
    off = _receive(
        accountant, w, [{"key": f"si-{w['inv']['id']}", "amount": "100"}], submit=True,
        advances=[{"advance": adv["id"], "amount": "100"}], mode="swift", reference="",
    )  # fmt: skip
    assert off.status_code == 201, off.json()
    off = off.json()
    assert (off["set_off_only"], off["advance_used"], off["exchange_difference"]) == (
        True, "9200.00", "-200.00",
    )  # fmt: skip
    with use_tenant(w["tenant"]):
        fx = accounts.system_ledger(company, accounts.EXCHANGE_DIFFERENCE)
        assert gl_balance(fx) == -D("200")  # a gain: in at 92, booked at 90
    assert _owed(w) == owed + D("200")
