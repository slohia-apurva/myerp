"""Opening Stock (Sidharth, 2026-12-01, mockups/opening-stock): each line one
batch in one bin at its own rate; stock only, no GL; a check against the
Stock-in-Hand ledgers' opening balances; Owner only."""

import io
from decimal import Decimal

import pytest
from openpyxl import Workbook, load_workbook

from core.models import Batch, Company, Item, Ledger, WarehouseLocation
from posting.models import GLEntry, StockLot, StockMove
from posting.service import StockLine, Voucher, post
from tenancy.context import tenant_atomic, use_tenant
from tests.test_books_reports import _pdf_text
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_sales_orders import HOST, call, owner, world  # noqa: F401  (fixtures)
from tests.test_stock_transfers import stores  # noqa: F401  (fixture)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def batched(books):  # noqa: F811
    """Loose Leaf keeps batches; batch L-1 is already in the master."""
    w = books
    with use_tenant(w["tenant"]):
        Item.objects.filter(pk=w["loose"]).update(batch_tracked=True)
        Batch.objects.create(item_id=w["loose"], number="L-1")
        rack = WarehouseLocation.objects.get(branch_id=w["branch"], name="FG-R1")
    return {**w, "rack": rack.pk}


def url(w):
    return f"companies/{w['company']}/opening-stock/"


def line(w, item="loose", where="bin", qty="100", rate="200", bags=1, **more):
    """One line packed as `bags` bags of qty / bags each."""
    each = Decimal(qty) / bags
    return {
        "item": w[item],
        "location": w[where],
        "packages": bags,
        "package_type": "bag",
        "package_qty": str(each),
        "rate": rate,
        **more,
    }


def body(w, lines, **more):
    return {"branch": w["branch"], "notes": "Count of 30-11", "lines": lines, **more}


