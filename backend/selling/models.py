"""Sales documents (spec 00, module 3c). This first slice is the sales order:
what a customer asked us for. It posts nothing to either ledger; the delivery
note and the sales invoice, built later, do.

A sales order is saved as a draft (changeable), then submitted: it gets its
number and is fixed. A submitted order is never edited; it is cancelled and a
new one made (Duplicate), as for every entry (rule 1).
"""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from core.models import (
    Batch,
    Branch,
    Company,
    CreditTerm,
    Item,
    ItemUnit,
    Ledger,
    Package,
    SalesPerson,
    TermsSet,
    Unit,
    WarehouseLocation,
)
from shipping.models import CourierAccount

MONEY = {"max_digits": 18, "decimal_places": 2}
QTY = {"max_digits": 18, "decimal_places": 6}


class SalesOrder(models.Model):
    DRAFT, ON_HOLD, ORDERED, PART_DELIVERED, DELIVERED, CLOSED, CANCELLED = (
        "draft",
        "on_hold",
        "ordered",
        "part_delivered",
        "delivered",
        "closed",
        "cancelled",
    )
    STATUSES = [
        (DRAFT, "Draft"),
        (ON_HOLD, "On Hold"),
        (ORDERED, "Ordered"),
        (PART_DELIVERED, "Part delivered"),
        (DELIVERED, "Delivered"),
        (CLOSED, "Closed"),
        (CANCELLED, "Cancelled"),
    ]
    OPEN = (ORDERED, PART_DELIVERED)

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="sales_orders")
    # The customer's ledger in this company (under Sundry Debtors).
    customer = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="sales_orders")
    # Where the goods go out from (Sidharth, 2026-11-19): a branch of the company,
    # or one area of it ("area"): stock is then looked for only in that area and
    # the racks and bins under it, else anywhere in the branch.
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="sales_orders")
    area = models.ForeignKey(
        WarehouseLocation, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # Given on Submit, from the company's (or branch's) Sales order series.
    number = models.CharField(max_length=30, blank=True)
    order_date = models.DateField()
    delivery_date = models.DateField(null=True, blank=True)
    credit_term = models.ForeignKey(
        CreditTerm, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # Our branch whose GST registration bills the goods ("Bill From").
    bill_from = models.ForeignKey(
        Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # The customer's addresses as they were on the order: billing (it decides the
    # place of supply) and shipping.
    bill_address = models.JSONField(default=dict, blank=True)
    ship_address = models.JSONField(default=dict, blank=True)
    # An export order's notify party, one of the customer's addresses (its "Notify"
    # one unless picked); empty prints "Same as consignee" (Sidharth 2026-12-23).
    notify_address = models.JSONField(default=dict, blank=True)
    # None: "By Customer" (the customer collects).
    transporter = models.ForeignKey(
        CourierAccount, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    salesman = models.ForeignKey(
        SalesPerson, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # The customer's contacts (ids) who get the order confirmation by mail.
    mail_to = models.JSONField(default=list, blank=True)
    customer_po_no = models.CharField(max_length=60, blank=True)
    customer_po_date = models.DateField(null=True, blank=True)
    terms_set = models.ForeignKey(
        TermsSet, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    terms = models.TextField(blank=True)  # printed for the customer
    notes = models.TextField(blank=True)  # internal, not printed
    status = models.CharField(max_length=14, choices=STATUSES, default=DRAFT)
    interstate = models.BooleanField(default=False)
    # The customer's Invoice Discount when the order was first saved (Sidharth,
    # 2026-12-22): kept for the order; lines carry their own share.
    discount_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    taxable_total = models.DecimalField(**MONEY, default=Decimal("0"))
    cgst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    igst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    round_off = models.DecimalField(**MONEY, default=Decimal("0"))
    total = models.DecimalField(**MONEY, default=Decimal("0"))
    cancel_reason = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # What Submit found short at the branch and what it did, one entry per item:
    # {item, item_name, expected, short, unit_name, action: ok|po|make|transfer|
    # no_supplier|failed, order, message} (buying/planning.py).
    shortages = models.JSONField(default=list, blank=True)
    # Why Submit put the order On Hold, below the customer's Minimum Order Value
    # (Sidharth, 2026-11-25, previews mockups/sales/20a-20c): {value, minimum,
    # at, mailed_to: [addresses], mail_error, released_by, released_at, reason}.
    # Kept after the hold ends, for the record. Empty: never held.
    hold = models.JSONField(default=dict, blank=True)
    # Bill and Hold (Sidharth, 2026-12-01, mockups/bill-and-hold): goods bought
    # for this customer are billed and kept at our factory as their own item.
    # No pick list; each purchase receipt makes and submits the delivery note
    # and the customer's stock receipt, and a draft invoice (selling/bill_and_hold.py).
    bill_and_hold = models.BooleanField(default=False)
    # "Waiting for Stock" (Sidharth, 2026-12-08): Submit found a line short, so
    # no pick list was made; each Goods Receipt or Stock Transfer received at the
    # branch checks again and makes it once every line is in stock (selling/picking.py).
    waiting_for_stock = models.BooleanField(default=False)
    # Goods Stay in Place (Sidharth, 2026-12-04, mockups/inter-company): a sale
    # to another company of the group whose branch shares these premises. No
    # stores pick list; Submit picks by the rule and makes the delivery note, and
    # the invoice's Submit makes and submits the other company's purchase order,
    # goods receipt (same bins, batches, bags) and bill (selling/in_place.py).
    in_place = models.BooleanField(default=False)
    # An overseas customer is sold to in their own currency (Sidharth, 2026-12-17,
    # mockups/export-docs/2): the rate typed on each line is in `currency`, kept
    # as fc_rate / fc_amount, and fc_total is the order's value in it. Every
    # other amount stays in rupees at `exchange_rate`, the rate expected when
    # booking, so reports read it like any order. The invoice reprices the lines
    # at the customs rate (selling/order_currency.py).
    currency = models.CharField(max_length=3, default="INR")
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=9, null=True, blank=True)
    fc_total = models.DecimalField(**MONEY, default=Decimal("0"))
    # Shipment and payment terms printed on the Proforma Invoice, filled from the
    # customer's Export box: incoterm, incoterm_place, port_of_loading,
    # port_of_discharge, final_destination, mode, shipment_by, valid_till,
    # advance_percent, payment, payment_days, freight, insurance (order_currency.py).
    export_details = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-order_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "number", condition=~models.Q(number=""), name="so_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft sales order {self.pk}"


class SalesOrderLine(models.Model):
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    # Printed under the item name: the item's sales description unless changed here.
    description = models.TextField(blank=True)
    # One of the item's own units (Sidharth, 2026-11-19): starts at its Sales Unit.
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    rate = models.DecimalField(**QTY, validators=[MinValueValidator(0)])
    # Where the rate came from when it was filled in: "own" (the customer's own
    # price), a price list's name, "mrp", or "" (typed).
    rate_source = models.CharField(max_length=80, blank=True)
    # The customer's Invoice Discount on this line (0 for an item ticked "No
    # Invoice Discount") and its amount: taxable is qty × rate less it.
    discount_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    discount = models.DecimalField(**MONEY, default=Decimal("0"))
    taxable = models.DecimalField(**MONEY)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    amount = models.DecimalField(**MONEY)
    # A foreign currency order's line: the rate typed and its value in the
    # order's currency (rate and taxable above are rupees at the booking rate).
    fc_rate = models.DecimalField(**QTY, null=True, blank=True)
    fc_amount = models.DecimalField(**MONEY, null=True, blank=True)
    # Filled by delivery notes, when they are built.
    delivered_qty = models.DecimalField(**QTY, default=Decimal("0"))
    # "Close Line": the rest will not be sent. A closed line has nothing pending.
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    close_reason = models.CharField(max_length=200, blank=True)
    # An export line counts toward this EPCG licence's export obligation; only the
    # licence's own company's exports count, and only for its listed products
    # (Sidharth, 2026-12-09: the person picks it).
    epcg_licence = models.ForeignKey(
        "buying.EpcgLicence", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item} × {self.qty}"


class SalesOrderLineLicence(models.Model):
    """Part of an export line's quantity under one advance licence's export line
    (Export S.No). One line may be split over several licences by quantity; what no
    licence takes is a plain export (Sidharth, 2026-12-09, preview 2)."""

    line = models.ForeignKey(SalesOrderLine, on_delete=models.CASCADE, related_name="licence_parts")
    position = models.PositiveSmallIntegerField()
    export_line = models.ForeignKey(
        "buying.AdvanceLicenceExport", on_delete=models.PROTECT, related_name="order_parts"
    )
    # In the order line's unit.
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.export_line} × {self.qty}"


class SalesOrderCharge(models.Model):
    """An extra we bill on the order, such as freight or packing: a service item
    marked "Use as Sales Charge". Its amount is fixed, a share of the items'
    taxable value, or a rate on their total quantity."""

    FIXED, PERCENT, PER_UNIT = "fixed", "percent", "per_unit"
    BASES = [(FIXED, "Fixed"), (PERCENT, "% of items"), (PER_UNIT, "Per unit")]

    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name="charges")
    position = models.PositiveSmallIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    basis = models.CharField(max_length=10, choices=BASES, default=FIXED)
    rate = models.DecimalField(**QTY, validators=[MinValueValidator(0)])
    amount = models.DecimalField(**MONEY)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item} {self.amount}"


class PickList(models.Model):
    """Where the stores take an order's goods from: bin and batch per item
    (Sidharth, 2026-11-19, preview 6). Made by itself when a sales order is
    submitted; an open list can be changed, and once submitted ("Picked") it is
    final. Stock on an open or picked list is kept aside, so the next order
    does not pick the same bags. It posts nothing: the delivery note moves the
    stock, and the list is then "Delivered"."""

    OPEN, PICKED, DELIVERED, CANCELLED = "open", "picked", "delivered", "cancelled"
    STATUSES = [
        (OPEN, "Open"),
        (PICKED, "Picked"),
        (DELIVERED, "Delivered"),
        (CANCELLED, "Cancelled"),
    ]
    HOLDING = (OPEN, PICKED)

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name="pick_lists")
    # The order's Despatch From, as it was when the list was made.
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    area = models.ForeignKey(
        WarehouseLocation, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    number = models.CharField(max_length=30)
    status = models.CharField(max_length=10, choices=STATUSES, default=OPEN)
    notes = models.TextField(blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)
    # The balance a delivery note did not send (Sidharth, 2026-12-14, preview
    # mockups/so-pending/1): made already "Picked", holding the same bags.
    balance_of = models.ForeignKey(
        "DeliveryNote",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="balance_lists",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-id"]
        constraints = [models.UniqueConstraint("company", "number", name="pick_list_number_unique")]

    def __str__(self) -> str:
        return self.number


class PickListLine(models.Model):
    """One bin and batch to take an order line's goods from. Quantities are in
    the item's stock unit. An order line with nothing found has no rows; what is
    short is the line's quantity less what its rows pick."""

    pick_list = models.ForeignKey(PickList, on_delete=models.CASCADE, related_name="lines")
    order_line = models.ForeignKey(SalesOrderLine, on_delete=models.PROTECT, related_name="+")
    position = models.PositiveSmallIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    location = models.ForeignKey(WarehouseLocation, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(
        Batch, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # The bag or box taken from (Sidharth, 2026-11-20, previews 12a/12b); none for
    # stock that has no package numbers (opening stock, goods before packages).
    package = models.ForeignKey(
        Package, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.item} {self.qty} from {self.location}"


class PickScan(models.Model):
    """One check while picking (Sidharth, 2026-11-25, preview mockups/scan-picking):
    a package label scanned, a unit barcode scanned for loose goods, a line
    ticked by hand, or a wrong scan. Kept against the row it checks by order
    line, bin, batch and package (not the row's id), so editing an open list
    keeps the ticks of rows that stay the same. Stock moves only with the
    delivery note; these only say the goods in hand match the list."""

    PACKAGE, UNIT, HAND, WRONG = "package", "unit", "hand", "wrong"
    KINDS = [
        (PACKAGE, "Scanned"),
        (UNIT, "Item barcode"),
        (HAND, "By hand"),
        (WRONG, "Wrong scan"),
    ]

    pick_list = models.ForeignKey(PickList, on_delete=models.CASCADE, related_name="scans")
    kind = models.CharField(max_length=8, choices=KINDS)
    code = models.CharField(max_length=60, blank=True)
    order_line = models.ForeignKey(
        SalesOrderLine, null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    location = models.ForeignKey(
        WarehouseLocation, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    batch = models.ForeignKey(
        Batch, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    package = models.ForeignKey(
        Package, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    item_unit = models.ForeignKey(
        ItemUnit, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # In the item's stock unit; zero for a wrong scan.
    qty = models.DecimalField(**QTY, default=Decimal("0"))
    # "PK-000242" when this package was taken in place of the listed one.
    swapped_for = models.CharField(max_length=20, blank=True)
    message = models.CharField(max_length=300, blank=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.pick_list} {self.kind} {self.code}"


class DeliveryNote(models.Model):
    """The goods going out to the customer (Sidharth, 2026-11-20, previews 7-9 in
    mockups/sales): made from a picked pick list, with its bins and batches.
    Submit takes the stock out at FIFO cost into "Goods Delivered but Bills not
    Made" (decided 2026-11-19); the sales invoice later moves that cost to Cost
    of Goods Sold and books the sale. The transport details are kept for the
    e-way bill, which comes with the invoice."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]
    ROAD, RAIL, AIR, SHIP = "road", "rail", "air", "ship"
    MODES = [(ROAD, "Road"), (RAIL, "Rail"), (AIR, "Air"), (SHIP, "Ship")]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="delivery_notes")
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name="delivery_notes")
    pick_list = models.ForeignKey(PickList, on_delete=models.PROTECT, related_name="delivery_notes")
    # The pick list's Despatch From.
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    area = models.ForeignKey(
        WarehouseLocation, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # Given on Submit, from the "Delivery challan" series.
    number = models.CharField(max_length=30, blank=True)
    note_date = models.DateField()
    bill_from = models.ForeignKey(
        Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    ship_address = models.JSONField(default=dict, blank=True)
    # None: "By Customer" (the customer collects).
    transporter = models.ForeignKey(
        CourierAccount, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    mode = models.CharField(max_length=5, choices=MODES, default=ROAD)
    vehicle_no = models.CharField(max_length=20, blank=True)
    distance_km = models.PositiveIntegerField(null=True, blank=True)
    lr_no = models.CharField(max_length=40, blank=True)
    lr_date = models.DateField(null=True, blank=True)
    packages = models.PositiveIntegerField(null=True, blank=True)
    gross_weight = models.DecimalField(**QTY, null=True, blank=True)  # kg
    # Pallet Load (Sidharth, 2026-12-09): the empty pallet's own weight, kg.
    pallet_kg = models.DecimalField(**QTY, null=True, blank=True)
    notes = models.TextField(blank=True)
    # Bill and Hold: nothing leaves; the goods become the customer's own stock
    # here on the stock receipt made with this note (no transport, no e-way bill).
    bill_and_hold = models.BooleanField(default=False)
    # Goods Stay in Place: sold to a group company at shared premises; nothing moves.
    in_place = models.BooleanField(default=False)
    # Made by "Create ▾ › Sales Invoice" on a picked pick list (Sidharth,
    # 2026-12-17, mockups/invoice-makes-delivery): the invoice holds its goods,
    # submits it with its own Submit and cancels it with its own Cancel.
    made_by_invoice = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    interstate = models.BooleanField(default=False)
    # At the order's rates, for the challan and the e-way bill.
    taxable_total = models.DecimalField(**MONEY, default=Decimal("0"))
    cgst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    igst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    total = models.DecimalField(**MONEY, default=Decimal("0"))
    # Set on Submit: the FIFO cost of the goods sent.
    cost_total = models.DecimalField(**MONEY, default=Decimal("0"))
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
        ordering = ["-note_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company",
                "number",
                condition=~models.Q(number=""),
                name="delivery_note_number_unique",
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft delivery note {self.pk}"


class DeliveryNoteLine(models.Model):
    """One order line going out; its quantity (in the line's unit) is what its
    bins send."""

    note = models.ForeignKey(DeliveryNote, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    order_line = models.ForeignKey(SalesOrderLine, on_delete=models.PROTECT, related_name="+")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY, default=Decimal("0"))
    rate = models.DecimalField(**QTY, default=Decimal("0"))
    taxable = models.DecimalField(**MONEY, default=Decimal("0"))
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    amount = models.DecimalField(**MONEY, default=Decimal("0"))
    cost = models.DecimalField(**MONEY, default=Decimal("0"))  # set on Submit
    # "Why Not Sent" when the line sends less than was picked (Sidharth,
    # 2026-12-14): needed to Submit; the rest gets a picked balance list.
    short_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.item} × {self.qty}"


class DeliveryNoteBin(models.Model):
    """A bin and batch a line's goods leave from. Quantities in the item's
    stock unit; `picked` is what the pick list had there."""

    line = models.ForeignKey(DeliveryNoteLine, on_delete=models.CASCADE, related_name="bins")
    location = models.ForeignKey(WarehouseLocation, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(
        Batch, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    package = models.ForeignKey(
        Package, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    picked = models.DecimalField(**QTY, default=Decimal("0"))
    qty = models.DecimalField(**QTY, default=Decimal("0"))
    cost = models.DecimalField(**MONEY, default=Decimal("0"))  # set on Submit

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.line.item} {self.qty} from {self.location}"


class DeliveryNotePallet(models.Model):
    """Pallet Load (Sidharth, 2026-12-09, preview mockups/pallet-load/2): how much
    of a line goes on pallet P-nn. One line may spread over several pallets and a
    pallet may carry several lines. Qty in the line's unit; posts nothing."""

    note = models.ForeignKey(DeliveryNote, on_delete=models.CASCADE, related_name="pallets")
    pallet_no = models.PositiveSmallIntegerField()
    line = models.ForeignKey(DeliveryNoteLine, on_delete=models.CASCADE, related_name="pallets")
    qty = models.DecimalField(**QTY)

    class Meta:
        ordering = ["pallet_no", "id"]

    def __str__(self) -> str:
        return f"P-{self.pallet_no:02d} {self.line.item} × {self.qty}"


class SalesInvoice(models.Model):
    """The tax invoice for one or more submitted delivery notes of one customer
    (Sidharth, 2026-11-20, previews 14a/14b in mockups/sales; several notes on one
    invoice, so one e-invoice, asked the same day). Quantities are what the notes
    sent; rates and the credit term are the order's and cannot change; an order's
    charges go on its first invoice. Submit books the sale: Dr the customer, Cr
    each item group's Sales Ledger and Output GST, and moves the notes' cost from
    "Goods Delivered but Bills not Made" to Cost of Goods Sold.

    The e-invoice (IRN) and e-way bill numbers are typed in from the portal for
    now (a JSON download feeds the portal); a provider's API comes later. The
    transport details stay open after Submit ("Update Transport"): they touch
    no ledger."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="sales_invoices")
    # The notes billed: same customer, Despatch From, Bill From, addresses and
    # credit term (selling.invoices.match_key).
    delivery_notes = models.ManyToManyField(DeliveryNote, related_name="invoices")
    # The notes' Despatch From branch: the voucher's branch.
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    bill_from = models.ForeignKey(
        Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # Given on Submit, from the "Sales invoice" series of the Bill From branch.
    number = models.CharField(max_length=30, blank=True)
    invoice_date = models.DateField()
    bill_address = models.JSONField(default=dict, blank=True)
    ship_address = models.JSONField(default=dict, blank=True)
    place_of_supply = models.CharField(max_length=2, blank=True)  # state code
    credit_term = models.ForeignKey(
        CreditTerm, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # Transport, for the e-way bill: from the note, changeable even after Submit.
    transporter = models.ForeignKey(
        CourierAccount, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    mode = models.CharField(max_length=5, choices=DeliveryNote.MODES, default=DeliveryNote.ROAD)
    vehicle_no = models.CharField(max_length=20, blank=True)
    distance_km = models.PositiveIntegerField(null=True, blank=True)
    lr_no = models.CharField(max_length=40, blank=True)
    lr_date = models.DateField(null=True, blank=True)
    # The shipment (Sidharth, 2026-12-01, previews mockups/shipment-tracking): when the
    # goods left, who pays the transporter and how much. Typed, or filled by the
    # transporter's API where it gives them; nothing here posts. The docket's
    # tracking lives on shipping.Shipment (its `invoices`).
    PREPAID, TO_PAY = "prepaid", "to_pay"
    FREIGHT_TERMS = [(PREPAID, "Prepaid"), (TO_PAY, "To Pay")]
    dispatched_on = models.DateField(null=True, blank=True)
    freight_terms = models.CharField(max_length=8, choices=FREIGHT_TERMS, blank=True)
    freight_amount = models.DecimalField(**MONEY, null=True, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    interstate = models.BooleanField(default=False)
    taxable_total = models.DecimalField(**MONEY, default=Decimal("0"))
    cgst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    igst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    round_off = models.DecimalField(**MONEY, default=Decimal("0"))
    total = models.DecimalField(**MONEY, default=Decimal("0"))
    # Export Details, an overseas customer's invoice only (Sidharth, 2026-12-09,
    # preview mockups/so-export-licence/6). Typed; they post nothing. The rates stay
    # in rupees; the FOB in the currency is the invoice value at the customs rate,
    # less freight and insurance. Once the shipping bill is typed, the export counts
    # on the advance and EPCG licences its lines are under (selling/export_licences.py).
    EXPORT_TERMS = [("FOB", "FOB"), ("CIF", "CIF"), ("CFR", "CFR"), ("EXW", "EXW")]
    export_currency = models.CharField(max_length=3, blank=True)
    export_rate = models.DecimalField(**QTY, null=True, blank=True)  # rupees per unit
    export_terms = models.CharField(max_length=3, choices=EXPORT_TERMS, blank=True)
    port_of_loading = models.CharField(max_length=6, blank=True)  # e.g. INCCU1
    port_of_discharge = models.CharField(max_length=60, blank=True)
    export_freight = models.DecimalField(**MONEY, null=True, blank=True)  # in the currency
    export_insurance = models.DecimalField(**MONEY, null=True, blank=True)
    shipping_bill_no = models.CharField(max_length=20, blank=True)
    shipping_bill_date = models.DateField(null=True, blank=True)
    # The "Shipment" box of an export (Sidharth, 2026-12-17, preview
    # mockups/export-docs/3): pre_carriage, place_of_receipt, vessel, voyage,
    # container_no, container_size, seal_no, stuffing, bl_no, bl_date,
    # booking_no, customs_agent and forwarder (supplier party ids). Printed on
    # the Export and Commercial invoices; posts nothing (selling/export_invoice.py).
    shipment = models.JSONField(default=dict, blank=True)
    # Pallet Load (Sidharth, 2026-12-17, previews mockups/export-docs/10-12): moved
    # here from the Delivery Note. Goods go on pallets (P-01 …) or, stuffed loose,
    # in loading lines (L-01 …); rows in SalesInvoicePallet. Posts nothing.
    LOAD_TYPES = [("pallet", "Palletised"), ("loose", "Loose")]
    load_type = models.CharField(max_length=10, choices=LOAD_TYPES, default="pallet")
    pallet_kg = models.DecimalField(**QTY, null=True, blank=True)  # an empty pallet
    pallet_sizes = models.JSONField(default=dict, blank=True)  # {"1": "120x80x150"} cm
    # The note's FIFO cost, moved to Cost of Goods Sold on Submit.
    cost_total = models.DecimalField(**MONEY, default=Decimal("0"))
    # From the government portal, typed in after Submit.
    irn = models.CharField(max_length=64, blank=True)
    ack_no = models.CharField(max_length=20, blank=True)
    ack_date = models.DateTimeField(null=True, blank=True)
    signed_qr = models.TextField(blank=True)
    # The signed invoice the portal returns when MyERP makes the e-invoice
    # through the API; the e-invoice PDF is drawn from it.
    signed_invoice = models.TextField(blank=True)
    eway_bill_no = models.CharField(max_length=12, blank=True)
    eway_bill_date = models.DateTimeField(null=True, blank=True)
    eway_valid_until = models.DateTimeField(null=True, blank=True)
    # Cancelled on the portal through its API (selling/einvoice_api.py).
    eway_cancelled_at = models.DateTimeField(null=True, blank=True)
    irn_cancelled_at = models.DateTimeField(null=True, blank=True)
    # Job work: the e-way bill's sub-type, picked while making the invoice and
    # needed for Submit (Sidharth, 2026-12-19, preview mockups/job-work-eway/2
    # v2); its document follows (selling/job_work_eway.py SUB_TYPES).
    eway_sub_type = models.CharField(max_length=20, blank=True, default="")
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
        ordering = ["-invoice_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company",
                "number",
                condition=~models.Q(number=""),
                name="sales_invoice_number_unique",
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft sales invoice {self.pk}"


class SalesInvoiceLine(models.Model):
    """One delivery note line billed: its quantity as sent, at the invoice's rate."""

    invoice = models.ForeignKey(SalesInvoice, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    note_line = models.ForeignKey(DeliveryNoteLine, on_delete=models.PROTECT, related_name="+")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY)
    rate = models.DecimalField(**QTY, validators=[MinValueValidator(0)])
    # The order line's Invoice Discount: taxable is qty × rate less it.
    discount_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    discount = models.DecimalField(**MONEY, default=Decimal("0"))
    taxable = models.DecimalField(**MONEY, default=Decimal("0"))
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    amount = models.DecimalField(**MONEY, default=Decimal("0"))
    cost = models.DecimalField(**MONEY, default=Decimal("0"))  # the note line's cost

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.item} × {self.qty}"


class SalesInvoicePallet(models.Model):
    """One row of an invoice's Pallet Load: so much of a delivery note line, from
    one batch, on pallet (or loading line) n. Qty in the item's stock unit. Held
    against the note line, which stays put when the draft invoice is saved again."""

    invoice = models.ForeignKey(SalesInvoice, on_delete=models.CASCADE, related_name="pallets")
    pallet_no = models.PositiveSmallIntegerField()
    note_line = models.ForeignKey(
        DeliveryNoteLine, on_delete=models.CASCADE, related_name="invoice_pallets"
    )
    batch = models.ForeignKey(
        Batch, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    qty = models.DecimalField(**QTY)

    class Meta:
        ordering = ["pallet_no", "id"]

    def __str__(self) -> str:
        return f"{self.pallet_no:02d} {self.note_line.item} × {self.qty}"


class SalesInvoiceCharge(models.Model):
    """An extra billed, such as freight: from the order, or added on the invoice."""

    invoice = models.ForeignKey(SalesInvoice, on_delete=models.CASCADE, related_name="charges")
    position = models.PositiveSmallIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    basis = models.CharField(
        max_length=10, choices=SalesOrderCharge.BASES, default=SalesOrderCharge.FIXED
    )
    rate = models.DecimalField(**QTY, validators=[MinValueValidator(0)])
    amount = models.DecimalField(**MONEY)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item} {self.amount}"


class SalesInvoiceDue(models.Model):
    """When the customer is to pay: one row per part of the credit term."""

    invoice = models.ForeignKey(SalesInvoice, on_delete=models.CASCADE, related_name="dues")
    position = models.PositiveSmallIntegerField()
    due_date = models.DateField()
    amount = models.DecimalField(**MONEY)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.due_date}: {self.amount}"


class CreditNote(models.Model):
    """A GST credit note against a submitted sales invoice (Sidharth, 2026-11-21,
    previews 18a/18b/18c in mockups/sales), of one of three types, all with GST:

    * "Sales Return – goods come back": the quantity returned, at the invoice's
      rate and GST; the goods go back into a bin, in the batch that went out, at
      the cost they left at (Dr Stock, Cr Cost of Goods Sold);
    * "Sales Return – goods not coming back": the same credit, with no stock
      (the cost stays in Cost of Goods Sold);
    * "Rate Difference": the billed quantity at a lower rate; no stock or cost.

    Every type posts Dr each item group's Sales Ledger and Output GST, Cr the
    customer. Numbers come from the one "Credit note" series. The e-invoice
    (document type CRN) is made from its JSON on the portal, as for the invoice."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]
    GOODS_BACK, GOODS_KEPT, RATE = "goods_back", "goods_kept", "rate"
    KINDS = [
        (GOODS_BACK, "Sales Return – goods come back"),
        (GOODS_KEPT, "Sales Return – goods not coming back"),
        (RATE, "Rate Difference"),
    ]
    REASONS = [
        ("damaged", "Damaged in transit"),
        ("destroyed", "Damaged, destroyed at customer"),
        ("wrong_item", "Wrong item sent"),
        ("excess", "Excess sent"),
        ("quality", "Quality complaint"),
        ("short", "Short received by customer"),
        ("rate_lower", "Rate agreed lower"),
        ("wrong_rate", "Billed at wrong rate"),
        ("other", "Other"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="credit_notes")
    invoice = models.ForeignKey(SalesInvoice, on_delete=models.PROTECT, related_name="credit_notes")
    # The invoice's Despatch From branch: the voucher's branch, where goods come back.
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    bill_from = models.ForeignKey(
        Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    kind = models.CharField(max_length=10, choices=KINDS, default=GOODS_BACK)
    reason = models.CharField(max_length=12, choices=REASONS, default="damaged")
    # Given on Submit, from the "Credit note" series of the Bill From branch.
    number = models.CharField(max_length=30, blank=True)
    note_date = models.DateField()
    customer_ref = models.CharField(max_length=60, blank=True)
    remarks = models.CharField(max_length=200, blank=True)
    place_of_supply = models.CharField(max_length=2, blank=True)
    interstate = models.BooleanField(default=False)
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    taxable_total = models.DecimalField(**MONEY, default=Decimal("0"))
    cgst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    igst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    round_off = models.DecimalField(**MONEY, default=Decimal("0"))
    total = models.DecimalField(**MONEY, default=Decimal("0"))
    # The cost of the goods that came back (goods_back only), set on Submit.
    cost_total = models.DecimalField(**MONEY, default=Decimal("0"))
    irn = models.CharField(max_length=64, blank=True)
    ack_no = models.CharField(max_length=20, blank=True)
    ack_date = models.DateTimeField(null=True, blank=True)
    signed_qr = models.TextField(blank=True)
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
        ordering = ["-note_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company",
                "number",
                condition=~models.Q(number=""),
                name="credit_note_number_unique",
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft credit note {self.pk}"


class CreditNoteLine(models.Model):
    """One invoice line credited. A return of goods that come back has one line
    per batch that went out, with the bin it comes back into. For a rate
    difference, `rate` is the reduction per unit and `new_rate` the correct rate."""

    note = models.ForeignKey(CreditNote, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    invoice_line = models.ForeignKey(SalesInvoiceLine, on_delete=models.PROTECT, related_name="+")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(
        Batch, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    location = models.ForeignKey(
        WarehouseLocation, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    qty = models.DecimalField(**QTY, default=Decimal("0"))
    rate = models.DecimalField(**QTY, default=Decimal("0"))
    new_rate = models.DecimalField(**QTY, null=True, blank=True)
    # The invoice line's Invoice Discount comes back with it: taxable is
    # qty × rate less this.
    discount = models.DecimalField(**MONEY, default=Decimal("0"))
    taxable = models.DecimalField(**MONEY, default=Decimal("0"))
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    amount = models.DecimalField(**MONEY, default=Decimal("0"))
    cost = models.DecimalField(**MONEY, default=Decimal("0"))  # goods back: set on Submit

    class Meta:
        ordering = ["position", "id"]

    def __str__(self) -> str:
        return f"{self.item} × {self.qty}"


class CreditNoteBag(models.Model):
    """A bag coming back on a "goods come back" line (Sidharth, 2026-12-08,
    mockups/bags-everywhere/2): only a bag that went to this customer on this
    invoice, keeping its number; `qty` in the line's unit, up to what went out
    in it. Submit puts the qty back in the bag, in the line's bin."""

    line = models.ForeignKey(CreditNoteLine, on_delete=models.CASCADE, related_name="bags")
    package = models.ForeignKey(Package, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.package} × {self.qty}"


class InPlaceTransfer(models.Model):
    """What a Goods Stay in Place invoice made in the buying company, made and
    submitted with the invoice and cancelled only with it (selling/in_place.py)."""

    invoice = models.OneToOneField(
        SalesInvoice, on_delete=models.PROTECT, related_name="in_place_transfer"
    )
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    purchase_order = models.ForeignKey(
        "buying.PurchaseOrder", on_delete=models.PROTECT, related_name="+"
    )
    goods_receipt = models.ForeignKey(
        "buying.GoodsReceipt", on_delete=models.PROTECT, related_name="+"
    )
    purchase_invoice = models.ForeignKey(
        "buying.PurchaseInvoice", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.invoice} -> {self.purchase_invoice}"


class MaterialRequest(models.Model):
    """Material Request to Customer (Sidharth, 2026-12-09, previews
    mockups/customer-material-request/1-5): the customer's own goods (Customer
    Provided items) that job work for their sales order needs and we do not
    hold. Made as a draft on Submit of the sales order, one per customer per
    order, a material needed by several products on one line with the total.
    A person checks it, submits it (numbered, series "material_request") and
    mails it with "Email Customer". Quantity only: nothing in the books."""

    DRAFT, SUBMITTED, RECEIVED, CANCELLED = "draft", "submitted", "received", "cancelled"
    STATUSES = [
        (DRAFT, "Draft"),
        (SUBMITTED, "Submitted"),
        (RECEIVED, "Received"),
        (CANCELLED, "Cancelled"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="+")
    # Where the goods are to be sent: the order's Despatch From branch.
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    sales_order = models.ForeignKey(
        SalesOrder,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="material_requests",
    )
    number = models.CharField(max_length=30, blank=True)  # given on Submit
    request_date = models.DateField()
    needed_by = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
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
        ordering = ["-request_date", "-id"]

    def __str__(self) -> str:
        return self.number or f"Draft material request {self.pk}"


class MaterialRequestLine(models.Model):
    """One of the customer's items and how much of it is needed, in its stock
    unit. `uses` says which manufacturing orders it is for and how the total
    splits: [{"mo": id, "item_name": "...", "qty": "125"}]."""

    request = models.ForeignKey(MaterialRequest, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    received = models.DecimalField(**QTY, default=Decimal("0"))
    uses = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item} × {self.qty}"


class Gstr1Filing(models.Model):
    """A GSTR-1 return marked as filed for one GSTIN and month (Sidharth, 2026-12-15,
    preview mockups/gstr-1/1): only the date and ARN the portal gave. It records the
    filing; it does not lock the month's entries."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    gstin = models.CharField(max_length=15)
    period = models.CharField(max_length=7)  # "2026-11"
    filed_on = models.DateField()
    arn = models.CharField(max_length=20, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    recorded_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "gstin", "period"], name="gstr1_filing_unique"
            )
        ]

    def __str__(self) -> str:
        return f"GSTR-1 {self.gstin} {self.period}"


class Receipt(models.Model):
    """Money received from one customer into a bank or cash ledger, set against
    its open sales invoices and opening bills (Sidharth, 2026-12-18, preview
    mockups/receipt-voucher/1, approved "Both ok"). Each bill takes what came
    in for it and the TDS the customer deducted on it: the bill is settled by
    both. Dr the bank, Dr "TDS Receivable", Cr the customer. What came in over
    the ticked bills is "On Account", an advance from the customer.

    The Accounts role saves and submits; only the Owner cancels a submitted one."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]
    MODES = [
        ("neft", "NEFT"),
        ("rtgs", "RTGS"),
        ("imps", "IMPS"),
        ("upi", "UPI"),
        ("cheque", "Cheque"),
        ("cash", "Cash"),
        ("swift", "Wire Transfer (SWIFT)"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="receipts")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="receipts")
    customer = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="receipts")
    received_in = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="receipts_in")
    number = models.CharField(max_length=30, blank=True)
    receipt_date = models.DateField()
    mode = models.CharField(max_length=8, choices=MODES, default="neft")
    reference = models.CharField(max_length=40, blank=True)  # UTR or cheque number
    cheque_date = models.DateField(null=True, blank=True)
    drawn_on = models.CharField(max_length=80, blank=True)  # the customer's bank, for a cheque
    narration = models.TextField(blank=True)
    on_account = models.DecimalField(**MONEY, default=Decimal("0"))
    # Earlier advances used on the invoices ticked, in rupees at their own rates
    # (ReceiptAdvanceUse): `total` is what came in less these. All of it from
    # advances = an "Advance Set-Off" (Sidharth, 2026-12-19, preview
    # mockups/receipt-advances/1).
    advance_used = models.DecimalField(**MONEY, default=Decimal("0"))
    tds_total = models.DecimalField(**MONEY, default=Decimal("0"))
    total = models.DecimalField(**MONEY, default=Decimal("0"))  # into the bank or cash
    # A customer with a foreign currency ledger pays in it (Sidharth, 2026-12-18,
    # preview mockups/receipt-voucher/2, any currency, not only USD): each bill
    # is settled in its currency at the rate it was booked at; the bank converts
    # at `exchange_rate` (rupees per unit, from its credit advice); what foreign
    # banks kept is `fc_bank_charges`. The difference is "Exchange Gain or Loss"
    # (`exchange_difference`, + a loss). Purpose Code and FIRC / e-BRC No are
    # kept for the export realisation; the e-BRC No can be typed after Submit.
    currency = models.CharField(max_length=3, default="INR")
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=9, null=True, blank=True)
    fc_total = models.DecimalField(**MONEY, default=Decimal("0"))  # into the bank, in it
    fc_on_account = models.DecimalField(**MONEY, default=Decimal("0"))
    fc_bank_charges = models.DecimalField(**MONEY, default=Decimal("0"))
    bank_charges = models.DecimalField(**MONEY, default=Decimal("0"))  # in rupees
    exchange_difference = models.DecimalField(**MONEY, default=Decimal("0"))
    PURPOSES = [
        ("P0102", "P0102 · Realisation of export bills"),
        ("P0103", "P0103 · Advance against exports"),
    ]
    purpose_code = models.CharField(max_length=5, choices=PURPOSES, blank=True)
    firc_no = models.CharField(max_length=40, blank=True)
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
        ordering = ["-receipt_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "number", condition=~models.Q(number=""), name="receipt_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft receipt {self.pk}"


class ReceiptAdvanceUse(models.Model):
    """An earlier receipt's "On Account" advance used on this receipt's invoices
    (Sidharth, 2026-12-19, preview mockups/receipt-advances/1). It posts nothing
    in rupees: the advance was credited to the customer when it came in; this
    only settles the invoices invoice-wise. Cancelling the receipt frees it."""

    receipt = models.ForeignKey(Receipt, on_delete=models.CASCADE, related_name="advances_used")
    position = models.PositiveSmallIntegerField()
    advance = models.ForeignKey(Receipt, on_delete=models.PROTECT, related_name="advance_uses")
    amount = models.DecimalField(**MONEY)
    # In a foreign currency: the amount used in it; `amount` is its rupees at
    # the advance's own rate.
    fc_amount = models.DecimalField(**MONEY, null=True, blank=True)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.advance_id} used on {self.receipt_id}: {self.amount}"


class ReceiptOrder(models.Model):
    """Part of a receipt's advance taken against one of the customer's sales
    orders (Sidharth, 2026-12-26, preview mockups/order-advances/2). The
    receipt's `on_account` holds it with any untagged advance; the sales
    invoice billing that order adjusts it on Submit (SalesInvoiceAdvance).
    Posts nothing of its own: the advance was credited to the customer when it
    came in. Can be changed after Submit (Owner, "Tag to Order") until used."""

    receipt = models.ForeignKey(Receipt, on_delete=models.CASCADE, related_name="orders")
    position = models.PositiveSmallIntegerField()
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name="advances")
    amount = models.DecimalField(**MONEY, validators=[MinValueValidator(Decimal("0.01"))])
    # A foreign currency customer: the amount in its currency; `amount` is its
    # rupees at the receipt's bank rate.
    fc_amount = models.DecimalField(**MONEY, null=True, blank=True)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.receipt_id} for {self.order_id}: {self.amount}"


class SalesInvoiceAdvance(models.Model):
    """An advance tagged to one of the invoice's sales orders, adjusted on the
    invoice (Sidharth, 2026-12-26, preview mockups/order-advances/2: all that
    is left, up to the invoice, can be lowered). On a draft a row is the
    person's choice (0 = not now); a tag with no row is filled in full at
    Submit. `amount` is what it settles of the invoice (rupees at the
    invoice's rate), `advance_amount` what it uses of the advance (rupees at
    the advance's rate); a difference is exchange gain or loss, posted with
    the invoice."""

    invoice = models.ForeignKey(
        SalesInvoice, on_delete=models.CASCADE, related_name="order_advances"
    )
    position = models.PositiveSmallIntegerField()
    advance = models.ForeignKey(Receipt, on_delete=models.PROTECT, related_name="invoice_uses")
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(**MONEY, default=Decimal("0"))
    advance_amount = models.DecimalField(**MONEY, default=Decimal("0"))
    fc_amount = models.DecimalField(**MONEY, null=True, blank=True)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.advance_id} on {self.invoice_id}: {self.amount}"


class ReceiptLine(models.Model):
    """One bill received against, in full or in part: a sales invoice, or an
    opening bill from the old books. `amount` came into the bank; `tds` is what
    the customer deducted on it under `tds_section` (the bill is settled by
    both)."""

    receipt = models.ForeignKey(Receipt, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    invoice = models.ForeignKey(
        SalesInvoice,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="receipt_lines",
    )
    opening_bill = models.ForeignKey(
        "core.LedgerOpeningBill",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="receipt_lines",
    )
    amount = models.DecimalField(**MONEY, default=Decimal("0"))
    tds = models.DecimalField(**MONEY, default=Decimal("0"))
    tds_section = models.CharField(max_length=12, blank=True)
    # A foreign currency bill: what came in for it and what foreign banks kept,
    # in its currency, and the rate it was booked at; `amount` is then the
    # rupees both settle at that rate.
    fc_amount = models.DecimalField(**MONEY, null=True, blank=True)
    fc_charges = models.DecimalField(**MONEY, null=True, blank=True)
    rate = models.DecimalField(max_digits=18, decimal_places=9, null=True, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(invoice__isnull=False, opening_bill__isnull=True)
                | models.Q(invoice__isnull=True, opening_bill__isnull=False),
                name="receipt_line_one_bill",
            )
        ]

    def __str__(self) -> str:
        return f"{self.invoice_id or self.opening_bill_id}: {self.amount} + TDS {self.tds}"


class Form26asFile(models.Model):
    """The company's Form 26AS (tax credit statement) for one financial year, as
    the text file downloaded from TRACES. A new upload for the year replaces it.
    Its Part I lines are the TDS customers reported deducting from us
    (selling.tds_customers)."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="form26as_files")
    year_start = models.DateField()  # 1 April of the financial year
    pan = models.CharField(max_length=10, blank=True)
    file_name = models.CharField(max_length=200, blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    uploaded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-year_start"]
        constraints = [
            models.UniqueConstraint("company", "year_start", name="form26as_file_unique")
        ]

    def __str__(self) -> str:
        return f"26AS {self.company_id} {self.year_start:%Y}"


class Form26asLine(models.Model):
    """One Part I line of a Form 26AS: TDS one deductor (by TAN) reported."""

    file = models.ForeignKey(Form26asFile, on_delete=models.CASCADE, related_name="lines")
    deductor = models.CharField(max_length=200)
    tan = models.CharField(max_length=10)
    section = models.CharField(max_length=12, blank=True)
    txn_date = models.DateField()
    booking = models.CharField(max_length=2, blank=True)  # F final, U unmatched, P provisional…
    booked_on = models.DateField(null=True, blank=True)
    paid = models.DecimalField(**MONEY, default=Decimal("0"))  # amount paid or credited
    tds = models.DecimalField(**MONEY, default=Decimal("0"))
    deposited = models.DecimalField(**MONEY, default=Decimal("0"))

    class Meta:
        ordering = ["txn_date", "pk"]
        indexes = [models.Index(fields=["file", "tan"])]

    def __str__(self) -> str:
        return f"{self.tan} {self.txn_date} {self.tds}"


class CollectionSchedule(models.Model):
    """The Collection Agent's mails to customers with money due (Sidharth,
    2026-12-19, preview collection-agent/3): one schedule for the whole group.
    Its steps count days from the due date of each customer's oldest unpaid
    bill; then a mail goes every `repeat_days`, up to `repeat_max` more. Sent
    once a day from `send_hour` by the hourly scheduler
    (selling/collection_agent.py), from each company's own mailbox. Switched
    off until the Owner switches it on."""

    is_on = models.BooleanField(default=False)
    send_hour = models.PositiveSmallIntegerField(default=10, validators=[MaxValueValidator(23)])
    skip_sundays = models.BooleanField(default=True)
    copy_salesman = models.BooleanField(default=True)
    # Customers owing less than this (after advances) get no mail.
    min_due = models.DecimalField(**MONEY, default=Decimal("1000"))
    repeat_days = models.PositiveSmallIntegerField(default=7)
    repeat_max = models.PositiveSmallIntegerField(default=4)
    repeat_template = models.ForeignKey(
        "core.MailTemplate", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    last_run_on = models.DateField(null=True, blank=True)
    # "Call Today When" (preview collection-agent/3): what puts a customer on the
    # Collections screen's call list (selling/collections.py).
    call_broken_promise = models.BooleanField(default=True)
    call_after_final = models.BooleanField(default=True)
    call_after_final_days = models.PositiveSmallIntegerField(default=5)
    call_over_limit = models.BooleanField(default=True)
    call_slow_payer = models.BooleanField(default=True)
    slow_payer_above = models.DecimalField(**MONEY, default=Decimal("200000"))
    call_mail_failed = models.BooleanField(default=True)
    # The daily look at promises falling due (kept or broken) and disputes ended.
    last_check_on = models.DateField(null=True, blank=True)
    # "Suggest Hold" (preview collection-agent/3): when a bill is this many days
    # past due the Owner is asked, by a bell, to put the customer On Hold
    # (selling/collection_hold.py). The agent never holds anyone by itself.
    suggest_hold = models.BooleanField(default=True)
    hold_after_days = models.PositiveSmallIntegerField(default=60)
    # Each salesman's morning list of calls and promises due, by mail and bell
    # (selling/collection_morning.py), from this hour on working days.
    morning_list = models.BooleanField(default=True)
    morning_hour = models.PositiveSmallIntegerField(default=9, validators=[MaxValueValidator(23)])
    last_morning_on = models.DateField(null=True, blank=True)

    def __str__(self) -> str:
        return "Collection Schedule"


class CollectionStep(models.Model):
    schedule = models.ForeignKey(CollectionSchedule, on_delete=models.CASCADE, related_name="steps")
    position = models.PositiveSmallIntegerField()
    days = models.PositiveSmallIntegerField(default=0)
    before = models.BooleanField(default=False)  # before the due date, else after
    template = models.ForeignKey(
        "core.MailTemplate", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.days} days {'before' if self.before else 'after'} due"


class CollectionMail(models.Model):
    """One mail to a customer about money due, sent by the schedule (or, later,
    by hand). `anchor` is the due date of the oldest unpaid bill the steps
    were counted from; a step goes once per anchor. A failed one (no mailbox,
    no address) is kept with `failed`, so people are told only once."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="collection_mails")
    sent_at = models.DateTimeField(auto_now_add=True)
    automatic = models.BooleanField(default=False)
    step = models.PositiveSmallIntegerField(null=True, blank=True)
    anchor = models.DateField(null=True, blank=True)
    template_name = models.CharField(max_length=80, blank=True)
    subject = models.CharField(max_length=200, blank=True)
    sent_to = models.JSONField(default=list, blank=True)
    copy_to = models.JSONField(default=list, blank=True)
    # The bills the mail listed: [{"no", "date", "due", "late", "amount"}].
    bills = models.JSONField(default=list, blank=True)
    amount = models.DecimalField(**MONEY, default=Decimal("0"))
    by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    failed = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["sent_at", "id"]
        indexes = [models.Index(fields=["customer", "sent_at"])]

    def __str__(self) -> str:
        return f"Collection mail to {self.customer_id}"


class Form16a(models.Model):
    """A Form 16A (TDS certificate) a customer gave us for one quarter, with its
    PDF in the Attachments box ("form_16a"). Reports › Sales › TDS Deducted by
    Customers shows it per customer and quarter."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="form16a")
    customer = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="form16a")
    quarter = models.DateField()  # first day of the financial quarter
    certificate_no = models.CharField(max_length=30, blank=True)
    amount = models.DecimalField(**MONEY, default=Decimal("0"))
    received_on = models.DateField()
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-quarter", "customer"]
        constraints = [
            models.UniqueConstraint("company", "customer", "quarter", name="form16a_unique")
        ]

    def __str__(self) -> str:
        return f"Form 16A {self.customer} {self.quarter:%m-%Y}"


class CollectionCall(models.Model):
    """A call to a customer about money due, logged on the Collections screen
    (preview collection-agent/2): who we spoke to, what came of it."""

    PROMISED, WILL_PAY, DISPUTED, NOT_REACHABLE = "promised", "will_pay", "disputed", "unreachable"
    COPY, PAID, OTHER = "copy", "paid", "other"
    OUTCOMES = [
        (PROMISED, "Promised to Pay"),
        (WILL_PAY, "Will Pay, No Date"),
        (DISPUTED, "Disputed"),
        (NOT_REACHABLE, "Not Reachable"),
        (COPY, "Asked for Copy of Bill"),
        (PAID, "Paid Already (check bank)"),
        (OTHER, "Other"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="collection_calls")
    called_on = models.DateField()
    spoke_to = models.CharField(max_length=100, blank=True)
    outcome = models.CharField(max_length=12, choices=OUTCOMES)
    notes = models.TextField(blank=True)
    by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["called_on", "id"]

    def __str__(self) -> str:
        return f"Call to {self.customer_id} on {self.called_on}"


class PaymentPromise(models.Model):
    """One part of what a customer promised to pay, by a date. Reminder mails
    wait for it; the day after `pay_by` the daily check marks it Kept (enough
    came in since the promise) or Broken. A newer promise replaces open ones."""

    OPEN, KEPT, BROKEN, REPLACED = "open", "kept", "broken", "replaced"
    STATUSES = [(OPEN, "Open"), (KEPT, "Kept"), (BROKEN, "Broken"), (REPLACED, "Replaced")]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="payment_promises")
    call = models.ForeignKey(
        CollectionCall, null=True, blank=True, on_delete=models.CASCADE, related_name="promises"
    )
    made_on = models.DateField()
    pay_by = models.DateField()
    amount = models.DecimalField(**MONEY, validators=[MinValueValidator(Decimal("0.01"))])
    bills = models.JSONField(default=list, blank=True)  # invoice numbers, as said
    status = models.CharField(max_length=10, choices=STATUSES, default=OPEN)
    received = models.DecimalField(**MONEY, default=Decimal("0"))
    settled_on = models.DateField(null=True, blank=True)
    by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["pay_by", "id"]

    def __str__(self) -> str:
        return f"Promise {self.amount} by {self.pay_by}"


class BillDispute(models.Model):
    """A customer's bill in dispute ("Mark Disputed"): no reminders ask for it
    until it is cleared, by hand or by a credit note against it."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="bill_disputes")
    bill_key = models.CharField(max_length=24)  # "si-<id>" or "ob-<id>", as receivables names it
    bill_no = models.CharField(max_length=60)
    reason = models.CharField(max_length=80)
    amount = models.DecimalField(**MONEY, default=Decimal("0"))
    notes = models.TextField(blank=True)
    by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    at = models.DateTimeField(auto_now_add=True)
    cleared_at = models.DateTimeField(null=True, blank=True)
    cleared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    cleared_how = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["at", "id"]
        constraints = [
            models.UniqueConstraint(
                "bill_key",
                condition=models.Q(cleared_at__isnull=True),
                name="one_open_dispute_per_bill",
            )
        ]

    def __str__(self) -> str:
        return f"Dispute on {self.bill_no}"


class CollectionPause(models.Model):
    """ "Pause Reminders" for one customer: no mails from the agent until the
    date (or until resumed)."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="collection_pauses")
    until = models.DateField(null=True, blank=True)
    reason = models.CharField(max_length=200)
    by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["at", "id"]

    def __str__(self) -> str:
        return f"Pause for {self.customer_id}"


class HoldSuggestion(models.Model):
    """The Collection Agent asking the Owner to put a customer On Hold because a
    bill is long past due (Sidharth, 2026-12-19, preview collection-agent/3).
    The Owner answers "Hold" (the party goes On Hold, as in Party Verification)
    or "Not Now" (asked again after NOT_NOW_DAYS if still unpaid). An open one
    ends by itself ("Cleared") once nothing is that late any more."""

    OPEN, HELD, NOT_NOW, CLEARED = "open", "held", "not_now", "cleared"
    STATUSES = [(OPEN, "Waiting"), (HELD, "Put On Hold"), (NOT_NOW, "Not Now"), (CLEARED, "Paid")]

    company = models.ForeignKey("core.Company", on_delete=models.CASCADE, related_name="+")
    customer = models.ForeignKey(
        "core.Ledger", on_delete=models.CASCADE, related_name="hold_suggestions"
    )
    made_on = models.DateField()
    late = models.PositiveIntegerField(default=0)  # days the oldest bill was past due
    overdue = models.DecimalField(**MONEY, default=Decimal("0"))
    status = models.CharField(max_length=10, choices=STATUSES, default=OPEN)
    decided_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["customer"], condition=models.Q(status="open"), name="hold_suggestion_once"
            )
        ]

    def __str__(self) -> str:
        return f"Hold {self.customer} · {self.get_status_display()}"
