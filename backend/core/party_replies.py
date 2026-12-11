"""Returned party verification files (Sidharth, 2026-12-03, preview
mockups/party-verification/3).

"Upload Returned Files…" takes the Excel files parties mailed back, several
at once. Each file finds its party by the code on its hidden sheet, even when
renamed. A file that changes nothing and says "Yes, checked" marks the party
Verified at once; any other goes to "Replied, To Check", where "Check Reply"
lists each change (now → party says) with a check, and a person ticks the ones
to use and applies them. Changes go through the party's own save (the same
checks as the ledger screen), so a GSTIN, PAN or GST type in use stays locked,
and a PIN code must be in the PIN list. Bank details are never ticked by
default: they are confirmed by phone first.
"""

from __future__ import annotations

import io
import json
import re

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import duplicates, ifsc, india
from core.api import EDIT, VIEW, Signed, _check, _company, _unique_ledger_name
from core.locks import lock_status
from core.models import (
    Ledger,
    Party,
    PartyDocument,
    PartyVerification,
    PartyVerificationReply,
)
from core.parties import save_bank_accounts, save_party
from core.party_verification import (
    ADDRESS_COLUMNS,
    CONTACT_COLUMNS,
    LABELS,
    SENT_AS,
    SHEET_ADDRESSES,
    SHEET_CODE,
    SHEET_CONTACTS,
    SHEET_DETAILS,
    XLSX,
    _parties,
    _party,
    _state_name,
    details,
    main_bank_account,
    note,
    row_for,
)
from tenancy.context import tenant_atomic

PV = PartyVerification
Reply = PartyVerificationReply
MAX_FILE = 5 * 1024 * 1024
# The lines of "Your Details" (core/party_verification.details): key -> (section, label).
LINES = {
    "name": ("Business", "Name"),
    "gst_type": ("Business", "GST Type"),
    "gstin": ("Business", "GSTIN"),
    "pan": ("Business", "PAN"),
    "udyam": ("Business", "MSME / Udyam No"),
    "address": ("Billing Address", "Address"),
    "city": ("Billing Address", "City"),
    "pincode": ("Billing Address", "PIN Code"),
    "state": ("Billing Address", "State"),
    "contact_name": ("Accounts Contact", "Name"),
    "contact_phone": ("Accounts Contact", "Phone"),
    "contact_email": ("Accounts Contact", "Email"),
    "bank_name": ("Bank Account", "Bank Name"),
    "account_number": ("Bank Account", "Account Number"),
    "ifsc": ("Bank Account", "IFSC"),
}
LABEL_OF = {k: label for k, (_, label) in LINES.items()}
SECTION_OF = {k: section for k, (section, _) in LINES.items()}
ADDRESS_LABELS = ["Label", "Address", "City", "PIN Code", "State", "GSTIN"]
CONTACT_LABELS = ["Name", "Designation", "Phone", "Email"]
BANK = ("bank_name", "account_number", "ifsc")
CONFIRM = ("checked_by", "all_checked")


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return " ".join(str(value).split())


def _same(a: str, b: str) -> bool:
    return a.casefold() == b.casefold()


class BadFile(Exception):
    pass


# Reading a file ------------------------------------------------------------------


