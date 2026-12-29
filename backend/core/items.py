"""Items: the group's shared catalogue. Each item has a stock unit and a
chain of other units (packet -> inner box -> carton -> pallet) with size,
weight and barcode (spec 00, "Item units of measure").

Rules kept here:
- the stock unit always has a row, with factor 1;
- every other row says how many of another row's unit it contains, and its
  factor (stock units in one) is worked out from the chain, never typed;
- volume is worked out from the size; a missing size is a warning only;
- the sales and purchase names are blank when they are the item name;
- the default sales and purchase units must be among the item's units;
- GST rates are dated rows: one per "from" date, a new law means a new row
  (`gst_rate_on` gives the rate for a day);
- Stock Planning (Sidharth, 2026-11-21): one line per branch with how that
  branch fills a shortage (buy, make, transfer from another branch of the
  same company, or the customer's goods), its safety stock and the level a
  refill brings it up to; the "Preferred Supplier" is one of the suppliers.
"""

import gzip
import json
import re
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import CharField, F, OuterRef, Q, Subquery
from django.db.models.functions import Cast
from django.http import HttpResponse
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.utils.encoders import JSONEncoder
from rest_framework.views import APIView

from audit import recorder
from core import duplicates, erpnext, exchange, item_labels, quality
from core.api import EDIT, VIEW, Signed, _check
from core.gst_rates import refuse_unlisted_rates
from core.locks import lock_status, refuse_key_changes, refuse_move_outside_top, uses
from core.models import (
    USED_FOR,
    Branch,
    Brand,
    Certification,
    Item,
    ItemGroup,
    ItemGstRate,
    ItemPlan,
    ItemUnit,
    Origin,
    Party,
    PartyItemName,
    QualityCheckList,
    Unit,
)
from core.numbering import follow_numbers, item_numbers, item_series, next_number
from core.tds_sections import check_section, current_sections
from tenancy.context import tenant_atomic
from tenancy.models import HsnCode

DESCRIPTION_MAX = 5000

CM3_PER_M3 = Decimal(1_000_000)


def volume_m3(row) -> Decimal | None:
    sizes = (row.length_cm, row.breadth_cm, row.height_cm)
    if any(v is None for v in sizes):
        return None
    return (sizes[0] * sizes[1] * sizes[2] / CM3_PER_M3).quantize(Decimal("0.00001"))


class PartyItemNameSerializer(serializers.ModelSerializer):
    """What one customer or supplier calls the item (name and/or code)."""

    party = serializers.PrimaryKeyRelatedField(queryset=Party.objects.all())
    party_name = serializers.CharField(source="party.name", read_only=True)
    party_kind = serializers.SerializerMethodField()
    name = serializers.CharField(max_length=120, allow_blank=True, required=False, default="")
    code = serializers.CharField(max_length=40, allow_blank=True, required=False, default="")

    def get_party_kind(self, row) -> str:
        kinds = []
        if row.party.customer_number:
            kinds.append("Customer")
        if row.party.vendor_number:
            kinds.append("Supplier")
        return ", ".join(kinds)

    class Meta:
        model = PartyItemName
        fields = ["party", "party_name", "party_kind", "name", "code"]


class ItemUnitSerializer(serializers.ModelSerializer):
    unit = serializers.PrimaryKeyRelatedField(queryset=Unit.objects.all())
    contains_unit = serializers.PrimaryKeyRelatedField(
        queryset=Unit.objects.all(), allow_null=True, required=False
    )
    unit_name = serializers.CharField(source="unit.name", read_only=True)
    contains_unit_name = serializers.CharField(
        source="contains_unit.name", read_only=True, default=None
    )
    factor = serializers.DecimalField(max_digits=18, decimal_places=6, read_only=True)
    volume_m3 = serializers.SerializerMethodField()
    used_for = serializers.ListField(
        child=serializers.ChoiceField(choices=USED_FOR), required=False, default=list
    )

    class Meta:
        model = ItemUnit
        fields = [
            "unit",
            "unit_name",
            "contains_qty",
            "contains_unit",
            "contains_unit_name",
            "factor",
            "length_cm",
            "breadth_cm",
            "height_cm",
            "net_kg",
            "gross_kg",
            "volume_m3",
            "barcode",
            "whole_numbers",
            "used_for",
        ]

    def get_volume_m3(self, row):
        v = volume_m3(row)
        return None if v is None else format(v, "f")


class ItemGstRateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ItemGstRate
        fields = ["valid_from", "rate"]


class ItemPlanSerializer(serializers.ModelSerializer):
    """Stock planning at one branch: fulfilment, safety stock and refill level."""

    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all())
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    company_name = serializers.CharField(source="branch.company.name", read_only=True)
    transfer_from = serializers.PrimaryKeyRelatedField(
        queryset=Branch.objects.all(), allow_null=True, required=False
    )
    transfer_from_name = serializers.CharField(
        source="transfer_from.name", read_only=True, default=None
    )
    safety_qty = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=0)
    order_up_to = serializers.DecimalField(
        max_digits=18, decimal_places=6, min_value=0, allow_null=True, required=False
    )
    transfer_days = serializers.IntegerField(min_value=0, allow_null=True, required=False)

    class Meta:
        model = ItemPlan
        fields = [
            "branch",
            "branch_name",
            "company_name",
            "fulfilment",
            "transfer_from",
            "transfer_from_name",
            "transfer_days",
            "safety_qty",
            "order_up_to",
        ]


