"""Group companies and shared premises (Sidharth, 2026-12-04, previews
mockups/inter-company/1-3): when one company of the group sells stock to
another and the goods do not move, the buying company's receipt puts them in
the same bins. This module holds the Owner's set-up:

- each other company of the group as a party here, found by GSTIN (the
  company's own or one of its branches'), customer and supplier both ways;
- pairs of branches of two companies at one address ("shared premises"), whose
  bins match by name: the bin F01/A-02 under the area Finished Goods here is
  the bin with those names there. Missing places are added there when first
  used (`match_location(create=True)`).
"""

from django.db.models import Q
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import api
from core.api import Signed
from core.models import Branch, Company, Ledger, Party, SharedPremises, WarehouseLocation
from tenancy.context import tenant_atomic

SIDES = {"customer": "sundry_debtors", "supplier": "sundry_creditors"}
# Places MyERP makes itself for its own use: never matched or copied.
SYSTEM_PURPOSES = ("transit", "bonded")


# ---- the other companies as parties -------------------------------------------------


def gstins_of(company: Company) -> set[str]:
    """The company's GSTIN and those of its branches in other states."""
    found = {company.gstin} | set(company.branches.values_list("gstin", flat=True))
    return {g for g in found if g}


def other_group_gstins(company: Company) -> set[str]:
    """Every GSTIN of the group's other companies: a customer with one of them is
    our own group company (for the Sales Order's "Goods Stay in Place" tick)."""
    found: set[str] = set()
    for other in Company.objects.exclude(pk=company.pk):
        found |= gstins_of(other)
    return found


def party_of(company: Company) -> Party | None:
    """The shared party that is this company, found by GSTIN."""
    gstins = gstins_of(company)
    if not gstins:
        return None
    return (
        Party.objects.filter(Q(gstin__in=gstins) | Q(addresses__gstin__in=gstins))
        .order_by("id")
        .first()
    )


def ledger_of(party: Party | None, company: Company, side: str) -> Ledger | None:
    """That party's customer or supplier ledger in this company."""
    if party is None:
        return None
    return party.ledgers.filter(company=company, party_side=side, is_active=True).first()


def group_company_of(ledger: Ledger | None) -> Company | None:
    """The company of the group a customer or supplier ledger stands for, if any."""
    if ledger is None or not ledger.party_id:
        return None
    party = ledger.party
    gstins = {party.gstin, *party.addresses.values_list("gstin", flat=True)} - {""}
    if not gstins:
        return None
    for company in Company.objects.exclude(pk=ledger.company_id):
        if gstins & gstins_of(company):
            return company
    return None


def _ledger_out(ledger: Ledger | None) -> dict | None:
    if ledger is None:
        return None
    party = ledger.party
    number = party.customer_number if ledger.party_side == "customer" else party.vendor_number
    return {"id": ledger.pk, "name": ledger.name, "number": number, "company": ledger.company_id}


def _known_pin(pin: str) -> bool:
    from tenancy.models import PinCode

    return bool(pin) and PinCode.objects.filter(pin=pin, is_active=True).exists()


def make_party(request, owner: Company, other: Company, side: str) -> Ledger:
    """Give `owner` a customer or supplier ledger for `other`: linked to the party
    another company already has for it, or a new party made from `other`'s own
    details. Runs the Ledgers screen's own save (core.api.add_ledger)."""
    party = party_of(other)
    found = ledger_of(party, owner, side)
    if found is not None:
        return found
    if not other.gstin:
        raise ValidationError(
            {"detail": f"Give {other.name} its GSTIN first, so it can be found as a party."}
        )
    group = owner.ledger_groups.filter(code=SIDES[side]).first()
    if group is None:
        raise ValidationError({"detail": f"{owner.name} has no group for {side}s."})
    name = other.name
    if party is not None and party.ledgers.filter(company=owner, name__iexact=name).exists():
        # Its ledger on the other side has the plain name (as core.parties does).
        name = f"{other.name} ({side.capitalize()})"
    data: dict = {"name": name, "group": group.pk}
    if party is not None:
        data["party_id"] = party.pk
    else:
        data["party"] = {
            "gst_type": Party.REGULAR,
            "gstin": other.gstin,
            "pan": other.pan or other.gstin[2:12],
            "state_code": other.state_code,
        }
        # An address needs a PIN code from the central list (as on the screen).
        if _known_pin(other.pincode):
            data["party"]["addresses"] = [
                {
                    "label": "Registered office",
                    "address": other.address,
                    "pincode": other.pincode,
                    "city": other.city,
                    "state_code": other.state_code,
                    "gstin": other.gstin,
                    "is_billing": True,
                    "is_shipping": True,
                }
            ]
    serializer = api.LedgerSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    return api.add_ledger(request, owner, dict(serializer.validated_data))


