""" "Fetch details" for overseas parties, from free public registers only
(Sidharth, 2026-12-12, previews mockups/foreign-party-lookup/1-2).

By the party's country, the Tax Number goes to:

- the 27 EU countries: EU VIES (no key). Germany and Spain answer valid or
  not valid only, without name and address.
- United Kingdom: HMRC "Check a UK VAT number" v2 (free; needs an HMRC
  Developer Hub application: HMRC_CLIENT_ID / HMRC_CLIENT_SECRET).
- Norway: the Brønnøysund Register (open data, no key).
- Australia: ABN Lookup (free; needs a GUID: ABN_LOOKUP_GUID).
- any country: an LEI (20 characters) goes to the GLEIF register (no key, CC0).

Other countries have no free register: the number is kept as typed. A
Chinese Unified Social Credit Code is checked for its check digit
(validate_uscc). "Search LEI register" finds firms by name in GLEIF, within
the chosen country.

Keys are read from the server's environment only, never kept in the code.
Every answer has the same shape: number, valid, legal_name, address (lines
joined by ", "), city, postcode, status, source.
"""

import json
import logging
import os
import re
import time

import requests
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import VIEW, Signed, _check
from tenancy.models import Country

log = logging.getLogger(__name__)

TIMEOUT = 15  # seconds

EU = {
    "AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU",
    "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK",
}  # fmt: skip
# VIES names Greece EL, not GR.
VIES_PREFIX = {"GR": "EL"}
LEI = re.compile(r"[A-Z0-9]{18}[0-9]{2}")

VIES_URL = "https://ec.europa.eu/taxation_customs/vies/rest-api/ms/{cc}/vat/{number}"
HMRC_TOKEN_URL = "https://api.service.hmrc.gov.uk/oauth/token"
HMRC_URL = "https://api.service.hmrc.gov.uk/organisations/vat/check-vat-number/lookup/{number}"
BRREG_URL = "https://data.brreg.no/enhetsregisteret/api/enheter/{number}"
ABN_URL = "https://abr.business.gov.au/json/AbnDetails.aspx"
GLEIF_URL = "https://api.gleif.org/api/v1/lei-records"

NOT_ANSWERING = (
    "The register is not answering just now. Try again in a little while, "
    "or enter the details by hand."
)


class LookupRefused(APIException):
    """The register could not give the details; `detail` says why in plain words."""

    def __init__(self, detail: str, status_code: int = 502):
        super().__init__(detail)
        self.status_code = status_code


# --- Chinese Unified Social Credit Code (GB 32100-2015) ---------------------

USCC_CHARS = "0123456789ABCDEFGHJKLMNPQRTUWXY"
USCC_WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)


def validate_uscc(code: str) -> None:
    """Refuse a Unified Social Credit Code with a wrong shape or check digit."""
    code = (code or "").strip().upper()
    if len(code) != 18 or any(c not in USCC_CHARS for c in code):
        raise DjangoValidationError(
            "A Chinese Unified Social Credit Code has 18 letters and digits (no I, O, S, V or Z)."
        )
    total = sum(USCC_CHARS.index(c) * w for c, w in zip(code[:17], USCC_WEIGHTS, strict=True))
    if USCC_CHARS[(31 - total % 31) % 31] != code[17]:
        raise DjangoValidationError(
            "This Unified Social Credit Code does not add up (its last character is wrong). "
            "Check it for a typo."
        )


# --- helpers -----------------------------------------------------------------


def clean(number: str) -> str:
    """The number without spaces, dots and dashes, in capitals."""
    return re.sub(r"[\s.\-/]", "", number or "").upper()


def country_code(name: str) -> str:
    """The ISO code of a country named as on the party ("Netherlands" → "NL")."""
    name = (name or "").strip()
    if len(name) == 2 and name.isalpha():
        return name.upper()
    found = Country.objects.filter(name__iexact=name).first()
    return found.code if found else ""


def source_for(code: str, number: str = "") -> str:
    """The register "Fetch details" uses for a country (and number), or ""."""
    if number and LEI.fullmatch(clean(number)):
        return "GLEIF"
    if code in EU:
        return "VIES"
    return {"GB": "HMRC", "NO": "BRREG", "AU": "ABN"}.get(code, "")