class ItemSerializer(serializers.ModelSerializer):
    stock_unit = serializers.PrimaryKeyRelatedField(queryset=Unit.objects.all())
    stock_unit_name = serializers.CharField(source="stock_unit.name", read_only=True)
    sales_unit = serializers.PrimaryKeyRelatedField(
        queryset=Unit.objects.all(), allow_null=True, required=False
    )
    sales_unit_name = serializers.CharField(source="sales_unit.name", read_only=True, default=None)
    purchase_unit = serializers.PrimaryKeyRelatedField(
        queryset=Unit.objects.all(), allow_null=True, required=False
    )
    purchase_unit_name = serializers.CharField(
        source="purchase_unit.name", read_only=True, default=None
    )
    item_group = serializers.PrimaryKeyRelatedField(
        queryset=ItemGroup.objects.all(), allow_null=True, required=False
    )
    item_group_name = serializers.CharField(source="item_group.name", read_only=True, default=None)
    brand = serializers.PrimaryKeyRelatedField(
        queryset=Brand.objects.all(), allow_null=True, required=False
    )
    brand_name = serializers.CharField(source="brand.name", read_only=True, default=None)
    origin = serializers.PrimaryKeyRelatedField(
        queryset=Origin.objects.all(), allow_null=True, required=False
    )
    origin_name = serializers.CharField(source="origin.name", read_only=True, default=None)
    certifications = serializers.PrimaryKeyRelatedField(
        queryset=Certification.objects.all(), many=True, required=False
    )
    certification_names = serializers.SerializerMethodField()
    mrp = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=0, allow_null=True, required=False
    )
    usp = serializers.CharField(max_length=60, allow_blank=True, allow_null=True, required=False)
    min_order_qty = serializers.DecimalField(
        max_digits=18, decimal_places=6, min_value=0, allow_null=True, required=False
    )
    retention_sample_qty = serializers.DecimalField(
        max_digits=18, decimal_places=6, min_value=0, allow_null=True, required=False
    )
    preferred_supplier = serializers.PrimaryKeyRelatedField(
        queryset=Party.objects.all(), allow_null=True, required=False
    )
    preferred_supplier_name = serializers.CharField(
        source="preferred_supplier.name", read_only=True, default=None
    )
    customer = serializers.PrimaryKeyRelatedField(
        queryset=Party.objects.all(), allow_null=True, required=False
    )
    customer_name = serializers.CharField(source="customer.name", read_only=True, default=None)
    customer_item = serializers.PrimaryKeyRelatedField(
        queryset=Item.objects.all(), allow_null=True, required=False
    )
    customer_item_name = serializers.CharField(
        source="customer_item.name", read_only=True, default=None
    )
    customer_item_number = serializers.CharField(
        source="customer_item.item_number", read_only=True, default=None
    )
    customer_item_customer = serializers.CharField(
        source="customer_item.customer.name", read_only=True, default=None
    )
    stock_report_customer = serializers.PrimaryKeyRelatedField(
        queryset=Party.objects.all(), allow_null=True, required=False
    )
    stock_report_customer_name = serializers.CharField(
        source="stock_report_customer.name", read_only=True, default=None
    )
    qc_check_list = serializers.PrimaryKeyRelatedField(
        queryset=QualityCheckList.objects.all(), allow_null=True, required=False
    )
    qc_check_list_name = serializers.CharField(
        source="qc_check_list.name", read_only=True, default=None
    )
    plans = ItemPlanSerializer(many=True, required=False)
    units = ItemUnitSerializer(many=True, required=False)
    gst_rates = ItemGstRateSerializer(many=True, required=False)
    party_names = PartyItemNameSerializer(many=True, required=False)
    warnings = serializers.SerializerMethodField()

    class Meta:
        model = Item
        fields = [
            "id",
            "item_number",
            "name",
            "item_type",
            "stock_unit",
            "stock_unit_name",
            "hsn",
            "delivery_hsn",
            "delivery_description",
            "item_group",
            "item_group_name",
            "brand",
            "brand_name",
            "origin",
            "origin_name",
            "certifications",
            "certification_names",
            "sales_description",
            "export_description",
            "sales_unit",
            "sales_unit_name",
            "purchase_description",
            "purchase_unit",
            "purchase_unit_name",
            "mrp",
            "usp",
            "best_before_value",
            "best_before_unit",
            "batch_no",
            "retention_sample_qty",
            "lead_time_days",
            "min_order_qty",
            "preferred_supplier",
            "preferred_supplier_name",
            "customer",
            "customer_name",
            "customer_item",
            "customer_item_name",
            "customer_item_number",
            "customer_item_customer",
            "stock_report_customer",
            "stock_report_customer_name",
            "batch_tracked",
            "qc_required",
            "qc_check_list",
            "qc_check_list_name",
            "default_request_type",
            "maintain_stock",
            "allow_purchase",
            "allow_sales",
            "purchase_charge",
            "sales_charge",
            "add_to_stock",
            "offer_to_all",
            "no_salesman_commission",
            "no_purchaser_commission",
            "no_invoice_discount",
            "tds_section",
            "reverse_charge",
            "gst_not_eligible",
            "notes",
            "is_active",
            "units",
            "gst_rates",
            "party_names",
            "plans",
            "warnings",
            "lock",
        ]
        read_only_fields = ["item_number"]

    lock = serializers.SerializerMethodField()

    def get_certification_names(self, item) -> list[str]:
        # Read from the prefetched rows, sorted here: one query for a whole page.
        return sorted((c.name for c in item.certifications.all()), key=str.lower)

    def get_lock(self, item) -> dict | None:
        # The list leaves it out: each item's "in use" tests are a dozen queries,
        # far too many for 12,000 items (Sidharth's ERPNext import, 2026-11-24).
        # The form and view read one item from items/<id>/, which has it.
        if self.context.get("list"):
            return None
        status = lock_status("item", item)
        # A short HSN code stays open even in use: it may move to a finer code (8 digits
        # starting with the same digits); the save refuses any other change.
        status["locked"] = [
            f
            for f in status["locked"]
            if f not in ("hsn", "delivery_hsn") or len(getattr(item, f) or "") >= 8
        ]
        if status["in_use"]:
            # GST rates up to this day are fixed (refuse_rate_changes).
            last = last_entry_date(item)
            status["entries_until"] = last.isoformat() if last else None
        return status

    def get_warnings(self, item) -> list[str]:
        missing = [
            str(r.unit)
            for r in item.units.all()
            if any(v is None for v in (r.length_cm, r.breadth_cm, r.height_cm))
        ]
        return [f"Size missing for: {', '.join(missing)}."] if missing else []


def _resolve_chain(item_stock: Unit, rows: list[dict]) -> list[dict]:
    """Check the rows and give each its factor. Raises ValidationError."""
    by_unit: dict[int, dict] = {}
    for r in rows:
        if r["unit"].pk in by_unit:
            raise ValidationError({"units": [f"{r['unit'].name} is listed twice."]})
        by_unit[r["unit"].pk] = r
    if item_stock.pk not in by_unit:
        by_unit[item_stock.pk] = {"unit": item_stock}
        rows.insert(0, by_unit[item_stock.pk])
    stock_row = by_unit[item_stock.pk]
    if stock_row.get("contains_unit") or stock_row.get("contains_qty"):
        raise ValidationError(
            {"units": [f"{item_stock.name} is the stock unit; it contains nothing."]}
        )
    stock_row["factor"] = Decimal(1)
    stock_row["contains_qty"] = None
    stock_row["contains_unit"] = None
    for r in rows:
        if r is stock_row:
            continue
        qty, below = r.get("contains_qty"), r.get("contains_unit")
        if qty is None or below is None or qty <= 0:
            raise ValidationError(
                {"units": [f"Say how many of which unit one {r['unit'].name} contains."]}
            )
        if below.pk == r["unit"].pk or below.pk not in by_unit:
            raise ValidationError(
                {"units": [f"{r['unit'].name} must contain a unit that is also in the list."]}
            )
    for _ in range(len(rows)):
        for r in rows:
            if "factor" in r:
                continue
            below = by_unit[r["contains_unit"].pk]
            if "factor" in below:
                r["factor"] = r["contains_qty"] * below["factor"]
    stuck = [r["unit"].name for r in rows if "factor" not in r]
    if stuck:
        raise ValidationError(
            {"units": [f"The chain of units goes round in a circle ({', '.join(stuck)})."]}
        )
    for r in rows:
        r["factor"] = r["factor"].quantize(Decimal("0.000001"))
    return rows


def gst_rate_on(item: Item, day: date) -> Decimal | None:
    """The item's GST rate on a day: the row with the latest "from" date on
    or before it. None when no rate had started by then."""
    row = item.gst_rates.filter(valid_from__lte=day).order_by("-valid_from").first()
    return None if row is None else row.rate


def _check_rates(rates: list[dict]) -> list[dict]:
    seen = set()
    for r in rates:
        if r["valid_from"] in seen:
            raise ValidationError(
                {"gst_rates": [f"Two rates start on {r['valid_from']:%d-%m-%Y}; keep one."]}
            )
        seen.add(r["valid_from"])
    return sorted(rates, key=lambda r: r["valid_from"])


