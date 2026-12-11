"""Own Use (Sidharth, 2026-11-22, preview 9c in mockups/planning): our own
stock used inside the company leaves its bins at FIFO cost: Dr the line's
Expense Ledger (the item's own Expense Account to start with), Cr Stock. A
draft counts as Reserved in the Stock Check."""

from decimal import Decimal

import pytest

from buying import planning
from core.models import Branch, Item, Ledger, LedgerGroup
from posting.models import GLEntry, StockMove
from tenancy.context import use_tenant
from tests.test_books_reports import _pdf_text
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_pick_lists import receive
from tests.test_sales_orders import (  # noqa: F401  (fixtures)
    TODAY,
    call,
    owner,
    world,
)
from tests.test_stock_transfers import stores  # noqa: F401  (fixture)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def url(w):
    return f"companies/{w['company']}/own-use/"


def body(w, qty="24", **more):
    return {
        "branch": w["branch"],
        "area": w["fg"],
        "entry_date": TODAY.isoformat(),
        "reason": "Office pantry, November",
        "lines": [{"item": w["tea"], "unit": w["pcs"], "qty": qty}],
        **more,
    }


def gl(w, pk):
    with use_tenant(w["tenant"]):
        rows = GLEntry.objects.filter(voucher_type="own_use", voucher_id=pk)
        return {(e.ledger.name, e.debit, e.credit, e.is_reversal) for e in rows}


def test_own_use_posts_at_fifo_cost(stores, owner, books):  # noqa: F811
    w = books
    receive(w, w["bin"], "300")  # at 10 a packet
    with use_tenant(w["tenant"]):
        group = LedgerGroup.objects.get(company_id=w["company"], code="indirect_expenses")
        welfare = Ledger.objects.create(company_id=w["company"], group=group, name="Staff Welfare")
    made = call(stores, "post", url(w), body(w))
    assert made.status_code == 201, made.json()
    e = made.json()
    [line] = e["lines"]
    assert line["ledger_name"] == "Cost of Tea"  # the item group's, as it has no own account
    assert [(b["location_name"], b["qty"]) for b in line["bins"]] == [("FG-R1-B1", "24")]
    with use_tenant(w["tenant"]):
        head = Branch.objects.get(pk=w["branch"])
        assert planning.reserved(head, [w["tea"]])[w["tea"]] == 24  # a draft is Reserved
    preview = call(stores, "get", f"own-use/{e['id']}/ledger-posting/").json()
    assert not preview["posted"]
    assert {(r["ledger_name"], r["debit"], r["credit"]) for r in preview["rows"]} == {
        ("Cost of Tea", "240.00", "0.00"),
        ("Stock", "0.00", "240.00"),
    }
    # Charged to Staff Welfare instead, and submitted.
    lines = [{"item": w["tea"], "unit": w["pcs"], "qty": "24", "expense_ledger": welfare.pk}]
    done = call(stores, "patch", f"own-use/{e['id']}/", body(w, lines=lines, submit=True))
    assert done.status_code == 200, done.json()
    e = done.json()
    assert e["status"] == "submitted" and "/OU/" in e["number"] and e["value"] == "240.00"
    assert gl(w, e["id"]) == {
        ("Staff Welfare", Decimal("240.00"), Decimal("0.00"), False),
        ("Stock", Decimal("0.00"), Decimal("240.00"), False),
    }
    with use_tenant(w["tenant"]):
        assert planning.reserved(head, [w["tea"]]).get(w["tea"], 0) == 0
        moves = StockMove.objects.filter(voucher_type="own_use", voucher_id=e["id"])
        assert [(m.qty, m.value) for m in moves] == [(Decimal("-24"), Decimal("-240.00"))]
    slip = call(stores, "get", f"own-use/{e['id']}/pdf/")
    assert slip.status_code == 200 and slip["Content-Type"] == "application/pdf"
    text = _pdf_text(slip.content)  # the postings print too (Sidharth, 2026-12-09)
    assert "Ledger Posting" in text and "Staff Welfare" in text
    assert "Stock Entries" in text and "Not yet posted" not in text
    gone = call(owner, "post", f"own-use/{e['id']}/cancel/", {"reason": "Not used"})
    assert gone.status_code == 200, gone.json()
    assert ("Staff Welfare", Decimal("0.00"), Decimal("240.00"), True) in gl(w, e["id"])
    with use_tenant(w["tenant"]):
        assert sum(m.qty for m in StockMove.objects.filter(item=w["tea"])) == 300


def test_short_stock_and_missing_ledgers(stores, world):  # noqa: F811
    w = world
    receive(w, w["bin"], "10")
    short = call(stores, "post", url(w), body(w, submit=True))
    assert short.status_code == 400
    texts = [p["text"] for p in short.json()["problems"]]
    assert any("only 10 " in t and "is free" in t for t in texts), texts
    assert any("pick the Expense Ledger" in t for t in texts)
    # Enough stock and a ledger to charge, but no Stock Ledger on the item group.
    with use_tenant(w["tenant"]):
        group = LedgerGroup.objects.get(company_id=w["company"], code="indirect_expenses")
        office = Ledger.objects.create(company_id=w["company"], group=group, name="Office")
    lines = [{"item": w["tea"], "unit": w["pcs"], "qty": "5", "expense_ledger": office.pk}]
    refused = call(stores, "post", url(w), body(w, lines=lines, submit=True))
    assert refused.status_code == 400 and refused.json()["missing_accounts"]
    assert refused.json()["id"]  # the draft is kept


