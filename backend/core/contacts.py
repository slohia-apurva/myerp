"""Shared contacts (Sidharth, 2026-12-11, mockups/shared-contacts).

One person is kept once, as a Contact, and linked to every customer or
supplier they deal for (PartyContact). The party's Contacts box picks an
existing contact or makes a new one; a name, phone or email changed there
changes on every party linked to that person. Designation and contact types
(Main, Accounting…) stay with each party's link.

A phone number belongs to one contact only. An email may repeat (a firm's
accounts@ mailbox read by two people). A row saved without a picked contact
(typed by hand, or from an import, a reply file or the ERPNext move) joins
the contact that already has its phone, or its email under the same name.
When the phone is another person's the screen and Excel imports refuse,
naming that contact; the ERPNext move (lenient) keeps the number as that
row's "Other Phone" instead, so a whole party is not lost over it.
"""

import contextlib
from contextvars import ContextVar

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count, Q
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import duplicates
from core.models import Contact, Party, PartyContact, phone_key

SEARCH_LIMIT = 20


_lenient: ContextVar[bool] = ContextVar("contacts_lenient", default=False)


@contextlib.contextmanager
def lenient():
    """Within this, a typed phone that is another person's becomes the row's
    Other Phone instead of refusing the save (the ERPNext move)."""
    token = _lenient.set(True)
    try:
        yield
    finally:
        _lenient.reset(token)


def _same_person(a: str, b: str) -> bool:
    return duplicates.tidy(a).casefold() == duplicates.tidy(b).casefold()


def phone_owner(phone: str, exclude: int | None = None) -> Contact | None:
    key = phone_key(phone)
    if not key:
        return None
    rows = Contact.objects.exclude(pk=exclude) if exclude else Contact.objects.all()
    return rows.filter(phone_key=key).first()


def find(name: str, phone: str, email: str) -> Contact | None:
    """The contact a typed row means: the one with its phone, else the one
    with its email and the same name."""
    if (hit := phone_owner(phone)) is not None:
        return hit
    if email:
        for hit in Contact.objects.filter(email__iexact=email):
            if _same_person(hit.name, name):
                return hit
    return None


def _refuse(i: int, field: str, message: str) -> None:
    raise ValidationError({"party": {"contacts": {i: {field: [message]}}}})


def _taken(i: int, phone: str, owner: Contact) -> None:
    _refuse(
        i,
        "phone",
        f'{phone} is already the phone number of the contact "{owner.name}". '
        f'Pick "{owner.name}" under "Add Contact" instead, or change the number.',
    )


def save_party_contacts(party: Party, rows: list[dict]) -> None:
    """Make the party's contacts these rows, in order. A row with `contact`
    edits that shared person (changing every party it is on); one without is
    matched by phone or email, else a new contact is made. Links not in the
    rows are taken off this party; the contacts themselves stay."""
    if sum(1 for c in rows if c.get("is_primary")) > 1:
        raise ValidationError({"party": {"contacts": ["Tick only one main contact."]}})
    links = {link.contact_id: link for link in party.contacts.all()}
    kept: set[int] = set()
    for i, row in enumerate(rows):
        name = duplicates.tidy(row.get("name"))
        phone = (row.get("phone") or "").strip()
        email = (row.get("email") or "").strip()
        other_phone = ""
        contact = None
        if row.get("contact"):
            contact = Contact.objects.filter(pk=row["contact"]).first()
            if contact is None:
                _refuse(i, "name", "This contact is no longer there. Pick it again.")
        else:
            match = find(name, phone, email)
            if match is not None and name and not _same_person(name, match.name):
                if not _lenient.get():
                    _taken(i, phone, match)
                other_phone, phone, match = phone, "", find(name, "", email)
            if match is not None:
                # The same person typed again: join them, filling only what was empty.
                contact = match
                name = match.name
                phone = match.phone or phone
                email = match.email or email
        if contact is not None and contact.pk in kept:
            _refuse(i, "name", f'"{contact.name}" is listed twice.')
        owner = phone_owner(phone, exclude=contact.pk if contact else None)
        if owner is not None:
            _taken(i, phone, owner)
        if contact is None:
            contact = Contact()
        contact.name, contact.phone, contact.email = name, phone, email
        if other_phone and not contact.other_phone:
            contact.other_phone = other_phone
        try:
            contact.full_clean(validate_constraints=False)
        except DjangoValidationError as exc:
            raise ValidationError({"party": {"contacts": {i: exc.message_dict}}}) from exc
        contact.save()
        link = links.get(contact.pk) or PartyContact(party=party, contact=contact)
        link.name, link.phone, link.email = contact.name, contact.phone, contact.email
        link.designation = (row.get("designation") or "").strip()
        link.is_primary = bool(row.get("is_primary"))
        link.kinds = row.get("kinds") or []
        try:
            link.full_clean(exclude=["party", "contact"], validate_constraints=False)
        except DjangoValidationError as exc:
            raise ValidationError({"party": {"contacts": {i: exc.message_dict}}}) from exc
        link.save()
        kept.add(contact.pk)
    party.contacts.exclude(contact_id__in=kept).delete()


def link_for_new(link: PartyContact) -> None:
    """A PartyContact saved without a contact (older code paths, tests): join
    the contact with its phone or email, else make one from its own details."""
    match = find(link.name, link.phone, link.email)
    if match is not None and link.name and not _same_person(match.name, link.name):
        match = None
    if match is None:
        mine = phone_owner(link.phone) is None
        match = Contact(
            name=link.name,
            phone=link.phone if mine else "",
            other_phone="" if mine else link.phone,
            email=link.email,
        )
        match.save()
    link.contact = match
    link.name, link.phone, link.email = match.name, match.phone, match.email


class ContactSearchView(APIView):
    """GET /contacts/?q=text: the first contacts whose name, phone or email
    holds every word typed, with the parties each is already contact for, for
    the party Contacts box's "Add Contact" picker."""

    def get(self, request):
        from core.api import VIEW, _check

        _check(request, VIEW)
        rows = Contact.objects.filter(is_active=True)
        for word in request.query_params.get("q", "").split():
            digits = phone_key(word)
            match = Q(name__icontains=word) | Q(email__icontains=word)
            if digits:
                match |= Q(phone_key__contains=digits) | Q(other_phone__contains=word)
            rows = rows.filter(match)
        rows = rows.annotate(n=Count("links")).order_by("name", "pk")[:SEARCH_LIMIT]
        found = list(rows)
        parties: dict[int, list[dict]] = {c.pk: [] for c in found}
        for link in (
            PartyContact.objects.filter(contact__in=found)
            .select_related("party")
            .order_by("party__name")
        ):
            parties[link.contact_id].append({"id": link.party_id, "name": link.party.name})
        return Response(
            [
                {
                    "id": c.pk,
                    "name": c.name,
                    "phone": c.phone,
                    "email": c.email,
                    "parties": parties[c.pk],
                }
                for c in found
            ]
        )