def read(data: bytes) -> dict:
    """The token and the changes in a returned file. Raises BadFile."""
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception as exc:  # noqa: BLE001 - any unreadable file
        raise BadFile("not an Excel file") from exc
    if SHEET_CODE not in wb.sheetnames or SHEET_DETAILS not in wb.sheetnames:
        raise BadFile("not a party verification file from MyERP")
    code = wb[SHEET_CODE]
    token = _text(code["B1"].value)
    if not token:
        raise BadFile("not a party verification file from MyERP")
    changes, checked_by, confirmed = [], "", False
    ws = wb[SHEET_DETAILS]
    for row in ws.iter_rows(min_row=5, max_col=4, values_only=True):
        key = _text(row[3])
        if not key:
            continue
        have, fix = _text(row[1]), _text(row[2])
        if key == "checked_by":
            checked_by = fix
            continue
        if key == "all_checked":
            confirmed = fix.lower().startswith("yes")
            continue
        if key not in LABEL_OF or not fix or _same(fix, have):
            continue
        changes.append(
            {
                "key": key,
                "area": "detail",
                "field": key,
                "label": f"{SECTION_OF[key]} › {LABEL_OF[key]}",
                "old": have,
                "new": fix,
            }
        )
    for sheet, fields, labels, area, noun in (
        (SHEET_ADDRESSES, ADDRESS_COLUMNS, ADDRESS_LABELS, "address", "Address"),
        (SHEET_CONTACTS, CONTACT_COLUMNS, CONTACT_LABELS, "contact", "Contact"),
    ):
        if sheet not in wb.sheetnames:
            continue
        sh = wb[sheet]
        head = [_text(c.value) for c in sh[1]]
        if SENT_AS not in head:
            continue
        sent_col = head.index(SENT_AS)
        remove_col = head.index("Remove?") if "Remove?" in head else None
        for n, row in enumerate(sh.iter_rows(min_row=2, values_only=True), 2):
            values = {f: _text(row[i]) if i < len(row) else "" for i, f in enumerate(fields)}
            raw = row[sent_col] if sent_col < len(row) else None
            sent = json.loads(raw) if raw else None
            remove = remove_col is not None and _text(row[remove_col]).lower().startswith("y")
            name = values["label"] if area == "address" else values["name"]
            if sent is None:
                if not any(values.values()):
                    continue
                changes.append(
                    {
                        "key": f"{area}-new-{n}", "area": area, "action": "add",
                        "label": f"New {noun.lower()}: {name or '(no name)'}",
                        "old": "", "new": _summary(values, labels), "values": values,
                    }
                )  # fmt: skip
                continue
            was = sent.get("label") if area == "address" else sent.get("name")
            if remove:
                changes.append(
                    {
                        "key": f"{area}-remove-{n}", "area": area, "action": "remove",
                        "label": f"Remove {noun.lower()}: {was}", "sent": sent,
                        "old": was, "new": "(remove)",
                    }
                )  # fmt: skip
                continue
            changes.append(
                {
                    "key": f"{area}-edit-{n}", "area": area, "action": "edit",
                    "label": f"{noun}: {was}", "sent": sent, "values": values,
                    "old": "", "new": _summary(values, labels),
                }
            )  # fmt: skip
    return {"token": token, "changes": changes, "checked_by": checked_by, "confirmed": confirmed}


def _summary(values: dict, labels: list[str]) -> str:
    return " · ".join(v for v in values.values() if v)


def _address_of(party: Party, label: str):
    return next((a for a in party.addresses.all() if _same(a.label, label or "")), None)


def _contact_of(party: Party, name: str, email: str):
    for c in party.contacts.all():
        if _same(c.name, name or "") and _same(c.email, email or ""):
            return c
    return None


def _drop_unchanged(party: Party, changes: list[dict]) -> list[dict]:
    """An edited row that matches the address or contact as it is now is no change."""
    out = []
    for ch in changes:
        if ch.get("action") == "edit":
            if ch["area"] == "address":
                a = _address_of(party, ch["sent"].get("label"))
                if a is not None:
                    now = {
                        "label": a.label, "address": " ".join(a.address.split()), "city": a.city,
                        "pincode": a.pincode, "state": _state_name(a.state_code), "gstin": a.gstin,
                    }  # fmt: skip
                    if all(_same(now[f], ch["values"][f]) for f in ADDRESS_COLUMNS):
                        continue
                    ch["old"] = _summary(now, ADDRESS_LABELS)
            else:
                c = _contact_of(party, ch["sent"].get("name"), ch["sent"].get("email"))
                if c is not None:
                    now = {
                        "name": c.name, "designation": c.designation, "phone": c.phone,
                        "email": c.email,
                    }  # fmt: skip
                    if all(_same(now[f], ch["values"][f]) for f in CONTACT_COLUMNS):
                        continue
                    ch["old"] = _summary(now, CONTACT_LABELS)
        out.append(ch)
    return out


# Checks shown beside each change ----------------------------------------------------


def _state_code(name: str) -> str | None:
    from tenancy.models import State

    if not name:
        return ""
    s = State.objects.filter(name__iexact=name).first() or State.objects.filter(code=name).first()
    return s.code if s else None


def _gst_type(label: str) -> str | None:
    for code, text in Party.GST_TYPES:
        if _same(label, text) or _same(label, code) or _same(label, text.split(" (")[0]):
            return code
    return None


def _valid(validator, value) -> str:
    try:
        validator(value)
    except DjangoValidationError as exc:
        return " ".join(exc.messages)
    return ""


