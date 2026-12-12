# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Payment voucher (Sidharth, 2026-12-10, previews mockups/payment-voucher/1-3):
money paid to one supplier against its open bills, Dr supplier, Cr bank; one
draft per supplier from Accounts Payable's "Make Payment"."""

import datetime
from decimal import Decimal as D

import pytest

from core.models import Ledger, LedgerGroup, LedgerOpeningBill, PartyBankAccount
from posting.service import gl_balance
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_import_bills import imported  # noqa: F401
from tests.test_purchase_invoices import _body, _inv_url, g_company, received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, client_for, owner, world  # noqa: F401
from tests.test_purchase_returns import _bill

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def accountant(alpha):
    return client_for(alpha, "accounts@x.in", "accountant")


@pytest.fixture
def billed(buyer, received, alpha):
    """A submitted bill of the supplier, a bank ledger and the supplier's account."""
    g = received
    inv = _bill(buyer, g)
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
    return {**g, "inv": inv, "bank": bank.pk, "account": account.pk}


def _url(g):
    return f"companies/{g['company']}/payments/"


def _owed(alpha, g) -> D:
    with use_tenant(alpha):
        return -gl_balance(Ledger.objects.get(pk=g["local"]))


def _pay(client, g, lines, submit=False, **more):
    body = {
        "supplier": g["local"],
        "paid_from": g["bank"],
        "pay_date": TODAY.isoformat(),
        "mode": "neft",
        "bank_account": g["account"],
        "lines": lines,
        "submit": submit,
        **more,
    }
    return call(client, "post", _url(g), body)


def _ap_bill(client, g, key):
    got = call(client, "get", f"companies/{g['company']}/accounts-payable/?view=bills&all=1")
    assert got.status_code == 200, got.json()
    return next((r for r in got.json()["results"] if r["id"] == key), None)


def test_part_payment_and_on_account_post_and_show_on_accounts_payable(
    billed, owner, accountant, alpha
):
    g = billed
    inv = g["inv"]
    key = f"pi-{inv['id']}"
    bills = call(accountant, "get", f"{_url(g)}bills/?supplier={g['local']}").json()
    row = next(b for b in bills["bills"] if b["key"] == key)
    owed = _owed(alpha, g)
    assert D(row["balance"]) == owed

    # The accountant saves a draft: part of the bill and an advance.
    draft = _pay(accountant, g, [{"key": key, "amount": "1000.00"}], on_account="500.00")
    assert draft.status_code == 201, draft.json()
    p = draft.json()
    assert p["status"] == "draft" and p["total"] == "1500.00" and p["number"] == ""
    assert p["bank_account_detail"]["is_main"] is True
    preview = call(accountant, "get", f"payments/{p['id']}/ledger-posting/").json()
    assert [(r["debit"], r["credit"]) for r in preview["rows"]] == [
        ("1500.00", "0.00"),
        ("0.00", "1500.00"),
    ]
    # The bill now shows "in draft" on Accounts Payable; nothing is paid yet.
    ap = _ap_bill(accountant, g, key)
    assert ap["in_draft"] == [p["id"]] and ap["paid"] == "0.00"

    # Only the Owner submits; no UTR is needed for that.
    refused = call(accountant, "patch", f"payments/{p['id']}/", {**_body_of(g, p), "submit": True})
    assert refused.status_code == 403
    done = call(owner, "patch", f"payments/{p['id']}/", {**_body_of(g, p), "submit": True})
    assert done.status_code == 200, done.json()
    p = done.json()
    assert p["status"] == "submitted" and p["number"]
    assert _owed(alpha, g) == owed - D("1500")
    with use_tenant(alpha):
        assert gl_balance(Ledger.objects.get(pk=g["bank"])) == D("-1500")

    ap = _ap_bill(accountant, g, key)
    assert ap["paid"] == "1000.00" and ap["paid_note"] == p["number"]
    assert D(ap["balance"]) == owed - D("1000")
    advance = _ap_bill(accountant, g, f"pv-{p['id']}")
    assert advance["our_no"] == "On Account" and advance["balance"] == "-500.00"

    # The lines as the advice prints them.
    line = p["lines"][0]
    assert line["paid_earlier"] == "0.00" and line["pay_now"] == "1000.00"
    assert D(line["still_due"]) == owed - D("1000")

    # The UTR comes later, on the submitted payment.
    utr = call(accountant, "post", f"payments/{p['id']}/reference/", {"reference": "HDFCN5201"})
    assert utr.status_code == 200 and utr.json()["reference"] == "HDFCN5201"

    # Prints, connections.
    for layout in ("", "&layout=voucher"):
        pdf = call(accountant, "get", f"payments/{p['id']}/pdf/?download=1{layout}")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    conn = call(
        accountant, "get", f"companies/{g['company']}/connections/purchase_invoice/{inv['id']}/"
    )
    kinds = [k for grp in conn.json()["groups"] for k in grp["kinds"]]
    assert any(k["type"] == "payment" and k["count"] == 1 for k in kinds)

    # The bill cannot be cancelled while a payment pays it.
    gone = call(owner, "post", f"purchase-invoices/{inv['id']}/cancel/", {"reason": "x"})
    assert gone.status_code == 400 and "Payment" in str(gone.json())

    # Cancel (Owner) reverses the books and opens the bill again.
    assert (
        call(accountant, "post", f"payments/{p['id']}/cancel/", {"reason": "x"}).status_code == 403
    )
    back = call(owner, "post", f"payments/{p['id']}/cancel/", {"reason": "Wrong bank"})
    assert back.status_code == 200 and back.json()["status"] == "cancelled"
    assert _owed(alpha, g) == owed
    assert _ap_bill(accountant, g, key)["paid"] == "0.00"