# The entries that carry an item, with the date that takes its GST rate (or
# dates the entry). Drafts and cancelled entries count too: they hold a rate.
ENTRY_DATES: list[tuple[str, str]] = [
    ("buying.PurchaseOrderLine", "order__order_date"),
    ("buying.PurchaseOrderCharge", "order__order_date"),
    ("buying.GoodsReceiptLine", "receipt__receipt_date"),
    ("buying.PurchaseInvoiceLine", "invoice__bill_date"),
    ("buying.PurchaseInvoiceLine", "invoice__posting_date"),
    ("buying.PurchaseInvoiceRateLine", "invoice__posting_date"),
    ("buying.PurchaseInvoiceExpenseLine", "invoice__posting_date"),
    ("buying.PurchaseInvoiceCharge", "invoice__posting_date"),
    ("buying.PurchaseReturnLine", "ret__return_date"),
    ("buying.DebitNoteLine", "note__note_date"),
    ("buying.DebitNoteCharge", "note__note_date"),
    ("buying.BillOfEntryLine", "entry__boe_date"),
    ("selling.SalesOrderLine", "order__order_date"),
    ("selling.SalesOrderCharge", "order__order_date"),
    ("selling.DeliveryNoteLine", "note__note_date"),
    ("selling.SalesInvoiceLine", "invoice__invoice_date"),
    ("selling.SalesInvoiceCharge", "invoice__invoice_date"),
    ("selling.CreditNoteLine", "note__note_date"),
    ("stock.StockTransferLine", "transfer__transfer_date"),
    ("stock.CustomerStockLine", "entry__entry_date"),
    ("stock.OwnUseLine", "entry__entry_date"),
    ("stock.OpeningStockLine", "entry__entry_date"),
    ("stock.StockAdjustmentLine", "entry__entry_date"),
    ("manufacturing.ManufacturingOrderLine", "order__order_date"),
    ("core.ErpnextEntryItem", "entry__posting_date"),
    ("posting.StockMove", "date"),
]


def last_entry_date(item: Item) -> date | None:
    """The latest date of any entry that carries the item, or None."""
    from django.apps import apps
    from django.db.models import Max

    last = None
    for label, path in ENTRY_DATES:
        day = apps.get_model(label).objects.filter(item=item).aggregate(d=Max(path))["d"]
        if day is not None and (last is None or day > last):
            last = day
    return last


def refuse_rate_changes(item: Item, rates: list[dict], user) -> None:
    """GST rates of an item in use (Sidharth, 2026-12-08). Only an Owner may
    change them, and only from a date after the item's last entry: a rate that
    entries have taken can be neither changed nor removed, and a new rate may be
    backdated only to a day with no entries on or after it. Imports run the same
    check. An item no entry has used yet keeps its rates open."""
    if not item.pk:
        return
    two = Decimal("0.01")
    old = {(r.valid_from, r.rate.quantize(two)) for r in item.gst_rates.all()}
    new = {(r["valid_from"], Decimal(r["rate"]).quantize(two)) for r in rates}
    if old == new:
        return
    in_use = uses("item", item)
    if not in_use:
        return
    if user is None or not getattr(user, "is_owner", False):
        raise ValidationError(
            {
                "gst_rates": [
                    "Only an Owner can change the GST rates of an item in use "
                    f"({', '.join(in_use)})."
                ]
            }
        )
    last = last_entry_date(item)
    if last is None:
        return
    # A row removed or changed matters from its own date on; so does a row added.
    day, rate = min(old ^ new)
    if day <= last:
        what = "changed or removed" if (day, rate) in old else "added"
        raise ValidationError(
            {
                "gst_rates": [
                    f"The rate of {rate.normalize():f}% from {day:%d-%m-%Y} cannot be {what}: "
                    f"entries use this item up to {last:%d-%m-%Y}. A rate change must start "
                    f"after {last:%d-%m-%Y}."
                ]
            }
        )


ITEM_NUMBER = re.compile(r"[A-Za-z0-9/._-]+")


def _take_number(item: Item, number: str | None) -> None:
    """An item number given in an import file (an ERPNext item code, say):
    used as it is. Empty leaves the item's number, or gives a new item the next
    one of the series."""
    number = (number or "").strip()
    if not number or number.lower() == (item.item_number or "").lower():
        return
    if not ITEM_NUMBER.fullmatch(number):
        raise ValidationError(
            {"item_number": ["Use only letters, digits and - / . _ in an item number."]}
        )
    clash = Item.objects.filter(item_number__iexact=number).exclude(pk=item.pk).first()
    if clash is not None:
        duplicates.refuse(
            "item_number",
            f'The item number {clash.item_number} is already on the item "{clash.name}".',
            clash,
            "item",
            name=clash.name,
        )
    item.item_number = number