def test_customer_goods_are_not_ours_to_use(stores, world):  # noqa: F811
    w = world
    with use_tenant(w["tenant"]):
        Item.objects.filter(pk=w["tea"]).update(default_request_type=Item.CUSTOMER_PROVIDED)
    refused = call(stores, "post", url(w), body(w))
    assert refused.status_code == 400 and "customer's own goods" in str(refused.json())


def test_form_gives_each_item_its_default_ledger(stores, owner, books):  # noqa: F811
    """The form names every item's default Expense Ledger, worked out for all items
    at once (12,000 items one by one took 48 s, 2026-11-24)."""
    w = books
    got = call(stores, "get", f"companies/{w['company']}/own-use/form/").json()
    tea = next(i for i in got["items"] if i["id"] == w["tea"])
    assert tea["ledger_name"] == "Cost of Tea"  # the item group's, as it has no own account
    with use_tenant(w["tenant"]):
        from core.models import ItemAccount

        group = LedgerGroup.objects.get(company_id=w["company"], code="indirect_expenses")
        own = Ledger.objects.create(company_id=w["company"], group=group, name="Tea for staff")
        ItemAccount.objects.create(item_id=w["tea"], company_id=w["company"], expense_ledger=own)
    got = call(stores, "get", f"companies/{w['company']}/own-use/form/").json()
    tea = next(i for i in got["items"] if i["id"] == w["tea"])
    assert (tea["ledger"], tea["ledger_name"]) == (own.pk, "Tea for staff")


def test_form_items_come_as_the_person_types(stores, books):  # noqa: F811
    """With search=1 the form sends only the items matching what is typed (q) and
    those on the lines (ids), not all 12,000 (Sidharth 2026-11-24)."""
    w = books
    base = f"companies/{w['company']}/own-use/form/?search=1"
    assert call(stores, "get", base).json()["items"] == []
    with use_tenant(w["tenant"]):
        name = Item.objects.get(pk=w["tea"]).name
    found = call(stores, "get", f"{base}&q={name.split()[0]}").json()["items"]
    assert w["tea"] in [i["id"] for i in found]
    assert len(found) <= 50
    assert [i["id"] for i in call(stores, "get", f"{base}&ids={w['tea']}").json()["items"]] == [
        w["tea"]
    ]
    assert call(stores, "get", f"{base}&q=no-such-item").json()["items"] == []


def _page_ids(client, base, **params):
    """One page of the list as the screen asks for it (core/paging.py entry_page)."""
    q = "&".join(f"{k}={v}" for k, v in {"view": "all", "page": 1, **params}.items())
    r = call(client, "get", f"{base}{'&' if '?' in base else '?'}{q}")
    assert r.status_code == 200, r.json()
    assert r.json()["page_size"] == 25
    return [x["id"] for x in r.json()["results"]]


def test_list_pages_searches_and_sorts_on_the_server(stores, books):  # noqa: F811
    """Sidharth, 2026-11-30: 25 a page, every search and sort on the server."""
    w = books
    receive(w, w["bin"], "300")
    e = call(stores, "post", url(w), body(w)).json()
    item = e["lines"][0]["item_name"]
    assert _page_ids(stores, url(w), number="draft", sort="reason") == [e["id"]]
    assert _page_ids(stores, url(w), items=item[:4].lower(), status="draft") == [e["id"]]
    assert _page_ids(stores, url(w), status="submitted") == []


def test_a_late_cheaper_receipt_lowers_the_own_use_cost(stores, owner, books):  # noqa: F811
    """Sidharth, 2026-12-11 (cost-follows-goods preview 2): a receipt dated
    before the Own Use costs it again; the difference goes to the ledger the
    entry charged, and the entry's own cost follows."""
    import datetime

    from core.models import Company, WarehouseLocation
    from posting import accounts
    from posting.models import StockRecost
    from posting.service import GLLine, StockLine, Voucher, post

    w = books
    receive(w, w["bin"], "300")  # at 10 a packet, today
    done = call(stores, "post", url(w), body(w, submit=True))
    assert done.status_code == 201, done.json()
    e = done.json()
    assert e["value"] == "240.00"
    with use_tenant(w["tenant"]):
        company = Company.objects.get(pk=w["company"])
        loc = WarehouseLocation.objects.get(pk=w["bin"])
        tea = Item.objects.get(pk=w["tea"])
        stock = accounts.stock_ledger(company, tea)
        grni = accounts.system_ledger(company, accounts.GRNI)
        post(
            Voucher(company, loc.branch, TODAY - datetime.timedelta(days=3), "test_receipt", 99,
                    "T-99"),
            stock=[StockLine(tea, loc, Decimal("24"), Decimal("8"))],
            gl=lambda v: [GLLine(stock, debit=v[0]), GLLine(grni, credit=v[0])],
        )  # fmt: skip
        rc = StockRecost.objects.get(issue__voucher_type="own_use")
        assert (rc.cost_was, rc.cost_now) == (Decimal("240.00"), Decimal("192.00"))
        rows = GLEntry.objects.filter(voucher_type="stock_recost", voucher_id=rc.pk)
        assert {(r.ledger.name, r.debit, r.credit) for r in rows} == {
            ("Stock", Decimal("48.00"), Decimal("0.00")),
            ("Cost of Tea", Decimal("0.00"), Decimal("48.00")),
        }
    again = call(stores, "get", f"own-use/{e['id']}/").json()
    assert again["value"] == "192.00"
