"""Export fields in the masters (Sidharth, 2026-12-17, mockups/export-docs/1): the
central ports list, an overseas customer's Export box, the customs agent and
forwarder ticks, the item's export description, the bank's AD code and
correspondent bank, the company's RoDTEP tick and the RCMC certificate."""

import pytest
from django.core.exceptions import ValidationError
from django.test import Client

from accounts.models import Role, User
from core.companies import create_company
from core.models import Certificate, Currency, Ledger
from tenancy.context import use_tenant
from tenancy.models import Port
from tests.test_central import _client

pytestmark = pytest.mark.django_db(databases="__all__")

HOST = "alpha.localhost"


@pytest.fixture
def owner(alpha):
    with use_tenant(alpha):
        user = User.objects.create_user("own@x.in", full_name="Sid")
        user.roles.set(Role.objects.filter(code="owner"))
        client = Client()
        client.force_login(user)
    return client


@pytest.fixture
def company(alpha):
    with use_tenant(alpha):
        Currency.objects.get_or_create(code="USD", defaults={"name": "US Dollar"})
        return create_company(name="Apurva Organics Ltd", state_code="19").pk


def call(client, method, path, data=None):
    kwargs = {"HTTP_HOST": HOST}
    if data is not None:
        kwargs.update(data=data, content_type="application/json")
    return getattr(client, method)(f"/api/v1/{path}", **kwargs)


def group_id(client, company, name):
    detail = call(client, "get", f"companies/{company}/").json()
    return next(g["id"] for g in detail["ledger_groups"] if g["name"] == name)


def customer(client, company, **party):
    data = {
        "name": "Hamburg Tea Imports GmbH",
        "group": group_id(client, company, "Sundry Debtors"),
        "party": {"gst_type": "overseas", "country": "Germany", **party},
    }
    return call(client, "post", f"companies/{company}/ledgers/", data)


def test_ports_are_seeded_and_searched(owner):
    assert Port.objects.get(code="INCCU1").name == "Kolkata Sea"
    assert Port.objects.get(code="DEHAM").country.name == "Germany"
    found = call(owner, "get", "ports/?q=hamburg").json()
    assert [p["code"] for p in found] == ["DEHAM"]
    assert found[0]["country"] == "Germany" and found[0]["kind_label"] == "Sea port"
    assert "INDEL4" in [p["code"] for p in call(owner, "get", "ports/?q=india air").json()]


def test_an_overseas_customers_export_box(owner, company):
    made = customer(
        owner,
        company,
        export_currency="USD",
        incoterm="CIF",
        incoterm_place="Hamburg",
        advance_percent="30",
        export_payment="dp",
        export_payment_days=60,
        port_of_discharge="deham",
        final_destination="Hamburg, Germany",
        addresses=[
            {
                "label": "Head Office",
                "address": "Speicherstadt 12",
                "city": "Hamburg",
                "pincode": "20457",
                "country": "Germany",
                "is_billing": True,
                "is_shipping": True,
            },
            {
                "label": "Elbe Customs Brokers GmbH",
                "address": "Bei St. Annen 2",
                "city": "Hamburg",
                "pincode": "20457",
                "country": "Germany",
                "is_notify": True,
            },
        ],
        bl_consignee="To Order of Deutsche Bank AG, Hamburg",
        buyer_bank="Deutsche Bank AG, Adolphsplatz 7, Hamburg",
        buyer_bank_swift="deutdehhxxx",
        shipping_marks="HTI / HAMBURG / PO {order} / C/No {cartons} / MADE IN INDIA",
        export_documents=["origin", "insurance"],
    )
    assert made.status_code == 201, made.json()
    p = made.json()["party"]
    assert (p["export_currency"], p["incoterm"], p["port_of_discharge"]) == ("USD", "CIF", "DEHAM")
    assert p["buyer_bank_swift"] == "DEUTDEHHXXX" and p["bl_originals"] == 3
    assert p["export_documents"] == ["origin", "insurance"]
    # The notify party is one of its addresses, ticked "Notify" (Sidharth 2026-12-23).
    assert [a["is_notify"] for a in p["addresses"]] == [False, True]
    # Days count only for D/A, a usance LC or open account.
    assert p["export_payment_days"] is None and p["advance_percent"] == "30.00"
    url = f"ledgers/{made.json()['id']}/"
    full = call(owner, "patch", url, {"party": {"export_payment": "advance"}}).json()
    assert full["party"]["advance_percent"] == "100.00"

    def refused(**party):
        return str(call(owner, "patch", url, {"party": party}).json())

    assert "not in the ports list" in refused(port_of_discharge="XXABC")
    assert "SWIFT" in refused(buyer_bank_swift="DEUT")
    assert "100% at most" in refused(advance_percent="120")
    assert "export_documents" in refused(export_documents=["visa"])
    two = [dict(a, is_notify=True) for a in p["addresses"]]
    assert "one default notify" in refused(addresses=two)


