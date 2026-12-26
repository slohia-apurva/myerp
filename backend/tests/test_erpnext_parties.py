"""Customers and suppliers from ERPNext's own exports (Sidharth, 2026-12-03,
preview mockups/erpnext-entries/3): one party per firm, a customer and/or
supplier ledger in every company ticked, addresses and contacts by their
"Links", parties already in MyERP matched and never made twice."""

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook

from core.india import gstin_check_char
from core.models import CreditTerm, Ledger, MigrationLink, Party
from tenancy.context import use_tenant
from tenancy.models import PinCode, State

from .test_exchange import HOST, _client

pytestmark = pytest.mark.django_db(databases="__all__")

URL = "/api/v1/migration/erpnext/parties/"


def gstin(state: str, pan: str = "AAPFU0939F") -> str:
    first14 = f"{state}{pan}1Z"
    return first14 + gstin_check_char(first14)


CUSTOMER = ["ID", "Customer Name", "Customer Group", "GSTIN", "GST Category", "Disabled",
            "Default Payment Terms Template"]  # fmt: skip
SUPPLIER = ["ID", "Supplier Name", "Supplier Group", "GSTIN", "GST Category", "Disabled",
            "Payment Terms Template"]  # fmt: skip
ADDRESS = ["ID", "Address Title", "Address Type", "Address Line 1", "Address Line 2", "City/Town",
           "State/Province", "Postal Code", "Country", "GSTIN", "Preferred Billing Address",
           "Preferred Shipping Address", "Link Document Type (Links)",
           "Link Name (Links)"]  # fmt: skip
CONTACT = ["ID", "First Name", "Last Name", "Designation", "Email Address", "Mobile No",
           "Is Primary Contact", "Link Document Type (Links)", "Link Name (Links)"]  # fmt: skip


def book(*sheets) -> bytes:
    wb = Workbook()
    for n, (title, rows) in enumerate(sheets):
        ws = wb.active if n == 0 else wb.create_sheet()
        ws.title = title
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def send(client, companies, customers=(), suppliers=(), addresses=(), contacts=(), commit=False,
         name_map=None, **extra):  # fmt: skip
    data = {
        "companies": ",".join(str(c) for c in companies),
        "commit": "1" if commit else "0",
        **extra,
    }
    for key, head, rows in (
        ("customer", CUSTOMER, customers),
        ("supplier", SUPPLIER, suppliers),
        ("address", ADDRESS, addresses),
        ("contact", CONTACT, contacts),
    ):
        if rows:
            data[key] = SimpleUploadedFile(f"{key}.xlsx", book((key, [head, *rows])))
    if name_map:
        data["map"] = SimpleUploadedFile("map.xlsx", book(*name_map.items()))
    return client.post(URL, data, HTTP_HOST=HOST)


@pytest.fixture
def setup(alpha):
    from core.companies import create_company

    PinCode.objects.get_or_create(
        pin="560001", defaults={"city": "Bengaluru", "state": State.objects.get(code="29")}
    )
    PinCode.objects.get_or_create(
        pin="700001", defaults={"city": "Kolkata", "state": State.objects.get(code="19")}
    )
    with use_tenant(alpha):
        one = create_company(name="Apurvam Organics LLP", state_code="19").pk
        two = create_company(name="Apurva Organics Ltd", state_code="19").pk
        if not CreditTerm.objects.filter(name__iexact="30 Days").exists():
            CreditTerm.objects.create(name="30 Days")
    return _client(alpha, "owner@x.in", "owner"), one, two


FOODS = gstin("29")


