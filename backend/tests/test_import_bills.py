"""Import bills (Sidharth, 2026-12-03): a Purchase Invoice against a goods
receipt in the supplier's currency, at an exchange rate, without GST."""

from decimal import Decimal as D

import pytest

from core.models import Batch, Currency, Item, Ledger, WarehouseLocation
from posting import accounts
from posting.service import StockLine, Voucher, gl_balance, post
from tenancy.context import use_tenant
from tests.test_goods_receipts import grn, store, url  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, order, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def imported(grn, store, buyer, owner, alpha):  # noqa: F811
    """1,000 Kg of tea from Sri Lanka at USD 2.55, received at 94.20; 400 Kg then used."""
    g = grn
    detail = call(owner, "get", f"companies/{g['company']}/").json()
    group = next(x["id"] for x in detail["ledger_groups"] if x["name"] == "Sundry Creditors")
    party = {"gst_type": "overseas", "country": "Sri Lanka", "state_code": ""}
    made = call(owner, "post", f"companies/{g['company']}/ledgers/",
                {"name": "Ceylon Spice Exports", "group": group, "party": party})  # fmt: skip
    assert made.status_code == 201, made.json()
    ceylon = made.json()["id"]
    with use_tenant(alpha):
        usd = Currency.objects.get_or_create(code="USD", defaults={"name": "US Dollar"})[0]
        Ledger.objects.filter(pk=ceylon).update(currency=usd)
    w = {**g, "ceylon": ceylon}
    lines = [{"item": g["tea"], "unit": g["kg"], "qty": "1000", "rate": "2.55"}]
    po = call(buyer, "post", f"companies/{g['company']}/purchase-orders/",
              order(w, supplier="ceylon", lines=lines, submit=True))  # fmt: skip
    assert po.status_code == 201, po.json()
    po = po.json()
    assert po["currency"] == "USD"
    body = {
        "supplier": ceylon,
        "branch": g["branch"],
        "receipt_date": TODAY.isoformat(),
        "orders": [po["id"]],
        "challan_no": "CSE/88",
        "exchange_rate": "94.20",
        "lines": [
            {"order_line": po["lines"][0]["id"], "received_qty": "1000",
             "putaways": [{"location": g["bin1"], "batch_number": "CSE-26-01", "qty": "1000"}]},
        ],
        "submit": True,
    }  # fmt: skip
    done = call(store, "post", url(g), body)
    assert done.status_code == 201, done.json()
    r = done.json()
    assert (r["currency"], r["stock_value"]) == ("USD", "240210.00")  # 2,550 x 94.20
    with use_tenant(alpha):
        from core.models import Branch, Company

        company = Company.objects.get(pk=g["company"])
        tea = Item.objects.get(pk=g["tea"])
        batch = Batch.objects.get(item=tea, number="CSE-26-01")
        bin1 = WarehouseLocation.objects.get(pk=g["bin1"])
        voucher = Voucher(company, Branch.objects.get(pk=g["branch"]), TODAY, "test_issue", 2,
                          "ISSUE-2")  # fmt: skip
        post(voucher, stock=[StockLine(tea, bin1, D("-400"), batch=batch)])
    return {**w, "receipt": r["id"], "receipt_number": r["number"]}


def _body(draft, **more):
    return {
        "supplier": draft["supplier"],
        "branch": draft["branch"],
        "bill_no": "CSE/INV/2611",
        "bill_date": TODAY.isoformat(),
        "exchange_rate": draft["exchange_rate"],
        "lines": [
            {"receipt_line": ln["receipt_line"], "qty": ln["qty"], "rate": ln["rate"],
             "gst_rate": ln["gst_rate"]}
            for ln in draft["lines"]
        ],
        **more,
    }  # fmt: skip


