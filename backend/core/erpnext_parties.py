"""Customers and suppliers from ERPNext (Admin › Migration Tools; preview
mockups/erpnext-entries/3, approved by Sidharth 2026-12-03).

ERPNext keeps customers, suppliers, addresses and contacts in four lists, each
exported as it is (list › Menu › Export, "Select All", Excel). Addresses and
contacts say whose they are in their "Links" table. Here they become MyERP
parties, each with a customer and/or supplier ledger in every company ticked,
saved through the Ledgers screen's own save (core.api.add_ledger), so every
row meets the form's checks.

- A customer and a supplier with the same GSTIN (or, without one, the same
  name) are one firm: ONE party with a customer ledger and a supplier ledger.
- ERPNext customers (or suppliers) with the same GSTIN are one firm's units:
  they join the first one, bringing their addresses, and the entries
  import finds the party from any of their ERPNext names.
- A party already in MyERP (found by an earlier run of this import, else by
  GSTIN, else by name) is matched, not made again: its empty fields are filled
  and its own values kept. Running the import twice changes nothing.
- Customer groups, supplier groups and payment terms are only matched to
  MyERP's ledger groups and credit terms, by name or through the name map;
  nothing is created.
- ERPNext's ID is kept as the customer or vendor number when it is a code
  (CUST-00123); otherwise MyERP numbers the party. Either way the ERPNext name
  is kept (core.MigrationLink) so the entries import finds the party.
- Opening balances stay at zero: they come with the entries.

A check or an import runs PART_SIZE parties per request, so no request runs
long; the screen goes through the parts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import ParseError, PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from core import contacts, duplicates, india
from core.api import EDIT, LedgerSerializer, Signed, _check, add_ledger, change_ledger
from core.erpnext import YES, _find, _key, _leave_out, _name_map
from core.exchange import IMPORT, read_tables
from core.models import (
    CreditTerm,
    LedgerGroup,
    MigrationLink,
    Party,
)
from tenancy.context import require_tenant, tenant_atomic

SOURCE = "erpnext"
IMPORT_LOCK = 7_240_001  # advisory lock id: one parties import at a time
PART_SIZE = 100  # parties per request: each saves a ledger or two per company
CODE_RE = re.compile(r"[A-Za-z]{1,10}[-/][A-Za-z0-9/-]*\d")

# ERPNext column headings (labels, or field names) -> what they are.
CUSTOMER = {
    "id": ("id", "name"),
    "name": ("customer name", "customer_name"),
    "group": ("customer group", "customer_group"),
    "gstin": ("gstin", "gstin/uin", "gstin / uin", "gst_in"),
    "category": ("gst category", "gst_category"),
    "pan": ("pan", "pan no", "pan_no"),
    "terms": ("default payment terms template", "payment terms template", "payment_terms"),
    "disabled": ("disabled",),
}
SUPPLIER = {
    **CUSTOMER,
    "name": ("supplier name", "supplier_name"),
    "group": ("supplier group", "supplier_group"),
}
ADDRESS = {
    "id": ("id", "name"),
    "title": ("address title", "address_title"),
    "type": ("address type", "address_type"),
    "line1": ("address line 1", "address_line1"),
    "line2": ("address line 2", "address_line2"),
    "city": ("city/town", "city"),
    "state": ("state/province", "state"),
    "pincode": ("postal code", "pincode", "pin code"),
    "country": ("country",),
    "gstin": ("gstin", "party gstin", "gstin/uin", "gstin / uin"),
    "state_number": ("gst state number", "gst_state_number"),
    "billing": ("preferred billing address", "is primary address", "is_primary_address"),
    "shipping": ("preferred shipping address", "is shipping address", "is_shipping_address"),
    "disabled": ("disabled",),
}
CONTACT = {
    "id": ("id", "name"),
    "first": ("first name", "first_name"),
    "last": ("last name", "last_name"),
    "designation": ("designation",),
    "email": ("email address", "email_id", "email id"),
    "mobile": ("mobile no", "mobile_no", "mobile number"),
    "phone": ("phone",),
    "primary": ("is primary contact", "is_primary_contact"),
}
LINKS = {
    "doctype": ("link document type (links)", "link_doctype (links)"),
    "name": ("link name (links)", "link_name (links)"),
}
CONTACT_CHILD = {
    **LINKS,
    "email": ("email id (email ids)", "email_id (email ids)"),
    "phone": (
        "number (contact numbers)",
        "phone (contact numbers)",
        "phone (phone nos)",
        "phone (contact phone)",
    ),
}
GST_CATEGORY = {
    "registered regular": Party.REGULAR,
    "registered composition": Party.COMPOSITION,
    "unregistered": Party.UNREGISTERED,
    "consumer": Party.CONSUMER,
    "sez": Party.SEZ,
    "overseas": Party.OVERSEAS,
    "deemed export": Party.REGULAR,
    "uin holders": Party.REGULAR,
    "tax deductor": Party.REGULAR,
    "input service distributor": Party.REGULAR,
}
ALL_GROUPS = {"", "all customer groups", "all supplier groups"}
STATE_CODES = {re.sub(r"[^a-z]", "", n.lower()): c for c, n in india.STATES.items()}
STATE_CODES.update({"orissa": "21", "pondicherry": "34", "jammukashmir": "01"})


@dataclass
class Side:
    """The customer or the supplier half of a party, as in ERPNext."""

    erp_id: str
    group: str
    terms: str
    file: str
    row: int


@dataclass
class Plan:
    """One MyERP party to be: from a customer, a supplier, or both."""

    name: str
    gstin: str = ""
    pan: str = ""
    category: str = ""
    customer: Side | None = None
    supplier: Side | None = None
    # More ERPNext customers or suppliers with this GSTIN (one firm's units,
    # e.g. "Coffee Day Global Limited - Pune" and "- Chennai"): joined here,
    # so their addresses and entries come to this one party.
    also: list[Side] = field(default_factory=list)
    addresses: list[dict] = field(default_factory=list)
    contacts: list[dict] = field(default_factory=list)
    problems: list[tuple[str, int, str]] = field(default_factory=list)

    @property
    def first(self) -> Side:
        return self.customer or self.supplier  # type: ignore[return-value]


def _sheet(tables, needs: set[str], what: str, how: str):
    """The header row (searched in the first 30 rows) and the rows under it."""
    if not tables:
        return None
    rows = tables[0][1]
    for i, row in enumerate(rows[:30]):
        if needs & {_key(c) for c in row}:
            return rows[i], rows[i + 1 :], i + 2  # Excel row of the first body row
    raise ParseError(f"This is not an ERPNext {what} export. {how}")


def _cell(row, at: dict, what: str) -> str:
    i = at.get(what)
    return str(row[i]).strip() if i is not None and i < len(row) and row[i] is not None else ""


def _yes(text: str) -> bool:
    return _key(text) in YES


def _phone(text: str) -> str:
    """A phone number MyERP accepts, or "" when it cannot be made one."""
    text = " ".join(text.replace("(", " ").replace(")", " ").split())
    if not text:
        return ""
    if india.PHONE_RE.match(text):
        return text[:20]
    digits = re.sub(r"\D", "", text)
    candidate = ("+" + digits) if text.startswith("+") else digits
    return candidate if india.PHONE_RE.match(candidate) and len(candidate) <= 20 else ""


def _state_code(name: str) -> str:
    return STATE_CODES.get(re.sub(r"[^a-z]", "", name.lower()), "")


def _gstin_problem(gstin: str) -> str:
    try:
        india.validate_gstin(gstin)
    except DjangoValidationError as exc:
        return f"GSTIN {gstin}: {exc.messages[0]}"
    return ""


def read(
    files: dict, options: dict
) -> tuple[list[Plan], list[tuple[str, int, str, str]], list[str], int]:
    """The four ERPNext exports as parties to be, the problems found in the
    files themselves (file, row, ERPNext name, problem), notes, and how many
    disabled ones were left out."""
    skip_disabled = bool(options.get("skip_disabled"))
    customer_groups = _name_map(options.get("map"), "customer groups")
    supplier_groups = _name_map(options.get("map"), "supplier groups")
    problems: list[tuple[str, int, str, str]] = []
    notes: list[str] = []
    skipped = 0
    plans: list[Plan] = []
    by_gstin: dict[str, Plan] = {}
    by_name: dict[str, Plan] = {}
    owner: dict[tuple[str, str], Plan] = {}  # ("customer", ERPNext ID) -> plan
    left_out: dict[str, int] = {}
    joined = {"customer": 0, "supplier": 0}

    for side, fmt, label in (
        ("customer", CUSTOMER, "Customer"),
        ("supplier", SUPPLIER, "Supplier"),
    ):
        found = _sheet(
            files.get(side),
            {fmt["name"][0], fmt["name"][1]},
            label,
            f"In ERPNext open the {label} list, Menu > Export, "
            'tick "Select All", and choose Excel.',
        )
        if found is None:
            continue
        header, body, first_row = found
        at = _find(header, fmt)
        if "id" not in at and "name" in at:
            at["id"] = at["name"]
        groups = customer_groups if side == "customer" else supplier_groups
        seen_gstin: dict[str, tuple[int, str]] = {}
        for n, row in enumerate(body):
            erp_id, name = _cell(row, at, "id"), _cell(row, at, "name") or _cell(row, at, "id")
            if not erp_id:
                continue
            excel_row = first_row + n
            if skip_disabled and _yes(_cell(row, at, "disabled")):
                skipped += 1
                continue
            group = _cell(row, at, "group")
            mapped = groups.get(_key(group), group)
            if _leave_out(mapped):
                left_out[group] = left_out.get(group, 0) + 1
                continue
            gstin = _cell(row, at, "gstin").upper().replace(" ", "")
            if gstin:
                bad = _gstin_problem(gstin)
                if bad:
                    problems.append((label, excel_row, name, bad))
                    continue
                if gstin in seen_gstin:
                    # Sidharth 2026-12-26: one firm's units are one party.
                    plan = by_gstin[gstin]
                    plan.also.append(Side(erp_id, mapped, "", label, excel_row))
                    joined[side] += 1
                    owner[(side, _key(erp_id))] = plan
                    if erp_id != name:
                        owner.setdefault((side, _key(name)), plan)
                    continue
                seen_gstin[gstin] = (excel_row, name)
            plan = by_gstin.get(gstin) if gstin else None
            if plan is None:
                plan = by_name.get(_key(name))
                if plan is not None and plan.gstin and gstin and plan.gstin != gstin:
                    problems.append(
                        (
                            label,
                            excel_row,
                            name,
                            f"The {'customer' if side == 'supplier' else 'supplier'} of the same "
                            f"name has GSTIN {plan.gstin}. Give them the same GSTIN, "
                            "or different names.",
                        )
                    )
                    continue
            if plan is not None and getattr(plan, side) is not None:
                problems.append(
                    (label, excel_row, name, f'There is already a {side} named "{plan.name}".')
                )
                continue
            if plan is None:
                plan = Plan(name=duplicates.tidy(name))
                plans.append(plan)
                by_name[_key(name)] = plan
            if gstin and not plan.gstin:
                plan.gstin = gstin
                by_gstin[gstin] = plan
            pan = _cell(row, at, "pan").upper()
            plan.pan = plan.pan or pan
            plan.category = plan.category or _key(_cell(row, at, "category"))
            setattr(
                plan,
                side,
                Side(erp_id, mapped, _cell(row, at, "terms"), label, excel_row),
            )
            owner[(side, _key(erp_id))] = plan
            if erp_id != name:
                owner.setdefault((side, _key(name)), plan)

    def plan_of(doctype: str, name: str) -> Plan | None:
        side = {"customer": "customer", "supplier": "supplier"}.get(_key(doctype))
        return owner.get((side, _key(name))) if side else None

    # Addresses: a row with an ID starts one; rows under it may add more links.
    found = _sheet(
        files.get("address"),
        {"address line 1", "address_line1"},
        "Address",
        'In ERPNext open the Address list, Menu > Export, tick "Select All" and the '
        'child table "Links", and choose Excel.',
    )
    if found is not None:
        header, body, first_row = found
        at, links = _find(header, ADDRESS), _find(header, LINKS)
        if "doctype" not in links:
            raise ParseError(
                'The Address export has no "Links" table, so MyERP cannot tell '
                "whose each address is. "
                'Tick the child table "Links" when exporting.'
            )
        current = None
        for n, row in enumerate(body):
            if _cell(row, at, "id"):
                if skip_disabled and _yes(_cell(row, at, "disabled")):
                    current = None
                    continue
                current = (first_row + n, row)
            if current is None:
                continue
            plan = plan_of(_cell(row, links, "doctype"), _cell(row, links, "name"))
            if plan is None:
                continue
            excel_row, head = current
            if any(x["_id"] == excel_row for x in plan.addresses):
                continue  # linked to both the customer and the supplier of one firm
            line = ", ".join(x for x in (_cell(head, at, "line1"), _cell(head, at, "line2")) if x)
            state = _cell(head, at, "state_number") or _state_code(_cell(head, at, "state"))
            country = _cell(head, at, "country") or "India"
            gstin = _cell(head, at, "gstin").upper().replace(" ", "")
            label = (_cell(head, at, "type") or _cell(head, at, "title") or "Address")[:55]
            link = _key(_cell(row, links, "name"))
            if any(_key(s.erp_id) == link for s in plan.also):
                # A joined unit's address is named after the unit.
                label = (_cell(head, at, "title") or label)[:55]
            taken = {a["label"].lower() for a in plan.addresses}
            k = 2
            base = label
            while label.lower() in taken:
                label = f"{base} {k}"
                k += 1
            plan.addresses.append(
                {
                    "label": label,
                    "address": line or _cell(head, at, "city") or label,
                    "pincode": re.sub(r"\s", "", _cell(head, at, "pincode")),
                    "city": _cell(head, at, "city")[:100],
                    "state_code": state if state in india.STATES else "",
                    "country": country[:60],
                    "gstin": gstin if gstin and gstin != plan.gstin else "",
                    "is_billing": _yes(_cell(head, at, "billing")),
                    "is_shipping": _yes(_cell(head, at, "shipping")),
                    "_row": excel_row,
                    "_gstin": gstin,
                    "_id": excel_row,
                }
            )

    # Contacts, the same way; emails and numbers may be in their own tables.
    found = _sheet(
        files.get("contact"),
        {"first name", "first_name"},
        "Contact",
        'In ERPNext open the Contact list, Menu > Export, tick "Select All" and '
        'the child tables "Links", '
        '"Email IDs" and "Contact Numbers", and choose Excel.',
    )
    dropped_phones = 0
    if found is not None:
        header, body, first_row = found
        at, child = _find(header, CONTACT), _find(header, CONTACT_CHILD)
        if "doctype" not in child:
            raise ParseError(
                'The Contact export has no "Links" table, so MyERP cannot tell '
                "whose each contact is. "
                'Tick the child table "Links" when exporting.'
            )
        current = None  # the contact being read: dict, and the plans it belongs to
        contacts: list[tuple[dict, list[Plan]]] = []
        for n, row in enumerate(body):
            if _cell(row, at, "id"):
                name = " ".join(x for x in (_cell(row, at, "first"), _cell(row, at, "last")) if x)
                current = (
                    {
                        "name": (name or _cell(row, at, "id"))[:100],
                        "designation": _cell(row, at, "designation")[:60],
                        "phones": [_cell(row, at, "mobile"), _cell(row, at, "phone")],
                        "email": _cell(row, at, "email"),
                        "is_primary": _yes(_cell(row, at, "primary")),
                        "_row": first_row + n,
                    },
                    [],
                )
                contacts.append(current)
            if current is None:
                continue
            plan = plan_of(_cell(row, child, "doctype"), _cell(row, child, "name"))
            if plan is not None and plan not in current[1]:
                current[1].append(plan)
            if _cell(row, child, "email") and not current[0]["email"]:
                current[0]["email"] = _cell(row, child, "email")
            if _cell(row, child, "phone"):
                current[0]["phones"].append(_cell(row, child, "phone"))
        for contact, owners in contacts:
            raw = [p for p in contact.pop("phones") if p]
            phone = next((x for x in (_phone(p) for p in raw) if x), "")
            if raw and not phone:
                dropped_phones += 1
            email = contact["email"].strip()
            try:
                from django.core.validators import validate_email

                if email:
                    validate_email(email)
            except DjangoValidationError:
                email = ""
            for plan in owners:
                if contact["name"].lower() in {c["name"].lower() for c in plan.contacts}:
                    continue
                plan.contacts.append({**contact, "phone": phone, "email": email[:254]})

    for plan in plans:
        for flag in ("is_billing", "is_shipping"):
            ticked = False
            for a in plan.addresses:
                if a[flag] and ticked:
                    a[flag] = False
                ticked = ticked or a[flag]
        if plan.addresses and not any(a["is_billing"] for a in plan.addresses):
            plan.addresses[0]["is_billing"] = True
        if not plan.gstin:
            # ERPNext (India Compliance) may keep the GSTIN on the address only.
            billing = next((a for a in plan.addresses if a["is_billing"]), None)
            if billing and billing["_gstin"] and not _gstin_problem(billing["_gstin"]):
                plan.gstin = billing["_gstin"]
                billing["gstin"] = ""
        primary = False
        for c in plan.contacts:
            if c["is_primary"] and primary:
                c["is_primary"] = False
            primary = primary or c["is_primary"]

    if dropped_phones:
        notes.append(
            f"{dropped_phones} contact phone number{'s' if dropped_phones != 1 else ''} "
            "could not be "
            "read as a phone number and were left out; the contacts came across without them."
        )
    if skipped:
        notes.append(f"{skipped} disabled customers or suppliers left out, as asked.")
    for group, n in left_out.items():
        notes.append(f'{n} in "{group}" left out, as the name map says.')
    for side, n in joined.items():
        if n:
            notes.append(
                f"{n} {side}{'s' if n != 1 else ''} share a GSTIN with another {side} and "
                "were joined to it: one party, with their addresses, and their entries "
                "come to its ledger."
            )
    return plans, problems, notes, skipped


def _gst_type(plan: Plan) -> str:
    kind = GST_CATEGORY.get(plan.category)
    if kind is None:
        kind = Party.REGULAR if plan.gstin else Party.UNREGISTERED
    if kind in Party.NEEDS_GSTIN and not plan.gstin:
        kind = Party.UNREGISTERED
    return kind


def _flatten(detail, prefix: str = "") -> list[str]:
    """A DRF error (nested dicts and lists) as plain sentences."""
    if isinstance(detail, dict):
        out = []
        for key, value in detail.items():
            if key in ("existing",):
                continue
            out += _flatten(value, prefix)
        return out
    if isinstance(detail, list):
        out = []
        for value in detail:
            out += _flatten(value, prefix)
        return out
    return [str(detail)]


def _find_party(plan: Plan) -> Party | None:
    for side in (plan.customer, plan.supplier):
        if side is None:
            continue
        link = MigrationLink.objects.filter(
            source=SOURCE, doctype=side.file, name=side.erp_id, record_type="party"
        ).first()
        if link is not None:
            party = Party.objects.filter(pk=link.record_id).first()
            if party is not None:
                return party
    if plan.gstin:
        party = Party.objects.filter(gstin=plan.gstin).first()
        if party is not None:
            return party
    return duplicates.same_name(Party.objects.all(), plan.name)


def _group(company, side: str, name: str) -> LedgerGroup:
    code = "sundry_debtors" if side == "customer" else "sundry_creditors"
    if _key(name) in ALL_GROUPS:
        group = company.ledger_groups.filter(code=code).first()
    else:
        group = duplicates.same_name(company.ledger_groups.all(), name)
    word = "Customer" if side == "customer" else "Supplier"
    under = "Sundry Debtors" if side == "customer" else "Sundry Creditors"
    if group is None:
        raise ValidationError(
            f'{word} group "{name}" is not in the name map and {company.name} has no ledger group '
            "of that name."
        )
    top = group
    while top is not None and top.code != code:
        top = top.parent
    if top is None:
        raise ValidationError(
            f'{company.name}\'s ledger group "{group.name}" is not under {under}.'
        )
    return group


def _credit_term(plan: Plan, terms_map: dict) -> CreditTerm | None:
    names = [s.terms for s in (plan.customer, plan.supplier) if s is not None and s.terms]
    if not names:
        return None
    name = terms_map.get(_key(names[0]), names[0])
    term = duplicates.same_name(CreditTerm.objects.all(), name)
    if term is None:
        raise ValidationError(
            f'Payment terms "{names[0]}" are not in the name map and MyERP has no '
            "credit terms of that name."
        )
    return term


def _number(side: Side, name: str, field_name: str, party: Party | None) -> str:
    """ERPNext's ID as the customer or vendor number when it is a code."""
    if party is not None and getattr(party, field_name):
        return ""
    if side.erp_id == name or not CODE_RE.fullmatch(side.erp_id) or len(side.erp_id) > 20:
        return ""
    number = side.erp_id.upper()
    if Party.objects.filter(**{field_name: number}).exclude(pk=getattr(party, "pk", None)).exists():
        return ""
    return number


