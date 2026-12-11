"""Receipts entered late cost the later issues again (Sidharth, 2026-12-11,
preview mockups/cost-follows-goods/2): posting/recost.py."""

from datetime import date
from decimal import Decimal as D

import pytest
from rest_framework.exceptions import ValidationError

from core.models import Batch, FiscalPeriod
from posting import accounts
from posting.models import GLEntry, StockLot, StockRecost
from posting.service import cancel, gl_balance, stock_value
from tenancy.context import tenant_atomic, use_tenant
from tests.test_posting import books, issue, receive  # noqa: F401

pytestmark = pytest.mark.django_db(databases="__all__")

D1, D2, D3, D4 = date(2026, 5, 4), date(2026, 5, 10), date(2026, 5, 20), date(2026, 5, 25)


def lots(b, item="tea"):
    return {lot.move.voucher_id: (lot.qty_left, lot.value_left)
            for lot in StockLot.objects.filter(item=b[item]).select_related("move")}  # fmt: skip


def books_agree(b, item="tea"):
    """The stock ledger, the lots and the GL say the same value."""
    on_lots = sum((v for _q, v in lots(b, item).values()), D("0"))
    assert stock_value(b["company"], b[item]) == on_lots
    assert gl_balance(b["stock_ledger"]) == on_lots


def test_a_late_older_receipt_costs_the_later_issue_again(books):  # noqa: F811
    b = books
    with use_tenant(b["tenant"]), tenant_atomic():
        receive(b, 1, "100", "10", D2)
        out = issue(b, 2, "50", D3)
        assert out.stock_values == [D("-500.00")]
        receive(b, 3, "100", "8", D1)  # came on D1, entered after the issue
        rc = StockRecost.objects.get()
        assert (rc.date, rc.cost_was, rc.cost_now) == (D3, D("500.00"), D("400.00"))
        assert rc.number.startswith("AOL/RC/") or "RC" in rc.number
        # The issue now took 50 of the older lot at 8; the newer lot is whole again.
        assert lots(b) == {1: (D("100"), D("1000.00")), 3: (D("50"), D("400.00"))}
        rows = GLEntry.objects.filter(voucher_type="stock_recost", voucher_id=rc.pk)
        assert {(r.ledger.name, r.debit, r.credit, r.date) for r in rows} == {
            ("Stock RM", D("100.00"), D("0"), D3),
            ("Purchase Price Difference", D("0"), D("100.00"), D3),  # a test issue's ledger
        }
        books_agree(b)


def test_cancelling_the_late_receipt_puts_the_issue_back(books):  # noqa: F811
    b = books
    with use_tenant(b["tenant"]), tenant_atomic():
        receive(b, 1, "100", "10", D2)
        issue(b, 2, "50", D3)
        receive(b, 3, "100", "8", D1)
        cancel("test_receipt", 3)
        assert lots(b) == {1: (D("50"), D("500.00")), 3: (D("0"), D("0.00"))}
        assert StockRecost.objects.get().cancelled_at is not None
        ppd = accounts.system_ledger(b["company"], accounts.PRICE_DIFFERENCE)
        assert gl_balance(ppd) == D("0.00")
        books_agree(b)


def test_cancelling_the_recosted_issue_keeps_the_books_right(books):  # noqa: F811
    b = books
    with use_tenant(b["tenant"]), tenant_atomic():
        receive(b, 1, "100", "10", D2)
        issue(b, 2, "50", D3)
        receive(b, 3, "100", "8", D1)
        cancel("test_issue", 2)
        assert lots(b) == {1: (D("100"), D("1000.00")), 3: (D("100"), D("800.00"))}
        books_agree(b)
        # and the receipt can still be cancelled after that
        cancel("test_receipt", 3)
        books_agree(b)