def test_an_import_bill_is_entered_in_its_currency_at_its_rate(buyer, owner, imported, alpha):  # noqa: F811
    g = imported
    base = f"companies/{g['company']}/purchase-invoices/"
    # The receipt is offered to bill, no longer refused as "comes later".
    unbilled = call(buyer, "get", f"{base}unbilled/").json()
    assert g["receipt_number"] in [x["receipt_number"] for x in unbilled]
    draft = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}")
    assert draft.status_code == 200, draft.json()
    draft = draft.json()
    assert (draft["currency"], draft["exchange_rate"]) == ("USD", "94.2")
    assert [(x["qty"], x["rate"]) for x in draft["lines"]] == [("1000", "2.55")]

    # Booked at 94.50, not the receipt's 94.20; a GST rate sent is ignored.
    draft["exchange_rate"] = "94.50"
    draft["lines"][0]["gst_rate"] = "5"
    made = call(buyer, "post", base, _body(draft, bill_total="2550.00"))
    assert made.status_code == 201, made.json()
    inv = made.json()
    assert (inv["currency"], inv["exchange_rate"], inv["fc_bill_total"], inv["fc_total"]) == (
        "USD", "94.5", "2550.00", "2550.00",
    )  # fmt: skip
    assert (inv["total"], inv["bill_total"], inv["igst_total"], inv["round_off"]) == (
        "240975.00", "240975.00", "0.00", "0.00",
    )  # fmt: skip
    line = inv["lines"][0]
    assert (line["fc_rate"], line["fc_amount"], line["rate"], line["taxable"]) == (
        "2.55", "2550.00", "240.975", "240975.00",
    )  # fmt: skip
    assert line["gst_rate"] == "0"
    assert not any("GST" in e["ledger"] for e in inv["entries"])

    link = f"purchase-invoices/{inv['id']}/"
    wrong = call(buyer, "patch", link, _body(draft, bill_total="2600", submit=True))
    assert wrong.status_code == 400 and "USD 2550.00" in str(wrong.json())
    no_rate = call(buyer, "patch", link, _body(draft, bill_total="2550", exchange_rate=None,
                                               submit=True))  # fmt: skip
    # Without a rate typed, the receipt's is taken.
    assert no_rate.status_code == 200, no_rate.json()
    assert (no_rate.json()["exchange_rate"], no_rate.json()["total"]) == ("94.2", "240210.00")
    gone = call(owner, "post", f"{link}cancel/", {"reason": "Wrong rate"})
    assert gone.status_code == 200, gone.json()

    again = call(buyer, "post", base, _body(draft, bill_no="CSE/INV/2611-A", bill_total="2550",
                                            submit=True))  # fmt: skip
    assert again.status_code == 201, again.json()
    inv = again.json()
    assert inv["status"] == "submitted"
    assert [d["fc_amount"] for d in inv["dues"]] == ["2550.00"]
    # 765.00 more than the receipt put in: 600 of 1,000 Kg still in stock take 459.00.
    assert (inv["lines"][0]["stock_difference"], inv["lines"][0]["price_difference"]) == (
        "459.00", "306.00",
    )  # fmt: skip
    with use_tenant(alpha):
        from core.models import Company

        company = Company.objects.get(pk=g["company"])
        assert gl_balance(accounts.system_ledger(company, accounts.GRNI)) == 0
        assert gl_balance(Ledger.objects.get(pk=g["ceylon"])) == -D("240975.00")
        assert gl_balance(accounts.system_ledger(company, accounts.PRICE_DIFFERENCE)) == D("306")


def test_an_import_bill_prints_its_currency_with_rupees_under(buyer, imported, alpha):  # noqa: F811
    """Sidharth, 2026-12-09: the import bill print shows the rate and amount in
    the supplier's currency first and the rupee value under each."""
    import os

    from buying import invoice_pdf
    from buying.models import PurchaseInvoice
    from tests.test_purchase_invoice_print import _dress

    g = imported
    _dress(alpha, {**g, "local": g["ceylon"]})
    base = f"companies/{g['company']}/purchase-invoices/"
    draft = call(buyer, "get", f"{base}draft-from/?receipt={g['receipt']}").json()
    with use_tenant(alpha):
        tea = Item.objects.get(pk=g["tea"])
        freight = Item.objects.create(
            item_number="FRT-01", name="Ocean Freight", hsn="0902", item_group=tea.item_group,
            brand=tea.brand, stock_unit=tea.stock_unit, item_type=Item.SERVICE,
            maintain_stock=False, purchase_charge=True, add_to_stock="value",
        )  # fmt: skip
    # USD 120.00 of freight on the supplier's bill, added to stock cost.
    charge = {"item": freight.pk, "amount": "120", "gst_rate": "0", "in_stock_cost": True}
    made = call(buyer, "post", base, _body(draft, bill_total="2670", charges=[charge],
                                           submit=True))  # fmt: skip
    assert made.status_code == 201, made.json()
    inv = made.json()
    assert inv["charges"][0]["fc_amount"] == "120.00", inv["charges"]
    with use_tenant(alpha):
        data = invoice_pdf.print_data(PurchaseInvoice.objects.get(pk=inv["id"]))
    assert data["fc"] == {"currency": "USD", "rate": D("94.2"), "total": D("2670.00")}
    assert data["amount_words"].startswith("US Dollars Two Thousand Six Hundred Seventy only")
    assert "Rupees Two Lakh Fifty-One Thousand Five Hundred Fourteen only" in data["amount_words"]
    got = buyer.get(f"/api/v1/purchase-invoices/{inv['id']}/pdf/", HTTP_HOST="alpha.localhost")
    assert got.status_code == 200 and got.content.startswith(b"%PDF")
    if keep := os.environ.get("KEEP_PRINTS"):
        with open(os.path.join(keep, "import-purchase-invoice.pdf"), "wb") as f:
            f.write(got.content)
    text = _text(got.content)
    assert "USD 2.55" in text and "× 94.20" in text and "₹240.21" in text
    assert "USD 2,550.00" in text and "₹2,40,210.00" in text
    assert "USD 120.00" in text and "₹11,304.00" in text and "USD 2,670.00" in text
    assert "Total (INR)" in text and "₹94.20 per USD" in text


def _text(pdf: bytes) -> str:
    import pypdfium2

    doc = pypdfium2.PdfDocument(pdf)
    return "\n".join(page.get_textpage().get_text_range() for page in doc)
