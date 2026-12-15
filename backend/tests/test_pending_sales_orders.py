"""Reports › Sales › Pending Sales Orders and the Sales Order list's "Pending"
column (Sidharth, 2026-12-14, preview mockups/so-pending/2): one row per line
still to send, with what is next for it."""

import pytest

from tests.test_delivery_notes import LATER, body, books, new_note, picked_list  # noqa: F401
from tests.test_pick_lists import receive, submit
from tests.test_sales_orders import (  # noqa: F401  (fixtures)
    call,
    owner,
    seller,
    world,
)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    res = call(client, "get", f"companies/{w['company']}/pending-sales-orders/?{q}")
    assert res.status_code == 200, res.json()
    return res.json()


def test_pending_lines_and_their_state(seller, books):  # noqa: F811
    w = books
    # Short: the order waits for stock, with no pick list.
    waiting = submit(seller, w, cases="5", manual=False)
    got = report(seller, w)
    assert got["totals"]["orders"] == 1 and got["totals"]["waiting"] == 1
    row = got["results"][0]
    assert row["number"] == waiting["number"] and row["state_label"] == "Waiting for Stock"
    assert row["pending"] == "5" and row["value"] == "11400.00"

    # In stock: a second order is picked; it sends half on a note.
    receive(w, w["bin"], "300", "A-LATE", LATER)
    so, pl = picked_list(seller, w)
    rows = {r["number"]: r for r in report(seller, w)["results"]}
    assert rows[so["number"]]["state_label"] == "Picked"
    assert rows[so["number"]]["pick_number"] == pl["number"]
    note = new_note(seller, pl)
    less = body(note, reasons=[{"line": note["lines"][0]["id"], "reason": "Truck Full"}])
    less["bins"][0]["qty"] = "120"
    assert call(seller, "patch", f"delivery-notes/{note['id']}/", less).status_code == 200
    assert call(seller, "post", f"delivery-notes/{note['id']}/submit/", {}).status_code == 200

    part = report(seller, w, part="1")
    assert part["totals"]["part"] == 1 and len(part["results"]) == 1
    row = part["results"][0]
    assert (row["ordered"], row["delivered"], row["pending"]) == ("10", "5", "5")
    assert row["part"] is True
    # The rest stays on a picked list for the next note (#575).
    assert row["state_label"] == "Picked"
    assert report(seller, w, state="waiting")["totals"]["lines"] >= 1
    assert report(seller, w, number=so["number"][-3:])["totals"]["lines"] >= 1

    # The Sales Order list: the order's pending lines and value; the "pending" view.
    listed = call(
        seller, "get", f"companies/{w['company']}/sales-orders/?view=pending&page=1"
    ).json()
    found = {r["number"]: r for r in listed["results"]}
    assert found[so["number"]]["pending_lines"] == 1
    assert found[so["number"]]["pending_value"] == "11400.00"
    assert waiting["number"] in found


def test_pending_despatch_report(owner, seller, books, alpha):  # noqa: F811
    """Reports › Sales › Pending Despatch (Sidharth, 2026-12-15, preview
    mockups/pending-despatch/1): a picked pick list shows until its delivery note is
    submitted; a saved draft note is named; the Owner home counts it too; it can be
    mailed on a schedule."""
    import datetime

    from accounts.models import User
    from core import report_kinds
    from core.models import Company
    from tenancy.context import use_tenant

    w = books
    path = f"companies/{w['company']}/pending-despatch/"
    assert call(seller, "get", path).json()["totals"]["lists"] == 0
    receive(w, w["bin"], "300", "A-LATE", LATER)
    so, pl = picked_list(seller, w)
    got = call(seller, "get", path).json()
    assert got["totals"]["lists"] == 1 and got["totals"]["drafts"] == 0
    [row] = got["results"]
    assert (row["id"], row["order"], row["waiting"], row["draft"]) == (
        pl["id"],
        so["number"],
        0,
        None,
    )
    assert row["qty"] == "10" and row["value"] == "22800.00"
    assert call(seller, "get", f"{path}?number=nothing-like-this").json()["totals"]["lists"] == 0

    owner_home = call(owner, "get", f"companies/{w['company']}/owner-dashboard/").json()
    assert owner_home["attention"]["despatch"] == 1
    assert owner_home["departments"]["warehouse"]["despatch"] == 1

    with use_tenant(alpha):
        run = report_kinds.Run(
            User.objects.get(email="owner@x.in"),
            Company.objects.get(pk=w["company"]),
            {},
            None,
            datetime.date.today(),
        )
        built = report_kinds.get("pending-despatch").build(run)
    assert built.rows == 1 and built.sheets[0]["rows"][0][0] == pl["number"]

    # A draft note is named; once submitted, the list leaves the report.
    note = new_note(seller, pl)
    assert call(seller, "get", path).json()["results"][0]["draft"] == note["id"]
    assert call(seller, "patch", f"delivery-notes/{note['id']}/", body(note)).status_code == 200
    assert call(seller, "post", f"delivery-notes/{note['id']}/submit/", {}).status_code == 200
    assert call(seller, "get", path).json()["totals"]["lists"] == 0
