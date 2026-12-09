"""Bills of entry (Sidharth, 2026-12-04, previews mockups/bill-of-entry/1-2):
customs duty onto the cost of the imported stock, import IGST as input credit."""

from decimal import Decimal as D

import pytest

from core.models import Ledger
from posting import accounts
from posting.service import gl_balance, stock_value
from tenancy.context import use_tenant
from tests.test_books_reports import _pdf_text
from tests.test_goods_receipts import grn, store  # noqa: F401
from tests.test_import_bills import imported  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _body(draft, **more):
    return {
        "supplier": draft["supplier"],
        "branch": draft["branch"],
        "boe_no": "4821937",
        "boe_date": TODAY.isoformat(),
        "port_code": "inccu1",
        "customs_rate": "94.35",
        "paid_by": "us",
        "challan_no": "ICG/558190",
        "lines": [
            {"receipt_line": ln["receipt_line"], "qty": ln["qty"], "bcd_rate": "10",
             "other_duty": "0", "igst_rate": "5"}
            for ln in draft["lines"]
        ],
        **more,
    }  # fmt: skip


def _company(g):
    from core.models import Company

    return Company.objects.get(pk=g["company"])


def test_a_bill_of_entry_adds_duty_to_stock_and_takes_igst_credit(buyer, owner, imported, alpha):  # noqa: F811
    g = imported
    base = f"companies/{g['company']}/bills-of-entry/"
    draft = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}")
    assert draft.status_code == 200, draft.json()
    draft = draft.json()
    assert (draft["currency"], draft["receipt_rate"]) == ("USD", "94.2")
    assert [(x["qty"], x["fc_value"]) for x in draft["lines"]] == [("1000", "2550.00")]

    made = call(buyer, "post", base, _body(draft))
    assert made.status_code == 201, made.json()
    e = made.json()
    ln = e["lines"][0]
    # 2,550 x 94.35; BCD 10%; SWS 10% of BCD; IGST 5% on all three; each to 10 paise.
    assert (ln["assessable"], ln["bcd"], ln["sws"], ln["igst"]) == (
        "240592.50", "24059.30", "2405.90", "13352.90",
    )  # fmt: skip
    assert (e["duty_total"], e["igst_total"], e["total"], e["port_code"]) == (
        "26465.20", "13352.90", "39818.00", "INCCU1",
    )  # fmt: skip
    # The same bill of entry (number and port) cannot be entered twice.
    twice = call(buyer, "post", base, _body(draft, lines=[]))
    assert twice.status_code == 400 and "already entered" in str(twice.json())

    with use_tenant(alpha):
        before = stock_value(_company(g))
    done = call(buyer, "patch", f"bills-of-entry/{e['id']}/", _body(draft, submit=True))
    assert done.status_code == 200, done.json()
    e = done.json()
    assert e["status"] == "submitted" and "BOE" in e["number"]
    # 600 of the 1,000 Kg are still in stock: they take 60% of the duty.
    assert (e["lines"][0]["stock_difference"], e["lines"][0]["price_difference"]) == (
        "15879.06", "10586.04",
    )  # fmt: skip
    with use_tenant(alpha):
        company = _company(g)
        assert stock_value(company) == before + D("15879.06")
        payable = accounts.system_ledger(company, accounts.CUSTOMS_DUTY_PAYABLE)
        assert gl_balance(payable) == -D("39818.00")
        assert gl_balance(accounts.system_ledger(company, accounts.INPUT_IGST)) == D("13352.90")

    # The print carries the postings too (Sidharth, 2026-12-09).
    slip = call(buyer, "get", f"bills-of-entry/{e['id']}/pdf/")
    assert slip.status_code == 200, slip.content
    text = _pdf_text(slip.content)
    assert "Ledger Posting" in text and "Customs Duty Payable" in text
    assert "Stock Entries" in text and "Not yet posted" not in text

    # Nothing is left to clear; the receipt cannot be cancelled meanwhile.
    more = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}")
    assert more.status_code == 400 and "already on a bill of entry" in str(more.json())
    grn_cancel = call(owner, "post", f"goods-receipts/{g['receipt']}/cancel/", {"reason": "x"})
    assert grn_cancel.status_code == 400 and e["number"] in str(grn_cancel.json())
    links = call(
        buyer, "get", f"companies/{g['company']}/connections/goods_receipt/{g['receipt']}/"
    )
    assert links.status_code == 200, links.json()
    assert e["number"] in str(links.json())
    # The item's and the supplier's Connections name it too (Sidharth, 2026-12-05).
    with use_tenant(alpha):
        party_id = Ledger.objects.get(pk=g["ceylon"]).party_id
    item = call(owner, "get", f"companies/{g['company']}/connections/item/{g['tea']}/").json()
    assert e["number"] in str(item) and "Bill of Entry 1" in item["summary"]
    party = call(owner, "get", f"companies/{g['company']}/connections/party/{party_id}/").json()
    assert "Bill of Entry 1" in party["summary"]

    gone = call(owner, "post", f"bills-of-entry/{e['id']}/cancel/", {"reason": "Wrong rate"})
    assert gone.status_code == 200, gone.json()
    with use_tenant(alpha):
        assert stock_value(_company(g)) == before
        assert gl_balance(accounts.system_ledger(_company(g), accounts.CUSTOMS_DUTY_PAYABLE)) == 0


