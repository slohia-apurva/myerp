"""Bank and branch of an IFSC, from Razorpay's free public IFSC list
(https://github.com/razorpay/ifsc, no key, no charge). Supplier bank
accounts take their bank and branch only from here, never typed (Sidharth,
2026-12-08, preview mockups/supplier-bank/3)."""

import logging
import re
import time

import requests
from rest_framework.exceptions import ValidationError

log = logging.getLogger(__name__)

URL = "https://ifsc.razorpay.com/{code}"
TIMEOUT = 10  # seconds
PATTERN = re.compile(r"[A-Z]{4}0[A-Z0-9]{6}")
# Branches seldom change: one process keeps what it has looked up for a day.
KEEP = 24 * 3600
_cache: dict[str, tuple[float, dict | None]] = {}


class NotAnswering(Exception):
    """The IFSC list could not be reached."""


def _fetch(code: str) -> dict | None:
    """The list's record for the code, or None when it has no such IFSC."""
    try:
        reply = requests.get(URL.format(code=code), timeout=TIMEOUT)
    except requests.RequestException as exc:
        log.warning("IFSC lookup failed for %s: %s", code, exc)
        raise NotAnswering from exc
    if reply.status_code == 404:
        return None
    if reply.status_code != 200:
        log.warning("IFSC lookup for %s answered %s", code, reply.status_code)
        raise NotAnswering
    return reply.json()


def _branch(data: dict) -> str:
    """The branch with its city and state: "Howrah, Howrah, West Bengal"."""
    parts: list[str] = []
    for key in ("BRANCH", "CITY", "STATE"):
        part = " ".join(str(data.get(key) or "").split()).title()
        if part:
            parts.append(part)
    return ", ".join(parts)


def look_up(code: str) -> dict | None:
    """{"ifsc", "bank", "branch", "address"} for the IFSC, or None when no bank
    has it. Raises NotAnswering when the list cannot be reached."""
    code = (code or "").strip().upper()
    if not PATTERN.fullmatch(code):
        return None
    kept = _cache.get(code)
    if kept and time.monotonic() - kept[0] < KEEP:
        return kept[1]
    data = _fetch(code)
    found = (
        None
        if data is None
        else {
            "ifsc": code,
            "bank": " ".join(str(data.get("BANK") or "").split()),
            "branch": _branch(data),
            "address": " ".join(str(data.get("ADDRESS") or "").split()),
        }
    )
    _cache[code] = (time.monotonic(), found)
    return found


def details_or_refuse(code: str, field: str = "ifsc") -> dict:
    """The IFSC's bank and branch; a readable refusal when it is not a real
    IFSC or the list cannot be reached just now."""
    code = (code or "").strip().upper()
    if not PATTERN.fullmatch(code):
        why = f'"{code}" is not an IFSC: 11 characters like HDFC0001234.'
        raise ValidationError({field: [why]})
    try:
        found = look_up(code)
    except NotAnswering as exc:
        raise ValidationError(
            {field: [f"Could not check the IFSC {code} just now. Try again in a minute."]}
        ) from exc
    if found is None:
        why = f"No bank branch has the IFSC {code}. Check it for a typo."
        raise ValidationError({field: [why]})
    return found