def _get(url: str, **kwargs) -> requests.Response:
    try:
        return requests.get(url, timeout=TIMEOUT, **kwargs)
    except requests.RequestException as exc:
        log.warning("foreign lookup %s failed: %s", url.split("/")[2], exc)
        raise LookupRefused(NOT_ANSWERING) from exc


def _found(**fields) -> dict:
    out = {
        "number": "",
        "valid": True,
        "legal_name": "",
        "address": "",
        "city": "",
        "postcode": "",
        "status": "",
        "source": "",
    }
    out.update({k: (v.strip() if isinstance(v, str) else v) for k, v in fields.items()})
    return out


def _join(*parts: str) -> str:
    seen: list[str] = []
    for part in parts:
        part = " ".join((part or "").split())
        if part and part.lower() not in ", ".join(seen).lower():
            seen.append(part)
    return ", ".join(seen)


# --- EU VIES -----------------------------------------------------------------

VIES_ERRORS = {
    "MS_UNAVAILABLE": "That country's VAT system is not answering just now. Try again later.",
    "MS_MAX_CONCURRENT_REQ": "Too many checks just now. Wait a minute and try again.",
    "GLOBAL_MAX_CONCURRENT_REQ": "Too many checks just now. Wait a minute and try again.",
    "SERVICE_UNAVAILABLE": "The EU VAT check (VIES) is not answering just now. Try again later.",
    "TIMEOUT": "The EU VAT check (VIES) is not answering just now. Try again later.",
    "INVALID_INPUT": "This is not a VAT number of that country. Check it for a typo.",
}


def vies(code: str, number: str) -> dict:
    prefix = VIES_PREFIX.get(code, code)
    number = clean(number)
    for start in (prefix, code):
        if number.startswith(start):
            number = number[len(start) :]
    reply = _get(VIES_URL.format(cc=prefix, number=number))
    if reply.status_code != 200:
        log.warning("VIES answered %s", reply.status_code)
        raise LookupRefused(VIES_ERRORS["SERVICE_UNAVAILABLE"])
    body = reply.json()
    error = body.get("userError") or ""
    if error and error not in ("VALID", "INVALID"):
        raise LookupRefused(VIES_ERRORS.get(error, NOT_ANSWERING))
    if not body.get("isValid"):
        raise LookupRefused(
            f"The EU VAT check (VIES) says {prefix}{number} is not a valid VAT number.", 404
        )
    blank = ("", "---")
    name = body.get("name") or ""
    lines = [line.strip() for line in (body.get("address") or "").splitlines() if line.strip()]
    address = "" if "".join(lines) in blank else ", ".join(lines)
    postcode, city = _postcode_city(lines[-1] if lines else "")
    return _found(
        number=f"{prefix}{number}",
        legal_name="" if name in blank else name,
        address=address,
        city=city,
        postcode=postcode,
        status="Valid",
        source="EU VIES",
    )


def _postcode_city(line: str) -> tuple[str, str]:
    """ "3011 AB ROTTERDAM" → ("3011 AB", "Rotterdam"), else ("", "")."""
    match = re.match(r"^([A-Z]{0,2}-?\d{3,5}(?:\s?[A-Z]{2})?)\s+(.+)$", line.strip().upper())
    if not match:
        return "", ""
    return match.group(1), match.group(2).title()


# --- UK HMRC -----------------------------------------------------------------

_hmrc_token: dict = {"value": "", "until": 0.0}