def _body_of(g, p):
    return {
        "supplier": p["supplier"],
        "paid_from": p["paid_from"],
        "pay_date": p["pay_date"],
        "mode": p["mode"],
        "bank_account": p["bank_account"],
        "on_account": p["on_account"],
        "lines": [{"key": ln["key"], "amount": ln["pay_now"]} for ln in p["lines"]],
    }


def test_a_bill_is_never_paid_twice(billed, owner, alpha):
    g = billed
    key = f"pi-{g['inv']['id']}"
    owed = _owed(alpha, g)
    too_much = _pay(owner, g, [{"key": key, "amount": str(owed + 1)}])
    assert too_much.status_code == 400 and "more than its balance" in str(too_much.json())

    # Two drafts each paying the whole bill: the second Submit finds it paid.
    first = _pay(owner, g, [{"key": key, "amount": str(owed)}]).json()
    second = _pay(owner, g, [{"key": key, "amount": str(owed)}]).json()
    assert (
        call(
            owner, "patch", f"payments/{first['id']}/", {**_body_of(g, first), "submit": True}
        ).status_code
        == 200
    )
    again = call(
        owner, "patch", f"payments/{second['id']}/", {**_body_of(g, second), "submit": True}
    )
    assert again.status_code == 400 and "not an open bill" in str(again.json())
    assert _owed(alpha, g) == 0

    # Nothing to pay at all is refused; so is a ledger that is not bank or cash.
    empty = _pay(owner, g, [])
    assert empty.status_code == 400
    wrong = _pay(owner, g, [], on_account="10", paid_from=g["local"])
    assert wrong.status_code == 400 and "paid_from" in wrong.json()


def test_make_payment_makes_one_draft_per_supplier_and_uses_a_saved_draft(
    billed, owner, accountant, alpha
):
    g = billed
    with use_tenant(alpha):
        company = g_company(g)
        creditors = LedgerGroup.objects.get(company=company, code="sundry_creditors")
        other = Ledger.objects.create(
            company=company, group=creditors, name="Sandi Chem", party_side="supplier",
            bill_wise=True,
        )  # fmt: skip
        old = LedgerOpeningBill.objects.create(
            ledger=other, ref="SC/118", bill_date=TODAY - datetime.timedelta(days=90),
            amount=D("21600"), side="cr",
        )  # fmt: skip
    inv_key, ob_key = f"pi-{g['inv']['id']}", f"ob-{old.pk}"
    body = {"pay_date": TODAY.isoformat(), "paid_from": g["bank"], "mode": "neft",
            "bills": [inv_key, ob_key]}  # fmt: skip
    url = f"{_url(g)}make/"
    preview = call(accountant, "post", url, {**body, "preview": True})
    assert preview.status_code == 200, preview.json()
    rows = preview.json()["payments"]
    assert len(rows) == 2 and all("id" not in r for r in rows)
    by = {r["supplier"]: r for r in rows}
    assert by[g["local"]]["bank_account"]["id"] == g["account"]
    assert by[other.pk]["bank_account"] is None and by[other.pk]["amount"] == "21600.00"

    made = call(accountant, "post", url, body).json()["payments"]
    assert len(made) == 2 and all(r["id"] for r in made)
    sandi = next(r for r in made if r["supplier"] == other.pk)
    got = call(accountant, "get", f"payments/{sandi['id']}/").json()
    assert got["lines"][0]["bill_no"] == "SC/118" and got["total"] == "21600.00"

    # Ticked again: the saved draft is used, never a second one.
    again = call(accountant, "post", url, {**body, "preview": True}).json()["payments"]
    assert {r["saved_draft"] for r in again} == {r["id"] for r in made}
    call(accountant, "post", url, body)
    drafts = call(accountant, "get", f"{_url(g)}?view=draft").json()
    assert len(drafts) == 2

    # An opening bill named on a payment cannot be removed from the ledger.
    with use_tenant(alpha):
        from rest_framework.exceptions import ValidationError

        from core.api import _refuse_paid_bills

        with pytest.raises(ValidationError):
            _refuse_paid_bills([old])

    # A paid opening bill drops off Accounts Payable once submitted.
    p = call(owner, "get", f"payments/{sandi['id']}/").json()
    body = {**_body_of(g, p), "supplier": other.pk, "bank_account": None, "submit": True}
    # A bank payment needs the supplier's account to pay to (the bank file uses it).
    no_account = call(owner, "patch", f"payments/{sandi['id']}/", body)
    assert no_account.status_code == 400 and "bank_account" in no_account.json()
    done = call(owner, "patch", f"payments/{sandi['id']}/", {**body, "mode": "cheque"})
    assert done.status_code == 200, done.json()
    assert _ap_bill(owner, g, ob_key) is None
    advice = call(owner, "get", f"payments/{sandi['id']}/").json()["lines"][0]
    assert advice["still_due"] == "0.00" and advice["pay_now"] == "21600.00"


