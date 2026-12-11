"""Shared contacts: one person linked to many customers and suppliers
(Sidharth, 2026-12-11, mockups/shared-contacts)."""

import importlib

import pytest

from core import contacts
from core.models import Contact, Party, PartyContact
from tenancy.context import use_tenant
from tests.test_parties import accountant, add_ledger, call, company  # noqa: F401

pytestmark = pytest.mark.django_db(databases="__all__")

PARTY = {"gst_type": "unregistered", "state_code": "27"}


def new_party(client, company, name, rows):  # noqa: F811
    response = add_ledger(
        client, company, "Sundry Creditors", name=name, party={**PARTY, "contacts": rows}
    )
    return response


def test_picked_contact_is_shared_and_edited_once(accountant, company, alpha):  # noqa: F811
    one = new_party(
        accountant,
        company,
        "Sumik Tea",
        [{"name": "Sourav", "phone": "+91 79802 40810", "email": "s@sumik.in", "is_primary": True}],
    )
    assert one.status_code == 201, one.json()
    sourav = one.json()["party"]["contacts"][0]
    assert sourav["contact"] and sourav["shared_with"] == []

    # The second party picks the same person, with its own designation and type.
    two = new_party(
        accountant,
        company,
        "Sumik Exports",
        [{"contact": sourav["contact"], "name": "Sourav", "phone": "+91 79802 40810",
          "email": "s@sumik.in", "designation": "Partner", "kinds": ["sales"]}],
    )  # fmt: skip
    assert two.status_code == 201, two.json()
    row = two.json()["party"]["contacts"][0]
    assert row["contact"] == sourav["contact"]
    assert row["shared_with"] == ["Sumik Tea"]
    assert row["designation"] == "Partner" and row["kinds"] == ["sales"]

    # A new phone typed on the second party changes it on the first too.
    change = {
        "party": {"contacts": [{**row, "phone": "+91 79802 40899", "name": "Sourav Sengupta"}]}
    }
    assert call(accountant, "patch", f"ledgers/{two.json()['id']}/", change).status_code == 200
    first = call(accountant, "get", f"ledgers/{one.json()['id']}/").json()["party"]["contacts"][0]
    assert (first["name"], first["phone"]) == ("Sourav Sengupta", "+91 79802 40899")
    assert first["is_primary"] is True and first["designation"] == ""
    with use_tenant(alpha):
        assert Contact.objects.count() == 1
        assert set(PartyContact.objects.values_list("phone", flat=True)) == {"+91 79802 40899"}


def test_typed_contact_joins_the_same_person(accountant, company, alpha):  # noqa: F811
    new_party(accountant, company, "A Foods", [{"name": "Ravi Kumar", "phone": "9830012345"}])
    # The same mobile written another way, and the same name: one person.
    two = new_party(
        accountant,
        company,
        "B Foods",
        [{"name": "ravi  kumar", "phone": "+91 98300 12345", "email": "ravi@b.in"}],
    )
    assert two.status_code == 201, two.json()
    row = two.json()["party"]["contacts"][0]
    assert row["name"] == "Ravi Kumar" and row["phone"] == "9830012345"
    assert row["shared_with"] == ["A Foods"]
    with use_tenant(alpha):
        assert Contact.objects.get().email == "ravi@b.in"  # an empty email filled in


def test_a_phone_belongs_to_one_person(accountant, company, alpha):  # noqa: F811
    one = new_party(accountant, company, "A Foods", [{"name": "Ravi", "phone": "9830012345"}])
    other = new_party(accountant, company, "B Foods", [{"name": "Amit", "phone": "09830012345"}])
    assert other.status_code == 400
    assert 'contact "Ravi"' in str(other.json())
    # Changing a picked contact's phone to another person's is refused too.
    new_party(accountant, company, "C Foods", [{"name": "Amit", "phone": "9830055555"}])
    with use_tenant(alpha):
        amit = Contact.objects.get(name="Amit")
    row = {"contact": amit.pk, "name": "Amit", "phone": "+91 98300 12345"}
    clash = call(
        accountant, "patch", f"ledgers/{one.json()['id']}/", {"party": {"contacts": [row]}}
    )
    assert clash.status_code == 400
    # An email may be a shared mailbox: two people keep it.
    both = new_party(
        accountant,
        company,
        "D Foods",
        [{"name": "Meena", "email": "accounts@d.in"}, {"name": "Isha", "email": "accounts@d.in"}],
    )
    assert both.status_code == 201, both.json()
    with use_tenant(alpha):
        assert Contact.objects.filter(email="accounts@d.in").count() == 2


