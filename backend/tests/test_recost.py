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