def test_part_clearances_and_a_cha_who_paid(buyer, imported, alpha):  # noqa: F811
    g = imported
    base = f"companies/{g['company']}/bills-of-entry/"
    draft = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}").json()
    draft["lines"][0]["qty"] = "400"
    first = call(buyer, "post", base, _body(draft, submit=True))
    assert first.status_code == 201, first.json()
    # The rest on a second bill of entry: only 600 Kg are left to clear.
    left = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}").json()
    assert left["lines"][0]["qty"] == "600"
    left["lines"][0]["qty"] = "700"
    over = call(buyer, "post", base, _body(left, boe_no="4821990"))
    assert over.status_code == 400 and "600" in str(over.json())

    with use_tenant(alpha):
        cha = Ledger.objects.create(
            company_id=g["company"], group=Ledger.objects.get(pk=g["ceylon"]).group,
            name="Kolkata Clearing Agents",
        )  # fmt: skip
    left["lines"][0]["qty"] = "600"
    no_cha = call(buyer, "post", base, _body(left, boe_no="4821990", paid_by="cha", submit=True))
    assert no_cha.status_code == 400 and "cha" in no_cha.json()
    paid = call(buyer, "post", base,
                _body(left, boe_no="4821991", paid_by="cha", cha=cha.pk, submit=True))  # fmt: skip
    assert paid.status_code == 201, paid.json()
    with use_tenant(alpha):
        assert gl_balance(Ledger.objects.get(pk=cha.pk)) == -D(paid.json()["total"])


def test_duties_and_total_as_customs_work_them_out(buyer, imported):  # noqa: F811
    """BE 8774919 (Sidharth, 2026-12-04): FOB terms with freight 20% and insurance
    1.125% of the invoice value, each duty to 10 paise, the total paid to the rupee."""
    g = imported
    base = f"companies/{g['company']}/bills-of-entry/"
    draft = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}").json()
    body = _body(draft, customs_rate="94.20", freight_pct="20", insurance_pct="1.125")
    body["lines"][0].update(bcd_rate="20", igst_rate="5")
    made = call(buyer, "post", base, body)
    assert made.status_code == 201, made.json()
    e = made.json()
    ln = e["lines"][0]
    # 2,550 x 1.21125 x 94.20; BCD 58,190.872 -> 58,190.9; IGST 17,748.198 -> 17,748.2.
    assert (ln["assessable"], ln["bcd"], ln["sws"], ln["igst"]) == (
        "290954.36", "58190.90", "5819.10", "17748.20",
    )  # fmt: skip
    assert (e["duty_total"], e["igst_total"], e["round_off"], e["total"]) == (
        "64010.00", "17748.20", "-0.20", "81758.00",
    )  # fmt: skip
    assert (e["freight_pct"], e["insurance_pct"]) == ("20", "1.125")


def test_charges_in_the_invoice_currency(buyer, imported):  # noqa: F811
    """BE 4354027 (Sidharth, 2026-12-05): freight as an amount in USD, a misc
    charge added to the value, insurance 1.125% of invoice + misc."""
    from buying.bills_of_entry import landed

    cif = landed(D("486"), {"misc_amount": D("419.30"), "freight_amount": D("97.20"),
                            "freight_pct": D("0"), "insurance_amount": D("0"),
                            "insurance_pct": D("1.125")})  # fmt: skip
    assert cif == D("1012.684625")
    assert round(cif * D("96.95"), 2) == D("98179.77")  # as printed
    assert round(D("162") * D("96.95") * cif / D("486"), 2) == D("32726.59")  # each item

    g = imported
    base = f"companies/{g['company']}/bills-of-entry/"
    draft = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}").json()
    both = _body(draft, customs_rate="94.20", freight_pct="20", freight_amount="300")
    refused = call(buyer, "post", base, both)
    assert refused.status_code == 400
    assert "not both" in str(refused.json())
    body = _body(draft, customs_rate="94.20", freight_amount="300", misc_amount="100",
                 insurance_pct="1.125")  # fmt: skip
    made = call(buyer, "post", base, body)
    assert made.status_code == 201, made.json()
    e = made.json()
    # (2,550 + 100 + 300 + 1.125% of 2,650) = 2,979.8125 USD x 94.20.
    assert e["lines"][0]["assessable"] == "280698.34"
    assert (e["freight_amount"], e["misc_amount"], e["insurance_pct"]) == ("300", "100", "1.125")


def test_unit_price_as_on_the_bill_of_entry_and_rates_typed(buyer, imported):  # noqa: F811
    """BE 6841648 (Sidharth, 2026-12-07): the invoice price differs from the
    order, customs multiply it out unrounded; duty rates are typed per item."""
    g = imported
    base = f"companies/{g['company']}/bills-of-entry/"
    draft = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}").json()
    ln = draft["lines"][0]
    assert (ln["fc_rate"], ln["bcd_rate"], ln["igst_rate"]) == ("2.55", "", "")
    blank = _body(draft)
    blank["lines"][0].update(bcd_rate=None, igst_rate=None)
    refused = call(buyer, "post", base, blank)
    assert refused.status_code == 400 and "BCD %" in str(refused.json())
    body = _body(draft, customs_rate="94.20")
    body["lines"][0]["fc_rate"] = "2.545678"
    made = call(buyer, "post", base, body)
    assert made.status_code == 201, made.json()
    got = made.json()["lines"][0]
    # 2.545678 x 1,000 x 94.20 = 2,39,802.8676.
    assert (got["fc_rate"], got["fc_value"], got["assessable"]) == (
        "2.545678", "2545.68", "239802.87",
    )  # fmt: skip