def test_lenient_save_keeps_a_clashing_phone_as_other_phone(alpha):
    with use_tenant(alpha):
        a = Party.objects.create(name="A Foods")
        b = Party.objects.create(name="B Foods")
        contacts.save_party_contacts(a, [{"name": "Ravi", "phone": "9830012345"}])
        with contacts.lenient():
            contacts.save_party_contacts(b, [{"name": "Sir", "phone": "9830012345"}])
        sir = Contact.objects.get(name="Sir")
        assert (sir.phone, sir.other_phone) == ("", "9830012345")


def test_removing_from_a_party_keeps_the_person(accountant, company, alpha):  # noqa: F811
    one = new_party(accountant, company, "A Foods", [{"name": "Ravi", "phone": "9830012345"}])
    with use_tenant(alpha):
        link_id = PartyContact.objects.get().pk
    url = f"ledgers/{one.json()['id']}/"
    rows = call(accountant, "get", url).json()["party"]["contacts"]
    # Saving the same rows again keeps the same line (orders name it by id).
    assert call(accountant, "patch", url, {"party": {"contacts": rows}}).status_code == 200
    with use_tenant(alpha):
        assert PartyContact.objects.get().pk == link_id
    assert call(accountant, "patch", url, {"party": {"contacts": []}}).status_code == 200
    with use_tenant(alpha):
        assert not PartyContact.objects.exists()
        assert Contact.objects.filter(name="Ravi").exists()


def test_contact_search(accountant, company):  # noqa: F811
    new_party(accountant, company, "A Foods", [{"name": "Amit Roy", "phone": "98305 55120"}])
    found = call(accountant, "get", "contacts/?q=9830555").json()
    assert [(c["name"], [p["name"] for p in c["parties"]]) for c in found] == [
        ("Amit Roy", ["A Foods"])
    ]
    assert call(accountant, "get", "contacts/?q=roy").json()[0]["name"] == "Amit Roy"
    assert call(accountant, "get", "contacts/?q=nobody").json() == []


def test_migration_merges_the_same_person(alpha):
    """The 0107 step: rows with the same phone (or same email and name)
    become one contact; another name on a used phone keeps it as Other Phone."""
    from django.apps import apps

    make_contacts = importlib.import_module("core.migrations.0107_shared_contacts").make_contacts
    with use_tenant(alpha):
        a = Party.objects.create(name="A Foods")
        b = Party.objects.create(name="B Foods")
        rows = [
            PartyContact(party=a, name="Ravi", phone="9830012345", kinds=["accounts"]),
            PartyContact(party=b, name="Ravi", phone="+91 98300 12345", email="r@x.in"),
            PartyContact(party=b, name="Sir", phone="9830012345"),
            PartyContact(party=a, name="Meena", email="m@x.in"),
            PartyContact(party=b, name="meena", email="M@x.in"),
            PartyContact(party=a, name="Ravi", phone="9830012345", kinds=["sales"]),
        ]
        PartyContact.objects.bulk_create(rows)  # as before: no contact yet
        make_contacts(apps, None)
        ravi = Contact.objects.get(name="Ravi")
        assert ravi.email == "r@x.in"
        assert sorted(ravi.links.values_list("party__name", flat=True)) == ["A Foods", "B Foods"]
        assert ravi.links.get(party=a).kinds == ["accounts", "sales"]
        sir = Contact.objects.get(name="Sir")
        assert (sir.phone, sir.other_phone) == ("", "9830012345")
        assert Contact.objects.filter(name__iexact="meena").count() == 1
        assert not PartyContact.objects.filter(contact__isnull=True).exists()


# The Contacts screen (PR 2): list, edit, Possible Duplicates and Merge.


