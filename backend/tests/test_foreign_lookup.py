"""Overseas parties: Tax Number, "Fetch details" from free registers and
"Search LEI register" (Sidharth, 2026-12-12, previews
mockups/foreign-party-lookup/1-2). The registers are never asked over the
internet here: each test answers for them."""

import json

import pytest
from django.core.exceptions import ValidationError as DjangoValidationError

from core import foreign_lookup
from tests.test_parties import accountant, add_ledger, call, company  # noqa: F401

pytestmark = pytest.mark.django_db(databases="__all__")


class Reply:
    def __init__(self, status: int, body=None, text: str = ""):
        self.status_code = status
        self._body = body
        self.text = text or json.dumps(body)

    def json(self):
        return self._body


@pytest.fixture
def registers(monkeypatch):
    """Answers keyed by a piece of the URL; returns the calls made."""
    answers: dict[str, Reply] = {}
    calls: list[tuple[str, dict]] = []

    def get(url, timeout=None, **kwargs):
        calls.append((url, kwargs))
        for piece, reply in answers.items():
            if piece in url:
                return reply
        raise AssertionError(f"unexpected call to {url}")

    def post(url, data=None, timeout=None, **kwargs):
        calls.append((url, data))
        return Reply(200, {"access_token": "t0ken", "expires_in": 14400})

    monkeypatch.setattr(foreign_lookup.requests, "get", get)
    monkeypatch.setattr(foreign_lookup.requests, "post", post)
    foreign_lookup._hmrc_token.update(value="", until=0.0)
    return answers, calls


def lookup(client, country, number):
    return call(client, "get", f"foreign-lookup/?country={country}&number={number}")


def test_an_eu_vat_number_is_fetched_from_vies(accountant, registers):  # noqa: F811
    answers, calls = registers
    answers["vies"] = Reply(
        200,
        {
            "isValid": True,
            "userError": "VALID",
            "name": "VAN DER BERG THEE IMPORT B.V.",
            "address": "HAVENSTRAAT 00012\n3011AB ROTTERDAM\n",
        },
    )
    got = lookup(accountant, "Netherlands", "nl 8123.45678 b01")
    assert got.status_code == 200, got.json()
    body = got.json()
    assert calls[0][0].endswith("/ms/NL/vat/812345678B01")
    assert body["legal_name"] == "VAN DER BERG THEE IMPORT B.V."
    assert body["address"] == "HAVENSTRAAT 00012, 3011AB ROTTERDAM"
    assert (body["postcode"], body["city"], body["source"]) == ("3011AB", "Rotterdam", "EU VIES")


def test_vies_without_name_and_refusals(accountant, registers):  # noqa: F811
    answers, calls = registers
    # Germany answers valid or not only; Greece is EL in VIES.
    answers["vies"] = Reply(200, {"isValid": True, "name": "---", "address": "---"})
    got = lookup(accountant, "Greece", "094014201")
    assert got.status_code == 200
    assert got.json()["legal_name"] == "" and got.json()["number"] == "EL094014201"
    assert "/ms/EL/vat/094014201" in calls[-1][0]
    answers["vies"] = Reply(200, {"isValid": False, "userError": "INVALID"})
    bad = lookup(accountant, "Germany", "DE123456789")
    assert bad.status_code == 404 and "not a valid VAT number" in bad.json()["detail"]
    answers["vies"] = Reply(200, {"isValid": False, "userError": "MS_UNAVAILABLE"})
    down = lookup(accountant, "Germany", "DE123456789")
    assert down.status_code == 502 and "not answering" in down.json()["detail"]


def test_uk_needs_its_keys_then_asks_hmrc(accountant, registers, monkeypatch):  # noqa: F811
    answers, calls = registers
    monkeypatch.delenv("HMRC_CLIENT_ID", raising=False)
    off = lookup(accountant, "United Kingdom", "GB220430231")
    assert off.status_code == 503 and "not set up" in off.json()["detail"]
    monkeypatch.setenv("HMRC_CLIENT_ID", "id")
    monkeypatch.setenv("HMRC_CLIENT_SECRET", "secret")
    answers["check-vat-number"] = Reply(
        200,
        {
            "target": {
                "name": "Thames Tea Ltd",
                "vatNumber": "220430231",
                "address": {"line1": "1 Dock Road", "line2": "London", "postcode": "E1 1AA"},
            }
        },
    )
    got = lookup(accountant, "United Kingdom", "GB 220 4302 31")
    assert got.status_code == 200, got.json()
    assert got.json()["legal_name"] == "Thames Tea Ltd"
    assert got.json()["address"] == "1 Dock Road, London, E1 1AA"
    assert calls[-1][1]["headers"]["Authorization"] == "Bearer t0ken"
    assert lookup(accountant, "United Kingdom", "GB12").status_code == 400


