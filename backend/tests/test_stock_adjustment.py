"""Stock Adjustment (Sidharth, 2026-12-08, mockups/stock-adjustment/2): our own
goods counted more (Gain, in at its own rate) or less (Shortage, out at the
batch's own cost) than the books show; Dr/Cr the item group's Stock Ledger
against the company's "Stock Adjustment" ledger, netted per ledger; Owner only."""

from decimal import Decimal

import pytest

from core.models import Batch, Company, Item, Ledger
from posting import accounts
from posting.models import GLEntry, StockMove
from posting.service import StockLine, Voucher, post
from tenancy.context import tenant_atomic, use_tenant
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_opening_stock import batched  # noqa: F401  (fixture)
from tests.test_sales_orders import call, owner, world  # noqa: F401  (fixtures)
from tests.test_stock_transfers import stores  # noqa: F401  (fixture)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def counted(owner, batched):  # noqa: F811
    """Opening stock: batch L-1 of Loose Leaf, 100 in the bin at 200; 50 of
    Green Tea at 10. Returns the world with the books' first day."""
    w = batched
    lines = [
        {
            "item": w["loose"],
            "location": w["bin"],
            "batch_number": "L-1",
            "qty": "100",
            "rate": "200",
        },
        {"item": w["tea"], "location": w["bin"], "qty": "50", "rate": "10"},
    ]
    made = call(
        owner,
        "post",
        f"companies/{w['company']}/opening-stock/",
        {"branch": w["branch"], "lines": lines, "submit": True},
    )
    assert made.status_code == 201, made.json()
    with use_tenant(w["tenant"]):
        company = Company.objects.get(pk=w["company"])
        l1 = Batch.objects.get(item_id=w["loose"], number="L-1")
    return {**w, "day": str(company.books_start), "l1": l1.pk}


def url(w):
    return f"companies/{w['company']}/stock-adjustments/"


def body(w, lines, **more):
    return {
        "branch": w["branch"],
        "entry_date": w["day"],
        "reason": "Physical Count",
        "notes": "Godown 1",
        "lines": lines,
        **more,
    }


