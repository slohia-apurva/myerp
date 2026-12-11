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
from django.db.models.functions import Lower
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import duplicates, exchange, paging
from core.api import EDIT, VIEW, Signed, _check
from core.models import Contact, Party, PartyContact, phone_key
from tenancy.context import tenant_atomic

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


def _picker(params) -> list[dict]:
    """?q=text: the first contacts whose name, phone or email holds every word
    typed, with the parties each is already contact for, for the party
    Contacts box's "Add Contact" picker."""
    rows = Contact.objects.filter(is_active=True)
    for word in params.get("q", "").split():
        digits = phone_key(word)
        match = Q(name__icontains=word) | Q(email__icontains=word)
        if digits:
            match |= Q(phone_key__contains=digits) | Q(other_phone__contains=word)
        rows = rows.filter(match)
    found = list(rows.order_by("name", "pk")[:SEARCH_LIMIT])
    parties: dict[int, list[dict]] = {c.pk: [] for c in found}
    for link in (
        PartyContact.objects.filter(contact__in=found)
        .select_related("party")
        .order_by("party__name")
    ):
        parties[link.contact_id].append({"id": link.party_id, "name": link.party.name})
    return [
        {"id": c.pk, "name": c.name, "phone": c.phone, "email": c.email, "parties": parties[c.pk]}
        for c in found
    ]


# The Contacts screen (Masters › Accounts › Contacts, preview 2 and 3) -------------


class ContactSerializer(serializers.ModelSerializer):
    party_count = serializers.IntegerField(read_only=True, default=0)
    parties = serializers.SerializerMethodField()

    def get_parties(self, c) -> list[dict]:
        """Each party this person is contact for, with its ledgers (to open it)."""
        out = []
        for link in c.links.all():
            party = link.party
            out.append(
                {
                    "party": party.pk,
                    "name": party.name,
                    "designation": link.designation,
                    "is_primary": link.is_primary,
                    "kinds": list(link.kinds or []),
                    "ledgers": [
                        {"id": led.pk, "company": led.company_id, "side": led.party_side}
                        for led in party.ledgers.all()
                    ],
                }
            )
        return sorted(out, key=lambda x: x["name"].lower())

    class Meta:
        model = Contact
        fields = [
            "id",
            "name",
            "phone",
            "email",
            "other_phone",
            "notes",
            "is_active",
            "party_count",
            "parties",
        ]


def _contacts():
    return Contact.objects.annotate(party_count=Count("links")).prefetch_related(
        "links__party__ledgers"
    )


def save_contact(contact: Contact, data: dict) -> Contact:
    """The Contacts screen's (and its import's) save. A name may repeat (two
    people can be called Rahul: "Show Possible Duplicates" lists them); a phone
    may not. Changes reach every party's line (Contact.save)."""
    if "name" in data:
        data["name"] = duplicates.tidy(data["name"])
    for field in ("name", "phone", "email", "other_phone", "notes", "is_active"):
        if field in data:
            value = data[field]
            setattr(contact, field, value.strip() if isinstance(value, str) else value)
    owner = phone_owner(contact.phone, exclude=contact.pk)
    if owner is not None:
        duplicates.refuse(
            "phone",
            f'{contact.phone} is already the phone number of the contact "{owner.name}".',
            owner,
            "contact",
        )
    try:
        contact.full_clean(validate_constraints=False)
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict) from exc
    contact.save()
    return contact


exchange.register(
    exchange.Master(
        key="contacts",
        label="Contacts",
        noun="contact",
        serializer=ContactSerializer,
        queryset=lambda ctx: Contact.objects.order_by("name", "pk"),
        save=lambda ctx, contact, data: save_contact(contact or Contact(), data),
        search=lambda ctx, rows, params: _search(rows, params),
        exclude=("party_count", "parties"),
        labels={"other_phone": "Other phone"},
    )
)

SEARCHES = {
    "name": ["name"],
    "phone": ["phone", "other_phone"],
    "email": ["email"],
    "parties": ["links__party__name"],
    "notes": ["notes"],
}
SORTS = {
    "name": "name",
    "phone": "phone",
    "email": "email",
    "parties": "party_count",
    "notes": "notes",
}


def _search(rows, params):
    rows = paging.search(rows, params, SEARCHES).distinct()
    if params.get("duplicates") == "1":
        rows = rows.filter(possible_duplicates())
    return rows


def possible_duplicates() -> Q:
    """Contacts that may be one person kept twice: the same name (capitals and
    spaces aside), or the same email under another contact."""
    names = (
        Contact.objects.annotate(key=Lower("name"))
        .values("key")
        .annotate(n=Count("pk"))
        .filter(n__gt=1)
        .values("key")
    )
    mails = (
        Contact.objects.exclude(email="")
        .annotate(key=Lower("email"))
        .values("key")
        .annotate(n=Count("pk"))
        .filter(n__gt=1)
        .values("key")
    )
    return Q(pk__in=Contact.objects.annotate(key=Lower("name")).filter(key__in=names)) | Q(
        pk__in=Contact.objects.annotate(key=Lower("email")).filter(key__in=mails)
    )