def test_norway_and_australia(accountant, registers, monkeypatch):  # noqa: F811
    answers, _ = registers
    answers["brreg"] = Reply(
        200,
        {
            "navn": "FJORD TE AS",
            "forretningsadresse": {
                "adresse": ["Bryggen 3"],
                "postnummer": "5003",
                "poststed": "BERGEN",
            },
        },
    )
    no = lookup(accountant, "Norway", "NO 923 609 016 MVA")
    assert no.status_code == 200, no.json()
    assert no.json()["address"] == "Bryggen 3, 5003 Bergen"
    assert no.json()["status"] == "Active"
    monkeypatch.delenv("ABN_LOOKUP_GUID", raising=False)
    assert lookup(accountant, "Australia", "51824753556").status_code == 503
    monkeypatch.setenv("ABN_LOOKUP_GUID", "guid")
    body = {
        "Abn": "51824753556",
        "AbnStatus": "Active",
        "EntityName": "OUTBACK CHAI PTY LTD",
        "AddressState": "NSW",
        "AddressPostcode": "2000",
        "Message": "",
    }
    answers["abr.business.gov.au"] = Reply(200, text=f"callback({json.dumps(body)})")
    au = lookup(accountant, "Australia", "51 824 753 556")
    assert au.status_code == 200, au.json()
    assert (au.json()["legal_name"], au.json()["address"]) == ("OUTBACK CHAI PTY LTD", "NSW, 2000")


LEI_RECORD = {
    "id": "9845001A2B3C4D5E6F78",
    "attributes": {
        "lei": "9845001A2B3C4D5E6F78",
        "entity": {
            "legalName": {"name": "GULF SPICE TRADING L.L.C."},
            "status": "ACTIVE",
            "legalAddress": {"addressLines": ["Office 1204, Al Maktoum Road"], "city": "DUBAI"},
        },
        "registration": {"status": "ISSUED"},
    },
}


def test_lei_by_number_and_by_name(accountant, registers):  # noqa: F811
    answers, calls = registers
    answers["lei-records/9845001A2B3C4D5E6F78"] = Reply(200, {"data": LEI_RECORD})
    # An LEI goes to GLEIF whatever the country.
    got = lookup(accountant, "United States", "9845001A2B3C4D5E6F78")
    assert got.status_code == 200, got.json()
    assert got.json()["legal_name"] == "GULF SPICE TRADING L.L.C."
    assert got.json()["address"] == "Office 1204, Al Maktoum Road, Dubai"
    answers["lei-records"] = Reply(200, {"data": [LEI_RECORD]})
    found = call(accountant, "get", "lei-search/?country=United Arab Emirates&name=Gulf Spice")
    assert found.status_code == 200, found.json()
    assert [r["status"] for r in found.json()["results"]] == ["Active"]
    assert calls[-1][1]["params"]["filter[entity.legalAddress.country]"] == "AE"
    assert call(accountant, "get", "lei-search/?name=ab").status_code == 400


def test_no_free_register_keeps_the_number(accountant, registers):  # noqa: F811
    got = lookup(accountant, "United States", "12-3456789")
    assert got.status_code == 404 and "No free register" in got.json()["detail"]


def test_tax_number_on_the_party(accountant, company):  # noqa: F811
    party = {"gst_type": "overseas", "country": "Netherlands", "tax_number": " nl812345678b01 "}
    made = add_ledger(accountant, company, "Sundry Debtors", name="Van der Berg", party=party)
    assert made.status_code == 201, made.json()
    assert made.json()["party"]["tax_number"] == "NL812345678B01"
    # The same number in the same country is the same firm.
    again = add_ledger(accountant, company, "Sundry Debtors", name="Van der Berg 2", party=party)
    assert again.status_code == 400 and "already on the customer or supplier" in str(again.json())
    # A Chinese Unified Social Credit Code must add up.
    china = {"gst_type": "overseas", "country": "China", "tax_number": "91350100M000100Y40"}
    bad = add_ledger(accountant, company, "Sundry Creditors", name="Fujian Tea", party=china)
    assert bad.status_code == 400 and "does not add up" in str(bad.json())
    good = add_ledger(
        accountant,
        company,
        "Sundry Creditors",
        name="Fujian Tea",
        party={**china, "tax_number": "91350100M000100Y43"},
    )
    assert good.status_code == 201, good.json()
    # An Indian party keeps no tax number (it has the GSTIN).
    india = {"gst_type": "unregistered", "state_code": "27", "tax_number": "X1"}
    local = add_ledger(accountant, company, "Sundry Debtors", name="Local Shop", party=india)
    assert local.status_code == 201 and local.json()["party"]["tax_number"] == ""


def test_uscc_check_digit():
    foreign_lookup.validate_uscc("91350100M000100Y43")
    with pytest.raises(DjangoValidationError):
        foreign_lookup.validate_uscc("91350100M000100Y4")