def _save_item(item: Item, data: dict, user=None) -> Item:
    _take_number(item, data.pop("item_number", None))
    rows = data.pop("units", None)
    rates = data.pop("gst_rates", None)
    party_names = data.pop("party_names", None)
    plans = data.pop("plans", None)
    certifications = data.pop("certifications", None)
    refuse_key_changes("item", item, _without_finer_hsn(item, data))
    if "item_group" in data:
        refuse_move_outside_top(
            "item", item, "item_group", item.item_group, data["item_group"], "item"
        )
    if "name" in data:
        data["name"] = duplicates.tidy(data["name"])
        duplicates.check_name(
            Item.objects.all(),
            data["name"],
            exclude=item.pk,
            kind="item",
            message='There is already an item named "{name}".',
        )
    if "preferred_supplier" in data:
        _check_supplier(item, data["preferred_supplier"], item.preferred_supplier_id)
    if "stock_report_customer" in data:
        check_report_customer(data["stock_report_customer"], item.stock_report_customer_id)
    quality.refuse_unless_owner(
        item,
        data,
        {"qc_required": "Quality check on receipt", "qc_check_list": "Quality check list"},
    )
    if "qc_check_list" in data:
        quality.check_pick("qc_check_list", data["qc_check_list"], item.qc_check_list_id)
    brand = data.get("brand")
    if brand is not None and not brand.is_active and brand.pk != item.brand_id:
        raise ValidationError({"brand": [f"{brand.name} is disabled."]})
    origin = data.get("origin")
    if origin is not None and not origin.is_active and origin.pk != item.origin_id:
        raise ValidationError({"origin": [f"{origin.name} is disabled."]})
    if certifications is not None:
        had = set(item.certifications.values_list("pk", flat=True)) if item.pk else set()
        for c in certifications:
            if not c.is_active and c.pk not in had:
                raise ValidationError({"certifications": [f"{c.name} is disabled."]})
    group = data.get("item_group")
    if group is not None and not group.is_active and group.pk != item.item_group_id:
        raise ValidationError({"item_group": [f"{group.name} is disabled."]})
    if group is not None and group.pk != item.item_group_id and group.children.exists():
        raise ValidationError(
            {"item_group": [f"{group.name} has sub-groups. Pick one of its sub-groups."]}
        )
    for field in (
        "name",
        "item_type",
        "stock_unit",
        "hsn",
        "delivery_hsn",
        "delivery_description",
        "sales_description",
        "export_description",
        "sales_unit",
        "purchase_description",
        "purchase_unit",
        "item_group",
        "brand",
        "origin",
        "mrp",
        "usp",
        "best_before_value",
        "best_before_unit",
        "batch_no",
        "retention_sample_qty",
        "lead_time_days",
        "min_order_qty",
        "preferred_supplier",
        "customer",
        "customer_item",
        "stock_report_customer",
        "batch_tracked",
        "qc_required",
        "qc_check_list",
        "default_request_type",
        "maintain_stock",
        "allow_purchase",
        "allow_sales",
        "purchase_charge",
        "sales_charge",
        "add_to_stock",
        "offer_to_all",
        "no_salesman_commission",
        "no_purchaser_commission",
        "no_invoice_discount",
        "tds_section",
        "reverse_charge",
        "gst_not_eligible",
        "notes",
        "is_active",
    ):
        if field in data:
            setattr(item, field, data[field])
    if item.origin_id is None:
        item.origin = item_labels.not_applicable()
    item.tds_section = check_section(item.tds_section)
    if item.purchase_charge and item.item_type != Item.SERVICE:
        raise ValidationError(
            {"purchase_charge": ["Only a service item can be a purchase charge."]}
        )
    if item.sales_charge and item.item_type != Item.SERVICE:
        raise ValidationError({"sales_charge": ["Only a service item can be a sales charge."]})
    if item.reverse_charge and item.item_type != Item.SERVICE:
        raise ValidationError(
            {"reverse_charge": ["Only a service is bought under reverse charge."]}
        )
    if "hsn" in data and data["hsn"] and not data["hsn"].isdigit():
        raise ValidationError({"hsn": ["The HSN code is digits only."]})
    if not item.hsn:
        raise ValidationError({"hsn": ["Give the HSN code."]})
    if item.item_group_id is None:
        raise ValidationError({"item_group": ["Pick the item group."]})
    if item.brand_id is None:
        raise ValidationError({"brand": ["Pick the brand."]})
    if (not item.pk or item.hsn != _saved_hsn(item)) and not HsnCode.objects.filter(
        hsn_code=item.hsn, is_active=True
    ).exists():
        raise ValidationError(
            {"hsn": ["That HSN code is not in the list. Pick one from the list."]}
        )
    # A service that keeps stock (job work) also has the goods code for the delivery
    # challan and e-way bill; for every other item the field is cleared.
    if item.item_type == Item.SERVICE and item.maintain_stock:
        if "delivery_hsn" in data and data["delivery_hsn"] and not data["delivery_hsn"].isdigit():
            raise ValidationError({"delivery_hsn": ["The delivery HSN code is digits only."]})
        if not item.delivery_hsn:
            raise ValidationError(
                {"delivery_hsn": ["Give the delivery HSN code (the goods code for the challan)."]}
            )
        if (not item.pk or item.delivery_hsn != _saved_hsn(item, "delivery_hsn")) and not (
            HsnCode.objects.filter(hsn_code=item.delivery_hsn, is_active=True).exists()
        ):
            raise ValidationError(
                {"delivery_hsn": ["That HSN code is not in the list. Pick one from the list."]}
            )
        item.delivery_description = (item.delivery_description or "").strip()
        if not item.delivery_description and not item.pk:
            # A new job-work item starts with its own name (Sidharth, 2026-12-19).
            item.delivery_description = item.name
    else:
        item.delivery_hsn = ""
        item.delivery_description = ""
    if rows is None and not item.pk:
        rows = []
    if rows is not None:
        rows = _resolve_chain(item.stock_unit, [dict(r) for r in rows])
        if item.pk:
            old = sorted((r.unit_id, r.contains_qty, r.contains_unit_id) for r in item.units.all())
            new = sorted(
                (r["unit"].pk, r.get("contains_qty"), getattr(r.get("contains_unit"), "pk", None))
                for r in rows
            )
            # Once in use, the units already listed stay as they are, but more may be added
            # (Sidharth, 2026-12-18): a new unit changes nothing an entry was made in.
            kept = sorted(t for t in new if t[0] in {o[0] for o in old})
            if kept != old:
                refuse_key_changes("item", item, {"units": new})
        had = set(item.units.values_list("unit_id", flat=True)) if item.pk else set()
        for r in rows:
            if (
                not r["unit"].is_active
                and r["unit"].pk not in had
                and r["unit"].pk != item.stock_unit_id
            ):
                raise ValidationError({"units": [f"{r['unit'].name} is disabled."]})
    elif item.pk and item.units.exists():
        # The stock unit may have changed: its chain must still hold.
        existing = [
            {
                "unit": r.unit,
                "contains_qty": r.contains_qty,
                "contains_unit": r.contains_unit,
            }
            for r in item.units.all()
        ]
        _resolve_chain(item.stock_unit, existing)
    # Plain text (Sidharth, 2026-11-15): no formatting; prints smaller under the item name.
    for field in ("sales_description", "purchase_description", "export_description"):
        lines = [line.rstrip() for line in (getattr(item, field) or "").splitlines()]
        text = "\n".join(lines).strip()
        if len(text) > DESCRIPTION_MAX:
            raise ValidationError({field: ["That description is too long; shorten it."]})
        setattr(item, field, text)
    item.usp = " ".join((item.usp or "").split())
    item.batch_no = item.batch_no.strip()
    if rows is not None:
        unit_ids = {r["unit"].pk for r in rows}
    elif item.pk:
        unit_ids = set(item.units.values_list("unit_id", flat=True)) | {item.stock_unit_id}
    else:
        unit_ids = {item.stock_unit_id}
    for field, label in (("sales_unit", "sales"), ("purchase_unit", "purchase")):
        chosen = getattr(item, field)
        if chosen is not None and chosen.pk not in unit_ids:
            raise ValidationError(
                {
                    field: [
                        f"The default {label} unit {chosen.name} is not one of the item's "
                        "units of measure. Add it there first."
                    ]
                }
            )
    if rates is not None:
        rates = _check_rates([dict(r) for r in rates])
        kept = {(r.valid_from, r.rate) for r in item.gst_rates.all()} if item.pk else set()
        refuse_unlisted_rates(rates, kept)
        refuse_rate_changes(item, rates, user)
    try:
        item.full_clean(validate_constraints=False, exclude=["item_number"])
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict) from exc
    if not item.item_number:
        item.item_number = next_number(
            item_series(item), lambda n: Item.objects.filter(item_number=n).exists()
        )
    item.save()
    if rows is not None:
        for r in rows:
            barcode = (r.get("barcode") or "").strip()
            if barcode:
                clash = ItemUnit.objects.filter(barcode=barcode).exclude(item=item).first()
                if clash is not None:
                    duplicates.refuse(
                        "units",
                        f'The barcode {barcode} is already on the item "{clash.item.name}".',
                        clash.item,
                        "item",
                        name=clash.item.name,
                    )
        item.units.all().delete()
        for r in rows:
            row = ItemUnit(
                item=item,
                unit=r["unit"],
                contains_qty=r.get("contains_qty"),
                contains_unit=r.get("contains_unit"),
                factor=r["factor"],
                length_cm=r.get("length_cm"),
                breadth_cm=r.get("breadth_cm"),
                height_cm=r.get("height_cm"),
                net_kg=r.get("net_kg"),
                gross_kg=r.get("gross_kg"),
                barcode=(r.get("barcode") or "").strip(),
                # Unsaid, it follows the unit master: kg takes 2.5, Nos does not.
                whole_numbers=r.get("whole_numbers", r["unit"].whole_numbers),
                used_for=r.get("used_for", []),
            )
            try:
                row.full_clean(validate_constraints=False)
            except DjangoValidationError as exc:
                raise ValidationError({"units": exc.messages}) from exc
            row.save()
    if rates is not None:
        old = [(r.valid_from, r.rate) for r in item.gst_rates.all()]
        new = [(r["valid_from"], r["rate"]) for r in rates]
        if old != new:
            item.gst_rates.all().delete()
            for r in rates:
                ItemGstRate.objects.create(item=item, valid_from=r["valid_from"], rate=r["rate"])
    if certifications is not None:
        # Ticks stay open once the item is in use: a certification is won or lost.
        item.certifications.set(certifications)
    if party_names is not None:
        _save_party_names(item, party_names)
    if plans is not None:
        _save_plans(item, plans)
    elif not item.maintain_stock and item.plans.exists():
        raise ValidationError(
            {"plans": ["An item without stock has no stock planning. Remove its branch lines."]}
        )
    if item.default_request_type == Item.CUSTOMER_PROVIDED and item.stock_report_customer_id:
        # Its own customer already gets it in their stock report.
        item.stock_report_customer = None
        Item.objects.filter(pk=item.pk).update(stock_report_customer=None)
    if item.default_request_type != Item.CUSTOMER_PROVIDED:
        item.customer = None
        Item.objects.filter(pk=item.pk).update(customer=None)
    elif item.customer_id is None:
        raise ValidationError({"customer": ["Pick the customer whose goods this item is."]})
    elif not item.customer.customer_number:
        raise ValidationError(
            {"customer": [f"{item.customer.name} is not a customer. Pick a customer."]}
        )
    if item.default_request_type != Item.PURCHASE_FOR_CUSTOMER:
        # Only an item bought for one customer has the customer's own item (CA item).
        if item.customer_item_id is not None:
            raise ValidationError(
                {
                    "customer_item": [
                        'Only an item with Main Fulfilment "Purchase for Customer (Bill and Hold)" '
                        "is linked to a customer's own item."
                    ]
                }
            )
    elif item.customer_item_id is None:
        raise ValidationError(
            {"customer_item": ["Pick the customer's own item (CA Item) this item is bought for."]}
        )
    _check_customer_item(item)
    if not item.default_request_type and item.plans.exists():
        raise ValidationError(
            {"default_request_type": ["Pick the Main Fulfilment: the item has branch lines."]}
        )
    if any(x is not None for x in (rows, rates, party_names, plans)):
        recorder.touch(item)
    return item


