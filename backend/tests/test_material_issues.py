"""Material Issue and Material Return (Sidharth, 2026-12-12, previews
mockups/manufacturing/4-5): packages scanned against the order's picks, extra
packages from free stock, over-issue allowed and sent back, Work in Progress
in the books, customer's goods as quantity only, and cancels."""

import datetime
from decimal import Decimal

import pytest

from core.models import Batch, Company, Item, Package, Party, WarehouseLocation
from manufacturing.models import ManufacturingOrder, ManufacturingOrderLine
from posting import accounts
from posting.models import GLEntry, StockMove
from posting.service import GLLine, StockLine, Voucher, post
from tenancy.context import use_tenant
from tests.test_boms import add_item, bom, line
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_sales_orders import TODAY, call, owner, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

_n = iter(range(500, 9000))


def bags(w, item, where, batch, count, each="10", rate="10", party=None):
    """Numbered bags of an item in a bin, posted in as a goods receipt would."""
    with use_tenant(w["tenant"]):
        company = Company.objects.get(pk=w["company"])
        it = Item.objects.get(pk=item)
        loc = WarehouseLocation.objects.get(pk=where)
        if not it.batch_tracked:
            it.batch_tracked = True
            it.save(update_fields=["batch_tracked"])
        lot = Batch.objects.get_or_create(item=it, number=batch)[0]
        n = next(_n)
        qty = Decimal(each) * count
        line_ = StockLine(
            it, loc, qty, None if party else Decimal(rate), batch=lot,
            valued=party is None, owner=party,
        )  # fmt: skip
        adj = accounts.system_ledger(company, accounts.STOCK_ADJUSTMENT)
        grni = accounts.system_ledger(company, accounts.GRNI)

        def gl(v):
            return [] if party else [GLLine(adj, debit=v[0]), GLLine(grni, credit=v[0])]

        post(Voucher(company, loc.branch, TODAY, "test_receipt", n, f"T-{n}"), stock=[line_], gl=gl)
        made = []
        for k in range(1, count + 1):
            seq = next(_n)
            made.append(
                Package.objects.create(
                    company=company, seq=seq, number=f"PK-{seq:06d}", kind="bag", item=it,
                    batch=lot, location=loc, qty=Decimal(each), left_qty=Decimal(each),
                    voucher_type="test_receipt", voucher_id=n, voucher_number=f"T-{n}",
                    position=k, of_count=count,
                )
            )  # fmt: skip
        return made


def make_order(client, w, qty="10", item="tea", bom_id=None):
    body = {
        "branch": w["branch"],
        "order_date": TODAY.isoformat(),
        "item": w[item],
        "qty": qty,
        "unit": w["case"],
        "start_date": TODAY.isoformat(),
        "due_date": (TODAY + datetime.timedelta(days=3)).isoformat(),
        "submit": True,
    }
    if bom_id:
        body["bom"] = bom_id
    made = call(client, "post", f"companies/{w['company']}/manufacturing-orders/", body)
    assert made.status_code == 201, made.json()
    return made.json()


def scan(client, mo, code):
    return call(client, "get", f"manufacturing-orders/{mo['id']}/scan/?code={code}")


def row(found, qty=None):
    return {k: found[k] for k in ("item", "location", "batch", "package")} | {
        "qty": qty or found["qty"]
    }


def issue(client, w, mo, rows, submit=True):
    body = {"order": mo["id"], "date": TODAY.isoformat(), "rows": rows, "submit": submit}
    return call(client, "post", f"companies/{w['company']}/material-issues/", body)


def give_back(client, w, mo, rows, submit=True):
    body = {"order": mo["id"], "date": TODAY.isoformat(), "rows": rows, "submit": submit}
    return call(client, "post", f"companies/{w['company']}/material-returns/", body)


def gl(w, kind, pk):
    with use_tenant(w["tenant"]):
        rows = GLEntry.objects.filter(voucher_type=kind, voucher_id=pk, is_reversal=False)
        return sorted((e.ledger.name, e.debit, e.credit) for e in rows)


def issued(w, mo):
    with use_tenant(w["tenant"]):
        return ManufacturingOrderLine.objects.get(order_id=mo["id"]).issued