class ContactListView(APIView):
    """GET ?q=: the Add Contact picker. GET ?page=N: one page of 25 for the
    Contacts screen (column searches, ?duplicates=1 for Possible Duplicates).
    POST: add a contact."""

    permission_classes = [Signed]

    def get(self, request):
        _check(request, VIEW)
        params = request.query_params
        if "q" in params:
            return Response(_picker(params))
        rows = _search(_contacts(), params)
        then = ("name", "pk")
        if params.get("duplicates") == "1":
            # Look-alikes next to each other.
            rows = rows.annotate(lname=Lower("name"))
            then = ("lname", "email", "pk")
        return Response(
            paging.one_page(
                rows,
                params,
                lambda shown: ContactSerializer(shown, many=True).data,
                sorts=SORTS,
                then=then,
            )
        )

    @tenant_atomic()
    def post(self, request):
        _check(request, EDIT)
        serializer = ContactSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        contact = save_contact(Contact(), dict(serializer.validated_data))
        return Response(
            ContactSerializer(_contacts().get(pk=contact.pk)).data,
            status=status.HTTP_201_CREATED,
        )


class ContactDetailView(APIView):
    """Contacts are never deleted from here, only disabled (or merged)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        contact = _contacts().filter(pk=pk).first()
        if contact is None:
            raise NotFound("No such contact.")
        return Response(ContactSerializer(contact).data)

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, EDIT)
        contact = Contact.objects.select_for_update().filter(pk=pk).first()
        if contact is None:
            raise NotFound("No such contact.")
        serializer = ContactSerializer(contact, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        save_contact(contact, dict(serializer.validated_data))
        return Response(ContactSerializer(_contacts().get(pk=contact.pk)).data)


def merge(keep: Contact, other: Contact, take: dict[str, str]) -> Contact:
    """Make two contacts one (preview 3): `keep` stays, with each of name, phone
    and email taken from whichever `take` says ("keep" or "other"); `other`'s
    parties move to it and `other` goes. A phone not kept becomes Other Phone
    when that is empty. The same party on both becomes one line, types joined;
    orders that mailed the dropped line now name the kept one."""
    from buying.models import PurchaseOrder
    from selling.models import SalesOrder

    if keep.pk == other.pk:
        raise ValidationError({"other": ["Pick another contact to merge with."]})
    values = {
        f: getattr(other if take.get(f) == "other" else keep, f) for f in ("name", "phone", "email")
    }
    dropped = other.phone if values["phone"] != other.phone else keep.phone
    other.phone = ""  # its number may move to keep: free it first
    other.save()
    keep.name, keep.phone, keep.email = values["name"], values["phone"], values["email"]
    if dropped and phone_key(dropped) != phone_key(keep.phone) and not keep.other_phone:
        keep.other_phone = dropped
    if not keep.other_phone:
        keep.other_phone = other.other_phone
    keep.notes = "; ".join(x for x in (keep.notes, other.notes) if x)[:300]
    mine = {link.party_id: link for link in keep.links.all()}
    for link in list(other.links.all()):
        same = mine.get(link.party_id)
        if same is None:
            link.contact = keep
            link.save()
            continue
        same.kinds = list(dict.fromkeys([*(same.kinds or []), *(link.kinds or [])]))
        same.is_primary = same.is_primary or link.is_primary
        same.designation = same.designation or link.designation
        same.save()
        for model, fields in (
            (PurchaseOrder, ("mail_to", "whatsapp_to")),
            (SalesOrder, ("mail_to",)),
        ):
            for field in fields:
                for order in model.objects.filter(**{f"{field}__contains": [link.pk]}):
                    ids = [same.pk if x == link.pk else x for x in getattr(order, field)]
                    setattr(order, field, list(dict.fromkeys(ids)))
                    order.save(update_fields=[field])
        link.delete()
    other.delete()
    keep.save()  # every party's line follows (Contact.save)
    return keep


class ContactMergeView(APIView):
    """POST /contacts/<id>/merge/ {other, name, phone, email}: merge `other`
    into this contact; each field says "keep" or "other"."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, EDIT)
        found = {c.pk: c for c in Contact.objects.select_for_update().filter(
            pk__in=[pk, request.data.get("other") or 0]
        )}  # fmt: skip
        if pk not in found:
            raise NotFound("No such contact.")
        other = found.get(request.data.get("other"))
        if other is None:
            raise ValidationError({"other": ["Pick the contact to merge with."]})
        take = {f: request.data.get(f, "keep") for f in ("name", "phone", "email")}
        keep = merge(found[pk], other, take)
        return Response(ContactSerializer(_contacts().get(pk=keep.pk)).data)
