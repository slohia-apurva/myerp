"""Bills of materials (Sidharth, 2026-11-22, preview 14 in mockups/planning).

A BOM says what one batch of an item needs: its materials, with a loss allowed
on each, and the by-products and scrap it gives. An item can have several
versions; exactly one active version is its Default, which planning and new
Manufacturing Orders start from. A BOM posts nothing.

BOMs are kept for the whole group of companies, like items."""

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower

from core.models import (
    PACKAGE_TYPES,
    Branch,
    Company,
    Item,
    Party,
    SalesPerson,
    Unit,
    WarehouseLocation,
)

QTY = {"max_digits": 18, "decimal_places": 6}
MONEY = {"max_digits": 18, "decimal_places": 2}


class Bom(models.Model):
    OWN, JOB_WORK = "own", "job_work"
    KINDS = [(OWN, "Own production"), (JOB_WORK, "Job work for a customer")]
    DRAFT, ACTIVE = "draft", "active"
    STATUSES = [(DRAFT, "Draft"), (ACTIVE, "Active")]

    number = models.CharField(max_length=20, unique=True)
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="boms")
    version = models.PositiveIntegerField()
    name = models.CharField(max_length=80)
    is_default = models.BooleanField(default=False)
    kind = models.CharField(max_length=10, choices=KINDS, default=OWN)
    # Job work: whose goods it is made from (optional: a version may serve any customer).
    customer = models.ForeignKey(
        Party, null=True, blank=True, on_delete=models.PROTECT, related_name="boms"
    )
    makes_qty = models.DecimalField(**QTY)
    makes_unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    valid_from = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=200, blank=True)
    # How to pack it (Sidharth, 2026-11-23): copied onto each Manufacturing Order.
    packing_notes = models.TextField(blank=True)
    # This product's own checks before production (Sidharth, 2026-12-12, preview 10c), added to
    # the company's Pre-Production Cleaning list on each Manufacturing Order.
    cleaning_notes = models.TextField(blank=True)
    status = models.CharField(max_length=8, choices=STATUSES, default=ACTIVE)
    is_active = models.BooleanField(default=True)  # cleared by the "Disabled" tick
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["item__name", "version"]
        verbose_name = "BOM"
        constraints = [
            models.UniqueConstraint(fields=["item", "version"], name="bom_version_once"),
            models.UniqueConstraint("item", Lower("name"), name="bom_name_once_per_item"),
            models.UniqueConstraint(
                fields=["item"], condition=models.Q(is_default=True), name="bom_one_default"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.number} {self.item} v{self.version}"


class BomLine(models.Model):
    """One material for `makes_qty` of the item. `loss_pct` is added on top when
    a Manufacturing Order works out what to issue."""

    bom = models.ForeignKey(Bom, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveIntegerField(default=0)
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="bom_uses")
    qty = models.DecimalField(**QTY)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    loss_pct = models.DecimalField(max_digits=7, decimal_places=3, default=0)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.item} {self.qty}"


class BomByproduct(models.Model):
    """A by-product or scrap a batch gives. One with a value lowers the cost of
    the main item; the production entry receives it into stock later."""

    SCRAP, BY_PRODUCT = "scrap", "by_product"
    KINDS = [(SCRAP, "Scrap"), (BY_PRODUCT, "By-product")]

    bom = models.ForeignKey(Bom, on_delete=models.CASCADE, related_name="byproducts")
    position = models.PositiveIntegerField(default=0)
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="bom_byproducts")
    qty = models.DecimalField(**QTY)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=10, choices=KINDS, default=SCRAP)
    rate = models.DecimalField(**QTY, default=0)  # value of one unit; 0 for worthless scrap

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.item} {self.qty}"