def held_as(item: Item) -> str:
    """The line a purchased item's prints and labels add under it when it is
    bought for a customer (Bill and Hold): "Customer Item IT-009001 (OHF Assam
    CTC)". Empty for every other item."""
    twin = item.customer_item
    return f"Customer Item {twin.item_number} ({twin.name})" if twin else ""


def _check_customer_item(item: Item) -> None:
    """Bill and Hold (Sidharth, 2026-12-01): the customer's own item a purchased
    item becomes once billed and kept for them. The bags move across one for one,
    so both keep stock in the same unit, and batches go across with them."""
    twin = item.customer_item
    if twin is None:
        return
    field = "customer_item"
    if twin.pk == item.pk:
        raise ValidationError({field: ["Pick another item: the customer's own item."]})
    if item.default_request_type == Item.CUSTOMER_PROVIDED:
        raise ValidationError(
            {field: ['A "Customer Provided" item is already the customer\'s. Leave this empty.']}
        )
    if twin.default_request_type != Item.CUSTOMER_PROVIDED or not twin.customer_id:
        raise ValidationError(
            {
                field: [
                    f'{twin.name} is not "Customer Provided" for a customer. Set its Main '
                    "Fulfilment and Customer first."
                ]
            }
        )
    if not (item.maintain_stock and twin.maintain_stock):
        raise ValidationError({field: ["Both items must keep stock."]})
    if twin.stock_unit_id != item.stock_unit_id:
        raise ValidationError(
            {
                field: [
                    f"{twin.name} keeps stock in {twin.stock_unit.short_name}, this item in "
                    f"{item.stock_unit.short_name}. Both must use the same unit."
                ]
            }
        )
    if item.batch_tracked and not twin.batch_tracked:
        raise ValidationError(
            {
                field: [
                    f'{twin.name} must also "Track batches": the batches go across with the bags.'
                ]
            }
        )


def check_report_customer(customer: Party | None, saved_id: int | None = None) -> None:
    """The Stock Report Customer must be a customer (have a customer number)."""
    if customer is None or customer.pk == saved_id:
        return
    if not customer.customer_number:
        raise ValidationError(
            {"stock_report_customer": [f"{customer.name} is not a customer. Pick a customer."]}
        )


def _check_supplier(item: Item, supplier: Party | None, saved_id: int | None) -> None:
    """The preferred supplier must be a supplier (have a vendor number)."""
    if supplier is None or supplier.pk == saved_id:
        return
    if not supplier.vendor_number:
        raise ValidationError(
            {"preferred_supplier": [f"{supplier.name} is not a supplier. Pick a supplier."]}
        )


def _save_plans(item: Item, rows: list[dict]) -> None:
    """Replace the item's Stock Planning lines. One line per branch; the branch
    keeps stock; a transfer comes from another stock branch of the same company,
    and transfers never go round in a circle; the refill level is not below the
    safety stock."""
    if rows and not item.maintain_stock:
        raise ValidationError(
            {"plans": ["An item without stock has no stock planning. Remove its branch lines."]}
        )
    kept = set(item.plans.values_list("branch_id", flat=True)) if item.pk else set()
    seen: dict[int, dict] = {}
    for r in rows:
        branch = r["branch"]
        if branch.pk in seen:
            raise ValidationError({"plans": [f"{branch.name} is listed twice."]})
        seen[branch.pk] = r
        if branch.no_stock:
            raise ValidationError({"plans": [f"{branch.name} keeps no stock."]})
        if not branch.is_active and branch.pk not in kept:
            raise ValidationError({"plans": [f"{branch.name} is disabled."]})
        source = r.get("transfer_from")
        if r["fulfilment"] == ItemPlan.TRANSFER:
            if source is None:
                raise ValidationError(
                    {"plans": [f"{branch.name}: pick the branch it transfers from."]}
                )
            if source.pk == branch.pk:
                raise ValidationError({"plans": [f"{branch.name} cannot transfer from itself."]})
            if source.company_id != branch.company_id:
                raise ValidationError(
                    {
                        "plans": [
                            f"{branch.name}: transfers come from a branch of the same "
                            f"company; {source.name} is not."
                        ]
                    }
                )
            if source.no_stock:
                raise ValidationError({"plans": [f"{source.name} keeps no stock."]})
        else:
            r["transfer_from"] = None
            r["transfer_days"] = None
        up_to = r.get("order_up_to")
        if up_to is not None and up_to < r["safety_qty"]:
            raise ValidationError(
                {"plans": [f"{branch.name}: Max Stock cannot be below the safety stock."]}
            )
    for start in seen:
        path, at = [start], seen[start]
        while at.get("transfer_from") is not None:
            nxt = at["transfer_from"].pk
            if nxt in path:
                names = ", ".join(seen[b]["branch"].name for b in path)
                raise ValidationError({"plans": [f"Transfers go round in a circle ({names})."]})
            path.append(nxt)
            at = seen.get(nxt, {})
    item.plans.all().delete()
    ItemPlan.objects.bulk_create(
        [
            ItemPlan(
                item=item,
                branch=r["branch"],
                fulfilment=r["fulfilment"],
                transfer_from=r.get("transfer_from"),
                transfer_days=r.get("transfer_days"),
                safety_qty=r["safety_qty"],
                order_up_to=r.get("order_up_to"),
            )
            for r in rows
        ]
    )


