"""A party On Hold till its details are verified: new orders, receipts, delivery
notes and invoices for it are saved as drafts but not submitted (Sidharth,
2026-12-03)."""

from types import SimpleNamespace

import pytest
from django.utils import timezone

from buying.models import PurchaseOrder
from core import holds
from core.models import Ledger, PartyVerification
from tenancy.context import use_tenant
from tests.test_purchase_orders import buyer, call, order, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]
PV = PartyVerification


def _hold(alpha, ledger_id):
    with use_tenant(alpha):
        party = Ledger.objects.get(pk=ledger_id).party
        PV.objects.create(party=party, token="t" * 32, status=PV.ON_HOLD, held_at=timezone.now())
        return party


def test_an_order_for_a_held_supplier_stays_a_draft(buyer, owner, world, alpha):  # noqa: F811
    party = _hold(alpha, world["local"])
    url = f"companies/{world['company']}/purchase-orders/"
    # Save And Submit: refused, but the draft is kept.
    refused = call(buyer, "post", url, order(world, submit=True))
    assert refused.status_code == 400
    body = refused.json()
    assert "Darjeeling Tea Traders is On Hold" in body["on_hold"][0]
    with use_tenant(alpha):
        assert PurchaseOrder.objects.get(pk=body["id"]).status == PurchaseOrder.DRAFT
    # Submit on the draft: refused too.
    again = call(buyer, "post", f"purchase-orders/{body['id']}/submit/", {})
    assert again.status_code == 400 and "on_hold" in again.json()
    # Another supplier is not held.
    other = call(buyer, "post", url, order(world, supplier="far", submit=True))
    assert other.status_code == 201, other.json()
    # The picker marks the held supplier; the form reads why.
    setup = call(buyer, "get", f"companies/{world['company']}/purchase-orders/setup/").json()
    marks = {s["name"]: s["on_hold"] for s in setup["suppliers"]}
    assert marks["Darjeeling Tea Traders"] and not marks["Assam Leaf Estates"]
    got = call(buyer, "get", f"companies/{world['company']}/party-hold/{world['local']}/").json()
    assert got["hold"]["party"] == party.pk and not got["is_owner"]
    free = call(buyer, "get", f"companies/{world['company']}/party-hold/{world['far']}/").json()
    assert free["hold"] is None
    # The Owner marks it verified: the draft submits.
    lifted = call(
        owner,
        "post",
        f"companies/{world['company']}/party-verification/{party.pk}/",
        {"kind": "note", "text": "Checked by phone", "mark": "verified"},
    )
    assert lifted.status_code == 200, lifted.json()
    done = call(buyer, "post", f"purchase-orders/{body['id']}/submit/", {})
    assert done.status_code == 200, done.json()


def test_every_held_entry_kind_names_its_party(world, alpha):  # noqa: F811
    _hold(alpha, world["local"])
    with use_tenant(alpha):
        ledger = Ledger.objects.get(pk=world["local"])
        for kind, (field, label) in holds.HELD.items():
            entry = SimpleNamespace(pk=7, **{field: ledger})
            refusal = holds.refusal(entry, kind)
            assert refusal["id"] == 7 and f"This {label} can be saved" in refusal["on_hold"][0]
        # Returns, notes and payments are not stopped.
        assert holds.refusal(SimpleNamespace(pk=7, supplier=ledger), "purchase_return") is None
