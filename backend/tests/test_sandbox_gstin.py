"""GSTIN lookup through Sandbox (Sidharth, 2026-12-02, previews
mockups/gstin-lookup/1-2): the main place and every additional place of
business, each call counted; gstinapi.in until the Sandbox keys are set."""

import pytest
from django.core.cache import cache

from core import gst_portal, gstinapi, sandbox_gstin
from core.gstin_lookup import LookupFailed
from core.models import GstApiCall
from tenancy.context import use_tenant
from tests.test_gst_portal import FakeGsp, Reply, ok
from tests.test_gstin_lookup import accountant, gstin, lookup  # noqa: F401

pytestmark = pytest.mark.django_db(databases="__all__")

FOUND = {
    "data": {
        "gstin": "",
        "lgnm": "FRESH MART RETAIL PRIVATE LIMITED",
        "tradeNam": "Fresh Mart",
        "sts": "Active",
        "dty": "Regular",
        "pradr": {
            "addr": {
                "bno": "Plot 5",
                "st": "MIDC Bhosari",
                "loc": "Bhosari",
                "dst": "Pune",
                "city": "",
                "stcd": "Maharashtra",
                "pncd": "411026",
            },
            "ntr": "Office / Sale Office",
        },
        "adadr": [
            {
                "addr": {
                    "bno": "Gala 12",
                    "st": "Rahnal Village",
                    "loc": "Bhiwandi",
                    "dst": "Thane",
                    "pncd": "421302",
                },
                "ntr": "Warehouse / Depot, Office / Sale Office",
            },
            {
                "addr": {
                    "bno": "Shop 3",
                    "st": "Linking Road",
                    "loc": "Bandra West",
                    "dst": "Mumbai",
                    "city": "Mumbai",
                    "pncd": "400050",
                },
                "ntr": "Retail Business",
            },
        ],
    },
    "status_cd": "1",
}


@pytest.fixture
def gsp(monkeypatch):
    cache.clear()
    fake = FakeGsp()
    fake.routes[("POST", "/gst/compliance/public/gstin/search")] = ok(FOUND)
    monkeypatch.setattr(gst_portal, "requests", fake)
    monkeypatch.setenv("SANDBOX_API_KEY", "key_test_1")
    monkeypatch.setenv("SANDBOX_API_SECRET", "secret_test_1")
    return fake


def test_fetch_gives_every_place_of_business_and_is_counted(accountant, gsp, alpha):  # noqa: F811
    reply = lookup(accountant, gstin())
    assert reply.status_code == 200, reply.json()
    body = reply.json()
    assert (body["legal_name"], body["trade_name"], body["status"]) == (
        "FRESH MART RETAIL PRIVATE LIMITED",
        "Fresh Mart",
        "Active",
    )
    assert (
        body["address"] == "Plot 5, MIDC Bhosari"
    )  # "Bhosari" not repeated; the city has its own field
    assert (body["pincode"], body["city"], body["state_code"]) == ("411026", "Pune", "27")
    assert [(p["label"], p["pincode"]) for p in body["places"]] == [
        ("Thane (Warehouse / Depot)", "421302"),
        ("Mumbai (Retail Business)", "400050"),
    ]
    assert body["places"][1]["address"] == "Shop 3, Linking Road, Bandra West"
    sent = [s for s in gsp.sent if s[1].endswith("/gstin/search")]
    assert sent[0][2]["json"] == {"gstin": gstin()}
    assert sent[0][1].startswith(gst_portal.TEST_URL)  # a test key goes to the test server
    with use_tenant(alpha):
        calls = list(GstApiCall.objects.filter(kind="gstin_lookup"))
    assert [(c.gstin, c.ok) for c in calls] == [(gstin(), True)]


def test_a_gstin_the_portal_does_not_know(accountant, gsp):  # noqa: F811
    gsp.routes[("POST", "/gst/compliance/public/gstin/search")] = ok(
        {"status_cd": "0", "error": {"error_cd": "SWEB_9035", "message": "Invalid GSTIN / UID"}}
    )
    reply = lookup(accountant, gstin())
    assert reply.status_code == 400
    assert "no registration" in str(reply.json())


def test_sandbox_down_says_so(accountant, gsp):  # noqa: F811
    gsp.routes[("POST", "/gst/compliance/public/gstin/search")] = Reply({}, status=500)
    reply = lookup(accountant, gstin())
    assert reply.status_code == 502


def test_owner_console_lookup_runs_outside_a_tenant(gsp):
    """Add Customer looks a GSTIN up with no tenant open: nothing is counted."""
    found = sandbox_gstin.lookup(gstin())
    assert found["legal_name"] == "FRESH MART RETAIL PRIVATE LIMITED"
    assert len(found["places"]) == 2


def test_gstinapi_until_the_sandbox_keys_are_set(monkeypatch):
    monkeypatch.delenv("SANDBOX_API_KEY", raising=False)
    monkeypatch.setattr(gstinapi, "lookup", lambda number: {"legal_name": "OLD WAY"})
    assert sandbox_gstin.lookup(gstin()) == {"legal_name": "OLD WAY"}
    monkeypatch.setenv("SANDBOX_API_KEY", "key_test_1")
    monkeypatch.setenv("SANDBOX_API_SECRET", "secret_test_1")
    monkeypatch.setattr(
        gst_portal,
        "search_gstin",
        lambda number: (_ for _ in ()).throw(
            gst_portal.PortalError("The GST portal is not answering.")
        ),
    )
    with pytest.raises(LookupFailed):
        sandbox_gstin.lookup(gstin())


def test_a_refused_gsp_sign_in_keeps_sandbox_reason(accountant, gsp, alpha):  # noqa: F811
    """Staging 2026-12-02: "connection is refused" with nothing in the call log
    to say why. Sandbox's reason is kept now (never the key)."""
    gsp.routes[("POST", "/authenticate")] = Reply(
        {"code": 403, "message": "Invalid API key or secret"}, status=403
    )
    reply = lookup(accountant, gstin())
    assert reply.status_code == 503
    with use_tenant(alpha):
        sign_in = GstApiCall.objects.get(kind="gsp_sign_in")
    assert (sign_in.ok, sign_in.message) == (False, "403 Invalid API key or secret")
    assert "key_test_1" not in sign_in.message


def test_lookup_needs_no_einvoice_switch(accountant, gsp, monkeypatch):  # noqa: F811
    monkeypatch.delenv("MYERP_EINVOICE_API", raising=False)
    reply = lookup(accountant, gstin())
    assert reply.status_code == 200 and reply.json()["legal_name"]