def _save_party_names(item: Item, rows: list[dict]) -> None:
    """Replace the item's list of what each customer or supplier calls it. A party
    appears once, a row needs a name or a code, and a party's code belongs to one
    item only (so a scanned code always finds one item)."""
    seen: set[int] = set()
    clean = []
    for r in rows:
        party, name, code = r["party"], r.get("name", "").strip(), r.get("code", "").strip()
        if party.pk in seen:
            raise ValidationError({"party_names": [f"{party.name} is listed twice."]})
        seen.add(party.pk)
        if not name and not code:
            raise ValidationError(
                {"party_names": [f"{party.name}: give their item name, their item code, or both."]}
            )
        if code:
            clash = (
                PartyItemName.objects.filter(party=party, code__iexact=code)
                .exclude(item=item)
                .select_related("item")
                .first()
            )
            if clash:
                raise ValidationError(
                    {
                        "party_names": [
                            f"The code {code} of {party.name} is already on the item "
                            f'"{clash.item.name}".'
                        ]
                    }
                )
            if any(c[0].pk == party.pk and c[2].lower() == code.lower() for c in clean):
                raise ValidationError(
                    {"party_names": [f"{party.name}: that code is listed twice."]}
                )
        clean.append((party, name, code))
    item.party_names.all().delete()
    PartyItemName.objects.bulk_create(
        [PartyItemName(item=item, party=p, name=n, code=c) for p, n, c in clean]
    )


class ItemImportSerializer(ItemSerializer):
    """The item as an import file has it: the form's fields, and the item
    number may be given (kept from the system the items come from)."""

    item_number = serializers.CharField(max_length=20, required=False, allow_blank=True)
    # A file may give the section's new number or a picker's text, longer than the
    # old number kept on the item; the save turns it into the old number.
    tds_section = serializers.CharField(max_length=120, required=False, allow_blank=True)

    class Meta(ItemSerializer.Meta):
        read_only_fields = []


def _certifications_cell(pks) -> str:
    """An item's certifications in one cell, by name, A to Z."""
    # Looked up once per export, as links to other masters are (exchange._names).
    if Certification not in exchange._names:
        exchange._names[Certification] = dict(Certification.objects.values_list("pk", "name"))
    names = exchange._names[Certification]
    return ", ".join(sorted((names.get(pk, str(pk)) for pk in pks or []), key=str.lower))


def _certifications_from(text: str) -> list[int]:
    out = []
    for part in text.split(","):
        name = " ".join(part.split())
        if not name:
            continue
        found = Certification.objects.filter(name__iexact=name).first()
        if found is None:
            raise ValueError(f"there is no certification called {name!r}")
        out.append(found.pk)
    return out


def _follow_item_numbers(ctx) -> None:
    for key in ("item", "service_item"):
        follow_numbers(key, item_numbers(key))


def _queryset():
    return Item.objects.select_related(
        "stock_unit",
        "sales_unit",
        "purchase_unit",
        "preferred_supplier",
        "customer",
        "customer_item__customer",
        "stock_report_customer",
        "item_group",
        "brand",
        "origin",
        "qc_check_list",
    ).prefetch_related(
        "certifications",
        "units__unit",
        "units__contains_unit",
        "gst_rates",
        "party_names__party",
        "plans__branch__company",
        "plans__transfer_from",
    )


exchange.register(
    exchange.Master(
        key="items",
        label="Items",
        noun="item",
        serializer=ItemImportSerializer,
        queryset=lambda ctx: _queryset().order_by("name"),
        save=lambda ctx, item, data: _save_item(
            item or Item(), data, getattr(getattr(ctx, "request", None), "user", None)
        ),
        search=lambda ctx, rows, params: _search(rows, params),
        after=_follow_item_numbers,
        codes={
            "item_number": exchange.Code(
                find=lambda text: Q(item_number__iexact=text), of=lambda item: item.item_number
            )
        },
        sources={"erpnext": erpnext.item_tables},
        codecs={
            # The help sheet lists the sections in force; the save checks what is typed.
            "tds_section": exchange.Codec(
                lambda v: v or "",
                lambda t: t.strip(),
                choices=lambda: [s.code for s in current_sections()],
            ),
            "certifications": exchange.Codec(
                _certifications_cell,
                _certifications_from,
                hint="Several may be written, separated by commas",
                choices=lambda: Certification.objects.filter(is_active=True).values_list(
                    "name", flat=True
                ),
                kind="list",
            ),
        },
        labels={
            "stock_unit": "Default unit (stock unit)",
            "mrp": "MRP (₹)",
            "usp": "USP",
            "best_before_value": "Best before",
            "best_before_unit": "Best before in",
            "batch_no": "Batch No",
            "retention_sample_qty": "Retention Sample Qty",
            "lead_time_days": "Lead time (days)",
            "min_order_qty": "Minimum order qty",
            "preferred_supplier": "Preferred supplier",
            "customer": "Customer (for Customer Provided)",
            "customer_item": "Customer Provided Item (Bill and Hold)",
            "stock_report_customer": "Stock Report Customer",
            "qc_required": "Quality check on receipt",
            "qc_check_list": "Quality check list",
            "sales_description": "Sales description",
            "export_description": "Export description",
            "sales_unit": "Default sales unit",
            "purchase_description": "Purchase description",
            "purchase_unit": "Default purchase unit",
            "batch_tracked": "Track batches",
            "default_request_type": "Main fulfilment",
            "maintain_stock": "Maintain stock",
            "allow_purchase": "Allow purchase",
            "allow_sales": "Allow sales",
            "purchase_charge": "Use as purchase charge",
            "sales_charge": "Use as sales charge",
            "add_to_stock": "Add to stock cost",
            "offer_to_all": "Offer to all",
            "no_salesman_commission": "No commission to salesman",
            "no_purchaser_commission": "No commission to purchaser",
            "no_invoice_discount": "No invoice discount",
            "tds_section": "TDS section",
            "reverse_charge": "Reverse charge",
            "gst_not_eligible": "Not eligible for GST input",
            "units": "Units of measure",
            "units.contains_qty": "Contains how many",
            "units.contains_unit": "Of",
            "units.length_cm": "Length (cm)",
            "units.breadth_cm": "Breadth (cm)",
            "units.height_cm": "Height (cm)",
            "units.net_kg": "Net weight (kg)",
            "units.gross_kg": "Gross weight (kg)",
            "units.barcode": "Barcode",
            "units.used_for": "Used for",
            "party_names": "Customer and supplier names",
            "party_names.party": "Customer or supplier",
            "party_names.name": "Their item name",
            "party_names.code": "Their item code",
            "plans": "Stock planning",
            "plans.branch": "Branch",
            "plans.fulfilment": "Fulfilment",
            "plans.transfer_from": "Transfer from",
            "plans.transfer_days": "Transfer days",
            "plans.safety_qty": "Safety stock",
            "plans.order_up_to": "Order up to",
            "gst_rates": "GST rates",
            "gst_rates.valid_from": "From",
            "gst_rates.rate": "GST rate (%)",
        },
        hints={
            "item_number": "Leave empty for the next number; or give the item's code "
            "from your old system (new items then carry on after the highest)",
            "best_before_value": "A number: manufacturing date plus this is the best-before date",
            "min_order_qty": "In the default unit",
            "retention_sample_qty": "In the default unit; made on top of a shortage when "
            "there is no Max Stock or Min Order Qty",
            "plans.safety_qty": "In the default unit",
            "plans.order_up_to": "In the default unit; empty refills to the safety stock",
            "plans.transfer_from": "Only for Transfer: the branch it comes from",
            "plans.transfer_days": "Only for Transfer: days on the way",
            "stock_report_customer": "The customer this white-label item is packed for: "
            "their Customer Item Stock Report lists it. Empty for our own items",
            "tds_section": "The section a purchase of this item deducts TDS under: its old "
            "number (194Q) or its new one (393(1) Sl. 8(ii)) where only one old section has "
            "it; empty for none (goods: 194Q when the company deducts it)",
            "reverse_charge": "Services only: whether we pay the GST instead of the supplier",
            "gst_not_eligible": "Yes when the GST on buying it cannot be claimed back (blocked "
            "credit): it is added to the item's cost",
            "units.contains_qty": "Leave empty on the stock unit's row",
            "units.contains_unit": "Leave empty on the stock unit's row",
        },
    )
)