def test_customer_and_supplier_become_one_party_in_each_company(setup, alpha):
    client, one, two = setup
    customers = [
        [
            "CUST-00012",
            "ABC Foods",
            "All Customer Groups",
            FOODS,
            "Registered Regular",
            0,
            "Net 30",
        ],
        ["Kumar Traders", "Kumar Traders", "Commercial", "", "Unregistered", 0, ""],
        ["Old Shop", "Old Shop", "All Customer Groups", "", "Unregistered", 1, ""],
    ]
    suppliers = [
        ["ABC Foods", "ABC Foods", "All Supplier Groups", FOODS, "Registered Regular", 0, ""]
    ]
    addresses = [
        ["ABC Foods-Billing", "ABC Foods", "Billing", "12 MG Road", "", "Bengaluru", "Karnataka",
         "560001", "India", FOODS, 1, 0, "Customer", "CUST-00012"],
        ["", "", "", "", "", "", "", "", "", "", "", "", "Supplier", "ABC Foods"],
        ["Kumar-Billing", "Kumar", "Billing", "5 BBD Bagh", "", "Kolkata", "West Bengal",
         "700001", "India", "", 1, 0, "Customer", "Kumar Traders"],
    ]  # fmt: skip
    contacts = [
        ["Ravi", "Ravi", "Kumar", "Owner", "ravi@abc.in", "+91 98300 12345", 1, "Customer",
         "CUST-00012"],
        ["Bad", "Bad", "Phone", "", "x@y.in", "ext 12", 0, "Supplier", "ABC Foods"],
    ]  # fmt: skip
    name_map = {
        "Customer groups": [["ERPNext", "MyERP group"], ["Commercial", "Sundry Debtors"]],
        "Payment terms": [["ERPNext", "MyERP credit terms"], ["Net 30", "30 Days"]],
    }
    args = dict(
        customers=customers,
        suppliers=suppliers,
        addresses=addresses,
        contacts=contacts,
        name_map=name_map,
        skip_disabled="1",
    )
    out = send(client, [one, two], **args).json()
    assert out["errors"] == [], out
    assert (out["new"], out["joined"], out["skipped"], out["saved"]) == (2, 1, 1, False)
    assert any("phone number" in n for n in out["notes"])
    with use_tenant(alpha):
        assert not Party.objects.exists()  # only checked

    out = send(client, [one, two], commit=True, **args).json()
    assert out["saved"] is True and out["errors"] == [], out
    with use_tenant(alpha):
        abc = Party.objects.get(gstin=FOODS)
        assert abc.customer_number == "CUST-00012" and abc.vendor_number
        assert abc.credit_term.name.lower() == "30 days" and abc.state_code == "29"
        ledgers = sorted((x.company_id, x.party_side, x.name) for x in abc.ledgers.all())
        assert ledgers == sorted(
            [
                (one, "customer", "ABC Foods"),
                (one, "supplier", "ABC Foods (Supplier)"),
                (two, "customer", "ABC Foods"),
                (two, "supplier", "ABC Foods (Supplier)"),
            ]
        )
        address = abc.addresses.get()
        assert (address.label, address.city, address.is_billing) == ("Billing", "Bengaluru", True)
        assert sorted(c.name for c in abc.contacts.all()) == ["Bad Phone", "Ravi Kumar"]
        assert abc.contacts.get(name="Bad Phone").phone == ""
        kumar = Party.objects.get(name="Kumar Traders")
        assert kumar.gst_type == "unregistered" and kumar.state_code == "19"
        assert not Party.objects.filter(name="Old Shop").exists()
        assert set(MigrationLink.objects.values_list("doctype", "name")) == {
            ("Customer", "CUST-00012"),
            ("Supplier", "ABC Foods"),
            ("Customer", "Kumar Traders"),
        }
        count = Ledger.objects.count()

    # Running it again changes nothing.
    out = send(client, [one, two], commit=True, **args).json()
    assert (out["new"], out["matched"], out["errors"]) == (0, 2, []), out
    with use_tenant(alpha):
        assert Ledger.objects.count() == count


def test_problems_are_listed_and_nothing_is_saved(setup, alpha):
    client, one, _ = setup
    bad = FOODS[:-1] + ("A" if FOODS[-1] != "A" else "B")
    customers = [
        ["C1", "Bad Gstin", "All Customer Groups", bad, "Registered Regular", 0, ""],
        ["C2", "Rahul Sharma", "Individual", "", "Unregistered", 0, ""],
        ["C3", "Good One", "All Customer Groups", "", "Unregistered", 0, "Unknown Terms"],
        ["C4", "Fine", "All Customer Groups", "", "Unregistered", 0, ""],
    ]
    suppliers = [
        ["S1", "Shree Packaging", "All Supplier Groups", FOODS, "Registered Regular", 0, ""],
        ["S2", "Shree Packaging Industries", "All Supplier Groups", FOODS, "", 0, ""],
    ]
    addresses = [
        [
            "A1",
            "Fine",
            "Billing",
            "1 Road",
            "",
            "",
            "",
            "70001",
            "India",
            "",
            1,
            0,
            "Customer",
            "C4",
        ],
    ]
    out = send(client, [one], customers=customers, suppliers=suppliers, addresses=addresses,
               commit=True).json()  # fmt: skip
    assert out["saved"] is False
    problems = {(e["file"], e["name"]): e["problem"] for e in out["errors"]}
    assert "GSTIN" in problems[("Customer", "Bad Gstin")]
    assert '"Individual"' in problems[("Customer", "Rahul Sharma")]
    assert '"Unknown Terms"' in problems[("Customer", "Good One")]
    assert "PIN code" in problems[("Customer", "Fine")]
    # Same GSTIN: one firm, joined rather than refused (Sidharth, 2026-12-26).
    assert ("Supplier", "Shree Packaging Industries") not in problems
    with use_tenant(alpha):
        assert not Party.objects.exists()