def check(ch: dict, party: Party) -> dict:
    """What the screen shows beside a change: `check` (words), `tone` (ok, warn
    or bad), `blocked` (cannot be used) and `use` (ticked to start with)."""
    key, new = ch.get("field", ""), ch.get("new", "")
    words, tone, blocked = "", "ok", False
    locked = set(lock_status("party", party)["locked"])
    if key == "name":
        clash = duplicates.same_name(Party.objects.all(), new, exclude=party.pk)
        if clash is not None:
            words, tone, blocked = f'There is already a party named "{clash.name}".', "bad", True
        else:
            words = "Renames the party and its ledgers in every company."
    elif key in ("gst_type", "gstin", "pan"):
        if key in locked:
            words = (
                f"The {LABEL_OF[key]} cannot change: this party is in use. "
                "A new registration is a new party."
            )
            tone, blocked = "bad", True
        elif key == "gst_type" and _gst_type(new) is None:
            words, tone, blocked = "Not a GST type MyERP knows.", "bad", True
        elif key == "gstin":
            bad = _valid(india.validate_gstin, new.upper())
            other = Party.objects.filter(gstin=new.upper()).exclude(pk=party.pk).first()
            if bad:
                words, tone, blocked = bad, "bad", True
            elif other is not None:
                words, tone, blocked = f'This GSTIN is on "{other.name}".', "bad", True
            else:
                words = "Right format."
        elif key == "pan":
            bad = _valid(india.validate_pan, new.upper())
            words, tone, blocked = (bad, "bad", True) if bad else ("Right format.", "ok", False)
    elif key == "udyam":
        bad = _valid(india.validate_udyam, new)
        if bad:
            words, tone, blocked = bad, "bad", True
        else:
            words = "Right format; kept under the party's documents."
    elif key == "pincode":
        words, tone, blocked = _pin_check(new)
    elif key == "state":
        if _state_code(new) is None:
            words, tone, blocked = "Not a state in the list.", "bad", True
    elif key == "contact_email":
        bad = _valid(_email, new)
        words, tone, blocked = (bad, "bad", True) if bad else ("", "ok", False)
    elif key == "contact_phone":
        bad = _valid(india.validate_phone, new)
        words, tone, blocked = (bad, "bad", True) if bad else ("", "ok", False)
    elif key in BANK:
        tone = "warn"
        words = "Bank details are not ticked by default: confirm by phone before using them."
        if key == "bank_name":
            words = "The bank and branch are taken from the IFSC, not from this line."
        if key == "ifsc" and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", new.upper()):
            words, tone, blocked = "An IFSC is 11 characters like HDFC0001234.", "bad", True
        elif key == "ifsc":
            try:
                found = ifsc.look_up(new)
            except ifsc.NotAnswering:
                found = {"bank": "", "branch": ""}
            if found is None:
                words, tone, blocked = "No bank branch has this IFSC.", "bad", True
            elif found["bank"]:
                words = f"{found['bank']}, {found['branch']}. {words}"
    elif ch.get("area") in ("address", "contact"):
        words, tone, blocked = _row_check(ch, party)
    return {
        **ch,
        "check": words,
        "tone": tone,
        "blocked": blocked,
        "use": not blocked and tone != "warn",
    }


def _email(value: str) -> None:
    from django.core.validators import validate_email

    validate_email(value)


def _pin_check(pin: str) -> tuple[str, str, bool]:
    from tenancy.models import PinCode

    found = PinCode.objects.select_related("state").filter(pin=pin).first()
    if found is None:
        return "Not in the PIN code list (Request Addition first).", "bad", True
    place = ", ".join(x for x in (found.city, found.state.name if found.state else "") if x)
    return f"PIN {pin} is {place}.", "ok", False


def _row_check(ch: dict, party: Party) -> tuple[str, str, bool]:
    action, area = ch.get("action"), ch["area"]
    if action in ("edit", "remove"):
        sent = ch["sent"]
        found = (
            _address_of(party, sent.get("label"))
            if area == "address"
            else _contact_of(party, sent.get("name"), sent.get("email"))
        )
        if found is None:
            return "No longer on the party (changed since the file was sent).", "bad", True
    if action == "remove":
        return f"Removes this {area}.", "ok", False
    v = ch["values"]
    if area == "address":
        if not v.get("address"):
            return "The address is empty.", "bad", True
        if v.get("pincode"):
            return _pin_check(v["pincode"])
        return "", "ok", False
    if not v.get("name"):
        return "The contact has no name.", "bad", True
    if v.get("email"):
        bad = _valid(_email, v["email"])
        if bad:
            return bad, "bad", True
    return "", "ok", False


