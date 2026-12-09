"""Stock Adjustment (Sidharth, 2026-12-08, mockups/stock-adjustment/2 and 4): our
own goods counted more (Gain, in at its own rate, in numbered bags) or less
(Shortage, out at the batch's own cost, from a bag when the bin holds bags)
than the books show; Dr/Cr the item group's Stock Ledger against the company's
"Stock Adjustment" ledger, netted per ledger; Owner only."""

from decimal import Decimal

import pytest

from core.models import Batch, Company, Item, Ledger, Package
from posting import accounts
from posting.models import GLEntry, StockMove
from posting.service import StockLine, Voucher, post
from tenancy.context import tenant_atomic, use_tenant
from tests.test_books_reports import _pdf_text
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_opening_stock import batched  # noqa: F401  (fixture)
from tests.test_sales_orders import call, owner, world  # noqa: F401  (fixtures)
from tests.test_stock_transfers import stores  # noqa: F401  (fixture)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def bags_of(n, each):
    return {"packages": n, "package_type": "bag", "package_qty": each}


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
            **bags_of(1, "100"),
            "rate": "200",
        },
        {"item": w["tea"], "location": w["bin"], **bags_of(1, "50"), "rate": "10"},
    ]
    made = call(
        owner,
        "post",
        f"companies/{w['company']}/opening-stock/",
        {"branch": w["branch"], "lines": lines, "submit": True},
    )
    assert made.status_code == 201, made.json()
    l1_bag, tea_bag = made.json()["packages"]
    with use_tenant(w["tenant"]):
        company = Company.objects.get(pk=w["company"])
        l1 = Batch.objects.get(item_id=w["loose"], number="L-1")
    return {
        **w,
        "day": str(company.books_start),
        "l1": l1.pk,
        "l1_bag": l1_bag["id"],
        "tea_bag": tea_bag,
    }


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


def bags(where, n, each, kind="bag", **more):
    return {"location": where, "packages": n, "package_type": kind, "package_qty": each, **more}


def gain(w, item, rows, rate=None):
    return {"direction": "gain", "item": w[item], "rate": rate, "bins": rows}


def short(w, item, rows):
    return {"direction": "short", "item": w[item], "bins": rows}


def gl_of(w, pk):
    with use_tenant(w["tenant"]):
        return {
            g.ledger.name: (g.debit, g.credit)
            for g in GLEntry.objects.filter(
                voucher_type="stock_adjustment", voucher_id=pk, is_reversal=False
            ).select_related("ledger")
        }