def _hmrc_bearer() -> str:
    client_id = os.environ.get("HMRC_CLIENT_ID", "").strip()
    secret = os.environ.get("HMRC_CLIENT_SECRET", "").strip()
    if not (client_id and secret):
        raise LookupRefused(
            "The UK VAT check is not set up yet (it needs a free HMRC developer sign-up). "
            "Enter the details by hand.",
            503,
        )
    if _hmrc_token["value"] and time.monotonic() < _hmrc_token["until"]:
        return _hmrc_token["value"]
    try:
        reply = requests.post(
            HMRC_TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": secret,
                "grant_type": "client_credentials",
                "scope": "read:vat",
            },
            timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        raise LookupRefused(NOT_ANSWERING) from exc
    if reply.status_code != 200:
        log.warning("HMRC token answered %s", reply.status_code)
        raise LookupRefused("The UK VAT check key is wrong. Ask your MyERP admin to check it.", 503)
    body = reply.json()
    _hmrc_token["value"] = body.get("access_token", "")
    _hmrc_token["until"] = time.monotonic() + int(body.get("expires_in", 3600)) - 60
    return _hmrc_token["value"]


def hmrc(number: str) -> dict:
    number = clean(number).removeprefix("GB")
    if not re.fullmatch(r"\d{9}|\d{12}", number):
        raise ValidationError({"tax_number": ["A UK VAT number has 9 digits after GB."]})
    reply = _get(
        HMRC_URL.format(number=number),
        headers={
            "Accept": "application/vnd.hmrc.2.0+json",
            "Authorization": f"Bearer {_hmrc_bearer()}",
        },
    )
    if reply.status_code == 404:
        raise LookupRefused(f"HMRC says GB{number} is not a registered UK VAT number.", 404)
    if reply.status_code != 200:
        log.warning("HMRC answered %s", reply.status_code)
        raise LookupRefused(NOT_ANSWERING)
    target = reply.json().get("target") or {}
    place = target.get("address") or {}
    lines = [place.get(f"line{i}") or "" for i in range(1, 6)]
    return _found(
        number=f"GB{number}",
        legal_name=target.get("name") or "",
        address=_join(*lines, place.get("postcode") or ""),
        city=(place.get("line4") or place.get("line3") or "").title(),
        postcode=place.get("postcode") or "",
        status="Valid",
        source="HMRC",
    )


# --- Norway, Brønnøysund -------------------------------------------------------


def brreg(number: str) -> dict:
    number = clean(number).removeprefix("NO").removesuffix("MVA")
    if not re.fullmatch(r"\d{9}", number):
        raise ValidationError({"tax_number": ["A Norwegian organisation number has 9 digits."]})
    reply = _get(BRREG_URL.format(number=number), headers={"Accept": "application/json"})
    if reply.status_code in (404, 410):
        raise LookupRefused(f"The Brønnøysund Register has no organisation {number}.", 404)
    if reply.status_code != 200:
        log.warning("Brønnøysund answered %s", reply.status_code)
        raise LookupRefused(NOT_ANSWERING)
    body = reply.json()
    place = body.get("forretningsadresse") or body.get("postadresse") or {}
    city = (place.get("poststed") or "").title()
    postcode = place.get("postnummer") or ""
    closed = body.get("konkurs") or body.get("underAvvikling") or body.get("slettedato")
    return _found(
        number=number,
        legal_name=body.get("navn") or "",
        address=_join(*(place.get("adresse") or []), f"{postcode} {city}".strip()),
        city=city,
        postcode=postcode,
        status="Closed or in liquidation" if closed else "Active",
        source="Brønnøysund Register",
    )


# --- Australia, ABN Lookup ------------------------------------------------------


def abn(number: str) -> dict:
    number = clean(number)
    if not re.fullmatch(r"\d{11}", number):
        raise ValidationError({"tax_number": ["An ABN has 11 digits."]})
    guid = os.environ.get("ABN_LOOKUP_GUID", "").strip()
    if not guid:
        raise LookupRefused(
            "The ABN check is not set up yet (it needs a free ABN Lookup sign-up). "
            "Enter the details by hand.",
            503,
        )
    reply = _get(ABN_URL, params={"abn": number, "guid": guid})
    if reply.status_code != 200:
        log.warning("ABN Lookup answered %s", reply.status_code)
        raise LookupRefused(NOT_ANSWERING)
    # The answer is JSONP: callback({...}).
    text = reply.text.strip()
    if text.startswith("callback"):
        text = text[text.find("(") + 1 : text.rfind(")")]
    body = json.loads(text)
    if body.get("Message") or not body.get("Abn"):
        raise LookupRefused(f"ABN Lookup has no ABN {number}.", 404)
    names = body.get("BusinessName") or []
    postcode, state = body.get("AddressPostcode") or "", body.get("AddressState") or ""
    return _found(
        number=number,
        legal_name=body.get("EntityName") or (names[0] if names else ""),
        address=_join(state, postcode),
        postcode=postcode,
        status="Active" if body.get("AbnStatus") == "Active" else "Cancelled",
        source="ABN Lookup",
    )