def test_scan_issue_over_and_return(owner, books):  # noqa: F811
    w = books
    call(owner, "post", "boms/", bom(w, "tea", [line(w["loose"], "2.4", w["kg"])]))
    p1, p2, p3 = bags(w, w["loose"], w["bin"], "B1", 3)
    [p4] = bags(w, w["loose"], w["bin"], "B1", 1)
    mo = make_order(owner, w)  # 24 kg: picks p1, p2 whole and 4 kg of p3
    picks = mo["lines"][0]["picks"]
    assert [(p["package_number"], p["qty"]) for p in picks] == [
        (p1.number, "10"),
        (p2.number, "10"),
        (p3.number, "4"),
    ]
    # A scan fills the row from the package; one not picked is "extra".
    first = scan(owner, mo, p1.number).json()
    assert (first["qty"], first["extra"], first["location_name"]) == ("10", False, "FG-R1-B1")
    assert scan(owner, mo, p4.number).json()["extra"] is True
    [tea_bag] = bags(w, w["tea"], w["bin"], "T1", 1)
    wrong = scan(owner, mo, tea_bag.number)
    assert wrong.status_code == 400 and "not a material of this order" in str(wrong.json())
    assert "No package" in str(scan(owner, mo, "PK-999999").json())
    # Another order holds p4: this one may no longer take it.
    other = make_order(owner, w, qty="2")
    assert [p["package_number"] for p in other["lines"][0]["picks"]] == [p4.number]
    held = scan(owner, mo, p4.number)
    assert held.status_code == 400 and "held for another order" in str(held.json())
    # Issue three whole bags (30 kg, 6 over): Work in Progress takes the value.
    rows = [row(scan(owner, mo, p.number).json(), "10") for p in (p1, p2, p3)]
    made = issue(owner, w, mo, rows)
    assert made.status_code == 201, made.json()
    mi = made.json()
    assert mi["status"] == "submitted" and "/MI/" in mi["number"] and mi["value"] == "300.00"
    assert [r["extra"] for r in mi["rows"]] == [False, False, False]
    assert gl(w, "material_issue", mi["id"]) == [
        ("Stock", Decimal("0.00"), Decimal("300.00")),
        ("Work in Progress", Decimal("300.00"), Decimal("0.00")),
    ]
    assert issued(w, mo) == 30 and mi["materials"][0]["over"] == "6"
    with use_tenant(w["tenant"]):
        assert ManufacturingOrder.objects.get(pk=mo["id"]).status == "in_process"
        assert not ManufacturingOrder.objects.get(pk=mo["id"]).picks.exists()
        assert Package.objects.get(pk=p3.pk).status == Package.USED_UP
    # A used-up bag cannot be scanned again.
    assert "used up" in str(scan(owner, mo, p1.number).json())
    # Back: 6 kg left in p3 and 1 kg loose, which needs a package type.
    out = call(owner, "get", f"manufacturing-orders/{mo['id']}/materials-now/").json()["out"]
    assert {r["package_number"]: r["out"] for r in out} == {
        p1.number: "10",
        p2.number: "10",
        p3.number: "10",
    }
    back = {"item": w["loose"], "location": w["bin"], "batch": p3.batch_id}
    too_much = give_back(owner, w, mo, [{**back, "package": p3.pk, "qty": "11"}])
    assert too_much.status_code == 400 and "not back yet" in str(too_much.json())
    no_type = give_back(owner, w, mo, [{**back, "qty": "1"}])
    assert no_type.status_code == 400 and "Package Type" in str(no_type.json())
    rows = [{**back, "package": p3.pk, "qty": "6"}, {**back, "package_type": "bag", "qty": "1"}]
    made = give_back(owner, w, mo, rows)
    assert made.status_code == 201, made.json()
    mr = made.json()
    assert "/MR/" in mr["number"] and mr["value"] == "70.00"
    assert gl(w, "material_return", mr["id"]) == [
        ("Stock", Decimal("70.00"), Decimal("0.00")),
        ("Work in Progress", Decimal("0.00"), Decimal("70.00")),
    ]
    assert issued(w, mo) == 23
    new_number = mr["rows"][1]["made_package_number"]
    with use_tenant(w["tenant"]):
        bag3 = Package.objects.get(pk=p3.pk)
        assert (bag3.left_qty, bag3.status) == (Decimal("6"), Package.PART_USED)
        assert Package.objects.get(number=new_number).left_qty == 1
    # The issue cannot be cancelled while its goods are partly back.
    stuck = call(owner, "post", f"material-issues/{mi['id']}/cancel/", {"reason": "Wrong"})
    assert stuck.status_code == 400 and mr["number"] in str(stuck.json())
    done = call(owner, "post", f"material-returns/{mr['id']}/cancel/", {"reason": "Wrong"})
    assert done.status_code == 200, done.json()
    assert issued(w, mo) == 30
    done = call(owner, "post", f"material-issues/{mi['id']}/cancel/", {"reason": "Wrong"})
    assert done.status_code == 200, done.json()
    assert issued(w, mo) == 0
    with use_tenant(w["tenant"]):
        assert Package.objects.get(pk=p1.pk).left_qty == 10
        assert Package.objects.get(number=new_number).status == Package.CANCELLED
        order = ManufacturingOrder.objects.get(pk=mo["id"])
        assert order.status == "not_started" and order.picks.exists()  # picked again
        assert GLEntry.objects.filter(voucher_type="material_issue").count() == 4
    pdf = call(owner, "get", f"material-issues/{mi['id']}/pdf/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    where = f"companies/{w['company']}/connections/manufacturing_order/{mo['id']}/"
    links = call(owner, "get", where)
    assert mi["number"] in str(links.json()) and mr["number"] in str(links.json())


def test_extra_package_from_free_stock_and_draft_posting(owner, books):  # noqa: F811
    w = books
    call(owner, "post", "boms/", bom(w, "tea", [line(w["loose"], "1", w["kg"])]))
    p1, p2 = bags(w, w["loose"], w["bin"], "B1", 2, rate="12")
    mo = make_order(owner, w)  # 10 kg: p1 picked
    found = scan(owner, mo, p2.number).json()
    assert found["extra"] is True
    made = issue(owner, w, mo, [row(found)], submit=False)
    assert made.status_code == 201, made.json()
    mi = made.json()
    assert mi["status"] == "draft" and mi["rows"][0]["extra"] is True
    preview = call(owner, "get", f"material-issues/{mi['id']}/ledger-posting/").json()
    assert {(r["ledger_name"], r["debit"], r["credit"]) for r in preview["rows"]} == {
        ("Work in Progress", "120.00", "0.00"),
        ("Stock", "0.00", "120.00"),
    }
    listed = call(owner, "get", f"companies/{w['company']}/material-issues/?view=draft&page=1")
    assert [e["id"] for e in listed.json()["results"]] == [mi["id"]]
    # Nobody else may take it once issued; the order's own pick of p1 stays held.
    done = call(owner, "post", f"material-issues/{mi['id']}/submit/")
    assert done.status_code == 200, done.json()
    with use_tenant(w["tenant"]):
        order = ManufacturingOrder.objects.get(pk=mo["id"])
        assert order.picks.count() == 0  # 10 kg issued: nothing left to pick


def test_customer_goods_move_as_quantity_only(owner, books):  # noqa: F811
    w = books
    with use_tenant(w["tenant"]):
        party = Party.objects.get(name="Organic Harvest Foods")
    theirs = add_item(
        w, "OHF CTC", default_request_type=Item.CUSTOMER_PROVIDED, customer_id=party.pk
    )
    job = call(owner, "post", "boms/", bom(w, "tea", [line(theirs, "2", w["kg"])])).json()
    [bag] = bags(w, theirs, w["bin"], "C1", 1, each="20", party=party)
    mo = make_order(owner, w, bom_id=job["id"])
    found = scan(owner, mo, bag.number).json()
    assert found["extra"] is False
    made = issue(owner, w, mo, [row(found)])
    assert made.status_code == 201, made.json()
    mi = made.json()
    assert mi["value"] == "0.00" and gl(w, "material_issue", mi["id"]) == []
    with use_tenant(w["tenant"]):
        move = StockMove.objects.get(voucher_type="material_issue", voucher_id=mi["id"])
        assert (move.qty, move.valued, move.owner_id) == (Decimal("-20"), False, party.pk)