def test_opening_stock_posts_each_batch_and_bin_at_its_own_rate(owner, batched):  # noqa: F811
    w = batched
    lines = [
        line(w, batch_number="L-1", qty="100", rate="200"),
        line(w, where="store", batch_number="L-1", qty="50", rate="210"),
        line(w, batch_number="L-2", mfg_date="2026-10-20", expiry_date="2028-10-19", rate="198"),
        line(w, item="tea", where="bin", qty="240", rate="10"),
    ]
    made = call(owner, "post", url(w), body(w, lines))
    assert made.status_code == 201, made.json()
    e = made.json()
    assert e["status"] == "draft" and e["value"] == "52700.00"
    assert [x["new_batch"] for x in e["lines"]] == [False, False, True, False]
    # Nothing in the books says so yet: the stock ledger "Stock" has no opening.
    [row] = e["check"]["rows"]
    assert (row["name"], row["books"], row["entry"], row["difference"]) == (
        "Stock",
        "0.00",
        "52700.00",
        "-52700.00",
    )
    done = call(owner, "post", f"opening-stock/{e['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    e = done.json()
    assert e["status"] == "submitted" and "/OS/" in e["number"]
    with use_tenant(w["tenant"]):
        company = Company.objects.get(pk=w["company"])
        moves = StockMove.objects.filter(voucher_type="opening_stock", voucher_id=e["id"])
        assert {m.date for m in moves} == {company.books_start}
        assert sorted((m.batch.number if m.batch else "", m.rate) for m in moves) == [
            ("", Decimal("10")),
            ("L-1", Decimal("200")),
            ("L-1", Decimal("210")),
            ("L-2", Decimal("198")),
        ]
        new = Batch.objects.get(item_id=w["loose"], number="L-2")
        assert str(new.expiry_date) == "2028-10-19"
        assert StockLot.objects.filter(item_id=w["loose"]).count() == 3
        # Stock only: the ledgers already hold their opening balances.
        assert not GLEntry.objects.filter(voucher_type="opening_stock").exists()
        # The books' opening balance set to match: the check balances.
        Ledger.objects.filter(company_id=w["company"], name="Stock").update(
            opening_amount=Decimal("52700"), opening_side="dr"
        )
    listed = call(owner, "get", url(w) + "?page=1").json()
    assert listed["check"]["balanced"] and listed["count"] == 1
    overview = call(owner, "get", f"companies/{w['company']}/").json()
    assert overview["opening"]["stock_difference"] == "0.00"
    # L-1 from the store goes out at its own 210, not the bin's 200.
    with use_tenant(w["tenant"]), tenant_atomic():
        company = Company.objects.get(pk=w["company"])
        out = post(
            Voucher(
                company, company.branches.get(pk=w["branch"]), company.books_start, "t", 1, "T1"
            ),
            stock=[
                StockLine(
                    Item.objects.get(pk=w["loose"]),
                    company.branches.get(pk=w["branch"]).locations.get(pk=w["store"]),
                    Decimal("-10"),
                    batch=Batch.objects.get(item_id=w["loose"], number="L-1"),
                )
            ],
        )
        assert out.stock_values == [Decimal("-2100.00")]


def test_line_checks(owner, batched):  # noqa: F811
    w = batched
    bad = [
        line(w),  # no batch for an item that keeps batches
        line(w, item="tea", batch_number="X"),  # a batch for one that does not
        line(w, where="rack", batch_number="L-1"),  # a rack is not a place for stock
        line(w, batch_number="L-1", rate=None),
        line(w, batch_number="N-1", mfg_date="2026-10-20", expiry_date="2026-01-01"),
    ]
    refused = call(owner, "post", url(w), body(w, bad))
    assert refused.status_code == 400
    text = " ".join(refused.json()["lines"])
    for words in (
        "Line 1: Loose Leaf keeps batches",
        "Line 2: Green Tea 100 g does not keep batches",
        "Line 3: pick the bin or area",
        "Line 4: give the rate",
        "Line 5: the Expiry Date",
    ):
        assert words in text, text


def test_only_an_owner_makes_opening_stock(stores, owner, batched):  # noqa: F811
    w = batched
    refused = call(stores, "post", url(w), body(w, [line(w, batch_number="L-1")]))
    assert refused.status_code == 403 and "Only an Owner" in str(refused.json())
    made = call(owner, "post", url(w), body(w, [line(w, batch_number="L-1")]))
    assert call(stores, "get", f"opening-stock/{made.json()['id']}/").status_code == 200
    assert call(stores, "post", f"opening-stock/{made.json()['id']}/submit/", {}).status_code == 403


def test_customer_goods_are_quantity_only(owner, batched):  # noqa: F811
    w = batched
    with use_tenant(w["tenant"]):
        party = Ledger.objects.get(pk=w["local"]).party
        Item.objects.filter(pk=w["tea"]).update(
            default_request_type=Item.CUSTOMER_PROVIDED, customer=party
        )
    refused = call(owner, "post", url(w), body(w, [line(w, item="tea", rate="5")]))
    assert "quantity only" in str(refused.json())
    made = call(owner, "post", url(w), body(w, [line(w, item="tea", rate=None)], submit=True))
    assert made.status_code == 201, made.json()
    with use_tenant(w["tenant"]):
        [m] = StockMove.objects.filter(voucher_type="opening_stock")
        assert (m.valued, m.value, m.owner_id) == (False, Decimal("0"), party.pk)


def test_cancel_is_refused_once_the_stock_is_used(owner, batched):  # noqa: F811
    w = batched
    made = call(owner, "post", url(w), body(w, [line(w, item="tea", qty="10")], submit=True))
    e = made.json()
    with use_tenant(w["tenant"]), tenant_atomic():
        company = Company.objects.get(pk=w["company"])
        branch = company.branches.get(pk=w["branch"])
        post(
            Voucher(company, branch, company.books_start, "t", 1, "T1"),
            stock=[
                StockLine(
                    Item.objects.get(pk=w["tea"]), branch.locations.get(pk=w["bin"]), Decimal("-4")
                )
            ],
        )
    gone = call(owner, "post", f"opening-stock/{e['id']}/cancel/", {"reason": "Wrong count"})
    assert gone.status_code == 400


def sheet(rows):
    book = Workbook()
    book.active.append(
        [
            "Item No",
            "Item Name",
            "Batch No",
            "Mfg Date",
            "Expiry Date",
            "Bin",
            "Packages",
            "Package Type",
            "Qty per Package",
            "Rate",
        ]
    )
    for r in rows:
        book.active.append(r)
    out = io.BytesIO()
    book.save(out)
    out.seek(0)
    out.name = "stock.xlsx"
    return out


def test_import_lines_from_excel(owner, batched):  # noqa: F811
    w = batched
    blank = owner.get(f"/api/v1/{url(w)}sheet/", HTTP_HOST=HOST)
    assert blank.status_code == 200
    heads = [c.value for c in load_workbook(io.BytesIO(blank.content)).active[1]]
    assert heads[:3] == ["Item No", "Item Name", "Batch No"]
    file = sheet(
        [
            ["ITEM-82", "", "L-1", "", "", "fg-r1-b1", 4, "Bag", 25, 200],
            ["", "Green Tea 100 g", "", "", "", "Finished Goods", 2, "Cartons", "600", 10.5],
            ["ITEM-82", "", "L-9", "20-10-2026", "19-10-2028", "FG-R1-B1", 1, "bag", 5, 198],
            ["NOPE", "", "", "", "", "FG-R1-B1", 1, "Bag", 1, 1],
            ["ITEM-82", "", "L-1", "", "", "Nowhere", 1, "Bag", 1, 1],
        ]
    )
    read = owner.post(
        f"/api/v1/{url(w)}import/", {"file": file, "branch": w["branch"]}, HTTP_HOST=HOST
    )
    assert read.status_code == 200, read.json()
    got = read.json()
    assert [(x["item_number"], x["batch_number"], x["qty"], x["rate"]) for x in got["lines"]] == [
        ("ITEM-82", "L-1", "100", "200"),
        ("ITEM-81", "", "1200", "10.5"),
        ("ITEM-82", "L-9", "5", "198"),
    ]
    assert [(x["packages"], x["package_type"]) for x in got["lines"]] == [
        (4, "bag"),
        (2, "carton"),
        (1, "bag"),
    ]
    assert got["lines"][0]["batch"] and got["lines"][2]["batch"] is None
    assert got["lines"][2]["expiry_date"] == "2028-10-19"
    assert got["error_count"] == 2 and "Row 5: no item 'NOPE'" in got["errors"][0]
    assert "Row 6: no bin or area 'Nowhere'" in got["errors"][1]


def test_opening_stock_prints(owner, batched):  # noqa: F811
    w = batched
    made = call(owner, "post", url(w), body(w, [line(w, batch_number="L-1")])).json()
    slip = call(owner, "get", f"opening-stock/{made['id']}/pdf/")
    assert slip.status_code == 200 and slip["Content-Type"] == "application/pdf"
    assert "Stock Entries · Not yet posted" in _pdf_text(slip.content)
    done = call(owner, "post", f"opening-stock/{made['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    text = _pdf_text(call(owner, "get", f"opening-stock/{made['id']}/pdf/").content)
    # Postings print too (Sidharth, 2026-12-09): no GL, the batch moved into its bin.
    assert "No ledger entry" in text and "Not yet posted" not in text
    assert "Stock Entries" in text and "L-1" in text


def test_every_bag_is_numbered_and_bags_are_a_must(owner, batched):  # noqa: F811
    w = batched
    loose = {k: v for k, v in line(w, batch_number="L-1").items() if not k.startswith("pack")}
    refused = call(owner, "post", url(w), body(w, [{**loose, "qty": "100"}]))
    assert refused.status_code == 400
    assert "give Packages, Package Type and Qty per Package" in str(refused.json())
    wrong = call(
        owner,
        "post",
        url(w),
        body(w, [line(w, batch_number="L-1", bags=4, qty="100") | {"qty": "90"}]),
    )
    assert "4 × 25 is 100, not 90" in str(wrong.json())
    lines = [
        line(w, batch_number="L-1", bags=4, qty="100"),  # 4 bags of 25
        line(w, item="tea", qty="30", rate="10", bags=3),  # 3 bags of 10
    ]
    made = call(owner, "post", url(w), body(w, lines, submit=True))
    assert made.status_code == 201, made.json()
    e = made.json()
    bags = e["packages"]
    assert [(b["item_name"], b["qty"], b["position"], b["of_count"]) for b in bags] == [
        ("Loose Leaf", "25", 1, 7),
        ("Loose Leaf", "25", 2, 7),
        ("Loose Leaf", "25", 3, 7),
        ("Loose Leaf", "25", 4, 7),
        ("Green Tea 100 g", "10", 5, 7),
        ("Green Tea 100 g", "10", 6, 7),
        ("Green Tea 100 g", "10", 7, 7),
    ]
    assert all(b["number"].startswith("PK-") and b["status"] == "in_stock" for b in bags)
    assert len({b["number"] for b in bags}) == 7
    assert e["lines"][0]["package_type_label"] == "Bag"
    gone = call(owner, "post", f"opening-stock/{e['id']}/cancel/", {"reason": "Wrong count"})
    assert gone.status_code == 200, gone.json()
    with use_tenant(w["tenant"]):
        from core.models import Package

        assert set(
            Package.objects.filter(voucher_type="opening_stock").values_list("status", flat=True)
        ) == {Package.CANCELLED}