def test_an_advance_is_used_on_a_later_bill_and_a_set_off_posts_nothing(billed, owner, alpha):
    """Sidharth, 2026-12-12, preview mockups/advances-forex/1."""
    g = billed
    key = f"pi-{g['inv']['id']}"
    owed = _owed(alpha, g)
    adv = _pay(owner, g, [], submit=True, on_account="3000.00")
    assert adv.status_code == 201, adv.json()
    adv = adv.json()
    assert _owed(alpha, g) == owed - D("3000")

    form = call(owner, "get", f"{_url(g)}bills/?supplier={g['local']}").json()
    assert [(a["number"], a["left"]) for a in form["advances"]] == [(adv["number"], "3000.00")]

    # Pay 5,000 of the bill using 2,000 of the advance: the bank pays 3,000.
    use = [{"advance": adv["id"], "amount": "2000.00"}]
    both = _pay(owner, g, [{"key": key, "amount": "5000.00"}], on_account="10", advances=use)
    assert both.status_code == 400 and "not both" in str(both.json())
    too_much = [{"advance": adv["id"], "amount": "3500.00"}]
    over = _pay(owner, g, [{"key": key, "amount": "5000.00"}], advances=too_much)
    assert over.status_code == 400 and "left of it" in str(over.json())
    paid = _pay(owner, g, [{"key": key, "amount": "5000.00"}], submit=True, advances=use)
    assert paid.status_code == 201, paid.json()
    paid = paid.json()
    assert (paid["total"], paid["advance_used"]) == ("3000.00", "2000.00")
    assert _owed(alpha, g) == owed - D("6000")  # 3,000 advance + 3,000 now
    with use_tenant(alpha):
        assert gl_balance(Ledger.objects.get(pk=g["bank"])) == D("-6000")
    ap = _ap_bill(owner, g, key)
    assert ap["paid"] == "5000.00"
    assert _ap_bill(owner, g, f"pv-{adv['id']}")["balance"] == "-1000.00"

    # The last 1,000 of the advance settles more of the bill: nothing posts, no bank.
    rest = [{"advance": adv["id"], "amount": "1000.00"}]
    off = _pay(owner, g, [{"key": key, "amount": "1000.00"}], submit=True, advances=rest,
               bank_account=None)  # fmt: skip
    assert off.status_code == 201, off.json()
    off = off.json()
    assert off["set_off_only"] is True and off["number"] and off["total"] == "0.00"
    assert _owed(alpha, g) == owed - D("6000")
    assert _ap_bill(owner, g, key)["paid"] == "6000.00"
    assert _ap_bill(owner, g, f"pv-{adv['id']}") is None  # fully used
    pdf = call(owner, "get", f"payments/{off['id']}/pdf/?download=1")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    # The advance cannot be cancelled while used; cancelling the users frees it.
    gone = call(owner, "post", f"payments/{adv['id']}/cancel/", {"reason": "x"})
    assert gone.status_code == 400 and paid["number"] in str(gone.json())
    for p in (off, paid):
        back = call(owner, "post", f"payments/{p['id']}/cancel/", {"reason": "x"})
        assert back.status_code == 200, back.json()
    assert _ap_bill(owner, g, f"pv-{adv['id']}")["balance"] == "-3000.00"
    assert _owed(alpha, g) == owed - D("3000")


