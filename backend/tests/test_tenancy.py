"""Design rule 16: a tenant can only ever reach its own database."""

import pytest
from django.core.exceptions import ValidationError
from django.db import connections

from core.models import Company
from core.tasks import count_companies
from tenancy.context import NoTenantSelected, use_tenant
from tenancy.middleware import tenant_slug_from_host
from tenancy.models import Tenant
from tenancy.provisioning import create_tenant
from tenancy.router import PLATFORM_ALIAS

pytestmark = pytest.mark.django_db(databases="__all__")


def table_names(alias: str) -> set[str]:
    with connections[alias].cursor() as cursor:
        return set(connections[alias].introspection.table_names(cursor))


@pytest.mark.parametrize(
    ("host", "slug"),
    [
        ("apurvam.myerp.in", "apurvam"),
        ("Apurvam.MyERP.in:443", "apurvam"),
        ("myerp.in", None),
        ("a.b.myerp.in", None),
        ("apurvam.example.com", None),
    ],
)
def test_tenant_slug_from_host(host, slug):
    assert tenant_slug_from_host(host, "myerp.in") == slug


def test_health_needs_no_tenant(client, tenants):
    response = client.get("/api/health/", HTTP_HOST="localhost")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_each_subdomain_sees_only_its_own_companies(logged_in):
    alpha = logged_in("alpha").get("/api/whoami/", HTTP_HOST="alpha.localhost").json()
    beta = logged_in("beta").get("/api/whoami/", HTTP_HOST="beta.localhost").json()
    assert alpha == {"tenant": "alpha", "name": "Alpha Group", "companies": ["Alpha Foods LLP"]}
    assert beta == {"tenant": "beta", "name": "Beta Group", "companies": ["Beta Traders Ltd"]}


@pytest.mark.parametrize("host", ["nobody.localhost", "localhost"])
def test_unknown_tenant_gets_404(client, tenants, host):
    response = client.get("/api/whoami/", HTTP_HOST=host)
    assert response.status_code == 404


def test_fallback_tenant_serves_hosts_without_subdomain(logged_in, settings):
    settings.MYERP_FALLBACK_TENANT = "alpha"
    bare = logged_in("alpha").get("/api/whoami/", HTTP_HOST="localhost")
    assert bare.status_code == 200
    assert bare.json()["tenant"] == "alpha"
    # A named subdomain is never redirected to the fallback tenant.
    beta = logged_in("beta")
    assert beta.get("/api/whoami/", HTTP_HOST="nobody.localhost").status_code == 404
    assert beta.get("/api/whoami/", HTTP_HOST="beta.localhost").json()["tenant"] == "beta"


def test_another_group_is_chosen_on_an_address_without_subdomain(logged_in, settings):
    """Staging has no domain yet: /api/group/<slug>/ opens another group on the
    same address (Sidharth, 2026-12-03, the migration trial group), at
    /g/<slug>/ so each tab keeps its own group (Sidharth, 2026-12-26)."""
    settings.MYERP_FALLBACK_TENANT = "alpha"
    client = logged_in("beta")
    assert client.get("/api/group/nobody/", HTTP_HOST="localhost").status_code == 404
    went = client.get("/api/group/beta/", HTTP_HOST="localhost")
    assert went.status_code == 302 and went["Location"] == "/g/beta/"
    assert went.cookies["myerp_group"]["max-age"] == 0  # the old shared choice is cleared
    assert client.get("/g/nobody/api/whoami/", HTTP_HOST="localhost").status_code == 404
    assert client.get("/g/beta", HTTP_HOST="localhost")["Location"] == "/g/beta/"
    # A subdomain still decides for itself.
    other = logged_in("alpha")
    assert other.get("/api/whoami/", HTTP_HOST="alpha.localhost").json()["tenant"] == "alpha"
    back = client.get("/api/group/default/", HTTP_HOST="localhost")
    assert back["Location"] == "/"
    assert client.get("/g/beta/api/health/", HTTP_HOST="localhost").status_code == 200


