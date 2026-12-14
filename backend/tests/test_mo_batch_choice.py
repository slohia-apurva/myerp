"""Choosing batches and bags on a draft Manufacturing Order (Sidharth,
2026-12-14, preview 11b): what is chosen is held from Save, other orders
cannot take it, and Submit keeps it instead of picking by the rule."""

import pytest

from tests.test_boms import bom, line
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_material_issues import bags
from tests.test_sales_orders import TODAY, call, owner, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def body(w, qty="10", picks=None, submit=False):
    import datetime

    out = {
        "branch": w["branch"],
        "order_date": TODAY.isoformat(),
        "item": w["tea"],
        "qty": qty,
        "unit": w["case"],
        "start_date": TODAY.isoformat(),
        "due_date": (TODAY + datetime.timedelta(days=3)).isoformat(),
        "submit": submit,
    }
    if picks is not None:
        out["picks"] = picks
    return out


def take(pk, qty, w):
    return {"location": w["bin"], "batch": pk.batch_id, "package": pk.pk, "qty": qty}


def test_draft_holds_chosen_batches_and_submit_keeps_them(owner, books):  # noqa: F811
    w = books
    call(owner, "post", "boms/", bom(w, "tea", [line(w["loose"], "2.4", w["kg"])]))
    a1, a2, a3 = bags(w, w["loose"], w["bin"], "A1", 3)  # older batch: the rule's first
    b1, b2, b3 = bags(w, w["loose"], w["bin"], "B2", 3)
    url = f"companies/{w['company']}/manufacturing-orders/"
    see = f"{url}batches/?item={w['loose']}&unit={w['kg']}&branch={w['branch']}"
    free = call(owner, "get", see).json()
    assert len(free["spots"]) == 6 and free["held"] == [] and free["factor"] == "1"
    # 24 kg: B2 in full is 30, more than the order needs.
    over = call(owner, "post", url, body(w, picks=[{"item": w["loose"], "rows": [
        take(b1, "10", w), take(b2, "10", w), take(b3, "10", w)]}]))  # fmt: skip
    assert over.status_code == 400 and "more than" in str(over.json()["picks"])
    chosen = [take(b1, "10", w), take(b2, "10", w), take(b3, "4", w)]
    made = call(owner, "post", url, body(w, picks=[{"item": w["loose"], "rows": chosen}]))
    assert made.status_code == 201, made.json()
    mo = made.json()
    assert mo["status"] == "draft"
    got = [(p["package_number"], p["qty"]) for p in mo["lines"][0]["picks"]]
    assert got == [(b1.number, "10"), (b2.number, "10"), (b3.number, "4")]
    assert mo["lines"][0]["pick_short"] == "0"
    # Another order no longer sees those bags, and is told who holds them.
    other = call(owner, "get", see).json()
    assert {s["package_number"] for s in other["spots"]} == {a1.number, a2.number, a3.number}
    assert [h["held_for"].startswith("Draft order") for h in other["held"]] == [True]
    assert other["held"][0]["qty"] == "24"
    # Saving the draft without picks keeps them; a smaller order trims them.
    smaller = call(owner, "patch", f"manufacturing-orders/{mo['id']}/", body(w, qty="5"))
    assert smaller.status_code == 200, smaller.json()
    got = [(p["package_number"], p["qty"]) for p in smaller.json()["lines"][0]["picks"]]
    assert got == [(b1.number, "10"), (b2.number, "2")]
    # Submit keeps the choice instead of the rule's older batch A1.
    done = call(owner, "post", f"manufacturing-orders/{mo['id']}/submit/").json()
    assert done["status"] == "not_started"
    got = [(p["package_number"], p["qty"]) for p in done["lines"][0]["picks"]]
    assert got == [(b1.number, "10"), (b2.number, "2")]
    # A draft with nothing chosen holds no bags; on Submit the rule picks.
    plain = call(owner, "post", url, body(w, qty="1")).json()
    assert plain["lines"][0]["picks"] == []
    ruled = call(owner, "post", f"manufacturing-orders/{plain['id']}/submit/").json()
    assert [p["package_number"] for p in ruled["lines"][0]["picks"]] == [a1.number]
