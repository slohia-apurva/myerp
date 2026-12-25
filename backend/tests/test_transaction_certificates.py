# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Transaction Certificates for certified (organic) goods bought (Sidharth,
2026-12-24, previews mockups/transaction-certificates/1-2): one certificate
covers many bills and batches, shows on the batch, and bills of items that need
one wait in "Bills Waiting for TC" until it is entered. Nothing is posted."""

import pytest

from core.models import Batch, Certification, CertificationBody, Item
from posting.models import GLEntry, StockMove
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401
from tests.test_purchase_returns import _bill

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def organic(received, buyer, alpha):
    """The tea is ticked NPOP Organic on the item master and billed."""
    with use_tenant(alpha):
        npop = Certification.objects.get(name="NPOP Organic")
        Item.objects.get(pk=received["tea"]).certifications.add(npop)
        body = CertificationBody.objects.create(name="OneCert International Pvt Ltd")
        other = CertificationBody.objects.create(name="Control Union")
    inv = _bill(buyer, received)
    return {
        **received,
        "invoice": inv["id"],
        "supplier": inv["supplier"],
        "npop": npop.pk,
        "body": body.pk,
        "other_body": other.pk,
    }


def _url(g):
    return f"companies/{g['company']}/transaction-certificates/"


def _lines(client, g):
    got = call(client, "get", f"{_url(g)}lines/?standard={g['npop']}&invoices={g['invoice']}")
    assert got.status_code == 200, got.json()
    return got.json()["lines"]


def _body(g, lines, **more):
    return {
        "number": "TC/NPOP/OCI/26-27/04127",
        "tc_date": TODAY.isoformat(),
        "supplier": g["supplier"],
        "standard": g["npop"],
        "body": g["body"],
        "invoices": [g["invoice"]],
        "lines": [
            {"invoice_line": ln["invoice_line"], "batch": ln["batch"], "qty": ln["qty"]}
            for ln in lines
        ],
        **more,
    }


def test_organic_certifications_were_ticked_to_need_a_certificate(alpha):
    with use_tenant(alpha):
        needs = set(Certification.objects.filter(needs_tc=True).values_list("name", flat=True))
    assert needs == {"NPOP Organic", "EU Organic", "NOP Organic"}


def test_only_the_certified_items_batches_are_offered_and_the_bill_waits(buyer, organic):
    lines = _lines(buyer, organic)
    # The tea is ticked NPOP Organic; the box is not.
    assert {ln["item"] for ln in lines} == {organic["tea"]}
    assert [ln["batch_number"] for ln in lines] == ["DTT-26-118"]
    waiting = call(buyer, "get", f"{_url(organic)}waiting/").json()
    assert [r["id"] for r in waiting["results"]] == [organic["invoice"]]
    row = waiting["results"][0]
    assert row["certifications"] == ["NPOP Organic"]
    assert [b["number"] for b in row["batches"]] == ["DTT-26-118"]
    bills = call(
        buyer,
        "get",
        f"{_url(organic)}bills/?supplier={organic['supplier']}&standard={organic['npop']}",
    ).json()
    assert [b["id"] for b in bills] == [organic["invoice"]] and bills[0]["waiting"]


def test_a_certificate_covers_the_batch_shows_on_it_and_posts_nothing(buyer, organic, alpha):
    with use_tenant(alpha):
        gl, moves = GLEntry.objects.count(), StockMove.objects.count()
    lines = _lines(buyer, organic)
    done = call(buyer, "post", _url(organic), _body(organic, lines))
    assert done.status_code == 201, done.json()
    tc = done.json()
    assert tc["body_name"] == "OneCert International Pvt Ltd"
    assert tc["bills"][0]["id"] == organic["invoice"]
    assert tc["lines"][0]["batch_number"] == "DTT-26-118"
    with use_tenant(alpha):
        assert (GLEntry.objects.count(), StockMove.objects.count()) == (gl, moves)
        batch = Batch.objects.get(item_id=organic["tea"], number="DTT-26-118")
    shown = call(buyer, "get", f"batches/{batch.pk}/transaction-certificates/").json()
    assert [s["number"] for s in shown] == ["TC/NPOP/OCI/26-27/04127"]
    # Covered: the bill no longer waits.
    waiting = call(buyer, "get", f"{_url(organic)}waiting/").json()
    assert waiting["results"] == []
    listed = call(buyer, "get", f"{_url(organic)}?batches=DTT-26").json()
    assert [r["id"] for r in listed["results"]] == [tc["id"]]


def test_the_bills_connections_show_the_certificate(buyer, organic):
    lines = _lines(buyer, organic)
    call(buyer, "post", _url(organic), _body(organic, lines))
    conn = call(
        buyer,
        "get",
        f"companies/{organic['company']}/connections/purchase_invoice/{organic['invoice']}/",
    )
    assert conn.status_code == 200, conn.json()
    assert "TC/NPOP/OCI/26-27/04127" in str(conn.json())


def test_one_supplier_may_use_another_body_and_it_can_be_changed_later(buyer, organic):
    lines = _lines(buyer, organic)
    tc = call(buyer, "post", _url(organic), _body(organic, lines)).json()
    changed = call(
        buyer,
        "patch",
        f"transaction-certificates/{tc['id']}/",
        _body(organic, lines, body=organic["other_body"], number="TC/NPOP/CU/9912"),
    )
    assert changed.status_code == 200, changed.json()
    assert changed.json()["body_name"] == "Control Union"
    assert changed.json()["number"] == "TC/NPOP/CU/9912"
    gone = call(buyer, "delete", f"transaction-certificates/{tc['id']}/")
    assert gone.status_code == 204


def test_more_than_billed_and_the_same_number_twice_are_refused(buyer, organic):
    lines = _lines(buyer, organic)
    too_much = [{**lines[0], "qty": str(float(lines[0]["billed_qty"]) + 1)}]
    done = call(buyer, "post", _url(organic), _body(organic, too_much))
    assert done.status_code == 400 and "only" in done.json()["lines"][0]
    less = [{**lines[0], "qty": "100"}]
    assert call(buyer, "post", _url(organic), _body(organic, less)).status_code == 201
    again = call(
        buyer, "post", _url(organic), _body(organic, less, number="tc/npop/oci/26-27/04127")
    )
    assert again.status_code == 400
    assert again.json()["existing"]["kind"] == "transaction_certificate"


def test_a_standard_without_the_tick_and_bills_without_its_items_are_refused(buyer, organic, alpha):
    with use_tenant(alpha):
        fair = Certification.objects.get(name="Fairtrade")
    lines = _lines(buyer, organic)
    done = call(buyer, "post", _url(organic), _body(organic, lines, standard=fair.pk))
    assert done.status_code == 400
    assert "Needs Transaction Certificate" in done.json()["standard"][0]
    with use_tenant(alpha):
        fair.needs_tc = True
        fair.save()
    done = call(buyer, "post", _url(organic), _body(organic, lines, standard=fair.pk))
    assert done.status_code == 400 and "no item ticked Fairtrade" in done.json()["invoices"][0]


def test_certification_bodies_are_a_name_list_without_duplicates(owner):
    made = call(owner, "post", "certification-bodies/", {"name": "  Lacon  Quality "})
    assert made.status_code == 201, made.json()
    assert made.json()["name"] == "Lacon Quality"
    again = call(owner, "post", "certification-bodies/", {"name": "lacon quality"})
    assert again.status_code == 400


def test_batch_trace_shows_the_certificate_of_a_bought_batch(buyer, owner, organic):
    lines = _lines(buyer, organic)
    assert call(buyer, "post", _url(organic), _body(organic, lines)).status_code == 201
    batch = lines[0]["batch"]
    t = call(owner, "get", f"batches/{batch}/trace/").json()
    assert t["needs_tc"] is True
    assert [(c["number"], c["standard_name"], c["body_name"]) for c in t["certificates"]] == [
        ("TC/NPOP/OCI/26-27/04127", "NPOP Organic", "OneCert International Pvt Ltd")
    ]
    assert t["made_from"]["materials"] == []