PAGE_SIZE = 25


def _words(text: str) -> list[str]:
    return [w for w in text.replace("%", " ").split() if w]


PICK_LIMIT = 50


def picked(rows, params):
    """For a type-to-search item picker on an entry form. With ?search=1 only the
    first 50 items (by name) whose name, item no. or barcode holds every word typed
    in q, plus the items named in ids (those already on the entry's lines), so a
    form never loads all 12,000 items (Sidharth 2026-11-24). With no q at all, only
    the ids. Without search=1, every row as before."""
    if params.get("search") != "1":
        return rows
    ids = {int(x) for x in params.get("ids", "").split(",") if x.strip().isdigit()}
    if "q" not in params:
        return rows.filter(pk__in=ids)
    found = rows
    for word in _words(params.get("q", "")):
        found = found.filter(
            Q(name__icontains=word)
            | Q(item_number__icontains=word)
            | Q(units__barcode__icontains=word)
        )
    first = found.order_by("name", "pk").values_list("pk", "name").distinct()[:PICK_LIMIT]
    return rows.filter(pk__in={pk for pk, _ in first} | ids)


def _search(rows, params):
    """Keep the items that match every column search of the Items screen; each word
    typed in a box must appear in that column (capitals ignored), as the boxes do on
    short lists."""
    for word in _words(params.get("no", "")):
        rows = rows.filter(
            Q(item_number__icontains=word) | Q(units__barcode__icontains=word)
        ).distinct()
    for word in _words(params.get("name", "")):
        rows = rows.filter(name__icontains=word)
    for word in _words(params.get("group_name", "")):
        rows = rows.filter(item_group__name__icontains=word)
    for word in _words(params.get("hsn", "")):
        rows = rows.filter(hsn__icontains=word)
    for word in _words(params.get("unit", "")):
        rows = rows.filter(
            Q(stock_unit__name__icontains=word) | Q(stock_unit__short_name__icontains=word)
        )
    # Columns a person may add with "Choose Columns…"
    for param, fields in {
        "brand": ["brand__name"],
        "origin": ["origin__name"],
        "delivery_hsn": ["delivery_hsn"],
        "supplier": ["preferred_supplier__name"],
        "customer": ["customer__name"],
        "report_customer": ["stock_report_customer__name"],
        "sales_unit": ["sales_unit__name", "sales_unit__short_name"],
        "purchase_unit": ["purchase_unit__name", "purchase_unit__short_name"],
    }.items():
        for word in _words(params.get(param, "")):
            match = Q()
            for field in fields:
                match |= Q(**{f"{field}__icontains": word})
            rows = rows.filter(match)
    # Certifications: the words typed, together, in the name of one of the item's ticks.
    phrase = " ".join(params.get("certifications", "").split())
    if phrase:
        rows = rows.filter(certifications__name__icontains=phrase).distinct()
    # TDS Section: the old number ("194q") or the new one ("393(1) sl. 8"); "none"
    # finds the items with no section (Sidharth 2026-11-26: fill them by Excel).
    tds = params.get("tds", "").strip()
    if tds.lower() in ("none", "-", "empty", "blank"):
        rows = rows.filter(tds_section="")
    elif tds:
        rows = rows.filter(tds_section__in=_sections_matching(tds))
    gst = _words(params.get("gst", ""))
    if gst or params.get("sort", "").removeprefix("-") == "gst":
        today = ItemGstRate.objects.filter(item=OuterRef("pk"), valid_from__lte=date.today())
        rows = rows.annotate(
            gst_rate=Subquery(today.order_by("-valid_from").values("rate")[:1]),
            gst_today=Cast("gst_rate", CharField()),
        )
        for word in gst:
            rows = rows.filter(gst_today__startswith=word)
    group = params.get("group", "")
    if group.isdigit():
        rows = rows.filter(item_group__in=_group_and_below(int(group)))
    return rows


def _sections_matching(text: str) -> set[str]:
    """The old numbers of the sections whose old number, new number or name holds
    every word typed (capitals ignored)."""
    words = [w.lower() for w in text.split()]
    found = set()
    for sec in current_sections():
        seen = f"{sec.code} {sec.new_code} {sec.name}".lower()
        if all(w in seen for w in words):
            found.add(sec.code)
    return found


# What each column of the Items list sorts by (Sidharth, 2026-11-24: click a heading).
SORTS = {
    "no": "item_number",
    "name": "name",
    "group": "item_group__name",
    "hsn": "hsn",
    "unit": "stock_unit__name",
    "gst": "gst_rate",
    "brand": "brand__name",
    "origin": "origin__name",
    "type": "item_type",
    "delivery_hsn": "delivery_hsn",
    "mrp": "mrp",
    "supplier": "preferred_supplier__name",
    "customer": "customer__name",
    "report_customer": "stock_report_customer__name",
    "sales_unit": "sales_unit__name",
    "purchase_unit": "purchase_unit__name",
    "maintain_stock": "maintain_stock",
    "batches": "batch_tracked",
    "qc": "qc_required",
    "allow_purchase": "allow_purchase",
    "allow_sales": "allow_sales",
    "no_salesman_commission": "no_salesman_commission",
    "no_purchaser_commission": "no_purchaser_commission",
    "no_invoice_discount": "no_invoice_discount",
    "lead": "lead_time_days",
    "moq": "min_order_qty",
    "tds": "tds_section",
}


def _sort(key: str) -> list:
    """`sort=hsn` sorts A to Z (smallest first), `sort=-hsn` Z to A; empty boxes last."""
    field = SORTS.get(key.removeprefix("-"))
    if field is None:
        return []
    expr = F(field)
    return [expr.desc(nulls_last=True) if key.startswith("-") else expr.asc(nulls_last=True)]


def _group_and_below(top: int) -> set[int]:
    children: dict[int | None, list[int]] = {}
    for pk, parent in ItemGroup.objects.values_list("pk", "parent_id"):
        children.setdefault(parent, []).append(pk)
    found, todo = set(), [top]
    while todo:
        pk = todo.pop()
        if pk not in found:
            found.add(pk)
            todo.extend(children.get(pk, []))
    return found


LIST_CHUNK = 500


