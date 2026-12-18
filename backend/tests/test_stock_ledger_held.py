"""Stock Ledger "Show Held Stock" (Sidharth, 2026-12-18, preview
mockups/stock-ledger/1-stock-ledger-held-stock-preview.png): under Closing, the
pick lists still holding the item, each with its status, and what is free."""

import datetime

import pytest

from tests.test_pick_lists import picked, receive, submit
from tests.test_sales_orders import TODAY, call, owner, seller, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def ledger(client, w, **more):
    q = "&".join(f"{k}={v}" for k, v in {"item": w["tea"], **more}.items())
    out = call(client, "get", f"companies/{w['company']}/stock-ledger/?{q}")
    assert out.status_code == 200, out.json()
    return out.json()


def test_held_stock_shows_under_closing_only_when_asked(seller, owner, world):  # noqa: F811
    later = TODAY + datetime.timedelta(days=200)
    receive(world, world["bin"], "800", "A-LATE", later)
    so = submit(seller, world, area=False)  # 25 cartons = 600 packets
    pl = picked(seller, so)

    plain = ledger(owner, world)
    assert plain["held"] is None and plain["held_live"] is True
    assert plain["closing_qty"] == "800.000000"

    shown = ledger(owner, world, held=1)
    [h] = shown["held"]
    assert h["entry"]["number"] == pl["number"] and h["entry"]["page"] == "pick-lists"
    assert (h["status"], h["batch"], h["qty"]) == ("Open", "A-LATE", "600.000000")
    assert h["for_entry"]["number"] == so["number"] and h["party"]
    assert h["balance_qty"] == "200.000000"
    assert (shown["held_qty"], shown["free_qty"]) == ("600.000000", "200.000000")

    # It follows the Bin filter: another bin holds nothing.
    other = ledger(owner, world, held=1, location=world["store"])
    assert other["held"] == [] and other["free_qty"] == other["closing_qty"]

    # Holds are live: a ledger ending on a past day shows none.
    old = (TODAY - datetime.timedelta(days=1)).isoformat()
    past = ledger(owner, world, held=1, to=old)
    assert past["held_live"] is False and past["held"] is None

    # A cancelled list holds nothing.
    call(owner, "post", f"pick-lists/{pl['id']}/cancel/", {"reason": "Order on hold"})
    assert ledger(owner, world, held=1)["held"] == []