# --- GLEIF (LEI) ----------------------------------------------------------------


def _lei_status(entity_status: str, registration: str) -> str:
    """ "Active", or why not: "Lapsed", "Retired", "Inactive"."""
    if entity_status == "ACTIVE" and registration != "LAPSED":
        return "Active"
    return registration.title() if registration and registration != "ISSUED" else "Inactive"


def _from_lei_record(record: dict) -> dict:
    entity = (record.get("attributes") or {}).get("entity") or {}
    place = entity.get("headquartersAddress") or entity.get("legalAddress") or {}
    city = (place.get("city") or "").title()
    postcode = place.get("postalCode") or ""
    status = (record.get("attributes") or {}).get("registration", {}).get("status") or ""
    return _found(
        number=(record.get("attributes") or {}).get("lei") or record.get("id") or "",
        legal_name=(entity.get("legalName") or {}).get("name") or "",
        address=_join(*(place.get("addressLines") or []), f"{postcode} {city}".strip()),
        city=city,
        postcode=postcode,
        status=_lei_status(entity.get("status") or "", status),
        source="GLEIF LEI register",
    )


def gleif(lei: str) -> dict:
    lei = clean(lei)
    reply = _get(f"{GLEIF_URL}/{lei}", headers={"Accept": "application/vnd.api+json"})
    if reply.status_code == 404:
        raise LookupRefused(f"The LEI register has no LEI {lei}.", 404)
    if reply.status_code != 200:
        log.warning("GLEIF answered %s", reply.status_code)
        raise LookupRefused(NOT_ANSWERING)
    return _from_lei_record(reply.json().get("data") or {})


def search_lei(name: str, code: str = "") -> list[dict]:
    """Up to 10 LEI holders whose name matches, within the country when given."""
    params = {"filter[fulltext]": name, "page[size]": 10}
    if code:
        params["filter[entity.legalAddress.country]"] = code
    reply = _get(GLEIF_URL, params=params, headers={"Accept": "application/vnd.api+json"})
    if reply.status_code != 200:
        log.warning("GLEIF search answered %s", reply.status_code)
        raise LookupRefused(NOT_ANSWERING)
    return [_from_lei_record(r) for r in reply.json().get("data") or []]


# --- the endpoints ----------------------------------------------------------------


def look_up(country: str, number: str) -> dict:
    code = country_code(country)
    number = clean(number)
    if not number:
        raise ValidationError({"tax_number": ["Type the tax number first."]})
    source = source_for(code, number)
    if source == "GLEIF":
        return gleif(number)
    if source == "VIES":
        return vies(code, number)
    if source == "HMRC":
        return hmrc(number)
    if source == "BRREG":
        return brreg(number)
    if source == "ABN":
        return abn(number)
    raise LookupRefused(
        f"No free register checks tax numbers of {country or 'this country'}. "
        'The number is kept as typed; enter the details by hand, or use "Search LEI register".',
        404,
    )


class ForeignLookupView(APIView):
    """GET /foreign-lookup/?country=Netherlands&number=NL123456789B01"""

    permission_classes = [Signed]

    def get(self, request):
        _check(request, VIEW)
        q = request.query_params
        return Response(look_up(q.get("country", ""), q.get("number", "")))


class LeiSearchView(APIView):
    """GET /lei-search/?country=United Arab Emirates&name=Gulf Spice"""

    permission_classes = [Signed]

    def get(self, request):
        _check(request, VIEW)
        name = " ".join(request.query_params.get("name", "").split())
        if len(name) < 3:
            raise ValidationError({"name": ["Type at least 3 letters of the name."]})
        code = country_code(request.query_params.get("country", ""))
        return Response({"results": search_lei(name, code)})