def save_plan(request, plan: Plan, companies, terms_map: dict) -> str:
    """Make or match the party and its ledgers. Returns "new" or "matched"."""
    party = _find_party(plan)
    state = "matched" if party is not None else "new"
    term = _credit_term(plan, terms_map)
    added = False
    for company in companies:
        for side_name in ("customer", "supplier"):
            side = getattr(plan, side_name)
            if side is None:
                continue
            group = _group(company, side_name, side.group)
            if (
                party is not None
                and party.ledgers.filter(company=company, party_side=side_name).exists()
            ):
                continue
            name = party.name if party is not None else plan.name
            clash = duplicates.same_name(company.ledgers.all(), name)
            if clash is not None and party is not None and clash.party_id == party.pk:
                name = f"{name} ({side_name.capitalize()})"
            number_field = "customer_number" if side_name == "customer" else "vendor_number"
            details = _party_details(plan, party, term)
            number = _number(side, plan.name, number_field, party)
            if number:
                details[number_field] = number
            data = {"name": name, "group": group.pk, "party": details}
            if party is not None:
                data["party_id"] = party.pk
            serializer = LedgerSerializer(data=data, context={"request": request})
            serializer.is_valid(raise_exception=True)
            ledger = add_ledger(request, company, serializer.validated_data)
            party = Party.objects.get(pk=ledger.party_id)
            added = True
    if state == "matched" and not added:
        # Every ledger was there already: still fill in what the party lacks.
        details = _party_details(plan, party, term)
        ledger = party.ledgers.select_related("company", "group").first()
        if details and ledger is not None:
            serializer = LedgerSerializer(
                ledger, data={"party": details}, partial=True, context={"request": request}
            )
            serializer.is_valid(raise_exception=True)
            change_ledger(request, ledger, serializer.validated_data)
    if party is not None:
        for side in (plan.customer, plan.supplier, *plan.also):
            if side is not None:
                MigrationLink.objects.update_or_create(
                    source=SOURCE,
                    doctype=side.file,
                    name=side.erp_id,
                    defaults={"record_type": "party", "record_id": party.pk},
                )
    return state


