"""Masters › Accounts › Fixed Assets (Sidharth, 2026-12-07, preview
mockups/fixed-assets/1-fixed-asset-register-preview): the basic register.

* An asset belongs to one company. People who may see masters see the list;
  only an Owner adds, changes or disables an asset (critical records are
  Owner only, Sidharth 2026-12-01).
* Its number comes from the group's "fixed_asset" series (FA-00001) on Save.
* "Asset Group" is a ledger of the company under Fixed Assets, Capital
  Work-in-Progress or Intangible Assets (or a group made under them).
* Nothing posts from here; depreciation, transfers, sale and scrap come later.
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import duplicates, exchange, numbering, paging
from core.api import VIEW, Signed, _check
from core.api import _company as _visible_company
from core.companies import visible_companies
from core.locks import lock_status, refuse_key_changes
from core.models import Branch, Item, Ledger, LedgerGroup
from core.parties import picked_ledgers
from fixed_assets.models import FixedAsset
from tenancy.context import tenant_atomic

OWNER_ONLY = "Only an Owner can add or change a fixed asset."
SERIES = "fixed_asset"
# The standard groups whose ledgers (and those of groups made under them) group assets.
ASSET_GROUPS = ("fixed_assets", "capital_wip", "intangible_assets")


def asset_group_ids(company) -> set[int]:
    """The ledger groups of the company an asset's ledger may sit in."""
    groups = list(LedgerGroup.objects.filter(company=company).values("pk", "parent_id", "code"))
    found = {g["pk"] for g in groups if g["code"] in ASSET_GROUPS}
    grew = True
    while grew:
        more = {g["pk"] for g in groups if g["parent_id"] in found} - found
        found |= more
        grew = bool(more)
    return found


def asset_ledgers(company):
    return Ledger.objects.filter(
        company=company, group_id__in=asset_group_ids(company), party__isnull=True
    )


def suppliers(company):
    return Ledger.objects.filter(company=company, party_side="supplier", party__isnull=False)


class AssetSerializer(serializers.ModelSerializer):
    group = serializers.PrimaryKeyRelatedField(queryset=Ledger.objects.all())
    item = serializers.PrimaryKeyRelatedField(
        queryset=Item.objects.all(), allow_null=True, required=False
    )
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all())
    supplier = serializers.PrimaryKeyRelatedField(
        queryset=Ledger.objects.all(), allow_null=True, required=False
    )
    lock = serializers.SerializerMethodField()

    def get_lock(self, asset) -> dict | None:
        if self.context.get("list"):  # an export: no per-record "in use" checks
            return None
        return lock_status("fixed_asset", asset)

    class Meta:
        model = FixedAsset
        fields = [
            "id", "number", "name", "group", "item", "branch", "place", "make_model",
            "serial_no", "supplier", "custodian", "bought_on", "cost", "put_to_use_on",
            "status", "notes", "is_active", "lock",
        ]  # fmt: skip
        read_only_fields = ["number"]