# Applying ------------------------------------------------------------------------


def _address_dict(a) -> dict:
    return {
        "label": a.label, "address": a.address, "pincode": a.pincode, "city": a.city,
        "state_code": a.state_code, "country": a.country, "gstin": a.gstin,
        "is_billing": a.is_billing, "is_shipping": a.is_shipping,
    }  # fmt: skip


def _contact_dict(c) -> dict:
    return {
        "contact": c.contact_id,
        "name": c.name, "designation": c.designation, "phone": c.phone, "email": c.email,
        "is_primary": c.is_primary, "kinds": list(c.kinds or []),
    }  # fmt: skip


def _flat(detail) -> str:
    if isinstance(detail, dict):
        return " ".join(_flat(v) for k, v in detail.items() if k != "existing")
    if isinstance(detail, list):
        return " ".join(_flat(v) for v in detail)
    return str(detail)


def apply(reply: Reply, company, keys: list[str], user) -> list[str]:
    """Make the ticked changes and mark the party verified. Returns the labels
    of the changes made. Runs inside tenant_atomic."""
    party = Party.objects.select_for_update().get(pk=reply.party_id)
    chosen = [check(ch, party) for ch in reply.changes if ch["key"] in set(keys)]
    for ch in chosen:
        if ch["blocked"]:
            raise ValidationError({"detail": f"{ch['label']}: {ch['check']}"})
    by_key = {ch["field"]: ch["new"] for ch in chosen if ch.get("area") == "detail"}
    ledgers = list(party.ledgers.select_related("company", "group"))
    own = [lg for lg in ledgers if lg.company_id == company.id]
    if not own:
        raise NotFound("No such customer or supplier in this company.")
    ledger = sorted(own, key=lambda lg: (lg.party_side != "supplier", lg.pk))[0]
    try:
        # The name, on the party and every ledger of it.
        if "name" in by_key:
            new = duplicates.tidy(by_key["name"])
            for lg in ledgers:
                _unique_ledger_name(lg.company, new, exclude=lg.pk)
            for lg in ledgers:
                lg.name = new
                lg.save(update_fields=["name"])
            party.name = new
            party.save(update_fields=["name"])
            ledger.refresh_from_db()
        data: dict = {}
        if "gst_type" in by_key:
            data["gst_type"] = _gst_type(by_key["gst_type"])
        for f in ("gstin", "pan"):
            if f in by_key:
                data[f] = by_key[f].upper()
        addresses = [_address_dict(a) for a in party.addresses.all()]
        contacts = [_contact_dict(c) for c in party.contacts.all()]
        billing_keys = {"address", "city", "pincode", "state"} & set(by_key)
        if billing_keys:
            billing = next((a for a in addresses if a["is_billing"]), None)
            if billing is None and addresses:
                billing = addresses[0]
            if billing is None:
                billing = {
                    **_address_dict(party.addresses.model(label="Billing")),
                    "is_billing": True,
                }
                billing["country"] = "India"
                addresses.append(billing)
            for f in ("address", "city", "pincode"):
                if f in by_key:
                    billing[f] = by_key[f]
            if "state" in by_key:
                billing["state_code"] = _state_code(by_key["state"]) or ""
        contact_keys = {"contact_name", "contact_phone", "contact_email"} & set(by_key)
        if contact_keys:
            sent = {k: v for _, k, _, v in details(party, company)}
            target = next(
                (
                    c for c in contacts
                    if _same(c["name"], sent.get("contact_name", ""))
                    and _same(c["email"], sent.get("contact_email", ""))
                ),
                None,
            )  # fmt: skip
            if target is None:
                target = {"name": "", "designation": "", "phone": "", "email": "",
                          "is_primary": not contacts, "kinds": ["accounts"]}  # fmt: skip
                contacts.append(target)
            for k, f in (("contact_name", "name"), ("contact_phone", "phone"),
                         ("contact_email", "email")):  # fmt: skip
                if k in by_key:
                    target[f] = by_key[k]
        rows = [ch for ch in chosen if ch.get("area") in ("address", "contact")]
        for ch in rows:
            v = ch.get("values", {})
            if ch["area"] == "address":
                if ch["action"] == "add":
                    addresses.append(
                        {
                            "label": v["label"] or f"Address {len(addresses) + 1}",
                            "address": v["address"], "pincode": v["pincode"], "city": v["city"],
                            "state_code": _state_code(v["state"]) or "", "country": "India",
                            "gstin": v["gstin"].upper(), "is_billing": False, "is_shipping": False,
                        }
                    )  # fmt: skip
                    continue
                target = next(
                    (a for a in addresses if _same(a["label"], ch["sent"].get("label", ""))), None
                )
                if target is None:
                    continue
                if ch["action"] == "remove":
                    addresses.remove(target)
                    continue
                target.update(
                    label=v["label"] or target["label"], address=v["address"],
                    pincode=v["pincode"], city=v["city"],
                    state_code=_state_code(v["state"]) or target["state_code"],
                    gstin=v["gstin"].upper(),
                )  # fmt: skip
            else:
                if ch["action"] == "add":
                    contacts.append(
                        {"name": v["name"], "designation": v["designation"], "phone": v["phone"],
                         "email": v["email"], "is_primary": False, "kinds": []}
                    )  # fmt: skip
                    continue
                sent = ch["sent"]
                target = next(
                    (
                        c for c in contacts
                        if _same(c["name"], sent.get("name", ""))
                        and _same(c["email"], sent.get("email", ""))
                    ),
                    None,
                )  # fmt: skip
                if target is None:
                    continue
                if ch["action"] == "remove":
                    contacts.remove(target)
                    continue
                target.update(
                    name=v["name"], designation=v["designation"], phone=v["phone"],
                    email=v["email"],
                )  # fmt: skip
        if billing_keys or any(ch["area"] == "address" for ch in rows):
            data["addresses"] = addresses
        if contact_keys or any(ch["area"] == "contact" for ch in rows):
            data["contacts"] = contacts
        if data:
            save_party(ledger, data)
        # The reply changes the party's Main bank account (or adds one); the
        # bank and branch come from the IFSC.
        if {"account_number", "ifsc"} & set(by_key):
            accounts = [
                {
                    "holder_name": a.holder_name,
                    "account_number": a.account_number,
                    "ifsc": a.ifsc,
                    "is_main": a.is_main,
                }
                for a in party.bank_accounts.all()
            ]
            main = main_bank_account(party)
            target = next(
                (a for a in accounts if main and a["account_number"] == main.account_number),
                None,
            )
            if target is None:
                target = {"holder_name": party.name, "account_number": "", "ifsc": ""}
                target["is_main"] = True
                accounts.append(target)
            if "account_number" in by_key:
                target["account_number"] = by_key["account_number"]
            if "ifsc" in by_key:
                target["ifsc"] = by_key["ifsc"].upper()
            save_bank_accounts(party, accounts)
        if "udyam" in by_key:
            doc = party.documents.filter(kind="udyam", is_active=True).first()
            doc = doc or PartyDocument(party=party, kind="udyam")
            doc.number = by_key["udyam"].upper()
            doc.full_clean()
            doc.save()
    except DjangoValidationError as exc:
        raise ValidationError({"detail": " ".join(exc.messages)}) from exc
    except ValidationError as exc:
        raise ValidationError({"detail": _flat(exc.detail)}) from exc
    now = timezone.now()
    reply.status, reply.applied_at, reply.applied_by = Reply.APPLIED, now, user
    reply.applied = [ch["key"] for ch in chosen]
    reply.save()
    v = row_for(party, lock=True)
    v.status, v.verified_at, v.verified_by = PV.VERIFIED, now, user
    v.save()
    made = [ch["label"] for ch in chosen]
    note(
        party, user,
        f"Verified from the returned file: {', '.join(made)}." if made
        else "Verified from the returned file, no changes.",
    )  # fmt: skip
    return made