def _party_details(plan: Plan, party: Party | None, term) -> dict:
    """The party fields to send: all of them for a new party; for one already
    in MyERP only those it has empty, so its own values are kept."""
    pan = plan.pan or (plan.gstin[2:12] if plan.gstin else "")
    values = {
        "gst_type": _gst_type(plan),
        "gstin": plan.gstin,
        "pan": pan if india.PAN_RE.match(pan or "") else "",
        "credit_term": term.pk if term is not None else None,
    }
    if plan.gstin:
        values["state_code"] = plan.gstin[:2]
    else:
        billing = next((a for a in plan.addresses if a["is_billing"]), None)
        if billing is not None and billing["country"].strip().lower() not in ("", "india"):
            values["country"] = billing["country"]
            values["state_code"] = ""
            if values["gst_type"] == Party.UNREGISTERED:
                values["gst_type"] = Party.OVERSEAS
        elif billing is not None and billing["state_code"]:
            values["state_code"] = billing["state_code"]
    addresses = [{k: v for k, v in a.items() if not k.startswith("_")} for a in plan.addresses]
    contacts = [{k: v for k, v in c.items() if not k.startswith("_")} for c in plan.contacts]
    if party is None:
        return {**values, "addresses": addresses, "contacts": contacts}
    out = {}
    for key, value in values.items():
        current = getattr(party, key + "_id" if key == "credit_term" else key)
        if value and not current:
            out[key] = value
    if "gstin" in out and party.gst_type == Party.UNREGISTERED:
        out["gst_type"] = values["gst_type"]
    else:
        out.pop("gst_type", None)
    if addresses and not party.addresses.exists():
        out["addresses"] = addresses
    if contacts and not party.contacts.exists():
        out["contacts"] = contacts
    return out


