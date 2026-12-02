"""GSTIN lookup through Sandbox, our GSP (see core.gstin_lookup and
core.gst_portal; Sidharth, 2026-12-02, previews mockups/gstin-lookup/1-2).

The portal's Search Taxpayer gives the main place of business (`pradr`) and
every additional place (`adadr`), so "Fetch details" can add them all as the
party's addresses. Until the Sandbox keys are set on the server
(SANDBOX_API_KEY / SANDBOX_API_SECRET), the lookup falls back to gstinapi.in
(core.gstinapi), which gives the main place only.
"""

import os

from core import gst_portal, gstinapi
from core.gstin_lookup import LookupFailed, NotSetUp

# The address parts, in reading order; a part already in the text is not
# repeated. The city (else the district) is kept in its own field, as on the
# party's address, so it is left out of the text.
ORDER = ("bno", "bnm", "flno", "st", "loc", "locality", "landMark")


def _address(addr: dict) -> str:
    text = ""
    for key in ORDER:
        part = str(addr.get(key) or "").strip()
        if part and part.lower() not in text.lower():
            text = f"{text}, {part}" if text else part
    return text


def _place(place: dict) -> dict:
    """One place of business as an address: its text, PIN, city and what it is."""
    addr = (place or {}).get("addr") or {}
    city = str(addr.get("city") or addr.get("dst") or "").strip().title()
    nature = str((place or {}).get("ntr") or "").split(",")[0].strip()
    return {
        "address": _address(addr),
        "pincode": str(addr.get("pncd") or "").strip(),
        "city": city,
        "nature": nature,
        "label": f"{city} ({nature})" if city and nature else (city or nature or "Other place"),
    }


def _sandbox_ready() -> bool:
    return bool(os.environ.get("SANDBOX_API_KEY") and os.environ.get("SANDBOX_API_SECRET"))


def lookup(gstin: str) -> dict:
    if not _sandbox_ready():
        return gstinapi.lookup(gstin)
    try:
        data = gst_portal.search_gstin(gstin)
    except gst_portal.NotSetUp as exc:
        raise NotSetUp(str(exc)) from exc
    except gst_portal.PortalError as exc:
        raise LookupFailed(str(exc), 502) from exc
    if not data:
        return {}
    main = _place(data.get("pradr") or {})
    places = [_place(p) for p in data.get("adadr") or [] if isinstance(p, dict)]
    return {
        "legal_name": data.get("lgnm") or "",
        "trade_name": data.get("tradeNam") or "",
        "status": data.get("sts") or "",
        "gst_type": gstinapi._gst_type(data.get("dty")),
        "address": main["address"],
        "pincode": main["pincode"],
        "city": main["city"],
        "places": [p for p in places if p["address"]],
    }