class ManufacturingOrder(models.Model):
    """What to make, how much, by when and with which BOM version (Sidharth,
    2026-11-23, preview 15d). It posts nothing: the Material Issue and the
    Production Entry that follow move the stock.

    Materials: the lines from the BOM version are fixed (worked out from it for
    the order's quantity); lines added on the order ("Added") may be changed or
    removed, on a draft and after Submit until the order is done. Pack Details
    start from the item (MRP, USP, Batch No, Best Before) and the BOM (Packing
    Notes) and may be changed on the order."""

    DRAFT, NOT_STARTED, IN_PROCESS = "draft", "not_started", "in_process"
    COMPLETED, CLOSED, CANCELLED = "completed", "closed", "cancelled"
    STATUSES = [
        (DRAFT, "Draft"),
        (NOT_STARTED, "Not Started"),
        (IN_PROCESS, "In Process"),
        (COMPLETED, "Completed"),
        (CLOSED, "Closed"),
        (CANCELLED, "Cancelled"),
    ]
    OPEN = (NOT_STARTED, IN_PROCESS)
    DAYS, MONTHS = Item.DAYS, Item.MONTHS

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    number = models.CharField(max_length=30, blank=True)  # given on Submit
    order_date = models.DateField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="manufacturing_orders")
    qty = models.DecimalField(**QTY)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    bom = models.ForeignKey(Bom, on_delete=models.PROTECT, related_name="orders")
    # Job work: whose goods it is made from.
    customer = models.ForeignKey(
        Party, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    start_date = models.DateField()
    due_date = models.DateField()
    sales_order = models.ForeignKey(
        "selling.SalesOrder", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    materials_from = models.ForeignKey(
        WarehouseLocation, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    goods_to = models.ForeignKey(
        WarehouseLocation, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    supervisor = models.ForeignKey(
        SalesPerson, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    notes = models.TextField(blank=True)
    # Pack Details.
    mrp = models.DecimalField(**MONEY, null=True, blank=True)
    usp = models.DecimalField(**MONEY, null=True, blank=True)
    usp_per = models.ForeignKey(
        Unit, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    batch_no = models.CharField(max_length=60, blank=True)
    pkd_date = models.DateField(null=True, blank=True)
    best_before_value = models.PositiveIntegerField(null=True, blank=True)
    best_before_unit = models.CharField(max_length=6, choices=Item.PERIODS, default=DAYS)
    expiry_date = models.DateField(null=True, blank=True)
    packing_notes = models.TextField(blank=True)
    # Pre-Production Cleaning: the company's list and the BOM version's Cleaning Notes, one check
    # per line, changeable on the order (preview 10c).
    cleaning_checklist = models.TextField(blank=True)
    made_qty = models.DecimalField(**QTY, default=0)  # in the order's unit, by Production Entries
    status = models.CharField(max_length=12, choices=STATUSES, default=DRAFT)
    cancel_reason = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-order_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "number", condition=~models.Q(number=""), name="mo_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft manufacturing order {self.pk}"


class MoSalesOrder(models.Model):
    """A sales order a manufacturing order makes for (Sidharth, 2026-12-12, preview 9):
    one draft order grows with each sales order short of the same product at the same
    branch (and customer, for job work) instead of a new order per sales order. `qty`
    is what that sales order added, in the order's unit; 0 with `covered` when the order
    was already big enough."""

    order = models.ForeignKey(
        "ManufacturingOrder", on_delete=models.CASCADE, related_name="for_sales"
    )
    sales_order = models.ForeignKey(
        "selling.SalesOrder", on_delete=models.CASCADE, related_name="made_on_mos"
    )
    qty = models.DecimalField(**QTY, default=0)
    covered = models.BooleanField(default=False)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["added_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["order", "sales_order"], name="mo_sales_order_once")
        ]

    def __str__(self) -> str:
        return f"{self.order} for {self.sales_order}"


class ManufacturingOrderLine(models.Model):
    """One material for the whole order. `per_unit` is for one of the order's
    unit; `required` = per_unit x qty, plus the loss. A line from the BOM is
    fixed; an added one is not."""

    order = models.ForeignKey(ManufacturingOrder, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    per_unit = models.DecimalField(**QTY)
    loss_pct = models.DecimalField(max_digits=7, decimal_places=3, default=0)
    required = models.DecimalField(**QTY)
    issued = models.DecimalField(**QTY, default=0)  # by Material Issues
    from_bom = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.item} x {self.required}"


class ManufacturingOrderPick(models.Model):
    """Where a material of a submitted order is to be taken from (Sidharth,
    2026-11-23, preview 17): one bin, batch and package each, in the item's
    stock unit. Chosen on the draft (Sidharth, 2026-12-14, preview 11b) or
    proposed on Submit by the pick list rule, and changeable while the order is
    open; a draft or open order's picks are held for it."""

    order = models.ForeignKey(ManufacturingOrder, on_delete=models.CASCADE, related_name="picks")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    location = models.ForeignKey(WarehouseLocation, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(
        "core.Batch", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    package = models.ForeignKey(
        "core.Package", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    qty = models.DecimalField(**QTY)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.item} x {self.qty} from {self.location}"


class MaterialIssue(models.Model):
    """Materials going out to a Manufacturing Order (Sidharth, 2026-12-12,
    preview mockups/manufacturing/4): one entry per day or trip; each package is
    scanned (or its number typed) and checked against the order's picks. On
    Submit the goods leave their bins at their batch's own cost into Work in
    Progress; a customer's goods move as quantity only."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    order = models.ForeignKey(ManufacturingOrder, on_delete=models.PROTECT, related_name="issues")
    number = models.CharField(max_length=30, blank=True)  # given on Submit
    issue_date = models.DateField()
    issued_to = models.ForeignKey(
        SalesPerson, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    notes = models.TextField(blank=True)
    value = models.DecimalField(**MONEY, default=0)
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    cancel_reason = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-issue_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company",
                "number",
                condition=~models.Q(number=""),
                name="material_issue_number_unique",
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft material issue {self.pk}"


class MaterialIssueRow(models.Model):
    """One package (or loose stock) going out, in the item's stock unit.
    `extra`: not on the order's picks, taken from free stock."""

    issue = models.ForeignKey(MaterialIssue, on_delete=models.CASCADE, related_name="rows")
    position = models.PositiveIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    location = models.ForeignKey(WarehouseLocation, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(
        "core.Batch", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    package = models.ForeignKey(
        "core.Package", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    qty = models.DecimalField(**QTY)
    extra = models.BooleanField(default=False)
    cost = models.DecimalField(**MONEY, default=0)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.item} {self.qty}"


class MaterialReturn(models.Model):
    """Materials issued to a Manufacturing Order and not used, back into the
    store (Sidharth, 2026-12-12, preview mockups/manufacturing/5). A package
    comes back with what is left in it, keeps its number and goes to a bin;
    loose goods go into a new package. Back at the cost they went out at."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    order = models.ForeignKey(ManufacturingOrder, on_delete=models.PROTECT, related_name="returns")
    number = models.CharField(max_length=30, blank=True)  # given on Submit
    return_date = models.DateField()
    returned_by = models.ForeignKey(
        SalesPerson, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    notes = models.TextField(blank=True)
    value = models.DecimalField(**MONEY, default=0)
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    cancel_reason = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-return_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company",
                "number",
                condition=~models.Q(number=""),
                name="material_return_number_unique",
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft material return {self.pk}"


class MaterialReturnRow(models.Model):
    """One package (or loose goods) coming back, in the item's stock unit, into
    `location`. Loose goods name a `package_type` and get a new package
    (`made_package`) on Submit."""

    ret = models.ForeignKey(MaterialReturn, on_delete=models.CASCADE, related_name="rows")
    position = models.PositiveIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    location = models.ForeignKey(WarehouseLocation, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(
        "core.Batch", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    package = models.ForeignKey(
        "core.Package", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    package_type = models.CharField(max_length=10, choices=PACKAGE_TYPES, blank=True)
    made_package = models.ForeignKey(
        "core.Package", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    qty = models.DecimalField(**QTY)
    cost = models.DecimalField(**MONEY, default=0)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.item} {self.qty}"


class ProductionEntry(models.Model):
    """Finished goods made on a manufacturing order, one entry per day (Sidharth,
    2026-12-12, preview 6, approved). Each entry has its own batch, Pkd and
    Expiry dates; the goods go into bins as numbered packages. The materials it
    takes are the BOM quantities for what was made (`uses`), at what they cost
    when issued to the order; by-products come in at their BOM rate. "Complete
    The Order" on the last entry closes the order: every batch of the order is
    given one cost per unit (materials really used less by-products, over all
    made), and the difference follows the goods (`closing`)."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    order = models.ForeignKey(ManufacturingOrder, on_delete=models.PROTECT, related_name="entries")
    number = models.CharField(max_length=30, blank=True)  # given on Submit
    entry_date = models.DateField()
    made_by = models.ForeignKey(
        SalesPerson, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    batch_no = models.CharField(max_length=60, blank=True)
    batch = models.ForeignKey(
        "core.Batch", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    pkd_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    qty = models.DecimalField(**QTY, default=0)  # made, in the item's stock unit
    complete = models.BooleanField(default=False)  # "Complete The Order"
    notes = models.TextField(blank=True)
    value = models.DecimalField(**MONEY, default=0)  # the goods made, as posted
    byproduct_value = models.DecimalField(**MONEY, default=0)
    closing_value = models.DecimalField(**MONEY, default=0)  # the order closing's true-up
    closing = models.JSONField(default=dict, blank=True)  # its tables, as posted
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    cancel_reason = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-entry_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company",
                "number",
                condition=~models.Q(number=""),
                name="production_entry_number_unique",
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft production entry {self.pk}"


class ProductionEntryPut(models.Model):
    """Where the goods made go: `packages` × `package_qty` (stock unit) into a bin."""

    entry = models.ForeignKey(ProductionEntry, on_delete=models.CASCADE, related_name="puts")
    position = models.PositiveIntegerField()
    location = models.ForeignKey(WarehouseLocation, on_delete=models.PROTECT, related_name="+")
    packages = models.PositiveIntegerField()
    package_type = models.CharField(max_length=10, choices=PACKAGE_TYPES)
    package_qty = models.DecimalField(**QTY)
    qty = models.DecimalField(**QTY)
    cost = models.DecimalField(**MONEY, default=0)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.qty} into {self.location}"


class ProductionEntryUse(models.Model):
    """A material the day's goods took: the BOM quantity for what was made, in
    the item's stock unit, at the cost it went out to the order at."""

    entry = models.ForeignKey(ProductionEntry, on_delete=models.CASCADE, related_name="uses")
    position = models.PositiveIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY)
    rate = models.DecimalField(**QTY, default=0)
    cost = models.DecimalField(**MONEY, default=0)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.item} {self.qty}"


class ProductionEntryByproduct(models.Model):
    """A by-product or scrap of the day, from the BOM, into a bin as packages
    like the goods, at the BOM's rate (stock unit)."""

    entry = models.ForeignKey(ProductionEntry, on_delete=models.CASCADE, related_name="byproducts")
    position = models.PositiveIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    location = models.ForeignKey(WarehouseLocation, on_delete=models.PROTECT, related_name="+")
    packages = models.PositiveIntegerField()
    package_type = models.CharField(max_length=10, choices=PACKAGE_TYPES)
    package_qty = models.DecimalField(**QTY)
    qty = models.DecimalField(**QTY)
    rate = models.DecimalField(**QTY, default=0)
    value = models.DecimalField(**MONEY, default=0)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.item} {self.qty}"


class ProductionPlan(models.Model):
    """A project order's products in one entry (Sidharth, 2026-12-12, preview 8): what
    all of them need together, at every level of their BOMs, against stock and open
    orders. The plan holds and posts nothing; "Create ▾" makes draft manufacturing
    orders and draft purchase orders from it, listed in `made`."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    number = models.CharField(max_length=40, blank=True)
    name = models.CharField(max_length=120)
    plan_date = models.DateField()
    customer = models.ForeignKey(
        "core.Ledger", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    sales_order = models.ForeignKey(
        "selling.SalesOrder", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    needed_by = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    use_free_stock = models.BooleanField(default=True)
    # What "Create ▾" made: {"mos": [ids], "pos": [ids]}.
    made = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "number"],
                condition=~models.Q(number=""),
                name="production_plan_number_unique",
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Production plan {self.pk}"


class ProductionPlanLine(models.Model):
    plan = models.ForeignKey(ProductionPlan, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    bom = models.ForeignKey(Bom, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    due_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.plan} line {self.position}"