def save_asset(asset: FixedAsset, data: dict) -> FixedAsset:
    """Add or change an asset; the screen and imports both save here."""
    company = asset.company
    data = dict(data)
    for field in ("name", "place", "make_model", "serial_no", "custodian", "notes"):
        if field in data:
            data[field] = duplicates.tidy(data[field] or "")
    if "name" in data:
        if not data["name"]:
            raise ValidationError({"name": ["Give the asset a name."]})
        duplicates.check_name(
            FixedAsset.objects.filter(company=company),
            data["name"],
            exclude=asset.pk,
            kind="fixed_asset",
            message='This company already has an asset named "{name}".',
        )
    if data.get("serial_no"):
        duplicates.check_name(
            FixedAsset.objects.filter(company=company),
            data["serial_no"],
            field="serial_no",
            exclude=asset.pk,
            kind="fixed_asset",
            message='Serial No "{name}" is already on another asset of this company.',
        )
    group = data.get("group")
    if group is not None and group.pk != asset.group_id:
        if group.company_id != company.pk or group.pk not in set(
            asset_ledgers(company).values_list("pk", flat=True)
        ):
            raise ValidationError(
                {"group": ["Pick a ledger of this company under Fixed Assets."]}
            )
        if not group.is_active:
            raise ValidationError({"group": [f"{group.name} is disabled."]})
    branch = data.get("branch")
    if branch is not None and branch.pk != asset.branch_id:
        if branch.company_id != company.pk:
            raise ValidationError({"branch": ["Pick a branch of this company."]})
        if not branch.is_active:
            raise ValidationError({"branch": [f"{branch.name} is closed."]})
    supplier = data.get("supplier")
    if supplier is not None and supplier.pk != asset.supplier_id:
        if supplier.company_id != company.pk or supplier.party_side != "supplier":
            raise ValidationError({"supplier": ["Pick one of this company's suppliers."]})
    item = data.get("item")
    if item is not None and item.pk != asset.item_id and not item.is_active:
        raise ValidationError({"item": [f"{item.name} is disabled."]})
    if asset.pk:
        refuse_key_changes("fixed_asset", asset, data)
    for field, value in data.items():
        setattr(asset, field, value)
    if asset.cost is not None and asset.cost < 0:
        raise ValidationError({"cost": ["The cost cannot be less than 0."]})
    if asset.bought_on and asset.put_to_use_on and asset.put_to_use_on < asset.bought_on:
        raise ValidationError({"put_to_use_on": ["It was put to use before it was bought."]})
    if asset.status == FixedAsset.IN_USE and not asset.put_to_use_on:
        raise ValidationError({"put_to_use_on": ['Give the day it was put to use ("In Use").']})
    if not asset.number:
        asset.number = numbering.next_number(
            SERIES, taken=lambda n: FixedAsset.objects.filter(number=n).exists()
        )
    try:
        asset.full_clean(validate_constraints=False)
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict) from exc
    asset.save()
    return asset


def asset_out(a: FixedAsset) -> dict:
    data = AssetSerializer(a).data
    data["company"] = a.company_id
    data["group_name"] = a.group.name
    data["item_name"] = f"{a.item.item_number} {a.item.name}" if a.item_id else ""
    data["branch_name"] = a.branch.name
    data["supplier_name"] = a.supplier.name if a.supplier_id else ""
    data["status_label"] = a.get_status_display()
    return data


def _assets(company):
    return FixedAsset.objects.filter(company=company).select_related(
        "group", "item", "branch", "supplier"
    )


SEARCHES = {
    "number": ["number"],
    "name": ["name", "make_model", "serial_no"],
    "group": ["group__name"],
    "place": ["branch__name", "place"],
    "item": ["item__name", "item__item_number"],
    "supplier": ["supplier__name"],
    "bought_on": [paging.date_search("bought_on")],
    "put_to_use_on": [paging.date_search("put_to_use_on")],
    "cost": [paging.amount_search("cost")],
    "status": [paging.choice_search("status", FixedAsset.STATUSES)],
    "custodian": ["custodian"],
}
SORTS = {
    "number": "number",
    "name": "name",
    "group": "group__name",
    "place": "branch__name",
    "bought_on": "bought_on",
    "put_to_use_on": "put_to_use_on",
    "cost": "cost",
    "status": "status",
}


def _search(rows, params):
    return paging.search(rows, params, SEARCHES)


def _import_asset(ctx, asset, data):
    if not ctx.request.user.is_owner:
        raise ValidationError({"name": [OWNER_ONLY]})
    return save_asset(asset or FixedAsset(company=ctx.company), data)


exchange.register(
    exchange.Master(
        key="fixed-assets",
        label="Fixed assets",
        noun="fixed asset",
        serializer=AssetSerializer,
        queryset=lambda ctx: _assets(ctx.company).order_by("number"),
        save=_import_asset,
        per_company=True,
        search=lambda ctx, rows, params: _search(rows, params),
        exclude=("lock",),
        labels={
            "number": "Asset No",
            "name": "Asset Name",
            "group": "Asset Group",
            "make_model": "Make · Model",
            "serial_no": "Serial No",
            "bought_on": "Bought On",
            "cost": "Cost",
            "put_to_use_on": "Put To Use On",
        },
        hints={
            "group": "A ledger of this company under Fixed Assets",
            "branch": "A branch of this company",
            "supplier": "A supplier of this company",
            "status": "Being Installed, In Use, Sold or Scrapped",
        },
    )
)


