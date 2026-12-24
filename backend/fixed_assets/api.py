"""Masters › Accounts › Fixed Assets (Sidharth, 2026-12-07, preview
mockups/fixed-assets/1-fixed-asset-register-preview): the basic register.

* An asset belongs to one company. People who may see masters see the list;
  only an Owner adds, changes or disables an asset (critical records are
  Owner only, Sidharth 2026-12-01).
* Its number comes from the group's "fixed_asset" series (FA-00001) on Save.
* "Asset Group" is a ledger of the company under Fixed Assets, Capital
  Work-in-Progress or Intangible Assets (or a group made under them).
* Nothing posts from here. A purchase bill line of kind "Fixed Asset" posts
  straight to the asset's ledger and adds to its cost: "Cost" is the opening
  cost plus what the submitted bills booked to it ("Cost Built Up").
  Depreciation, transfers, sale and scrap come later.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Case, DecimalField, F, OuterRef, Q, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import duplicates, exchange, numbering, paging
from core.api import VIEW, Signed, _check
from core.api import _company as _visible_company
from core.companies import visible_companies
from core.locks import lock_status, refuse_key_changes
from core.models import Branch, Ledger, LedgerGroup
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
            "id", "number", "name", "group", "branch", "place", "make_model",
            "serial_no", "supplier", "custodian", "bought_on", "opening_cost", "put_to_use_on",
            "status", "gst_not_eligible", "notes", "is_active", "lock",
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
            raise ValidationError({"group": ["Pick a ledger of this company under Fixed Assets."]})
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
    if asset.pk:
        refuse_key_changes("fixed_asset", asset, data)
    for field, value in data.items():
        setattr(asset, field, value)
    if asset.opening_cost is not None and asset.opening_cost < 0:
        raise ValidationError({"opening_cost": ["The cost cannot be less than 0."]})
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


ZERO = Decimal("0")
MONEY_FIELD = DecimalField(max_digits=18, decimal_places=2)


def _booked(prefix: str = ""):
    """What a submitted bill line debited the asset: its taxable value, plus its
    GST when the bill is under reverse charge without input credit or the asset
    is not eligible for GST input."""
    p = prefix
    return F(f"{p}taxable") + Case(
        When(
            Q(**{f"{p}invoice__reverse_charge": True, f"{p}invoice__rcm_input_credit": False})
            | Q(**{f"{p}asset__gst_not_eligible": True}),
            then=F(f"{p}cgst") + F(f"{p}sgst") + F(f"{p}igst"),
        ),
        default=Value(ZERO),
        output_field=MONEY_FIELD,
    )


def _submitted(prefix: str = "") -> Q:
    from buying.models import PurchaseInvoice

    return Q(**{f"{prefix}invoice__status": PurchaseInvoice.SUBMITTED})


def cost_lines(asset: FixedAsset) -> list[dict]:
    """The submitted bills and bills of entry (customs duty on an imported
    asset) that built up the asset's cost, oldest first."""
    from buying.models import BillOfEntryLine, PurchaseInvoiceExpenseLine

    rows = (
        PurchaseInvoiceExpenseLine.objects.filter(_submitted(), asset=asset)
        .select_related("invoice__supplier")
        .annotate(added=_booked())
        .order_by("invoice__posting_date", "invoice_id", "position")
    )
    out = [
        {
            "kind": "purchase_invoice",
            "invoice": ln.invoice_id,
            "number": ln.invoice.number,
            "date": ln.invoice.posting_date,
            "supplier": ln.invoice.supplier.name,
            "bill_no": ln.invoice.bill_no,
            "what": ln.description or ln.hsn,
            "added": f"{ln.added:.2f}",
        }
        for ln in rows
    ]
    duty = BillOfEntryLine.objects.filter(_boe_submitted(), bill_line__asset=asset).select_related(
        "entry"
    )
    out += [
        {
            "kind": "bill_of_entry",
            "invoice": bl.entry_id,
            "number": bl.entry.number,
            "date": bl.entry.boe_date,
            "supplier": "Customs",
            "bill_no": f"BE {bl.entry.boe_no}",
            "what": "Customs duty (BCD, SWS, other)"
            + (" and IGST (not eligible for GST input)" if asset.gst_not_eligible else ""),
            "added": f"{bl.asset_cost:.2f}",
        }
        for bl in duty
    ]
    out.sort(key=lambda r: (r["date"], r["kind"] != "purchase_invoice", r["invoice"]))
    return out


