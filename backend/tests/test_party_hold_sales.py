"""A customer On Hold till its details are verified: its sales orders stay drafts."""

import pytest
from django.utils import timezone

from core.models import Ledger, PartyVerification
from tenancy.context import use_tenant
from tests.test_sales_orders import call, order, owner, seller, url, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]
PV = PartyVerification


def test_a_sales_order_for_a_held_customer_stays_a_draft(seller, world, alpha):  # noqa: F811
    with use_tenant(alpha):
        party = Ledger.objects.get(pk=world["local"]).party
        PV.objects.create(party=party, token="s" * 32, status=PV.ON_HOLD, held_at=timezone.now())
    refused = call(seller, "post", url(world), order(world, submit=True))
    assert refused.status_code == 400
    assert "This sales order can be saved as a draft" in refused.json()["on_hold"][0]
    setup = call(seller, "get", f"companies/{world['company']}/sales-orders/setup/").json()
    held = [c["name"] for c in setup["customers"] if c["on_hold"]]
    assert held == [party.name]