class Rollback(Exception):
    pass


def run(request, files: dict, options: dict, companies, commit: bool) -> dict:
    """Check (or import) one part of the parties."""
    from core.numbering import follow_numbers

    plans, file_problems, notes, skipped = read(files, options)
    terms_map = _name_map(options.get("map"), "payment terms")
    try:
        part = max(int(options.get("part") or 0), 0)
    except (TypeError, ValueError):
        raise ParseError("Say which part of the files to read.") from None
    parts = max((len(plans) + PART_SIZE - 1) // PART_SIZE, 1)
    if part >= parts:
        raise ParseError(f"The files have {parts} part(s) only.")
    mine = plans[part * PART_SIZE : (part + 1) * PART_SIZE]
    problems = list(file_problems) if part == 0 else []
    counts = {"new": 0, "matched": 0, "joined": 0}
    try:
        with tenant_atomic():
            if commit:
                # One import at a time (2026-12-28: a second run of the same
                # part, from another tab, collided with the first). A second
                # run waits here, then finds the first one's parties.
                from django.db import connections

                with connections[require_tenant().db_alias].cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_xact_lock(%s)", [IMPORT_LOCK])
            for plan in mine:
                side = plan.first
                try:
                    with tenant_atomic():
                        # A phone already another person's stays as Other Phone.
                        with contacts.lenient():
                            counts[save_plan(request, plan, companies, terms_map)] += 1
                        if plan.customer and plan.supplier:
                            counts["joined"] += 1
                except (ValidationError, DjangoValidationError) as exc:
                    detail = (
                        getattr(exc, "detail", None)
                        or getattr(exc, "message_dict", None)
                        or exc.messages
                    )
                    for message in dict.fromkeys(_flatten(detail)):
                        problems.append((side.file, side.row, plan.name, message))
            if commit and problems:
                raise Rollback
            if commit:
                parties = Party.objects.all()
                follow_numbers("customer", parties.values_list("customer_number", flat=True))
                follow_numbers("vendor", parties.values_list("vendor_number", flat=True))
            else:
                raise Rollback
    except Rollback:
        pass
    return {
        **counts,
        "skipped": skipped if part == 0 else 0,
        "parties": len(plans),
        "part": part,
        "parts": parts,
        "saved": commit and not problems,
        "errors": [{"file": f, "row": r, "name": n, "problem": p} for f, r, n, p in problems],
        "notes": notes if part == 0 else [],
    }


FILES = ("customer", "supplier", "address", "contact")
MAX_BYTES = 20 * 1024 * 1024


class ErpnextPartiesView(APIView):
    """POST multipart files customer, supplier, address, contact (any of the
    first two at least), map (optional), companies (comma-separated ids),
    skip_disabled, part, commit ("1" saves)."""

    permission_classes = [Signed]
    parser_classes = [MultiPartParser]

    def post(self, request):
        _check(request, EDIT)
        if not request.user.can(IMPORT):
            raise PermissionDenied("Your role does not allow importing from a file.")
        if not require_tenant().migration_tools:
            raise PermissionDenied(
                "Migration Tools are switched off for your group. Ask MyERP support."
            )
        files: dict = {}
        for key in (*FILES, "map"):
            upload = request.FILES.get(key)
            if upload is None:
                continue
            if upload.size > MAX_BYTES:
                raise ParseError(f"The {key} file is too big; at most 20 MB.")
            files[key] = read_tables(upload.name, upload.read())
        if "customer" not in files and "supplier" not in files:
            raise ParseError("Choose ERPNext's Customer export, its Supplier export, or both.")
        from core.companies import visible_companies

        ids = [
            int(x)
            for x in str(request.data.get("companies") or "").split(",")
            if x.strip().isdigit()
        ]
        companies = list(visible_companies(request.user).filter(pk__in=ids).order_by("name"))
        if not ids or len(companies) != len(set(ids)):
            raise ValidationError({"companies": ["Tick the companies to make the ledgers in."]})
        options = {
            "map": files.pop("map", None),
            "skip_disabled": request.data.get("skip_disabled") == "1",
            "part": request.data.get("part") or "0",
        }
        return Response(run(request, files, options, companies, request.data.get("commit") == "1"))