def _boe_submitted(prefix: str = "") -> Q:
    from buying.models import BillOfEntry

    return Q(**{f"{prefix}entry__status": BillOfEntry.SUBMITTED})


def asset_out(a: FixedAsset) -> dict:
    data = AssetSerializer(a).data
    data["company"] = a.company_id
    data["group_name"] = a.group.name
    data["branch_name"] = a.branch.name
    data["supplier_name"] = a.supplier.name if a.supplier_id else ""
    data["status_label"] = a.get_status_display()
    bought = getattr(a, "bought_cost", None)
    if bought is None:
        bought = sum((Decimal(x["added"]) for x in cost_lines(a)), ZERO)
    data["bills_cost"] = f"{bought:.2f}"
    data["cost"] = f"{(a.opening_cost or ZERO) + bought:.2f}"
    return data


def _assets(company):
    from buying.models import BillOfEntryLine, PurchaseInvoiceExpenseLine

    # Each sum in its own subquery: two joins in one query would count twice.
    bills = (
        PurchaseInvoiceExpenseLine.objects.filter(_submitted(), asset=OuterRef("pk"))
        .values("asset")
        .annotate(n=Sum(_booked()))
        .values("n")
    )
    duty = (
        BillOfEntryLine.objects.filter(_boe_submitted(), bill_line__asset=OuterRef("pk"))
        .values("bill_line__asset")
        .annotate(n=Sum("asset_cost"))
        .values("n")
    )
    return (
        FixedAsset.objects.filter(company=company)
        .select_related("group", "branch", "supplier")
        .annotate(
            bought_cost=Coalesce(Subquery(bills, output_field=MONEY_FIELD), Value(ZERO))
            + Coalesce(Subquery(duty, output_field=MONEY_FIELD), Value(ZERO))
        )
    )


SEARCHES = {
    "number": ["number"],
    "name": ["name", "make_model", "serial_no"],
    "group": ["group__name"],
    "place": ["branch__name", "place"],
    "supplier": ["supplier__name"],
    "bought_on": [paging.date_search("bought_on")],
    "put_to_use_on": [paging.date_search("put_to_use_on")],
    "opening_cost": [paging.amount_search("opening_cost")],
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
    "opening_cost": "opening_cost",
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
            "opening_cost": "Opening Cost",
            "put_to_use_on": "Put To Use On",
            "gst_not_eligible": "Not Eligible For GST Input",
        },
        hints={
            "group": "A ledger of this company under Fixed Assets",
            "branch": "A branch of this company",
            "supplier": "A supplier of this company",
            "status": "Being Installed, In Use, Sold or Scrapped",
            "gst_not_eligible": "Yes when the GST on buying it cannot be claimed back (a motor "
            "car, works for a building): it is added to the asset's cost",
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
        out = asset_out(_assets(company).get(pk=asset.pk))
        return Response(out, status=status.HTTP_201_CREATED)


def _group_id(company, code: str) -> int | None:
    return (
        LedgerGroup.objects.filter(company=company, code=code).values_list("pk", flat=True).first()
    )


class AssetSetupView(APIView):
    """GET: what the form's pickers offer: the asset ledgers and branches of
    the company (suppliers are searched as the person types)."""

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
                # Where "Create …" adds a new asset ledger or supplier.
                "asset_group": _group_id(company, "fixed_assets"),
                "supplier_group": _group_id(company, "sundry_creditors"),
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
        out = asset_out(_assets(asset.company).get(pk=asset.pk))
        out["cost_lines"] = cost_lines(asset)
        # Open purchase orders still to be billed (2026-12-24): shown, never cost.
        from buying.order_assets import on_order

        out["on_order"] = on_order(asset)
        return Response(out)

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