def test_a_party_already_in_myerp_is_matched_and_keeps_its_values(setup, alpha):
    client, one, _ = setup
    first = send(
        client,
        [one],
        customers=[["Fresh Mart", "Fresh Mart", "All Customer Groups", "", "Unregistered", 0, ""]],
        commit=True,
    ).json()
    assert first["saved"], first
    with use_tenant(alpha):
        MigrationLink.objects.all().delete()  # made by hand, say
    out = send(
        client,
        [one],
        customers=[["FM-1", "fresh  mart", "All Customer Groups", "", "", 0, "Net 30"]],
        name_map={"Payment terms": [["ERPNext", "MyERP"], ["Net 30", "30 Days"]]},
        commit=True,
    ).json()
    assert (out["new"], out["matched"], out["saved"]) == (0, 1, True), out
    with use_tenant(alpha):
        party = Party.objects.get()
        assert party.name == "Fresh Mart" and party.credit_term.name.lower() == "30 days"
        assert party.ledgers.count() == 1
        assert MigrationLink.objects.get().name == "FM-1"


def test_needs_migration_tools_and_import_rights(setup, alpha):
    client, one, _ = setup
    viewer = _client(alpha, "view@x.in", "viewer")
    rows = [["C1", "A", "All Customer Groups", "", "", 0, ""]]
    assert send(viewer, [one], customers=rows).status_code == 403
    alpha.migration_tools = False
    alpha.save()
    assert send(client, [one], customers=rows).status_code == 403


def test_erpnext_gstin_heading_with_spaces_is_read():
    """ERPNext's own export heads the column "GSTIN / UIN" (found on
    Sidharth's export, 2026-12-26): without it every party came in with no
    GSTIN and customers were not joined to suppliers of the same firm."""
    from core.erpnext_parties import read

    head = ["ID", "Customer Name", "Customer Group", "GSTIN / UIN"]
    sup = ["ID", "Supplier Name", "Supplier Group", "GSTIN / UIN"]
    files = {
        "customer": [("Customer", [head, ["CUST-00001", "ABC Foods", "Commercial", FOODS]])],
        "supplier": [("Supplier", [sup, ["VEN-00001", "ABC Foods Pvt", "", FOODS]])],
    }
    plans, problems, _, _ = read(files, {})
    assert problems == []
    assert len(plans) == 1
    assert plans[0].gstin == FOODS
    assert plans[0].customer and plans[0].supplier


def test_customers_with_one_gstin_join_one_party(setup, alpha):
    """One firm's units in ERPNext (same GSTIN, own names) become one party
    with each unit's address, and every ERPNext name finds it (Sidharth,
    2026-12-26)."""
    client, one, two = setup
    customers = [
        ["CUST-00001", "Cafe Group - Bengaluru", "", FOODS, "Registered Regular", 0, ""],
        ["CUST-00002", "Cafe Group - Mysuru", "", FOODS, "Registered Regular", 0, ""],
    ]
    addresses = [
        ["A1", "Cafe Group - Bengaluru", "Billing", "1 MG Road", "", "Bengaluru", "Karnataka",
         "560001", "India", FOODS, 1, 1, "Customer", "CUST-00001"],
        ["A2", "Cafe Group - Mysuru", "Billing", "2 MG Road", "", "Bengaluru", "Karnataka",
         "560001", "India", FOODS, 1, 1, "Customer", "CUST-00002"],
    ]  # fmt: skip
    r = send(client, [one], customers=customers, addresses=addresses, commit=True)
    assert r.status_code == 200, r.content
    body = r.json()
    assert body["errors"] == [] and body["saved"]
    assert body["parties"] == 1
    assert any("joined" in n for n in body["notes"])
    with use_tenant(alpha):
        party = Party.objects.get(gstin=FOODS)
        assert sorted(a.label for a in party.addresses.all()) == [
            "Billing",
            "Cafe Group - Mysuru",
        ]
        links = MigrationLink.objects.filter(source="erpnext", record_type="party")
        assert {x.name for x in links.filter(record_id=party.pk)} == {"CUST-00001", "CUST-00002"}
        assert Ledger.objects.filter(party=party).count() == 1