# Taking a file in ------------------------------------------------------------------


def take(company, name: str, data: bytes, user) -> dict:
    """Read one returned file; the result line the screen lists."""
    out = {"file": name, "party": "", "party_id": None, "outcome": "skipped", "why": ""}
    if len(data) > MAX_FILE:
        return {**out, "why": "larger than 5 MB"}
    try:
        got = read(data)
    except BadFile as exc:
        return {**out, "why": str(exc)}
    v = PV.objects.select_related("party").filter(token=got["token"]).first()
    if v is None:
        return {**out, "why": "its code matches no party (sent from another MyERP?)"}
    party = v.party
    out.update(party=party.name, party_id=party.pk)
    if not _parties(company).filter(pk=party.pk).exists():
        return {**out, "why": "not a customer or supplier of this company"}
    if v.status == PV.VERIFIED:
        return {**out, "why": "already verified"}
    changes = _drop_unchanged(party, got["changes"])
    with tenant_atomic():
        v = row_for(party, lock=True)
        party.verification_replies.filter(status=Reply.PENDING).delete()  # the latest counts
        reply = Reply.objects.create(
            party=party, received_by=user, file_name=name[:200], data=data, changes=changes,
            checked_by=got["checked_by"][:100], confirmed=got["confirmed"],
        )  # fmt: skip
        v.replied_at = timezone.now()
        v.save(update_fields=["replied_at"])
        if not changes and got["confirmed"]:
            apply(reply, company, [], user)
            return {**out, "outcome": "verified", "why": "no changes, confirmed"}
        v.status = PV.REPLIED
        v.save()
        who = f" (checked by {got['checked_by']})" if got["checked_by"] else ""
        if changes:
            what = f"{len(changes)} change{'' if len(changes) == 1 else 's'}"
        else:
            what = 'no changes, but "Yes, checked" not picked'
        note(party, user, f"Reply received{who}: {what}.")
    return {**out, "outcome": "to_check", "why": what, "changes": len(changes)}


