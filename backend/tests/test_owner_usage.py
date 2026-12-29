"""Owner Console usage (Sidharth, 2026-12-01, previews mockups/owner-console/2
and 3): each customer's entries, users, database size and GST calls, its page,
and Suspend / Reactivate with Activity."""

import pytest
from django.utils import timezone

from accounts.models import User
from core.models import GstApiCall
from tenancy.context import use_tenant
from tenancy.models import Tenant
from tests.conftest import console_client
from tests.test_purchase_orders import buyer, call, order, owner, world  # noqa: F401

pytestmark = pytest.mark.django_db(databases="__all__")

HOST = "alpha.localhost"


def _boss(settings):
    settings.MYERP_PLATFORM_ADMINS = "boss@x.in"
    return console_client("boss@x.in")


def test_customers_list_shows_usage_and_totals(alpha, beta, settings, buyer, world):  # noqa: F811
    url = f"companies/{world['company']}/purchase-orders/"
    call(buyer, "post", url, order(world, submit=True))
    call(buyer, "post", url, order(world))  # a draft is not counted
    with use_tenant(alpha):
        GstApiCall.objects.create(kind="make_einvoice", record="SI/1")
        User.objects.filter(email="buyer@x.in").update(last_login=timezone.now())
    boss = _boss(settings)
    listed = boss.get("/api/v1/central/customers/", HTTP_HOST=HOST).json()
    row = next(r for r in listed["results"] if r["slug"] == "alpha")
    u = row["usage"]
    assert u["entries_this_month"] == 1 and u["companies"] >= 1
    assert u["gst_calls_this_month"] == 1 and u["signed_in_this_month"] >= 1
    assert u["database_bytes"] > 0 and u["last_sign_in"]
    totals = listed["totals"]
    assert totals["customers"] >= 2 and totals["entries_this_month"] >= 1
    assert totals["database_bytes"] >= u["database_bytes"]
    # Column search on the server.
    found = boss.get("/api/v1/central/customers/?slug=alph", HTTP_HOST=HOST).json()
    assert [r["slug"] for r in found["results"]] == ["alpha"]


def test_customer_page_and_suspend_with_a_reason(alpha, settings, buyer, world):  # noqa: F811
    url = f"companies/{world['company']}/purchase-orders/"
    call(buyer, "post", url, order(world, submit=True))
    boss = _boss(settings)
    page = boss.get("/api/v1/central/tenants/alpha/", HTTP_HOST=HOST).json()
    assert page["slug"] == "alpha" and len(page["daily"]) == 14
    assert page["daily"][-1]["count"] == 1
    orders = next(g for g in page["entries_by_month"] if g["label"] == "Purchase Orders")
    assert orders["months"][-1] == 1
    assert any(c["entries_this_month"] == 1 for c in page["companies"])
    assert any(u["email"] == "buyer@x.in" for u in page["users"])
    assert [g["label"] for g in page["gst_by_month"]][0] == "Make e-invoice"

    patch = {"content_type": "application/json", "HTTP_HOST": HOST}
    refused = boss.patch("/api/v1/central/tenants/alpha/", {"status": "suspended"}, **patch)
    assert refused.status_code == 400 and "reason" in refused.json()
    done = boss.patch(
        "/api/v1/central/tenants/alpha/",
        {"status": "suspended", "reason": "Unpaid since October"},
        **patch,
    )
    assert done.json()["status"] == "Suspended"
    assert buyer.get("/api/auth/session/", HTTP_HOST=HOST).status_code == 403
    # Suspended customers leave the list unless asked for, and then sit in A to Z order.
    listed = boss.get("/api/v1/central/customers/", HTTP_HOST=HOST).json()
    assert "alpha" not in [r["slug"] for r in listed["results"]]
    listed = boss.get("/api/v1/central/customers/?inactive=1", HTTP_HOST=HOST).json()
    in_order = list(Tenant.objects.order_by("name", "pk").values_list("slug", flat=True))
    assert [r["slug"] for r in listed["results"]] == in_order[:25]

    boss.patch("/api/v1/central/tenants/alpha/", {"status": "active"}, **patch)
    boss.patch("/api/v1/central/tenants/alpha/", {"migration_tools": False}, **patch)
    events = boss.get("/api/v1/central/tenants/alpha/", HTTP_HOST=HOST).json()["events"]
    assert [(e["action"], e["by"]) for e in events][:3] == [
        ("Migration Tools turned off", "boss@x.in"),
        ("Reactivated", "boss@x.in"),
        ("Suspended", "boss@x.in"),
    ]
    assert events[2]["note"] == "Unpaid since October"
    assert Tenant.objects.get(slug="alpha").status == "active"


def test_only_the_software_owner_sees_usage(alpha, settings, owner):  # noqa: F811
    settings.MYERP_PLATFORM_ADMINS = "boss@x.in"
    assert owner.get("/api/v1/central/customers/", HTTP_HOST=HOST).status_code == 403
    assert owner.get("/api/v1/central/tenants/alpha/", HTTP_HOST=HOST).status_code == 403


def test_kyc_documents_are_kept_for_the_software_owner(alpha, settings, owner):  # noqa: F811
    """KYC documents (Sidharth, 2026-12-01): kept on MyERP's side, added, opened,
    marked checked and removed on the Owner Console, each in Activity."""
    from django.core.files.uploadedfile import SimpleUploadedFile

    boss = _boss(settings)
    url = "/api/v1/central/tenants/alpha/documents/"
    pdf = SimpleUploadedFile("gst-reg.pdf", b"%PDF-1.4 test", content_type="application/pdf")
    made = boss.post(url, {"kind": "gst_certificate", "file": pdf}, HTTP_HOST=HOST)
    assert made.status_code == 201, made.json()
    doc = made.json()
    assert (doc["kind_name"], doc["added_by"], doc["checked_at"]) == (
        "GST Registration Certificate",
        "boss@x.in",
        None,
    )
    bad = SimpleUploadedFile("run.exe", b"MZ", content_type="application/octet-stream")
    assert boss.post(url, {"kind": "other", "file": bad}, HTTP_HOST=HOST).status_code == 400
    odd = SimpleUploadedFile("a.pdf", b"%PDF", content_type="application/pdf")
    assert boss.post(url, {"kind": "selfie", "file": odd}, HTTP_HOST=HOST).status_code == 400

    opened = boss.get(f"{url}{doc['id']}/", HTTP_HOST=HOST)
    assert opened["Content-Type"] == "application/pdf" and opened.content == b"%PDF-1.4 test"
    checked = boss.patch(
        f"{url}{doc['id']}/", {"checked": True}, content_type="application/json", HTTP_HOST=HOST
    )
    assert checked.json()["checked_by"] == "boss@x.in"
    page = boss.get("/api/v1/central/tenants/alpha/", HTTP_HOST=HOST).json()
    assert [d["filename"] for d in page["documents"]] == ["gst-reg.pdf"]
    assert page["events"][0]["action"] == "KYC document checked"

    # A customer's own Owner never reaches them.
    assert owner.get(f"{url}{doc['id']}/", HTTP_HOST=HOST).status_code == 403
    assert boss.delete(f"{url}{doc['id']}/", HTTP_HOST=HOST).status_code == 204
    page = boss.get("/api/v1/central/tenants/alpha/", HTTP_HOST=HOST).json()
    assert page["documents"] == [] and page["events"][0]["action"] == "KYC document removed"
