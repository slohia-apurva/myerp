"""Group companies and shared premises (Sidharth, 2026-12-04, previews
mockups/inter-company/1-3): an Owner links the group's other companies as
parties by GSTIN and pairs branches at one address, whose bins match by name."""

import pytest

from core import group_companies
from core.companies import create_company
from core.models import Branch, Party, WarehouseLocation
from tenancy.context import use_tenant
from tenancy.models import PinCode, State
from tests.test_sales_orders import call, client_for, gstin, owner  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__")]

L = WarehouseLocation


@pytest.fixture
def group(alpha):
    with use_tenant(alpha):
        llp = create_company(
            name="Apurvam Organics LLP",
            state_code="19",
            gstin=gstin("19", "AAWFA1234K"),
            address="NH-6, Dhulagori",
            city="Howrah",
            pincode="711302",
        )
        ltd = create_company(
            name="Apurva Organics Ltd",
            state_code="19",
            gstin=gstin("19", "AACCA7502N"),
            address="NH-6, Dhulagori",
            city="Howrah",
            pincode="711302",
        )
        a = llp.branches.get(is_head_office=True)
        b = ltd.branches.get(is_head_office=True)
        fg = L.objects.create(branch=a, kind=L.AREA, name="Finished Goods", purpose="storage")
        rack = L.objects.create(branch=a, kind=L.RACK, name="F01", parent=fg)
        bin1 = L.objects.create(branch=a, kind=L.BIN, name="A-02", parent=rack)
        bin2 = L.objects.create(branch=a, kind=L.BIN, name="A-03", parent=rack)
        # The Ltd has the same area and rack, but only the first bin so far.
        fg_b = L.objects.create(branch=b, kind=L.AREA, name="finished goods", purpose="storage")
        rack_b = L.objects.create(branch=b, kind=L.RACK, name="F01", parent=fg_b)
        twin1 = L.objects.create(branch=b, kind=L.BIN, name="A-02", parent=rack_b)
    return {
        "tenant": alpha,
        "llp": llp.pk,
        "ltd": ltd.pk,
        "a": a.pk,
        "b": b.pk,
        "bin1": bin1.pk,
        "bin2": bin2.pk,
        "twin1": twin1.pk,
    }


def url(g, which="llp"):
    return f"companies/{g[which]}/group-companies/"


def the(got, g):
    return next(o for o in got["others"] if o["id"] == g["ltd"])


def test_only_an_owner_sees_or_changes_it(alpha, group):
    seller = client_for(alpha, "seller@x.in", "sales")
    assert call(seller, "get", url(group)).status_code == 403
    body = {"action": "pair", "branch": group["a"], "partner": group["b"]}
    assert call(seller, "post", url(group), body).status_code == 403


def test_make_parties_gives_both_companies_customer_and_supplier(owner, group):  # noqa: F811
    PinCode.objects.create(pin="711302", city="Howrah", state=State.objects.get(code="19"))
    got = call(owner, "get", url(group)).json()
    ltd = the(got, group)
    assert ltd["name"] == "Apurva Organics Ltd"
    assert ltd["customer_here"] is None and ltd["supplier_there"] is None

    made = call(owner, "post", url(group), {"action": "make_parties", "company": group["ltd"]})
    assert made.status_code == 200, made.json()
    ltd = the(made.json(), group)
    for key in ("customer_here", "supplier_here", "customer_there", "supplier_there"):
        assert ltd[key] is not None, key
    assert ltd["customer_here"]["name"] == "Apurva Organics Ltd"
    assert ltd["customer_here"]["number"].startswith("CUST-")
    assert ltd["supplier_there"]["number"].startswith("VEND-")
    with use_tenant(group["tenant"]):
        # One shared party per company, found by GSTIN, with the company's address.
        party = Party.objects.get(name="Apurva Organics Ltd")
        assert party.gstin == gstin("19", "AACCA7502N")
        assert party.addresses.get().city == "Howrah"
        assert party.ledgers.count() == 2
        assert Party.objects.filter(name="Apurvam Organics LLP").count() == 1

    # Again: nothing new is made.
    call(owner, "post", url(group), {"action": "make_parties", "company": group["ltd"]})
    with use_tenant(group["tenant"]):
        assert Party.objects.filter(name="Apurva Organics Ltd").get().ledgers.count() == 2