def test_a_usd_supplier_is_paid_in_usd_with_exchange_gain_or_loss(buyer, owner, imported, alpha):
    """Sidharth, 2026-12-12: the bill at its booked (bill of entry) rate, the bank
    at today's rate; the difference is exchange gain or loss."""
    from posting import accounts
    from tests.test_import_bills import _body as import_body

    g = imported
    base = f"companies/{g['company']}/purchase-invoices/"
    draft = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}").json()
    draft["exchange_rate"] = "94.50"
    inv = call(buyer, "post", base, import_body(draft, bill_total="2550", submit=True))
    assert inv.status_code == 201, inv.json()
    inv = inv.json()  # USD 2,550 = Rs 2,40,975.00
    with use_tenant(alpha):
        company = g_company(g)
        group = LedgerGroup.objects.get(company=company, code="bank_accounts")
        bank = Ledger.objects.create(company=company, group=group, name="HDFC Bank CA 5020")
        supplier = Ledger.objects.get(pk=g["ceylon"])

    def pay(lines, **more):
        body = {"supplier": g["ceylon"], "paid_from": bank.pk, "pay_date": TODAY.isoformat(),
                "mode": "swift", "lines": lines, **more}  # fmt: skip
        return call(owner, "post", f"companies/{g['company']}/payments/", body)

    key = f"pi-{inv['id']}"
    form = call(owner, "get", f"companies/{g['company']}/payments/bills/?supplier={g['ceylon']}")
    row = next(b for b in form.json()["bills"] if b["key"] == key)
    assert (row["currency"], row["fc_balance"], row["balance"]) == ("USD", "2550.00", "240975.00")

    no_rate = pay([{"key": key, "amount": "1000"}], submit=True)
    assert no_rate.status_code == 400 and "bank's rate" in str(no_rate.json())
    # USD 1,000 at 95.10 against the bill's 94.50, with Rs 500 bank charges.
    first = pay([{"key": key, "amount": "1000"}], exchange_rate="95.10", bank_charges="500",
                submit=True)  # fmt: skip
    assert first.status_code == 201, first.json()
    first = first.json()
    assert (first["fc_total"], first["total"], first["exchange_difference"]) == (
        "1000.00", "95600.00", "600.00",
    )  # fmt: skip
    assert first["lines"][0]["pay_now"] == "94500.00"
    with use_tenant(alpha):
        assert gl_balance(supplier) == -D("146475.00")
        fx = accounts.system_ledger(company, accounts.EXCHANGE_DIFFERENCE)
        assert gl_balance(fx) == D("600.00")
        assert gl_balance(accounts.system_ledger(company, accounts.BANK_CHARGES)) == D("500")
        assert gl_balance(bank) == -D("95600.00")

    # A USD 500 advance at 95.00, then used on the bill: booked 94.50, so a loss of 250.
    adv = pay([], on_account="500", exchange_rate="95", submit=True)
    assert adv.status_code == 201, adv.json()
    adv = adv.json()
    assert (adv["on_account"], adv["fc_on_account"]) == ("47500.00", "500.00")
    use = [{"advance": adv["id"], "amount": "500"}]
    off = pay([{"key": key, "amount": "500"}], advances=use, submit=True)
    assert off.status_code == 201, off.json()
    off = off.json()
    assert off["set_off_only"] is True and off["exchange_difference"] == "250.00"
    with use_tenant(alpha):
        assert gl_balance(fx) == D("850.00")

    # The rest, USD 1,050, at 96: the bill clears exactly in rupees too.
    last = pay([{"key": key, "amount": "1050"}], exchange_rate="96", submit=True)
    assert last.status_code == 201, last.json()
    last = last.json()
    assert (last["lines"][0]["pay_now"], last["total"]) == ("99225.00", "100800.00")
    with use_tenant(alpha):
        assert gl_balance(supplier) == 0
        assert gl_balance(fx) == D("2425.00")
    pdf = call(owner, "get", f"payments/{last['id']}/pdf/?download=1")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    # Cancelling puts the bill back, in both currencies.
    back = call(owner, "post", f"payments/{last['id']}/cancel/", {"reason": "x"})
    assert back.status_code == 200, back.json()
    with use_tenant(alpha):
        assert gl_balance(supplier) == -D("99225.00")