# ---- shared premises ---------------------------------------------------------------


def partner_branch(branch: Branch, company: Company) -> Branch | None:
    """The branch of `company` at the same address as `branch`, if paired."""
    pair = (
        SharedPremises.objects.filter(Q(branch=branch) | Q(partner=branch))
        .filter(Q(branch__company=company) | Q(partner__company=company))
        .select_related("branch", "partner")
        .first()
    )
    if pair is None:
        return None
    return pair.partner if pair.branch_id == branch.pk else pair.branch


def _usable(location: WarehouseLocation) -> bool:
    return location.is_active and location.purpose not in SYSTEM_PURPOSES


def path_of(location: WarehouseLocation) -> list[WarehouseLocation]:
    """The place and those it stands in, outermost first: area, rack, bin."""
    chain = [location]
    while chain[0].parent_id:
        chain.insert(0, chain[0].parent)
    return chain


def path_name(location: WarehouseLocation) -> str:
    return " / ".join(p.name for p in path_of(location))


def _same(place: WarehouseLocation, branch: Branch, parent) -> WarehouseLocation | None:
    if place.is_default:
        return branch.locations.filter(is_default=True).first()
    return branch.locations.filter(
        kind=place.kind, parent=parent, name__iexact=place.name, is_active=True
    ).first()


def match_location(
    location: WarehouseLocation, partner: Branch, create: bool = False
) -> WarehouseLocation | None:
    """The same place in the partner branch: same kind and names all the way up
    (each branch's default store matches the other's). With `create`, missing
    areas, racks and bins are added there, as they are here."""
    parent = None
    for place in path_of(location):
        found = _same(place, partner, parent)
        if found is None:
            if not create:
                return None
            found = WarehouseLocation.objects.create(
                branch=partner,
                kind=place.kind,
                parent=parent,
                name=place.name,
                purpose=place.purpose,
                notes=place.notes,
            )
        parent = found
    return parent


def premises_summary(branch: Branch, partner: Branch) -> dict:
    """How many areas, racks and bins the branch has, and how many of them its
    partner lacks (they are added there when first used)."""
    counts = {"area": 0, "rack": 0, "bin": 0}
    missing = 0
    places = branch.locations.select_related("parent__parent")
    for place in places:
        if not _usable(place):
            continue
        counts[place.kind] += 1
        if match_location(place, partner) is None:
            missing += 1
    return {
        "areas": counts["area"],
        "racks": counts["rack"],
        "bins": counts["bin"],
        "missing": missing,
    }


def _branch_out(b: Branch) -> dict:
    return {
        "id": b.pk,
        "name": b.name,
        "company": b.company_id,
        "company_name": b.company.name,
        "address": ", ".join(x for x in (b.address, b.city, b.pincode) if x),
    }


def pair(user, branch: Branch, partner: Branch) -> SharedPremises:
    """Pair two branches of different companies as one premises (Owner only)."""
    if branch.company_id == partner.company_id:
        raise ValidationError({"partner": ["Pick a branch of another company."]})
    for b in (branch, partner):
        if not b.is_active:
            raise ValidationError({"partner": [f"{b.name} is disabled."]})
        if b.no_stock:
            raise ValidationError({"partner": [f"{b.name} holds no stock."]})
    taken = partner_branch(branch, partner.company)
    if taken is not None:
        raise ValidationError(
            {"branch": [f"{branch.name} is already paired with {taken.name} of {taken.company}."]}
        )
    taken = partner_branch(partner, branch.company)
    if taken is not None:
        raise ValidationError(
            {"partner": [f"{partner.name} is already paired with {taken.name} of {taken.company}."]}
        )
    low, high = sorted((branch, partner), key=lambda b: b.pk)
    return SharedPremises.objects.create(branch=low, partner=high, created_by=user)


