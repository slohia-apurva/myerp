# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Batch Trace shows Transaction Certificates (Sidharth, 2026-12-24, preview
mockups/transaction-certificates/2): a bought batch shows the certificates that
cover it, and a batch we made shows the batches it was made from (issued to its
Manufacturing Order less what came back), each with its certificate, or
"TC pending" when a certified material has none yet."""

from decimal import Decimal

import pytest

from core.models import Batch, Certification, Item
from manufacturing.models import MaterialIssue
from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401  (fixture)
from tests.test_material_issues import give_back
from tests.test_production_entries import produce, setup_order
from tests.test_sales_orders import TODAY, call, owner, world  # noqa: F401  (fixtures)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


def _sent(client, mo):
    lines = call(client, "get", f"manufacturing-orders/{mo['id']}/").json()["lines"]
    return [b for ln in lines for b in ln.get("sent_batches", [])]


def test_a_made_batch_shows_its_materials_and_their_certificates(owner, books, monkeypatch):
    w = books
    mo, (_p1, _p2, p3) = setup_order(owner, w)  # 30 kg of leaf batch L1 issued
    back = {"item": w["loose"], "location": w["bin"], "batch": p3.batch_id, "package": p3.pk}
    assert give_back(owner, w, mo, [{**back, "qty": "4"}]).status_code == 201
    day1 = produce(owner, w, mo, 5, "B-14")
    assert day1.status_code == 201, day1.json()
    with use_tenant(w["tenant"]):
        made = Batch.objects.get(item_id=w["tea"], number="B-14").pk
        Item.objects.get(pk=w["loose"]).certifications.add(
            Certification.objects.get(name="NPOP Organic")
        )

    # The Operator Copy shows the batch sent to the floor with "TC pending".
    sent = _sent(owner, mo)
    assert [(b["batch_number"], b["qty"], b["tc"]) for b in sent] == [("L1", "26", "TC pending")]

    t = call(owner, "get", f"batches/{made}/trace/").json()
    m = t["made_from"]
    assert [o["number"] for o in m["orders"]] == [mo["number"]]
    assert [(r["batch_number"], r["qty"], r["level"]) for r in m["materials"]] == [
        ("L1", "26", 1)
    ]  # 30 issued, 4 back
    assert m["materials"][0]["needs_tc"] is True and m["tc_pending"] == 1
    # The Production Entry names its order in "Where It Came From".
    came = [r for r in t["came_from"] if r["entry"]["type"] == "production_entry"]
    assert came and came[0]["orders"][0]["number"] == mo["number"]

    # Once the leaf batch has its certificate (entered against its bill; a
    # bought batch's own certificates are tested in test_transaction_certificates).
    import buying.certificates as certificates

    real = certificates.by_batch
    tc = {
        "id": 1, "company": w["company"], "number": "TC/NPOP/26-27/0991", "qty": "30",
        "tc_date": TODAY,
    }  # fmt: skip

    def by_batch(ids, companies):
        got = real(ids, companies)
        if p3.batch_id in ids:
            got[p3.batch_id] = [tc]
        return got

    monkeypatch.setattr(certificates, "by_batch", by_batch)
    m = call(owner, "get", f"batches/{made}/trace/").json()["made_from"]
    assert m["tc_pending"] == 0
    assert [c["number"] for c in m["materials"][0]["certificates"]] == [tc["number"]]
    leaf = call(owner, "get", f"batches/{p3.batch_id}/trace/").json()
    assert leaf["needs_tc"] is True
    assert [c["number"] for c in leaf["certificates"]] == [tc["number"]]
    # The Operator Copy and the Material Issue Slip print the certificate under the batch.
    line = f"TC TC/NPOP/26-27/0991 dt {TODAY.strftime('%d-%m-%Y')}"
    assert [b["tc"] for b in _sent(owner, mo)] == [line]
    from buying.certificates import tc_lines

    with use_tenant(w["tenant"]):
        assert tc_lines([p3.batch_id]) == {p3.batch_id: line}
        slip = MaterialIssue.objects.filter(order_id=mo["id"]).first().pk
    assert call(owner, "get", f"material-issues/{slip}/pdf/").status_code == 200
    assert leaf["made_from"] == {"orders": [], "materials": [], "tc_pending": 0}
    assert Decimal(leaf["balance"]["in_stock"]) == Decimal("4")