def test_freed_stock_goes_to_the_next_issue(books):  # noqa: F811
    """The first issue gives back newer stock; a later issue that took even
    newer stock takes it instead."""
    b = books
    with use_tenant(b["tenant"]), tenant_atomic():
        receive(b, 1, "10", "10", D2)
        issue(b, 2, "10", D3)  # all of lot 1
        receive(b, 3, "10", "12", D3)
        issue(b, 4, "10", D4)  # all of lot 3
        receive(b, 5, "10", "5", D1)
        # issue 2 now takes lot 5 (oldest); lot 1 is freed and issue 4 takes it.
        assert StockRecost.objects.count() == 2
        assert lots(b) == {1: (D("0"), D("0.00")), 3: (D("10"), D("120.00")),
                           5: (D("0"), D("0.00"))}  # fmt: skip
        books_agree(b)


def test_a_late_batch_does_not_change_another_batchs_issue(books):  # noqa: F811
    b = books
    with use_tenant(b["tenant"]), tenant_atomic():
        b["b9"] = Batch.objects.create(item=b["green"], number="9")
        receive(b, 1, "10", "10", D2, item="green", batch="b1234")
        issue(b, 2, "5", D3, item="green", batch="b1234")
        receive(b, 3, "10", "7", D1, item="green", batch="b9")
        assert not StockRecost.objects.exists()


def test_a_locked_month_stops_the_recost(books):  # noqa: F811
    b = books
    with use_tenant(b["tenant"]), tenant_atomic():
        receive(b, 1, "100", "10", date(2026, 4, 20))
        issue(b, 2, "50", D1)  # in May
        FiscalPeriod.objects.filter(year__company=b["company"], start_date=date(2026, 5, 1)).update(
            is_locked=True
        )
        with pytest.raises(ValidationError, match="month is locked"):
            receive(b, 3, "100", "8", date(2026, 4, 10))


# A receipt's value changed: the cost follows the goods (preview cost-follows-goods/1)


def _moved(b, n, qty, day, to):
    """Goods moved on as ex-bond clearance moves them: out of one place, into
    another with the value they left at (a carrying pair of vouchers)."""
    from posting.service import StockLine, Voucher, post

    out = post(
        Voucher(b["company"], b["branch"], day, "bill_of_entry_out", n, f"BOE-{n}"),
        stock=[StockLine(b["tea"], b["store"], -D(qty))],
    )
    post(
        Voucher(b["company"], b["branch"], day, "bill_of_entry", n, f"BOE-{n}"),
        stock=[StockLine(b["tea"], b[to], D(qty), value=-out.stock_values[0])],
    )


def test_a_bills_difference_follows_moved_and_used_goods(books):  # noqa: F811
    from posting import recost
    from posting.models import CostFollow
    from posting.service import GLLine, Voucher, post

    b = books
    with use_tenant(b["tenant"]), tenant_atomic():
        receive(b, 1, "100", "100", D1)  # 10,000
        _moved(b, 7, "30", D2, "bin")  # 30 kg moved to bin A-02
        issue(b, 2, "20", D3)  # 20 kg used
        effect = recost.Effect()
        lots = recost.receipt_lots("test_receipt", 1, b["tea"].pk)
        held = recost.spread(lots, D("700"), effect)
        assert held == D("560.00")  # 50 here + 30 moved, at 7 a kg
        supplier = accounts.system_ledger(b["company"], accounts.GRNI)
        post(
            Voucher(b["company"], b["branch"], D4, "test_bill", 1, "B-1"),
            gl=[*effect.lines(), GLLine(supplier, credit=D("700"))],
            revalue=effect.revalue,
        )
        recost.finish("test_bill", 1, effect)
        ppd = accounts.system_ledger(b["company"], accounts.PRICE_DIFFERENCE)
        assert gl_balance(ppd) == D("140.00")  # the 20 kg used (a test issue's ledger)
        left = {
            lot.move.voucher_type: (lot.qty_left, lot.value_left)
            for lot in StockLot.objects.filter(item=b["tea"]).select_related("move")
        }
        assert left == {
            "test_receipt": (D("50"), D("5350.00")),  # 50 at 107
            "bill_of_entry": (D("30"), D("3210.00")),  # moved, and revalued too
        }
        books_agree(b)
        assert CostFollow.objects.filter(voucher_type="test_bill").count() == 3
        cancel("test_bill", 1)
        assert gl_balance(ppd) == D("0.00")
        books_agree(b)