# ---- screen ------------------------------------------------------------------------


def _owner_only(request) -> None:
    if not request.user.is_owner:
        raise PermissionDenied("Only an Owner can set group companies and shared premises.")


def setup(company: Company) -> dict:
    """What the Group Companies and Shared Premises screen shows for a company."""
    me = party_of(company)
    others = []
    for other in Company.objects.exclude(pk=company.pk).order_by("name"):
        them = party_of(other)
        others.append(
            {
                "id": other.pk,
                "name": other.name,
                "gstin": other.gstin,
                # They buy from us: our customer here; we are their supplier there.
                "customer_here": _ledger_out(ledger_of(them, company, "customer")),
                "supplier_there": _ledger_out(ledger_of(me, other, "supplier")),
                # And the other way round, for sales from them to us.
                "supplier_here": _ledger_out(ledger_of(them, company, "supplier")),
                "customer_there": _ledger_out(ledger_of(me, other, "customer")),
            }
        )
    own = list(company.branches.filter(is_active=True, no_stock=False).order_by("name"))
    premises = []
    for pair_ in SharedPremises.objects.filter(
        Q(branch__company=company) | Q(partner__company=company)
    ).select_related("branch__company", "partner__company"):
        ours, theirs = (
            (pair_.branch, pair_.partner)
            if pair_.branch.company_id == company.pk
            else (pair_.partner, pair_.branch)
        )
        premises.append(
            {
                "id": pair_.pk,
                "branch": _branch_out(ours),
                "partner": _branch_out(theirs),
                "places": premises_summary(ours, theirs),
            }
        )
    partners = (
        Branch.objects.exclude(company=company)
        .filter(is_active=True, no_stock=False)
        .select_related("company")
        .order_by("company__name", "name")
    )
    return {
        "company": {"id": company.pk, "name": company.name, "gstin": company.gstin},
        "others": others,
        "premises": premises,
        "branches": [_branch_out(b) for b in own],
        "partner_choices": [_branch_out(b) for b in partners],
    }


class GroupCompaniesView(APIView):
    """GET companies/<pk>/group-companies/: the set-up. POST {action}:
    "make_parties" {company} gives both companies their ledgers for each other;
    "pair" {branch, partner} pairs two branches; "unpair" {id} removes a pair.
    Owner only."""

    permission_classes = [Signed]

    def _company(self, request, pk: int) -> Company:
        _owner_only(request)
        return api._company(request, pk)

    def get(self, request, pk: int):
        return Response(setup(self._company(request, pk)))

    @tenant_atomic()
    def post(self, request, pk: int):
        company = self._company(request, pk)
        action = request.data.get("action")
        if action == "make_parties":
            other = Company.objects.exclude(pk=company.pk).filter(pk=request.data.get("company"))
            other = other.first()
            if other is None:
                raise NotFound("No such company.")
            make_party(request, company, other, "customer")
            make_party(request, company, other, "supplier")
            make_party(request, other, company, "customer")
            make_party(request, other, company, "supplier")
        elif action == "pair":
            branch = company.branches.filter(pk=request.data.get("branch")).first()
            partner = (
                Branch.objects.exclude(company=company)
                .filter(pk=request.data.get("partner"))
                .first()
            )
            if branch is None:
                raise ValidationError({"branch": ["Pick one of this company's branches."]})
            if partner is None:
                raise ValidationError({"partner": ["Pick a branch of another company."]})
            pair(request.user, branch, partner)
        elif action == "unpair":
            found = SharedPremises.objects.filter(
                Q(branch__company=company) | Q(partner__company=company),
                pk=request.data.get("id"),
            ).first()
            if found is None:
                raise NotFound("No such pair.")
            found.delete()
        else:
            raise ValidationError({"action": ["Unknown action."]})
        return Response(setup(company))