def test_contacts_screen_lists_and_edits(accountant, company, alpha):  # noqa: F811
    new_party(accountant, company, "A Foods", [{"name": "Amit Roy", "phone": "9830555120"}])
    new_party(accountant, company, "B Foods", [{"name": "Rina Das", "phone": "9830012345"}])
    page = call(accountant, "get", "contacts/?page=1&name=amit").json()
    assert page["count"] == 1
    amit = page["results"][0]
    assert amit["party_count"] == 1 and amit["parties"][0]["name"] == "A Foods"
    assert amit["parties"][0]["ledgers"][0]["company"] == company
    by_party = call(accountant, "get", "contacts/?page=1&parties=b%20foods").json()
    assert [c["name"] for c in by_party["results"]] == ["Rina Das"]

    # Changed on the Contacts screen: every party line follows.
    url = f"contacts/{amit['id']}/"
    change = {"phone": "+91 98305 55199", "other_phone": "033 2210 4455", "notes": "WhatsApp"}
    assert call(accountant, "patch", url, change).status_code == 200
    with use_tenant(alpha):
        assert PartyContact.objects.get(party__name="A Foods").phone == "+91 98305 55199"
    clash = call(accountant, "patch", url, {"phone": "098300 12345"})
    assert clash.status_code == 400
    assert clash.json()["existing"]["kind"] == "contact"
    # A new contact on its own, not yet on any party.
    made = call(accountant, "post", "contacts/", {"name": "Sourav", "phone": "7980240810"})
    assert made.status_code == 201, made.json()
    assert made.json()["party_count"] == 0


def test_possible_duplicates_and_merge(accountant, company, alpha):  # noqa: F811
    new_party(
        accountant,
        company,
        "Kolkata Tea Agents",
        [{"name": "Amit Roy", "phone": "9830555120", "email": "amit@tea.in", "kinds": ["sales"]}],
    )
    new_party(
        accountant,
        company,
        "Assam Gold Teas",
        [{"name": "AMIT ROY", "phone": "9830555121", "designation": "Owner", "is_primary": True}],
    )
    new_party(accountant, company, "Other Foods", [{"name": "Isha", "phone": "9000000001"}])
    found = call(accountant, "get", "contacts/?page=1&duplicates=1").json()
    assert sorted(c["name"] for c in found["results"]) == ["AMIT ROY", "Amit Roy"]
    keep, other = sorted(found["results"], key=lambda c: c["name"] != "Amit Roy")
    with use_tenant(alpha):
        dropped_link = PartyContact.objects.get(contact_id=other["id"]).pk
    merged = call(
        accountant,
        "post",
        f"contacts/{keep['id']}/merge/",
        {"other": other["id"], "name": "keep", "phone": "other", "email": "keep"},
    )
    assert merged.status_code == 200, merged.json()
    body = merged.json()
    assert (body["name"], body["phone"], body["email"]) == ("Amit Roy", "9830555121", "amit@tea.in")
    assert body["other_phone"] == "9830555120"
    assert sorted(p["name"] for p in body["parties"]) == ["Assam Gold Teas", "Kolkata Tea Agents"]
    with use_tenant(alpha):
        assert not Contact.objects.filter(pk=other["id"]).exists()
        moved = PartyContact.objects.get(pk=dropped_link)  # the same line, now the kept person
        assert (moved.name, moved.designation, moved.is_primary) == ("Amit Roy", "Owner", True)
    assert call(accountant, "get", "contacts/?page=1&duplicates=1").json()["count"] == 0


def test_merge_joins_the_same_party(alpha):
    with use_tenant(alpha):
        a = Party.objects.create(name="A Foods")
        contacts.save_party_contacts(
            a,
            [
                {"name": "Ravi", "phone": "9830012345", "kinds": ["accounts"]},
                {"name": "Ravi K", "phone": "9830012399", "kinds": ["sales"], "is_primary": True},
            ],
        )
        ravi, ravi_k = Contact.objects.get(name="Ravi"), Contact.objects.get(name="Ravi K")
        contacts.merge(ravi, ravi_k, {"name": "keep", "phone": "keep", "email": "keep"})
        line = PartyContact.objects.get(party=a)
        assert line.contact_id == ravi.pk
        assert line.kinds == ["accounts", "sales"] and line.is_primary
        assert Contact.objects.get(pk=ravi.pk).other_phone == "9830012399"