class RepliesUploadView(APIView):
    """POST companies/<id>/party-verification/replies/ with files: read each."""

    permission_classes = [Signed]

    def post(self, request, pk: int):
        _check(request, EDIT)
        company = _company(request, pk)
        files = request.FILES.getlist("files")
        if not files:
            raise ValidationError({"files": "Choose the returned Excel files."})
        if len(files) > 200:
            raise ValidationError({"files": "Up to 200 files at a time."})
        results = [take(company, f.name, f.read(), request.user) for f in files]
        return Response({"results": results})


def _pending(party: Party) -> Reply:
    reply = party.verification_replies.filter(status=Reply.PENDING).first()
    if reply is None:
        raise NotFound("There is no reply to check for this party.")
    return reply


class ReplyView(APIView):
    """GET companies/<id>/party-verification/<party>/reply/: the reply to check,
    each change with its check. POST {use: [keys]}: apply those changes and mark
    the party verified."""

    permission_classes = [Signed]

    def get(self, request, pk: int, party_id: int):
        _check(request, VIEW)
        company = _company(request, pk)
        party = _party(company, party_id)
        reply = _pending(party)
        v = row_for(party)
        ledger = Ledger.objects.filter(company=company, party=party).order_by("pk").first()
        return Response(
            {
                "party": party.name,
                "party_id": party.pk,
                "ledger": ledger.pk if ledger else None,
                "status": v.status,
                "status_label": LABELS[v.status],
                "received_at": reply.received_at,
                "received_by": reply.received_by.display_name if reply.received_by_id else "",
                "file_name": reply.file_name,
                "checked_by": reply.checked_by,
                "confirmed": reply.confirmed,
                "changes": [check(ch, party) for ch in reply.changes],
                "can_edit": request.user.can(EDIT),
            }
        )

    @tenant_atomic()
    def post(self, request, pk: int, party_id: int):
        _check(request, EDIT)
        company = _company(request, pk)
        party = _party(company, party_id)
        reply = _pending(party)
        keys = request.data.get("use", [])
        if not isinstance(keys, list):
            raise ValidationError({"use": "A list of the changes to use."})
        made = apply(reply, company, [str(k) for k in keys], request.user)
        return Response({"applied": made, "status": PV.VERIFIED})


class ReplyFileView(APIView):
    """GET …/<party>/reply/file/: the returned file, as received."""

    permission_classes = [Signed]

    def get(self, request, pk: int, party_id: int):
        _check(request, VIEW)
        company = _company(request, pk)
        party = _party(company, party_id)
        reply = party.verification_replies.first()
        if reply is None:
            raise NotFound("No returned file for this party.")
        response = HttpResponse(bytes(reply.data), content_type=XLSX)
        response["Content-Disposition"] = f'attachment; filename="{reply.file_name}"'
        return response