def test_two_groups_stay_apart_in_two_tabs(logged_in, settings):
    """Both groups open side by side on one address: each has its own address
    and its own sign-in cookie, so neither tab follows the other."""
    from django.test import Client

    settings.MYERP_FALLBACK_TENANT = "alpha"
    browser = Client()  # one browser, so one cookie jar for every tab
    for slug in ("alpha", "beta"):
        browser.cookies[f"sessionid_{slug}"] = logged_in(slug).cookies["sessionid"].value
    for slug in ("alpha", "beta"):
        assert browser.get(f"/g/{slug}/api/whoami/", HTTP_HOST="localhost").json()["tenant"] == slug
    # The address's own group has a sign-in of its own (none here).
    assert browser.get("/api/whoami/", HTTP_HOST="localhost").status_code in (401, 403)
    # Signing out of one group leaves the other signed in.
    out = browser.post("/g/alpha/api/auth/logout/", HTTP_HOST="localhost")
    assert "sessionid" not in out.cookies and "sessionid_alpha" in out.cookies
    assert browser.get("/g/alpha/api/whoami/", HTTP_HOST="localhost").status_code in (401, 403)
    assert browser.get("/g/beta/api/whoami/", HTTP_HOST="localhost").json()["tenant"] == "beta"


def test_suspended_tenant_is_refused_with_a_plain_message(client, alpha):
    Tenant.objects.filter(pk=alpha.pk).update(status=Tenant.Status.SUSPENDED)
    response = client.get("/api/whoami/", HTTP_HOST="alpha.localhost")
    assert response.status_code == 403
    assert "suspended" in response.json()["detail"]


def test_tenant_data_without_a_tenant_raises(tenants):
    with pytest.raises(NoTenantSelected):
        Company.objects.count()


def test_tenant_a_cannot_reach_tenant_b_rows(alpha, beta):
    with use_tenant(alpha):
        assert not Company.objects.filter(name="Beta Traders Ltd").exists()
        Company.objects.create(name="Only In Alpha")
    with use_tenant(beta):
        assert not Company.objects.filter(name="Only In Alpha").exists()


def test_each_tenant_uses_its_own_database(alpha, beta):
    assert connections[alpha.db_alias].settings_dict["NAME"] == alpha.db_name
    assert connections[beta.db_alias].settings_dict["NAME"] == beta.db_name
    assert alpha.db_name != beta.db_name


def test_platform_and_tenant_tables_never_mix(alpha):
    platform_tables = table_names(PLATFORM_ALIAS)
    tenant_tables = table_names(alpha.db_alias)
    assert "tenancy_tenant" in platform_tables
    assert "tenancy_tenant" not in tenant_tables
    assert {"core_company", "accounts_user", "django_session"} <= tenant_tables
    assert not {"core_company", "accounts_user", "django_session"} & platform_tables


def test_background_task_runs_inside_named_tenant(alpha, beta):
    with use_tenant(beta):
        Company.objects.create(name="Second Beta Company")
    assert count_companies("alpha") == 1
    assert count_companies("beta") == 2


@pytest.mark.parametrize("bad_slug", ["A", "ab", "-abc", "has space", "x" * 41])
def test_create_tenant_rejects_bad_slugs(bad_slug):
    with pytest.raises(ValidationError):
        create_tenant(bad_slug, "Bad")


def test_tenant_atomic_opens_the_transaction_on_the_tenant_database(alpha):
    from tenancy.context import tenant_atomic

    with use_tenant(alpha):
        alias = alpha.db_alias
        depth = len(connections[alias].savepoint_ids)
        with tenant_atomic():
            # One savepoint deeper on the tenant database, not on the platform one.
            assert len(connections[alias].savepoint_ids) == depth + 1
            assert Company.objects.select_for_update().filter(name="Alpha Foods LLP").exists()


def test_tenant_atomic_needs_a_tenant(tenants):
    from tenancy.context import tenant_atomic

    with pytest.raises(NoTenantSelected), tenant_atomic():
        pass


def test_session_names_the_group(logged_in):
    """The top bar shows owners which group of companies is open, since an
    owner can open several groups at one address."""
    alpha = logged_in("alpha").get("/api/auth/session/", HTTP_HOST="alpha.localhost").json()
    beta = logged_in("beta").get("/api/auth/session/", HTTP_HOST="beta.localhost").json()
    assert alpha["group"]["slug"] == "alpha"
    assert beta["group"]["slug"] == "beta"


def test_tenant_connections_close_after_each_request(alpha):
    """Kept tenant connections filled staging's slots with two groups open."""
    from tenancy.db import tenant_database_settings

    assert tenant_database_settings(alpha)["CONN_MAX_AGE"] == 0