def test_gains_and_shortages_post_stock_bags_and_books(owner, counted):  # noqa: F811
    w = counted
    lines = [
        # 5 more of batch L-1 found in 2 bags: its own cost, 200, whatever is typed.
        gain(w, "loose", [bags(w["bin"], 2, "2.5", batch=w["l1"])], rate="999"),
        # A new batch found, at the typed rate; a chest of another weight is another row.
        gain(
            w,
            "loose",
            [
                bags(w["bin"], 1, "2", batch_number="L-7", mfg_date="2026-10-01"),
                bags(w["bin"], 1, "1.5", kind="chest", batch_number="L-7"),
            ],
            rate="150",
        ),
        # 8 Green Tea short from its opening bag: leaves at its cost, 10.
        short(w, "tea", [{"location": w["bin"], "package": w["tea_bag"]["id"], "qty": "8"}]),
    ]
    made = call(owner, "post", url(w), body(w, lines))
    assert made.status_code == 201, made.json()
    e = made.json()
    assert (e["gain"], e["short"], e["value"]) == ("1525.00", "80.00", "1445.00")
    assert [ln["qty"] for ln in e["lines"]] == ["5", "3.5", "8"]
    assert (
        e["lines"][0]["bins"][0]["in_books"] == "100" and e["lines"][0]["bins"][0]["rate"] == "200"
    )
    shown = call(owner, "get", f"stock-adjustments/{e['id']}/ledger-posting/").json()
    assert [(r["ledger_name"], r["debit"], r["credit"]) for r in shown["rows"]] == [
        ("Stock", "1445.00", "0.00"),
        ("Stock Adjustment", "0.00", "1445.00"),
    ]
    done = call(owner, "post", f"stock-adjustments/{e['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    e = done.json()
    assert e["status"] == "submitted" and "/SA/" in e["number"] and e["value"] == "1445.00"
    assert [(k["kind"], k["qty"], k["position"], k["of_count"]) for k in e["packages"]] == [
        ("bag", "2.5", 1, 4),
        ("bag", "2.5", 2, 4),
        ("bag", "2", 3, 4),
        ("chest", "1.5", 4, 4),
    ]
    # Only the batch first made here gets retention sample labels; the label names the branch.
    assert [[b["new_batch"] for b in ln["bins"]] for ln in e["lines"]] == [
        [False],
        [True, True],
        [False],
    ]
    assert e["branch_title"]
    with use_tenant(w["tenant"]):
        moves = StockMove.objects.filter(voucher_type="stock_adjustment", voucher_id=e["id"])
        assert sorted((m.item_id, m.batch.number if m.batch else "", m.qty) for m in moves) == [
            (w["tea"], "", Decimal("-8")),
            (w["loose"], "L-1", Decimal("5")),
            (w["loose"], "L-7", Decimal("1.5")),
            (w["loose"], "L-7", Decimal("2")),
        ]
        assert Batch.objects.filter(item_id=w["loose"], number="L-7").exists()
        adj = Ledger.objects.get(company_id=w["company"], name="Stock Adjustment")
        assert adj.system_code == accounts.STOCK_ADJUSTMENT
    assert gl_of(w, e["id"]) == {
        "Stock": (Decimal("1445.00"), Decimal("0")),
        "Stock Adjustment": (Decimal("0"), Decimal("1445.00")),
    }


def test_a_shortage_comes_out_of_a_bag(owner, counted):  # noqa: F811
    w = counted
    found = call(
        owner, "post", url(w), body(w, [gain(w, "tea", [bags(w["bin"], 2, "5")])], submit=True)
    ).json()
    first, second = found["packages"]
    look = call(
        owner,
        "get",
        url(w) + f"look/?branch={w['branch']}&item={w['tea']}&location={w['bin']}&date={w['day']}",
    ).json()
    texts = [b["text"] for b in look["bags"]]
    opening = w["tea_bag"]["number"]
    assert [t.split(" · ")[0] for t in texts] == [opening, first["number"], second["number"]]
    assert all(" · 5.000 " in t for t in texts[1:])  # number, quantity and unit
    loose = call(
        owner, "post", url(w), body(w, [short(w, "tea", [{"location": w["bin"], "qty": "3"}])])
    )
    assert loose.status_code == 400 and "holds bags: tick the bag" in str(loose.json())
    too_much = [{"location": w["bin"], "package": first["id"], "qty": "6"}]
    refused = call(owner, "post", url(w), body(w, [short(w, "tea", too_much)]))
    assert refused.status_code == 400 and "cannot be missing from it" in str(refused.json())
    part = [{"location": w["bin"], "package": first["id"], "qty": "3"}]
    made = call(owner, "post", url(w), body(w, [short(w, "tea", part)], submit=True))
    assert made.status_code == 201, made.json()
    e = made.json()
    assert e["value"] == "-30.00" and e["lines"][0]["bins"][0]["package_number"] == first["number"]
    with use_tenant(w["tenant"]):
        bag = Package.objects.get(pk=first["id"])
        assert (bag.left_qty, bag.status) == (Decimal("2"), Package.PART_USED)
    assert gl_of(w, e["id"]) == {
        "Stock Adjustment": (Decimal("30.00"), Decimal("0")),
        "Stock": (Decimal("0"), Decimal("30.00")),
    }
    gone = call(owner, "post", f"stock-adjustments/{e['id']}/cancel/", {"reason": "Found it"})
    assert gone.status_code == 200, gone.json()
    with use_tenant(w["tenant"]):
        bag = Package.objects.get(pk=first["id"])
        assert (bag.left_qty, bag.status) == (Decimal("5"), Package.IN_STOCK)


def test_line_checks(owner, counted):  # noqa: F811
    w = counted
    with use_tenant(w["tenant"]):
        party = Ledger.objects.get(pk=w["local"]).party
        Item.objects.filter(pk=w["tea"]).update(
            default_request_type=Item.CUSTOMER_PROVIDED, customer=party
        )
    bad = [
        short(
            w,
            "loose",
            [{"location": w["bin"], "batch": w["l1"], "package": w["l1_bag"], "qty": "101"}],
        ),
        short(w, "loose", [{"location": w["bin"], "batch_number": "NEW", "qty": "1"}]),
        gain(w, "loose", [bags(w["bin"], 1, "1", batch_number="L-8")]),
        gain(w, "loose", [{"location": w["bin"], "batch": w["l1"], "packages": 2}]),
        gain(w, "tea", [bags(w["bin"], 1, "1")], rate="1"),
    ]
    refused = call(owner, "post", url(w), body(w, bad, reason=""))
    assert refused.status_code == 400
    text = " ".join(refused.json()["lines"])
    for words in (
        "Give the reason",
        "101.000 kg cannot be missing from it",
        "Line 2: a shortage is taken from a batch that is there",
        "Line 3: give the rate of Loose Leaf's new batch",
        "Line 4: give the Packages, Package Type and Qty per Package",
        "Line 5: Green Tea 100 g is a customer's own goods",
    ):
        assert words in text, text


def test_only_an_owner_adjusts(stores, owner, counted):  # noqa: F811
    w = counted
    one = [gain(w, "tea", [bags(w["bin"], 1, "1")])]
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
    [bag] = look.pop("bags")
    assert bag["id"] == w["l1_bag"]  # the opening stock's bag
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
    got = (tea["rate"], tea["rate_from"], tea["rate_fixed"])
    assert got == ("10", "latest cost in store", True)


def test_cancel_reverses_goods_bags_and_books(owner, counted):  # noqa: F811
    w = counted
    one = [gain(w, "tea", [bags(w["bin"], 2, "2")])]
    e = call(owner, "post", url(w), body(w, one, submit=True)).json()
    gone = call(owner, "post", f"stock-adjustments/{e['id']}/cancel/", {"reason": "Recounted"})
    assert gone.status_code == 200, gone.json()
    with use_tenant(w["tenant"]):
        moves = StockMove.objects.filter(voucher_type="stock_adjustment", voucher_id=e["id"])
        assert sum(m.qty for m in moves) == 0
        gl = GLEntry.objects.filter(voucher_type="stock_adjustment", voucher_id=e["id"])
        assert sum(g.debit - g.credit for g in gl) == 0 and gl.filter(is_reversal=True).exists()
        made = Package.objects.filter(voucher_type="stock_adjustment", voucher_id=e["id"])
        assert {k.status for k in made} == {Package.CANCELLED}


def test_cancel_is_refused_once_gained_goods_are_used(owner, counted):  # noqa: F811
    w = counted
    one = [gain(w, "tea", [bags(w["bin"], 1, "4")])]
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
    one = [gain(w, "tea", [bags(w["bin"], 1, "1")])]
    made = call(owner, "post", url(w), body(w, one)).json()
    slip = call(owner, "get", f"stock-adjustments/{made['id']}/pdf/")
    assert slip.status_code == 200 and slip["Content-Type"] == "application/pdf"
    text = _pdf_text(slip.content)  # a draft: what Submit will post (Sidharth, 2026-12-09)
    assert "Ledger Posting · Not yet posted" in text
    assert "Stock Entries · Not yet posted" in text


def test_a_submit_stopped_for_ledgers_keeps_one_draft(owner, counted):  # noqa: F811
    """Sidharth, 2026-12-09 (staging, AL/SA/2627/00001 and a Draft twin): Submit
    on a new entry was stopped for missing ledgers; the draft it saved comes
    back with the answer, so the screen opens it and Submit again goes to the
    same draft, never a second entry."""
    from core.models import ItemGroupAccount
    from stock.models import StockAdjustment

    w = counted
    with use_tenant(w["tenant"]):
        ItemGroupAccount.objects.all().delete()
    lines = [gain(w, "tea", [bags(w["bin"], 1, "5")], rate="10")]
    res = call(owner, "post", url(w), body(w, lines, submit=True))
    assert res.status_code == 400 and res.json()["missing_accounts"]
    kept = res.json()["id"]
    again = call(owner, "patch", f"stock-adjustments/{kept}/", body(w, lines, submit=True))
    assert again.status_code == 400 and again.json()["id"] == kept
    with use_tenant(w["tenant"]):
        assert list(StockAdjustment.objects.values_list("pk", "status")) == [(kept, "draft")]


def test_goods_found_fill_a_short_pick_list(owner, counted):  # noqa: F811
    """Sidharth, 2026-12-09: an order's pick list came out short ("Nothing
    found"); a stock adjustment then found the goods. Its Submit chooses the
    list's bins again, as a goods receipt would, and the order stops waiting."""
    from tests.test_pick_lists import submit as order_submitted

    w = counted
    so = order_submitted(owner, w, cases="5", area=False)  # 5 cartons; only 50 packets there
    assert so["waiting_for_stock"] is True
    pl = call(owner, "get", f"pick-lists/{so['pick_lists'][-1]['id']}/").json()
    assert pl["all_in"] is False
    lines = [gain(w, "tea", [bags(w["bin"], 1, "500")], rate="10")]
    made = call(owner, "post", url(w), body(w, lines, submit=True))
    assert made.status_code == 201, made.json()
    pl = call(owner, "get", f"pick-lists/{pl['id']}/").json()
    assert pl["all_in"] is True, pl["text"]
    so = call(owner, "get", f"sales-orders/{so['id']}/").json()
    assert so["waiting_for_stock"] is False and len(so["pick_lists"]) == 1
