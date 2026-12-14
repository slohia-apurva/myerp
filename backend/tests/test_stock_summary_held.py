"""Stock Summary "Held" and "Free" (Sidharth, 2026-12-14, preview
mockups/stock-summary/13-stock-summary-held-preview.png): stock picked for a
manufacturing order is shown as held, with who holds it, and only for today."""

import datetime

import pytest

from tests.test_boms import bom, line
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_material_issues import bags, make_order
from tests.test_sales_orders import TODAY, call, owner, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def test_summary_shows_stock_held_for_an_order(owner, books):  # noqa: F811
    w = books
    call(owner, "post", "boms/", bom(w, "tea", [line(w["loose"], "2.4", w["kg"])]))
    bags(w, w["loose"], w["bin"], "H1", 3)  # 30 kg
    url = f"companies/{w['company']}/stock-summary/"
    before = call(owner, "get", url).json()
    [tea] = [r for r in before["lines"] if r["item"] == w["loose"]]
    assert before["holds"] is True and (tea["held"], tea["free"]) == ("0", "30.000000")
    mo = make_order(owner, w)  # 24 kg picked on Submit
    now = call(owner, "get", url).json()
    [tea] = [r for r in now["lines"] if r["item"] == w["loose"]]
    assert (tea["held"], tea["free"]) == ("24.000000", "6.000000")
    [who] = tea["held_for"]
    assert (who["label"], who["page"], who["id"], who["bags"]) == (
        mo["number"], "manufacturing-orders", mo["id"], 3,
    )  # fmt: skip
    # On a past day holds are not shown.
    old = (TODAY - datetime.timedelta(days=1)).isoformat()
    past = call(owner, "get", f"{url}?as_on={old}").json()
    assert past["holds"] is False
    assert all(r["held_for"] == [] for r in past["lines"])
