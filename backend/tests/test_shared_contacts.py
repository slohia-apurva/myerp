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