def test_customs_agents_and_forwarders_are_ticked_suppliers(owner, company):
    data = {
        "name": "Speedway Clearing Agency",
        "group": group_id(owner, company, "Sundry Creditors"),
        "party": {"gst_type": "unregistered", "customs_agent": True, "freight_forwarder": True},
    }
    made = call(owner, "post", f"companies/{company}/ledgers/", data)
    assert made.status_code == 201, made.json()
    assert made.json()["party"]["customs_agent"] and made.json()["party"]["freight_forwarder"]


def test_bank_ad_code_and_correspondent(owner, company, alpha):
    data = {
        "name": "HDFC Bank",
        "group": group_id(owner, company, "Bank Accounts"),
        "bank_name": "HDFC Bank Ltd",
        "account_number": "50200012345678",
        "ifsc": "HDFC0000123",
        "ad_code": "0510005",
        "correspondent_bank": "Citibank N.A. New York",
        "correspondent_swift": "citius33",
        "correspondent_account": "36317434",
    }
    made = call(owner, "post", f"companies/{company}/ledgers/", data)
    assert made.status_code == 201, made.json()
    got = made.json()
    assert (got["ad_code"], got["correspondent_swift"]) == ("0510005", "CITIUS33")
    with use_tenant(alpha):
        ledger = Ledger.objects.get(pk=got["id"])
        ledger.ad_code = "05100"
        with pytest.raises(ValidationError):
            ledger.full_clean()
        ledger.ad_code, ledger.correspondent_swift = "05100050000001", "CITI"
        with pytest.raises(ValidationError):
            ledger.full_clean()


def test_company_rodtep_tick_and_rcmc(owner, company, alpha):
    r = call(owner, "patch", f"companies/{company}/", {"claim_rodtep": True})
    assert r.status_code == 200, r.json()
    assert call(owner, "get", f"companies/{company}/").json()["company"]["claim_rodtep"] is True
    with use_tenant(alpha):
        rcmc = Certificate(
            company_id=company,
            kind=Certificate.RCMC,
            number="TB/RCMC/2024/0412",
            issued_by="Tea Board",
        )
        rcmc.full_clean()
        assert rcmc.get_kind_display() == "RCMC (export promotion council)"


def test_customers_request_ports(alpha, settings):
    settings.MYERP_PLATFORM_ADMINS = "boss@x.in"
    boss = _client(alpha, "boss@x.in")
    owner = _client(alpha, "owner@x.in", owner=True)

    def ask(data):
        return owner.post(
            "/api/v1/central-requests/", data, content_type="application/json", HTTP_HOST=HOST
        )

    assert "5 or 6 characters" in str(ask({"kind": "port", "entry": "HAM"}).json())
    assert "already in the ports" in str(
        ask({"kind": "port", "entry": "deham", "description": "Hamburg"}).json()
    )
    assert "name" in str(ask({"kind": "port", "entry": "SEGOT"}).json())
    made = ask({"kind": "port", "entry": "segot", "description": "Gothenburg"})
    assert made.status_code == 201, made.json()
    r = boss.patch(
        f"/api/v1/central/requests/{made.json()['id']}/",
        {"status": "added"},
        content_type="application/json",
        HTTP_HOST=HOST,
    )
    assert r.status_code == 200, r.json()
    port = Port.objects.get(code="SEGOT")
    assert port.name == "Gothenburg" and port.country.code == "SE"