def _owner(request) -> None:
    if not request.user.is_owner:
        raise PermissionDenied(OWNER_ONLY)


class AssetListView(APIView):
    permission_classes = [Signed]

    def get(self, request, pk: int):
        """?page=N: one page of 25 for the screen, with its column searches.
        ?search=1&q=&ids=: the assets a picker offers as the person types.
        Otherwise every asset of the company."""
        _check(request, VIEW)
        company = _visible_company(request, pk)
        params = request.query_params
        rows = _assets(company)
        if params.get("search") == "1":
            return Response(
                [
                    {"id": a.pk, "name": f"{a.number} {a.name}", "is_active": a.is_active}
                    for a in paging.picked(rows, params, ["number", "name", "serial_no"])
                ]
            )
        if "page" in params:
            return Response(
                paging.one_page(
                    _search(rows, params),
                    params,
                    lambda shown: [asset_out(a) for a in shown],
                    sorts=SORTS,
                    then=("number", "pk"),
                )
            )
        return Response([asset_out(a) for a in rows.order_by("number")])

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, VIEW)
        _owner(request)
        company = _visible_company(request, pk)
        serializer = AssetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        asset = save_asset(FixedAsset(company=company), dict(serializer.validated_data))
        return Response(asset_out(_assets(company).get(pk=asset.pk)), status=status.HTTP_201_CREATED)


class AssetSetupView(APIView):
    """GET: what the form's pickers offer: the asset ledgers and branches of
    the company (suppliers and items are searched as the person types)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _visible_company(request, pk)
        return Response(
            {
                "groups": [
                    {"id": g.pk, "name": g.name, "is_active": g.is_active}
                    for g in asset_ledgers(company).order_by("name")
                ],
                "branches": [
                    {"id": b.pk, "name": b.name, "is_active": b.is_active}
                    for b in Branch.objects.filter(company=company).order_by("name")
                ],
                "can_edit": request.user.is_owner,
            }
        )


class AssetSuppliersView(APIView):
    """GET ?search=1&q=&ids=: the company's suppliers, as the person types."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _visible_company(request, pk)
        params = request.query_params.copy()
        params["search"] = "1"
        return Response(
            [
                {"id": s.pk, "name": s.name, "is_active": s.is_active}
                for s in picked_ledgers(suppliers(company), params).order_by("name")
            ]
        )


def _one(request, pk: int, lock: bool = False) -> FixedAsset:
    rows = FixedAsset.objects.filter(pk=pk, company__in=visible_companies(request.user))
    if lock:
        rows = rows.select_for_update()
    asset = rows.first()
    if asset is None:
        raise NotFound("No such fixed asset.")
    return asset


class AssetDetailView(APIView):
    """View and edit only: assets are never deleted, only disabled."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        asset = _one(request, pk)
        return Response(asset_out(_assets(asset.company).get(pk=asset.pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, VIEW)
        _owner(request)
        asset = _one(request, pk, lock=True)
        serializer = AssetSerializer(asset, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        save_asset(asset, dict(serializer.validated_data))
        return Response(asset_out(_assets(asset.company).get(pk=asset.pk)))


# The asset's own files: installation certificate, invoice copy, photos.


def _asset_files(request, pk: int):
    from core import attachments

    if not request.user.can(VIEW):
        raise attachments.NotFound("No such fixed asset.")
    asset = FixedAsset.objects.filter(pk=pk, company__in=visible_companies(request.user)).first()
    if asset is None:
        raise attachments.NotFound("No such fixed asset.")
    return attachments.Found(asset, request.user.is_owner)


def _register_files() -> None:
    from core import attachments

    attachments.register("fixed_asset", _asset_files, "Fixed Asset", entry=False)


_register_files()