def test_gains_and_shortages_post_stock_and_books(owner, counted):  # noqa: F811
    w = counted
    lines = [
        # 5 more of batch L-1 found: its own cost, 200, whatever is typed.
        {"direction": "gain", "item": w["loose"], "location": w["bin"], "batch": w["l1"],
         "qty": "5", "rate": "999"},
        # A new batch found, at a typed rate.
        {"direction": "gain", "item": w["loose"], "location": w["bin"], "batch_number": "L-7",
         "mfg_date": "2026-10-01", "expiry_date": "2028-09-30", "qty": "2", "rate": "150"},
        # 8 Green Tea short: leaves at its cost, 10.
        {"direction": "short", "item": w["tea"], "location": w["bin"], "qty": "8"},
    ]  # fmt: skip
    made = call(owner, "post", url(w), body(w, lines))
    assert made.status_code == 201, made.json()
    e = made.json()
    assert (e["gain"], e["short"], e["value"]) == ("1300.00", "80.00", "1220.00")
    assert [x["in_books"] for x in e["lines"]] == ["100", None, "50"]
    shown = call(owner, "get", f"stock-adjustments/{e['id']}/ledger-posting/").json()
    assert [(r["ledger_name"], r["debit"], r["credit"]) for r in shown["rows"]] == [
        ("Stock", "1220.00", "0.00"),
        ("Stock Adjustment", "0.00", "1220.00"),
    ]
    done = call(owner, "post", f"stock-adjustments/{e['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    e = done.json()
    assert e["status"] == "submitted" and "/SA/" in e["number"] and e["value"] == "1220.00"
    with use_tenant(w["tenant"]):
        moves = StockMove.objects.filter(voucher_type="stock_adjustment", voucher_id=e["id"])
        assert sorted((m.item_id, m.batch.number if m.batch else "", m.qty) for m in moves) == [
            (w["tea"], "", Decimal("-8")),
            (w["loose"], "L-1", Decimal("5")),
            (w["loose"], "L-7", Decimal("2")),
        ]
        assert Batch.objects.filter(item_id=w["loose"], number="L-7").exists()
        gl = {
            g.ledger.name: (g.debit, g.credit)
            for g in GLEntry.objects.filter(voucher_type="stock_adjustment").select_related(
                "ledger"
            )
        }
        assert gl == {
            "Stock": (Decimal("1220.00"), Decimal("0")),
            "Stock Adjustment": (Decimal("0"), Decimal("1220.00")),
        }
        adj = Ledger.objects.get(company_id=w["company"], name="Stock Adjustment")
        assert adj.system_code == accounts.STOCK_ADJUSTMENT


def test_a_net_shortage_is_debited_to_stock_adjustment(owner, counted):  # noqa: F811
    w = counted
    lines = [
        {"direction": "short", "item": w["loose"], "location": w["bin"], "batch": w["l1"],
         "qty": "3"},
    ]  # fmt: skip
    made = call(owner, "post", url(w), body(w, lines, submit=True))
    assert made.status_code == 201, made.json()
    e = made.json()
    assert e["value"] == "-600.00" and e["lines"][0]["rate"] == "200"
    with use_tenant(w["tenant"]):
        gl = {
            g.ledger.name: (g.debit, g.credit)
            for g in GLEntry.objects.filter(voucher_type="stock_adjustment").select_related(
                "ledger"
            )
        }
        assert gl == {
            "Stock Adjustment": (Decimal("600.00"), Decimal("0")),
            "Stock": (Decimal("0"), Decimal("600.00")),
        }


def test_line_checks(owner, counted):  # noqa: F811
    w = counted
    with use_tenant(w["tenant"]):
        party = Ledger.objects.get(pk=w["local"]).party
        Item.objects.filter(pk=w["tea"]).update(
            default_request_type=Item.CUSTOMER_PROVIDED, customer=party
        )
    bad = [
        {"direction": "short", "item": w["loose"], "location": w["bin"], "batch": w["l1"],
         "qty": "101"},
        {"direction": "short", "item": w["loose"], "location": w["bin"], "batch_number": "NEW",
         "qty": "1"},
        {"direction": "gain", "item": w["loose"], "location": w["bin"], "batch_number": "L-8",
         "qty": "1"},
        {"direction": "gain", "item": w["tea"], "location": w["bin"], "qty": "1", "rate": "1"},
    ]  # fmt: skip
    refused = call(owner, "post", url(w), body(w, bad, reason=""))
    assert refused.status_code == 400
    text = " ".join(refused.json()["lines"])
    for words in (
        "Give the reason",
        "Line 1: only 100 of Loose Leaf can leave",
        "Line 2: a shortage is taken from a batch that is there",
        "Line 3: give the rate",
        "Line 4: Green Tea 100 g is a customer's own goods",
    ):
        assert words in text, text


def test_only_an_owner_adjusts(stores, owner, counted):  # noqa: F811
    w = counted
    one = [{"item": w["tea"], "location": w["bin"], "qty": "1", "rate": "10"}]
    refused = call(stores, "post", url(w), body(w, one))
    assert refused.status_code == 403 and "Only an Owner" in str(refused.json())
    made = call(owner, "post", url(w), body(w, one)).json()
    assert call(stores, "get", f"stock-adjustments/{made['id']}/").status_code == 200
    assert call(stores, "post", f"stock-adjustments/{made['id']}/submit/", {}).status_code == 403


def test_look_fills_in_books_and_rate(owner, counted):  # noqa: F811
    w = counted
    look = call(
        owner,
        "get",
        url(w)
        + f"look/?branch={w['branch']}&item={w['loose']}&location={w['bin']}"
        + f"&batch={w['l1']}&date={w['day']}",
    ).json()
    assert look == {
        "in_books": "100",
        "rate": "200",
        "rate_from": "batch's own cost",
        "rate_fixed": True,
    }
    new = call(
        owner, "get", url(w) + f"look/?branch={w['branch']}&item={w['loose']}&location={w['bin']}"
    ).json()
    assert (new["rate"], new["rate_from"], new["rate_fixed"]) == ("200", "last batch's cost", False)
    tea = call(
        owner, "get", url(w) + f"look/?branch={w['branch']}&item={w['tea']}&location={w['bin']}"
    ).json()
    assert (tea["rate"], tea["rate_from"], tea["rate_fixed"]) == (
        "10",
        "latest cost in store",
        True,
    )


def test_cancel_reverses_goods_and_books(owner, counted):  # noqa: F811
    w = counted
    one = [{"item": w["tea"], "location": w["bin"], "qty": "4", "rate": "10"}]
    e = call(owner, "post", url(w), body(w, one, submit=True)).json()
    gone = call(owner, "post", f"stock-adjustments/{e['id']}/cancel/", {"reason": "Recounted"})
    assert gone.status_code == 200, gone.json()
    with use_tenant(w["tenant"]):
        moves = StockMove.objects.filter(voucher_type="stock_adjustment", voucher_id=e["id"])
        assert sum(m.qty for m in moves) == 0
        gl = GLEntry.objects.filter(voucher_type="stock_adjustment", voucher_id=e["id"])
        assert sum(g.debit - g.credit for g in gl) == 0 and gl.filter(is_reversal=True).exists()


def test_cancel_is_refused_once_gained_goods_are_used(owner, counted):  # noqa: F811
    w = counted
    one = [{"item": w["tea"], "location": w["bin"], "qty": "4", "rate": "10"}]
    e = call(owner, "post", url(w), body(w, one, submit=True)).json()
    with use_tenant(w["tenant"]), tenant_atomic():
        company = Company.objects.get(pk=w["company"])
        branch = company.branches.get(pk=w["branch"])
        post(
            Voucher(company, branch, company.books_start, "t", 1, "T1"),
            stock=[
                StockLine(
                    Item.objects.get(pk=w["tea"]), branch.locations.get(pk=w["bin"]), Decimal("-54")
                )
            ],
        )
    gone = call(owner, "post", f"stock-adjustments/{e['id']}/cancel/", {"reason": "Recounted"})
    assert gone.status_code == 400


def test_stock_adjustment_prints(owner, counted):  # noqa: F811
    w = counted
    one = [{"item": w["tea"], "location": w["bin"], "qty": "1", "rate": "10"}]
    made = call(owner, "post", url(w), body(w, one)).json()
    slip = call(owner, "get", f"stock-adjustments/{made['id']}/pdf/")
    assert slip.status_code == 200 and slip["Content-Type"] == "application/pdf"