class ItemListView(APIView):
    permission_classes = [Signed]

    def get(self, request):
        _check(request, VIEW)
        if "page" in request.query_params:
            return self._page(request)
        # A picker on a masters screen (batches, BOMs, price lists, a party's
        # products, the stock reports): the first 50 items that match what is
        # typed, plus the ones already chosen (Sidharth, 2026-11-25). Without
        # this the screen downloaded all 12,457 items, 16 MB of JSON.
        if request.query_params.get("search") == "1":
            rows = _queryset()
            # The Batches screen picks among the items that keep batches.
            if request.query_params.get("batch_tracked") == "1":
                rows = rows.filter(batch_tracked=True)
            # Bill and Hold picks a customer's own item.
            if request.query_params.get("request_type") == Item.CUSTOMER_PROVIDED:
                rows = rows.filter(default_request_type=Item.CUSTOMER_PROVIDED)
            # The stock reports pick among the items that keep stock.
            if request.query_params.get("maintain_stock") == "1":
                rows = rows.filter(maintain_stock=True)
            # A party's own Item Prices pick among the items it may deal in: those
            # allowed for sale (side=customer) or purchase (side=supplier), and with
            # products listed on its form, only those plus "Offer to all".
            side = request.query_params.get("side")
            if side in ("customer", "supplier"):
                rows = rows.filter(
                    **{"allow_sales" if side == "customer" else "allow_purchase": True}
                )
                listed = {
                    int(x)
                    for x in request.query_params.get("products", "").split(",")
                    if x.strip().isdigit()
                }
                if listed:
                    rows = rows.filter(Q(offer_to_all=True) | Q(pk__in=listed))
            rows = picked(rows, request.query_params).order_by("name")
            return Response(ItemSerializer(rows, many=True, context={"list": True}).data)
        # Built LIST_CHUNK items at a time and kept only as JSON text: the whole
        # list at once (12,457 items after the ERPNext import, 2026-11-24) went
        # past the server's 1 GB of memory.
        ids = list(Item.objects.order_by("name").values_list("pk", flat=True))
        parts = []
        for start in range(0, len(ids), LIST_CHUNK):
            chunk = _queryset().filter(pk__in=ids[start : start + LIST_CHUNK]).order_by("name")
            data = ItemSerializer(chunk, many=True, context={"list": True}).data
            if data:
                parts.append(json.dumps(data, cls=JSONEncoder, ensure_ascii=False)[1:-1])
        body = f"[{','.join(parts)}]".encode()
        response = HttpResponse(content_type="application/json")
        if "gzip" in request.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body, compresslevel=5)  # 17 MB of JSON is about 1 MB
            response["Content-Encoding"] = "gzip"
        response["Vary"] = "Accept-Encoding"
        response.content = body
        return response

    def _page(self, request):
        """The Items screen asks for one page of 25 at a time, with its column searches
        (Sidharth, 2026-11-24): a long catalogue must open at once. Inactive items are
        left out, or with ?inactive=1 shown in A to Z order with the active ones
        (Sidharth, 2026-12-29), marked inactive on the screen."""
        rows = _search(_queryset(), request.query_params)
        # Inactive items stay hidden unless "Show Inactive Items" is ticked (Sidharth, 2026-11-24).
        if request.query_params.get("inactive") != "1":
            rows = rows.filter(is_active=True)
        by = _sort(request.query_params.get("sort", ""))
        rows = rows.order_by(*by, "name", "pk")
        count = rows.count()
        last = max(1, -(-count // PAGE_SIZE))
        try:
            page = min(max(1, int(request.query_params["page"])), last)
        except ValueError:
            page = 1
        shown = rows[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        return Response(
            {
                "count": count,
                "page": page,
                "pages": last,
                "page_size": PAGE_SIZE,
                "results": ItemSerializer(shown, many=True, context={"list": True}).data,
            }
        )

    @tenant_atomic()
    def post(self, request):
        _check(request, EDIT)
        serializer = ItemSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        item = Item()
        _save_item(item, dict(serializer.validated_data), request.user)
        return Response(
            ItemSerializer(_queryset().get(pk=item.pk)).data, status=status.HTTP_201_CREATED
        )


BULK_LIMIT = 1000


class StockReportCustomerView(APIView):
    """Items list > Actions > "Set Stock Report Customer…" (Sidharth, 2026-12-05,
    mockups/customer-stock-report): sets, or clears with customer null, the
    customer of every ticked item at once. "Customer Provided" items are left
    alone: their own customer already gets them in the report."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request):
        _check(request, EDIT)
        ids = request.data.get("items")
        if not isinstance(ids, list) or not ids or not all(isinstance(x, int) for x in ids):
            raise ValidationError({"items": ["Tick the items to set."]})
        if len(ids) > BULK_LIMIT:
            raise ValidationError({"items": [f"Set at most {BULK_LIMIT:,} items at a time."]})
        customer = None
        if request.data.get("customer") is not None:
            customer = Party.objects.filter(pk=request.data["customer"]).first()
            if customer is None:
                raise ValidationError({"stock_report_customer": ["No such customer."]})
            check_report_customer(customer)
        rows = Item.objects.select_for_update().filter(pk__in=ids)
        changed = skipped = 0
        for item in rows:
            if item.default_request_type == Item.CUSTOMER_PROVIDED:
                skipped += 1
                continue
            if item.stock_report_customer_id == (customer.pk if customer else None):
                continue
            item.stock_report_customer = customer
            item.save(update_fields=["stock_report_customer"])
            changed += 1
        return Response({"changed": changed, "skipped": skipped})


class PlanBranchesView(APIView):
    """Every branch of every company that keeps stock, for the Stock Planning
    lines of an item (items are shared by the whole group)."""

    permission_classes = [Signed]

    def get(self, request):
        _check(request, VIEW)
        rows = Branch.objects.filter(no_stock=False).select_related("company")
        return Response(
            [
                {
                    "id": b.pk,
                    "name": b.name,
                    "company": b.company_id,
                    "company_name": b.company.name,
                    "is_active": b.is_active,
                }
                for b in rows.order_by("company__name", "name")
            ]
        )


class ItemCountsView(APIView):
    """What the Dashboard needs to count, as numbers. It used to read the whole
    item list for this (16 MB of JSON on every sign-in, 2026-11-25)."""

    permission_classes = [Signed]

    def get(self, request):
        _check(request, VIEW)
        return Response(
            {
                # Items from before the brand became required: shown until a brand is picked.
                "without_brand": Item.objects.filter(is_active=True, brand__isnull=True).count()
            }
        )


class ItemDetailView(APIView):
    """Edit only: items are never deleted, only made inactive."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        item = _queryset().filter(pk=pk).first()
        if item is None:
            raise NotFound("No such item.")
        return Response(ItemSerializer(item).data)

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, EDIT)
        item = Item.objects.select_for_update().filter(pk=pk).first()
        if item is None:
            raise NotFound("No such item.")
        serializer = ItemSerializer(item, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        _save_item(item, dict(serializer.validated_data), request.user)
        return Response(ItemSerializer(_queryset().get(pk=item.pk)).data)


def finer_hsn(old: str, new: str) -> bool:
    """True when `new` only makes `old` more exact: a longer code that starts with the
    same digits (090240 -> 09024020). Sidharth 2026-12-17: items move to 8-digit HSN
    codes even after entries; old entries keep the code they were made with."""
    return bool(old) and len(new) > len(old) and new.startswith(old)


def _without_finer_hsn(item: Item, data: dict) -> dict:
    """`data` less any HSN change that only makes the code more exact, so the in-use
    lock (refuse_key_changes) lets it through and still refuses every other change."""
    if not item.pk:
        return data
    keep = dict(data)
    for field in ("hsn", "delivery_hsn"):
        new = keep.get(field)
        old = _saved_hsn(item, field)
        if not new or new == old:
            continue
        if finer_hsn(old, new):
            keep.pop(field)
        elif len(old) < 8 and (why := uses("item", item)):
            raise ValidationError(
                {
                    field: [
                        f"This item is in use ({', '.join(why)}), so its HSN code can only "
                        f"move to a longer code that starts with {old}."
                    ]
                }
            )
    return keep


def _saved_hsn(item, field: str = "hsn") -> str:
    """The HSN code stored for an existing item (blank for a new one)."""
    return Item.objects.filter(pk=item.pk).values_list(field, flat=True).first() or ""