def test_an_existing_party_with_the_gstin_is_used(owner, group):  # noqa: F811
    detail = call(owner, "get", f"companies/{group['llp']}/").json()
    debtors = next(g["id"] for g in detail["ledger_groups"] if g["name"] == "Sundry Debtors")
    party = {"gst_type": "regular", "state_code": "19", "gstin": gstin("19", "AACCA7502N")}
    body = {"name": "AOL Ltd", "group": debtors, "party": party}
    made = call(owner, "post", f"companies/{group['llp']}/ledgers/", body)
    assert made.status_code == 201, made.json()

    got = call(owner, "get", url(group)).json()
    assert the(got, group)["customer_here"]["name"] == "AOL Ltd"
    call(owner, "post", url(group), {"action": "make_parties", "company": group["ltd"]})
    with use_tenant(group["tenant"]):
        assert Party.objects.filter(gstin=gstin("19", "AACCA7502N")).count() == 1


def test_pair_branches_and_match_bins_by_name(owner, group):  # noqa: F811
    body = {"action": "pair", "branch": group["a"], "partner": group["b"]}
    got = call(owner, "post", url(group), body)
    assert got.status_code == 200, got.json()
    [pair] = got.json()["premises"]
    assert pair["branch"]["id"] == group["a"] and pair["partner"]["id"] == group["b"]
    # Default store, 1 area, 1 rack, 2 bins; the second bin is missing there.
    assert pair["places"] == {"areas": 2, "racks": 1, "bins": 2, "missing": 1}

    # The Ltd's screen shows the same pair from its side.
    [theirs] = call(owner, "get", url(group, "ltd")).json()["premises"]
    assert theirs["branch"]["id"] == group["b"] and theirs["partner"]["id"] == group["a"]

    with use_tenant(group["tenant"]):
        a, b = Branch.objects.get(pk=group["a"]), Branch.objects.get(pk=group["b"])
        assert group_companies.partner_branch(a, b.company) == b
        assert group_companies.partner_branch(b, a.company) == a
        bin1, bin2 = L.objects.get(pk=group["bin1"]), L.objects.get(pk=group["bin2"])
        assert group_companies.match_location(bin1, b).pk == group["twin1"]
        assert group_companies.match_location(bin2, b) is None
        made = group_companies.match_location(bin2, b, create=True)
        assert made.name == "A-03" and made.branch == b
        assert made.parent.name == "F01" and made.parent.parent.name == "finished goods"
        store = a.locations.get(is_default=True)
        assert group_companies.match_location(store, b) == b.locations.get(is_default=True)


def test_pairing_refusals(owner, group):  # noqa: F811
    with use_tenant(group["tenant"]):
        llp = Branch.objects.get(pk=group["a"]).company
        other = Branch.objects.create(company=llp, name="Sankrail-2", state_code="19")
    same = call(
        owner, "post", url(group), {"action": "pair", "branch": group["a"], "partner": other.pk}
    )
    assert same.status_code == 400  # same company: not offered as a partner
    call(owner, "post", url(group), {"action": "pair", "branch": group["a"], "partner": group["b"]})
    twice = call(
        owner, "post", url(group), {"action": "pair", "branch": other.pk, "partner": group["b"]}
    )
    assert twice.status_code == 400
    assert "already paired" in str(twice.json())

    [pair] = call(owner, "get", url(group)).json()["premises"]
    gone = call(owner, "post", url(group), {"action": "unpair", "id": pair["id"]})
    assert gone.json()["premises"] == []
