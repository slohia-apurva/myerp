"""Purchase documents (spec 00, module 3b). This first slice is the purchase
order: what we asked a supplier for. It posts nothing to either ledger; the
goods receipt and the purchase invoice, built next, do.

A purchase order is saved as a draft (changeable), then submitted: it gets
its number and is fixed. A submitted order is never edited; it is cancelled
and a new one made (Duplicate), as for every entry (rule 1).
"""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Lower

from core.models import Branch, Company, CreditTerm, Item, Ledger, Party, Unit
from shipping.models import CourierAccount

MONEY = {"max_digits": 18, "decimal_places": 2}
QTY = {"max_digits": 18, "decimal_places": 6}


class PurchaseOrder(models.Model):
    DRAFT, ORDERED, PART_RECEIVED, RECEIVED, CLOSED, CANCELLED = (
        "draft",
        "ordered",
        "part_received",
        "received",
        "closed",
        "cancelled",
    )
    STATUSES = [
        (DRAFT, "Draft"),
        (ORDERED, "Ordered"),
        (PART_RECEIVED, "Part received"),
        (RECEIVED, "Received"),
        (CLOSED, "Closed"),
        (CANCELLED, "Cancelled"),
    ]
    OPEN = (ORDERED, PART_RECEIVED)

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="purchase_orders")
    # The supplier's ledger in this company (under Sundry Creditors).
    supplier = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="purchase_orders")
    # Where the goods are to come: a branch of the company. Its state decides
    # CGST + SGST (same state as the supplier) or IGST.
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="purchase_orders")
    # Given on Submit, from the company's (or branch's) Purchase order series.
    number = models.CharField(max_length=30, blank=True)
    order_date = models.DateField()
    expected_date = models.DateField(null=True, blank=True)
    # The Stock Check run (daily or "Create Purchase Orders") that made this draft.
    stock_check_run = models.ForeignKey(
        "buying.StockCheckRun",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="purchase_orders",
    )
    # The sales order whose Submit made this draft for its shortages, if any.
    sales_order = models.ForeignKey(
        "selling.SalesOrder",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="purchase_orders",
    )
    credit_term = models.ForeignKey(
        CreditTerm, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # The company's billing address on the order (a branch; the default billing one
    # unless changed). The goods go to `branch`, which is the Ship To.
    bill_to = models.ForeignKey(
        Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # The supplier's address picked for the order, copied as it was (label, address,
    # city, pincode, state_code, country, gstin): its addresses are re-saved whole.
    supplier_address = models.JSONField(default=dict, blank=True)
    # Who brings the goods: one of our transporters, or none for "By Supplier"
    # (the supplier sends them). Comes from the supplier's preferred transporter.
    transporter = models.ForeignKey(
        CourierAccount, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # Transit insurance (Sidharth, 2026-11-18, preview 93b): who insures the goods
    # on the way, and, when we do, under which of our marine policies and for how
    # much (the order total, plus 10% where the policy says so). The goods
    # receipts and purchase invoices of the order show it.
    US, SUPPLIER, NOT_INSURED = "us", "supplier", "none"
    INSURED_BY = [(US, "Us"), (SUPPLIER, "Supplier"), (NOT_INSURED, "Not insured")]
    insured_by = models.CharField(max_length=10, choices=INSURED_BY, default=NOT_INSURED)
    insurance_policy = models.ForeignKey(
        "insurance.InsurancePolicy",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="purchase_orders",
    )
    insured_value = models.DecimalField(**MONEY, default=Decimal("0"))
    # A buying agent: a firm from the company's suppliers (a broker, say), or one of
    # the Purchasers (Masters > Salesmen and Purchasers), which starts as the
    # supplier's own Purchaser in this company. At most one of the two.
    agent = models.ForeignKey(
        Ledger, null=True, blank=True, on_delete=models.PROTECT, related_name="agent_orders"
    )
    purchaser = models.ForeignKey(
        "core.SalesPerson",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="purchase_orders",
    )
    # Who the order is mailed to: ids of the supplier's and the agent firm's contacts,
    # and whether the purchaser gets it too.
    mail_to = models.JSONField(default=list, blank=True)
    # Leave this order out of the automatic reminders (buying/auto_reminders.py).
    no_auto_reminders = models.BooleanField(default=False)
    # Contacts ticked to get the order on WhatsApp (kept now; sending comes later).
    whatsapp_to = models.JSONField(default=list, blank=True)
    mail_agent_user = models.BooleanField(default=False)
    supplier_ref = models.CharField(max_length=80, blank=True)
    # The order's currency: the supplier ledger's (INR unless it is overseas with a
    # foreign currency ledger). No exchange rate is kept on an order.
    currency = models.CharField(max_length=3, default="INR")
    # Shipment and payment terms of an import (buying.imports); empty otherwise.
    import_details = models.JSONField(default=dict, blank=True)
    # The set the terms were taken from (the supplier's, else the company's
    # default); the text below is the order's own copy and may be changed.
    terms_set = models.ForeignKey(
        "core.TermsSet", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    terms = models.TextField(blank=True)  # printed for the supplier
    notes = models.TextField(blank=True)  # internal, not printed
    status = models.CharField(max_length=14, choices=STATUSES, default=DRAFT)
    # GST is charged only by a regular registered supplier; the split follows
    # the supplier's state against the branch's.
    interstate = models.BooleanField(default=False)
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
    # Who submitted (approved) it: printed under the signature.
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # Changed after Submit, before any goods came (Sidharth, 2026-12-07, previews
    # mockups/po-edit-after-submit): how many times, the last time, by whom and
    # why. The print shows "Revised n · date" under the number.
    revision = models.PositiveSmallIntegerField(default=0)
    revised_at = models.DateTimeField(null=True, blank=True)
    revised_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    revise_reason = models.CharField("reason for change", max_length=300, blank=True)
    # Where the supplier's reply stands (buying/supplier_link.py): blank until
    # the order is mailed with its link. Kept here for the orders list.
    SUPPLIER_STATUSES = [
        ("", "Not sent"),
        ("sent", "Sent"),
        ("opened", "Opened"),
        ("accepted", "Accepted"),
        ("issue", "Issue"),
    ]
    supplier_status = models.CharField(
        max_length=10, choices=SUPPLIER_STATUSES, blank=True, default=""
    )

    class Meta:
        ordering = ["-order_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "number", condition=~models.Q(number=""), name="po_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft purchase order {self.pk}"

    def supplier_status_label(self) -> str:
        """The orders list's "Supplier Reply" (Sidharth, 2026-11-26): an order
        never mailed whose goods all came in the quantities ordered needs no
        reply, so it reads "Not required". Short or excess goods still read
        "Not sent": the supplier is to be mailed about them."""
        if not self.supplier_status and self.status == self.RECEIVED:
            lines = [ln for ln in self.lines.all() if ln.item.maintain_stock]
            if lines and all(ln.received_qty == ln.qty for ln in lines):
                return "Not required"
        return self.get_supplier_status_display()


class PurchaseOrderLine(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    # Printed under the item name: the item's purchase description unless changed here.
    description = models.TextField(blank=True)
    # The supplier's batch or lot asked for (Sidharth, 2026-12-01): optional,
    # printed on the order, and the Goods Receipt starts its bins with it.
    batch_number = models.CharField(max_length=60, blank=True)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    rate = models.DecimalField(**QTY, validators=[MinValueValidator(0)])
    # Where the rate came from: "Supplier's own price", "Price list: <name>" (both
    # locked, Sidharth 2026-11-26) or "Typed" (core.price_lists.check_rate).
    rate_source = models.CharField(max_length=80, blank=True)
    discount_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    taxable = models.DecimalField(**MONEY)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    amount = models.DecimalField(**MONEY)
    # Filled by goods receipts, when they are built.
    received_qty = models.DecimalField(**QTY, default=Decimal("0"))
    # Billed before the goods came (Sidharth, 2026-12-11, preview service-po/3):
    # what submitted bills billed ahead, and how much of it has since been received.
    billed_ahead = models.DecimalField(**QTY, default=Decimal("0"))
    received_ahead = models.DecimalField(**QTY, default=Decimal("0"))
    # "Close Line" (Sidharth, 2026-11-15): the rest will not come. A closed line
    # has nothing pending; "Reopen Line" clears these.
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    close_reason = models.CharField(max_length=200, blank=True)
    # The advance licence item (licence and S.No) this line is imported under
    # (Sidharth, 2026-12-07): each line its own, so one order can use several
    # licences. Empty: duty is paid. Only on orders in a foreign currency.
    licence_line = models.ForeignKey(
        "AdvanceLicenceImport",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="order_lines",
    )

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item} × {self.qty}"


class PurchaseOrderAssetLine(models.Model):
    """A fixed asset bought on a purchase order (Sidharth, 2026-12-24, preview
    mockups/fixed-assets/3-asset-on-purchase-order-preview): the machine, or
    the supplier's own costs for it (packing, freight, erection). Never on a
    goods receipt: "Create ▾ › Purchase Invoice" bills it from the order, and
    the bill posts to the asset's group ledger. HSN or SAC and GST are typed,
    an asset having no item master to bring them. Kept apart from the item
    lines so that everything built on items stays as it is."""

    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="asset_lines")
    # Numbered after the order's item lines.
    position = models.PositiveSmallIntegerField()
    asset = models.ForeignKey(
        "fixed_assets.FixedAsset", on_delete=models.PROTECT, related_name="order_lines"
    )
    description = models.TextField(blank=True)
    hsn = models.CharField(max_length=8)  # HSN or SAC
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    rate = models.DecimalField(**QTY, validators=[MinValueValidator(0)])
    taxable = models.DecimalField(**MONEY)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    amount = models.DecimalField(**MONEY)
    # What submitted bills made from the order have billed of it.
    billed_qty = models.DecimalField(**QTY, default=Decimal("0"))
    # The EPCG licence S.No the machine is bought against: carried to the
    # bill (an Indian machine) or the bill of entry (an imported one).
    epcg_line = models.ForeignKey(
        "EpcgLicenceImport",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="order_asset_lines",
    )
    # "Close Line": the rest will not be billed.
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    close_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.asset_id} × {self.qty}"


class PurchaseOrderCharge(models.Model):
    """An extra the supplier bills on the order (Sidharth, 2026-11-14): a service
    item marked "Use as Purchase Charge". Its amount is fixed, a share of the
    items' taxable value, or a rate on their total quantity. "Add to Stock Cost"
    says how it is spread over the items when the goods are received (by
    quantity or by value), or "No" for the expense account."""

    FIXED, PERCENT, PER_UNIT = "fixed", "percent", "per_unit"
    BASES = [(FIXED, "Fixed"), (PERCENT, "% of items"), (PER_UNIT, "Per unit")]

    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="charges")
    position = models.PositiveSmallIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    basis = models.CharField(max_length=10, choices=BASES, default=FIXED)
    # The amount for Fixed, the percent for "% of items", the rate per unit for "Per unit".
    rate = models.DecimalField(**QTY, validators=[MinValueValidator(0)])
    amount = models.DecimalField(**MONEY)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    add_to_stock = models.CharField(max_length=5, choices=Item.STOCK_COST, default=Item.BY_VALUE)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item} {self.amount}"


class GoodsReceipt(models.Model):
    """A goods receipt (GRN): what arrived at one of our warehouses against one
    or more purchase orders of a supplier, and which bins and batches it was
    put into. On Submit it posts the stock (one move per bin and batch, each a
    FIFO lot) and Dr Stock / Cr Goods Received but Bills not Received at order
    rates plus the order's charges added to stock (decision 0017, rule 11)."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]
    OK, DAMAGED, MATCHES, WRONG = "ok", "damaged", "matches", "wrong"
    CARTONS = [(OK, "OK"), (DAMAGED, "Damaged")]
    PRINTS = [(MATCHES, "Matches"), (WRONG, "Wrong / Missing")]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="goods_receipts")
    supplier = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="goods_receipts")
    # The receiving warehouse: our branch the goods came into.
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="goods_receipts")
    orders = models.ManyToManyField(PurchaseOrder, related_name="receipts", blank=True)
    number = models.CharField(max_length=30, blank=True)
    receipt_date = models.DateField()
    challan_no = models.CharField(max_length=40, blank=True)
    challan_date = models.DateField(null=True, blank=True)
    transporter = models.ForeignKey(
        CourierAccount, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    lr_no = models.CharField(max_length=40, blank=True)
    vehicle_no = models.CharField(max_length=20, blank=True)
    eway_bill_no = models.CharField(max_length=20, blank=True)
    # Masters > People ticked "Stores" (Sidharth, 2026-11-17, preview 88).
    received_by = models.ForeignKey(
        "core.SalesPerson", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # Orders in a foreign currency: rupees per unit of it, for the stock value.
    currency = models.CharField(max_length=3, default="INR")
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=9, null=True, blank=True)
    # Quality check (optional add-on; for items marked "QC required").
    qc_cartons = models.CharField(max_length=8, choices=CARTONS, blank=True)
    qc_batch_print = models.CharField(max_length=8, choices=PRINTS, blank=True)
    # Masters > People ticked "Stores" (Sidharth, 2026-11-17, preview 88).
    qc_by = models.ForeignKey(
        "core.SalesPerson", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    stock_value = models.DecimalField(**MONEY, default=Decimal("0"))
    # What Submit did for Bill and Hold sales orders (selling/bill_and_hold.py), one
    # entry per order: {order, order_number, delivery_note(_number),
    # stock_receipt(_number), invoice, error}.
    bill_and_hold = models.JSONField(default=list, blank=True)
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
                "company", "number", condition=~models.Q(number=""), name="grn_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft goods receipt {self.pk}"


class GoodsReceiptLine(models.Model):
    """One item received, against one order line, in that line's unit.
    Accepted = received - rejected; only the accepted quantity goes into stock."""

    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    order_line = models.ForeignKey(
        PurchaseOrderLine, on_delete=models.PROTECT, related_name="receipt_lines"
    )
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    received_qty = models.DecimalField(**QTY, validators=[MinValueValidator(0)])
    rejected_qty = models.DecimalField(
        **QTY, default=Decimal("0"), validators=[MinValueValidator(0)]
    )
    accepted_qty = models.DecimalField(**QTY, default=Decimal("0"))
    # Set on Submit: the rupee value posted (order rate + charges to stock).
    value = models.DecimalField(**MONEY, default=Decimal("0"))
    charges_value = models.DecimalField(**MONEY, default=Decimal("0"))
    # What purchase invoices have billed of it so far, and the receipt value
    # they took out of "Goods Received but Bills not Received".
    billed_qty = models.DecimalField(**QTY, default=Decimal("0"))
    billed_value = models.DecimalField(**MONEY, default=Decimal("0"))
    # Sent back to the supplier by purchase returns, and settled by debit notes,
    # with the receipt value each moved in or out of that ledger.
    returned_qty = models.DecimalField(**QTY, default=Decimal("0"))
    returned_value = models.DecimalField(**MONEY, default=Decimal("0"))
    debited_qty = models.DecimalField(**QTY, default=Decimal("0"))
    debited_value = models.DecimalField(**MONEY, default=Decimal("0"))

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item} × {self.accepted_qty}"


class GoodsReceiptPutaway(models.Model):
    """Where part of a line's accepted quantity went: a bin or an area of the
    receiving warehouse, and its batch. A new batch is typed here with its
    dates and added to the Batches master on Submit (Sidharth, 2026-11-15)."""

    line = models.ForeignKey(GoodsReceiptLine, on_delete=models.CASCADE, related_name="putaways")
    position = models.PositiveSmallIntegerField()
    # Blank only on a draft: a part receipt is saved before every line has its
    # bin (Sidharth, 2026-11-30); Submit needs a bin for every part.
    location = models.ForeignKey(
        "core.WarehouseLocation", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    batch = models.ForeignKey(
        "core.Batch", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # A new batch, until Submit makes it.
    batch_number = models.CharField(max_length=60, blank=True)
    mfg_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    # How it came packed: 5 bags of 20 (qty is then 100). Blank for loose goods.
    packages = models.PositiveIntegerField(null=True, blank=True)
    package_type = models.CharField(max_length=10, blank=True)
    package_qty = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.location_id}: {self.qty}"


class SupplierLink(models.Model):
    """The private link mailed with a purchase order (Sidharth, 2026-11-15):
    the supplier opens it without signing in to accept the order or report an
    issue. Only a hash of the code is kept, so the code itself lives only in
    the mail. Each mailing makes a new link; each stays valid until it expires
    or the order is cancelled."""

    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="links")
    token_hash = models.CharField(max_length=64, unique=True)
    mailed_to = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    opened_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self) -> str:
        return f"Link for {self.order}"


class SupplierResponse(models.Model):
    """What the supplier said through a link: accepted, an issue, or a later
    comment. Never changed after it is made."""

    ACCEPTED, ISSUE, COMMENT = "accepted", "issue", "comment"
    KINDS = [(ACCEPTED, "Accepted"), (ISSUE, "Issue"), (COMMENT, "Comment")]

    link = models.ForeignKey(SupplierLink, on_delete=models.CASCADE, related_name="responses")
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="responses")
    kind = models.CharField(max_length=10, choices=KINDS)
    name = models.CharField(max_length=100)
    dispatch_date = models.DateField(null=True, blank=True)
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} by {self.name}"


class PurchaseInvoice(models.Model):
    """The supplier's bill, entered against goods receipts (Sidharth,
    2026-11-15, preview 67). Submit posts: the receipts' value out of "Goods
    Received but Bills not Received", input GST, a rate difference into the
    stock still on hand (else "Purchase Price Difference"), and the supplier
    credited with its due dates. Saved as a draft first; never edited once
    submitted (cancel and make a new one)."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]

    REGULAR, SUPPLEMENTARY, DIRECT = "regular", "supplementary", "direct"
    KINDS = [
        (REGULAR, "Purchase invoice"),
        (SUPPLEMENTARY, "Supplementary bill"),
        (DIRECT, "Without goods receipt"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="purchase_invoices")
    # A supplementary bill (Sidharth, 2026-11-16, preview 79): the supplier
    # charges more for goods already billed on `original`; it has rate lines only.
    kind = models.CharField(max_length=15, choices=KINDS, default=REGULAR)
    original = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="supplementaries"
    )
    supplier = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="purchase_invoices")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="purchase_invoices")
    receipts = models.ManyToManyField(GoodsReceipt, related_name="invoices", blank=True)
    number = models.CharField(max_length=30, blank=True)
    bill_no = models.CharField(max_length=40, blank=True)  # the supplier's invoice number
    bill_date = models.DateField(null=True, blank=True)
    posting_date = models.DateField(null=True, blank=True)  # starts as the bill date
    credit_term = models.ForeignKey(
        CreditTerm, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # The grand total printed on the supplier's bill; Submit needs ours to match.
    bill_total = models.DecimalField(**MONEY, null=True, blank=True)
    interstate = models.BooleanField(default=False)
    taxable_total = models.DecimalField(**MONEY, default=Decimal("0"))
    cgst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    igst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    round_off = models.DecimalField(**MONEY, default=Decimal("0"))
    total = models.DecimalField(**MONEY, default=Decimal("0"))
    # TDS deducted on the bill (buying/tds.py); the supplier is owed total less this.
    tds_total = models.DecimalField(**MONEY, default=Decimal("0"))
    # GST reverse charge (Sidharth, 2026-12-01): the supplier's bill carries no
    # GST; we owe the line GST (the cgst/sgst/igst totals) to the government and
    # take it back as input credit unless rcm_input_credit is off. Set from the
    # items and supplier (buying/reverse_charge.py); a person who switches it
    # against them gives a reason.
    reverse_charge = models.BooleanField(default=False)
    reverse_charge_reason = models.CharField(max_length=200, blank=True)
    rcm_input_credit = models.BooleanField(default=True)
    # The Self Invoice we make at Submit for a reverse charge bill of an
    # unregistered or overseas supplier (CGST s.31(3)(f)), dated the posting
    # date; and when the bell said a draft of one was getting late (20 days).
    self_invoice_no = models.CharField(max_length=30, blank=True)
    self_invoice_reminded_at = models.DateTimeField(null=True, blank=True)
    # An import bill (Sidharth, 2026-12-03, previews mockups/import-bill): a
    # bill against goods receipts in the supplier's currency. Every amount
    # above stays in rupees at `exchange_rate` (rupees per unit of `currency`),
    # so books and reports read it like any bill; fc_bill_total is the total
    # printed on the supplier's bill and fc_total ours, both in that currency.
    # No GST: import IGST and duty are paid on the bill of entry.
    currency = models.CharField(max_length=3, default="INR")
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=9, null=True, blank=True)
    fc_bill_total = models.DecimalField(**MONEY, null=True, blank=True)
    fc_total = models.DecimalField(**MONEY, default=Decimal("0"))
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
        ordering = ["-posting_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "number", condition=~models.Q(number=""), name="pinv_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft purchase invoice {self.pk}"


class PurchaseInvoiceLine(models.Model):
    """One billed line: a quantity of a goods receipt line at the bill's rate."""

    invoice = models.ForeignKey(PurchaseInvoice, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    receipt_line = models.ForeignKey(
        GoodsReceiptLine, on_delete=models.PROTECT, related_name="invoice_lines"
    )
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    rate = models.DecimalField(**QTY, validators=[MinValueValidator(0)])
    taxable = models.DecimalField(**MONEY)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    amount = models.DecimalField(**MONEY)
    # An import bill's line in the supplier's currency (rate and taxable above
    # are these at the bill's exchange rate).
    fc_rate = models.DecimalField(**QTY, null=True, blank=True)
    fc_amount = models.DecimalField(**MONEY, null=True, blank=True)
    # Set on Submit: the receipt value cleared, and the rate difference split
    # between the stock still on hand and "Purchase Price Difference".
    receipt_value = models.DecimalField(**MONEY, default=Decimal("0"))
    stock_difference = models.DecimalField(**MONEY, default=Decimal("0"))
    price_difference = models.DecimalField(**MONEY, default=Decimal("0"))

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item_id}: {self.qty} @ {self.rate}"


class PurchaseInvoiceRateLine(models.Model):
    """A supplementary bill's line: more per unit on a quantity of a line of
    the original bill. No quantity moves; the extra goes onto the stock still
    on hand, the rest to "Purchase Price Difference"."""

    invoice = models.ForeignKey(
        PurchaseInvoice, on_delete=models.CASCADE, related_name="rate_lines"
    )
    position = models.PositiveSmallIntegerField()
    original_line = models.ForeignKey(
        PurchaseInvoiceLine, on_delete=models.PROTECT, related_name="supplementary_lines"
    )
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    rate = models.DecimalField(**QTY)  # the original bill's rate
    new_rate = models.DecimalField(**QTY)  # the revised, higher rate
    taxable = models.DecimalField(**MONEY)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    amount = models.DecimalField(**MONEY)
    stock_difference = models.DecimalField(**MONEY, default=Decimal("0"))  # set on Submit
    price_difference = models.DecimalField(**MONEY, default=Decimal("0"))

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item_id}: {self.qty} @ +{self.new_rate - self.rate}"


class PurchaseInvoiceExpenseLine(models.Model):
    """A line of a bill without goods receipt (Sidharth, 2026-11-16, preview
    82): a service or goods not kept in stock (an item, booked to the item's
    Expense Account), or an expense ledger booked to itself. No stock moves."""

    invoice = models.ForeignKey(
        PurchaseInvoice, on_delete=models.CASCADE, related_name="expense_lines"
    )
    position = models.PositiveSmallIntegerField()
    item = models.ForeignKey(
        Item, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    ledger = models.ForeignKey(
        Ledger, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # A fixed asset bought or added to (the machine, its freight, erection...),
    # booked to the asset's Asset Group ledger (Sidharth, 2026-12-07, preview
    # mockups/fixed-assets/2-buying-an-asset-preview).
    asset = models.ForeignKey(
        "fixed_assets.FixedAsset",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="bill_lines",
    )
    description = models.CharField(max_length=200, blank=True)
    hsn = models.CharField(max_length=8, blank=True)  # HSN or SAC
    unit = models.ForeignKey(
        Unit, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    rate = models.DecimalField(**QTY, validators=[MinValueValidator(0)])
    taxable = models.DecimalField(**MONEY)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    amount = models.DecimalField(**MONEY)
    # Goods kept in stock billed before they came (2026-12-11): how much of the
    # line goods receipts have taken since.
    received_qty = models.DecimalField(**QTY, default=Decimal("0"))
    # A bill in the supplier's foreign currency (an imported fixed asset,
    # Sidharth 2026-12-07): rate and taxable above are these at the bill's
    # exchange rate.
    fc_rate = models.DecimalField(**QTY, null=True, blank=True)
    fc_amount = models.DecimalField(**MONEY, null=True, blank=True)
    # The ledger debited: the picked ledger, or the item's Expense Account,
    # worked out on save and fixed on Submit.
    booked_to = models.ForeignKey(
        Ledger, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # An Indian machine bought under an EPCG licence (Sidharth, 2026-12-07,
    # preview mockups/epcg-licence/5): the licence S.No it is bought against and
    # the notional customs duty saved, as typed from the invalidation letter.
    # GST is charged as usual; the licence only records it.
    epcg_line = models.ForeignKey(
        "EpcgLicenceImport",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="bill_lines",
    )
    epcg_duty_saved = models.DecimalField(**MONEY, null=True, blank=True)
    # A purchase order line of goods never received (a printing cylinder kept by
    # the printer), billed straight from the order (Sidharth, 2026-12-10).
    order_line = models.ForeignKey(
        "PurchaseOrderLine",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="bill_lines",
    )
    # Or the purchase order's fixed asset line it bills (Sidharth, 2026-12-24).
    order_asset_line = models.ForeignKey(
        "PurchaseOrderAssetLine",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="bill_lines",
    )

    class Meta:
        ordering = ["position"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(epcg_line__isnull=True) | models.Q(asset__isnull=False),
                name="expense_line_epcg_needs_asset",
            ),
            models.CheckConstraint(
                condition=models.Q(item__isnull=False, ledger__isnull=True, asset__isnull=True)
                | models.Q(item__isnull=True, ledger__isnull=False, asset__isnull=True)
                | models.Q(item__isnull=True, ledger__isnull=True, asset__isnull=False),
                name="expense_line_item_ledger_or_asset",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_id or self.ledger_id or self.asset_id}: {self.taxable}"

    @property
    def label(self) -> str:
        """What the line is for: the item, the ledger or the asset."""
        if self.item_id:
            return self.item.name
        if self.asset_id:
            return f"{self.asset.number} {self.asset.name}"
        return self.ledger.name


class ExpenseAgainst(models.Model):
    """An expense bill (a bill without goods receipt: freight, loading,
    clearing, bagging) tracked against the purchase or sales bill it was spent
    for (Sidharth, 2026-12-01, previews mockups/expense-tracking/1-3). Tracking
    only: no entries, stock cost or GST change. One bill may be split over
    several, each with its amount before GST; tags can be added or changed after
    the expense bill is submitted (buying/expense_against.py)."""

    invoice = models.ForeignKey(PurchaseInvoice, on_delete=models.CASCADE, related_name="against")
    position = models.PositiveSmallIntegerField()
    purchase_invoice = models.ForeignKey(
        PurchaseInvoice,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="expenses_against",
    )
    sales_invoice = models.ForeignKey(
        "selling.SalesInvoice",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="expenses_against",
    )
    amount = models.DecimalField(**MONEY, validators=[MinValueValidator(Decimal("0.01"))])

    class Meta:
        ordering = ["position"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(purchase_invoice__isnull=False, sales_invoice__isnull=True)
                | models.Q(purchase_invoice__isnull=True, sales_invoice__isnull=False),
                name="expense_against_one_bill",
            )
        ]

    def __str__(self) -> str:
        return f"{self.invoice_id} against {self.bill}: {self.amount}"

    @property
    def bill(self):
        return self.purchase_invoice if self.purchase_invoice_id else self.sales_invoice


class PurchaseInvoiceCharge(models.Model):
    """A charge on the bill (freight, loading): a service item with its GST.
    "In stock cost" charges were already added to the goods by the receipt,
    so they only settle against it; the others go to the item's expense."""

    invoice = models.ForeignKey(PurchaseInvoice, on_delete=models.CASCADE, related_name="charges")
    position = models.PositiveSmallIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(**MONEY, validators=[MinValueValidator(0)])
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    in_stock_cost = models.BooleanField(default=True)
    fc_amount = models.DecimalField(**MONEY, null=True, blank=True)  # an import bill's charge

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item_id}: {self.amount}"


class PurchaseInvoiceDue(models.Model):
    """When the bill is to be paid: one row per part of the credit term."""

    invoice = models.ForeignKey(PurchaseInvoice, on_delete=models.CASCADE, related_name="dues")
    position = models.PositiveSmallIntegerField()
    due_date = models.DateField()
    amount = models.DecimalField(**MONEY)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.due_date}: {self.amount}"


class PurchaseInvoiceTds(models.Model):
    """TDS on one line of a purchase bill (buying/tds.py), worked out again on
    every save of a draft and on Submit. `section` is the line's own (from its
    item or ledger, else 194Q for goods or none) unless `by_hand`, when the
    person chose it, or chose none, on the bill."""

    LINE, CHARGE, RATE, EXPENSE = "line", "charge", "rate", "expense"
    KINDS = [(LINE, "Goods"), (CHARGE, "Charge"), (RATE, "Rate change"), (EXPENSE, "Line")]

    invoice = models.ForeignKey(PurchaseInvoice, on_delete=models.CASCADE, related_name="tds_rows")
    position = models.PositiveSmallIntegerField()
    line_kind = models.CharField(max_length=8, choices=KINDS)
    line_position = models.PositiveSmallIntegerField()
    label = models.CharField(max_length=200, blank=True)
    section = models.CharField(max_length=12, blank=True)
    by_hand = models.BooleanField(default=False)
    taxable = models.DecimalField(**MONEY, default=Decimal("0"))  # the line, before GST
    base = models.DecimalField(**MONEY, default=Decimal("0"))  # what TDS is worked out on
    rate = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("0"))
    amount = models.DecimalField(**MONEY, default=Decimal("0"))
    note = models.CharField(max_length=300, blank=True)
    # A lower TDS certificate (buying/tds_certificates.py): the part of `base`
    # it covers, at its rate, and the TDS on that part (in `amount` too). The
    # rest of `base` is at `rate`, the section's normal rate.
    certificate = models.ForeignKey(
        "TdsCertificate", null=True, blank=True, on_delete=models.SET_NULL, related_name="rows"
    )
    certificate_base = models.DecimalField(**MONEY, default=Decimal("0"))
    certificate_rate = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("0"))
    certificate_amount = models.DecimalField(**MONEY, default=Decimal("0"))
    # No TDS: the supplier is a transporter with the 194C declaration (code "T").
    transporter = models.BooleanField(default=False)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.section or '-'}: {self.amount}"


class TdsCertificate(models.Model):
    """A supplier's lower or nil TDS certificate (section 197 of the 1961 Act,
    395 of the 2025 Act; Sidharth, 2026-12-02, previews mockups/lower-tds). The
    Income-tax department issues it for one deductor (one of our companies)
    and one section: bills dated from `valid_from` to `valid_to` deduct at
    `rate` (0 for nil) on amounts up to `limit`, then at the normal rate. It
    covers every supplier ledger whose party has the same PAN."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="tds_certificates")
    party = models.ForeignKey(Party, on_delete=models.PROTECT, related_name="tds_certificates")
    number = models.CharField("certificate no.", max_length=30)
    section = models.CharField("TDS section", max_length=12)
    rate = models.DecimalField(max_digits=6, decimal_places=3)
    valid_from = models.DateField()
    valid_to = models.DateField()
    limit = models.DecimalField("amount limit", **MONEY)
    notes = models.CharField(max_length=300, blank=True)
    # When the bell said it was nearly used up, or about to end (buying/tds_certificates.py).
    low_reminded_at = models.DateTimeField(null=True, blank=True)
    ending_reminded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-valid_from", "number"]
        constraints = [
            models.UniqueConstraint("company", Lower("number"), name="tds_certificate_number_once")
        ]

    def __str__(self) -> str:
        return f"Certificate {self.number}"


class PurchaseReturn(models.Model):
    """Goods sent back to the supplier from one goods receipt (Sidharth,
    2026-11-15, preview 74): damaged, short, rejected. Submit takes them out of
    stock at the receipt's cost and back out of "Goods Received but Bills not
    Received"; the supplier's account is touched only by the Debit Note."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]
    REASONS = [
        ("damaged", "Damaged in transit"),
        ("short", "Short supplied"),
        ("quality", "Quality rejected"),
        ("wrong", "Wrong item"),
        ("other", "Other"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="purchase_returns")
    supplier = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="purchase_returns")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="purchase_returns")
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.PROTECT, related_name="returns")
    # The quality inspection that rejected the goods, when it made this return's draft.
    inspection = models.ForeignKey(
        "buying.QualityInspection",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="purchase_returns",
    )
    number = models.CharField(max_length=30, blank=True)
    return_date = models.DateField()
    reason = models.CharField(max_length=10, choices=REASONS, default="damaged")
    transporter = models.ForeignKey(
        CourierAccount, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    lr_no = models.CharField(max_length=40, blank=True)
    vehicle_no = models.CharField(max_length=20, blank=True)
    eway_bill_no = models.CharField(max_length=20, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    value = models.DecimalField(**MONEY, default=Decimal("0"))  # receipt value sent back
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
                "company", "number", condition=~models.Q(number=""), name="pret_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft return {self.pk}"


class PurchaseReturnLine(models.Model):
    """A quantity of one receipt line going back, from one bin and batch, in
    the receipt line's unit."""

    ret = models.ForeignKey(PurchaseReturn, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    receipt_line = models.ForeignKey(
        GoodsReceiptLine, on_delete=models.PROTECT, related_name="return_lines"
    )
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    location = models.ForeignKey(
        "core.WarehouseLocation", on_delete=models.PROTECT, related_name="+"
    )
    batch = models.ForeignKey(
        "core.Batch", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # The bag going back (Sidharth, 2026-12-08): only a bag that came in on this
    # receipt; Submit takes the qty out of it, Cancel puts it back.
    package = models.ForeignKey(
        "core.Package", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    # Set on Submit: the receipt value out of "Goods Received but Bills not
    # Received", and the stock value taken out (they differ once a bill has
    # revalued the lot; the difference is "Purchase Price Difference").
    value = models.DecimalField(**MONEY, default=Decimal("0"))
    stock_value = models.DecimalField(**MONEY, default=Decimal("0"))
    debited_qty = models.DecimalField(**QTY, default=Decimal("0"))

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item_id} × {self.qty}"


class DebitNote(models.Model):
    """Our debit note to the supplier against one purchase invoice, for goods
    sent back on purchase returns (Sidharth, 2026-11-15, preview 75): at the
    bill's rate and GST. Submit debits the supplier against that bill, clears
    the returned goods from "Goods Received but Bills not Received" and
    reverses the input GST."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]
    REASONS = [
        ("returned", "Goods returned"),
        ("rate", "Rate charged higher"),
        ("charges", "Charges claimed back"),
        # A cash discount (Sidharth, 2026-12-26): lines as a rate note, but the
        # difference is income ("Discount Received"), the goods' cost unchanged.
        ("cash", "Cash discount"),
        # A bill without goods receipt, goods not kept in stock (Sidharth,
        # 2026-12-11, preview service-po/2): per line a lower rate or pieces sent back.
        ("bill_only", "Bill without goods receipt"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="debit_notes")
    supplier = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="debit_notes")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="debit_notes")
    invoice = models.ForeignKey(
        PurchaseInvoice, on_delete=models.PROTECT, related_name="debit_notes"
    )
    number = models.CharField(max_length=30, blank=True)
    note_date = models.DateField()
    reason = models.CharField(max_length=10, choices=REASONS, default="returned")
    supplier_note_no = models.CharField(max_length=40, blank=True)
    supplier_note_date = models.DateField(null=True, blank=True)
    interstate = models.BooleanField(default=False)
    taxable_total = models.DecimalField(**MONEY, default=Decimal("0"))
    cgst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    igst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    round_off = models.DecimalField(**MONEY, default=Decimal("0"))
    total = models.DecimalField(**MONEY, default=Decimal("0"))
    # TDS taken back from the bill in proportion (buying/tds.py); the supplier's
    # balance goes down by total less this.
    tds_total = models.DecimalField(**MONEY, default=Decimal("0"))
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
        ordering = ["-note_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "number", condition=~models.Q(number=""), name="dn_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft debit note {self.pk}"


class DebitNoteLine(models.Model):
    """A returned quantity debited at the bill line's rate and GST."""

    note = models.ForeignKey(DebitNote, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    invoice_line = models.ForeignKey(
        PurchaseInvoiceLine,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="debit_lines",
    )
    # A bill without goods receipt (reason "bill_only"): its line instead.
    # `new_rate` set = a lower rate on `qty`; empty = `qty` pieces sent back.
    expense_line = models.ForeignKey(
        PurchaseInvoiceExpenseLine,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="debit_lines",
    )
    # Goods returned: the return line settled. Rate charged higher (Sidharth,
    # 2026-11-16, preview 78): no return; `rate` is the bill's, `new_rate` the
    # agreed one, and the taxable is the difference on `qty`.
    return_line = models.ForeignKey(
        PurchaseReturnLine,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="debit_lines",
    )
    new_rate = models.DecimalField(**QTY, null=True, blank=True)
    # A cash discount note (2026-12-26): the % off the bill rate on `qty`;
    # `new_rate` is the bill rate less it.
    discount_pct = models.DecimalField(max_digits=7, decimal_places=4, null=True, blank=True)
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    rate = models.DecimalField(**QTY)
    taxable = models.DecimalField(**MONEY)
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    amount = models.DecimalField(**MONEY)
    receipt_value = models.DecimalField(**MONEY, default=Decimal("0"))  # set on Submit
    stock_difference = models.DecimalField(**MONEY, default=Decimal("0"))  # rate notes
    price_difference = models.DecimalField(**MONEY, default=Decimal("0"))

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item_id}: {self.qty} @ {self.rate}"


class DebitNoteCharge(models.Model):
    """A charge debited back to the supplier (Sidharth, 2026-11-25, preview 106):
    the bill's charge's share for the goods returned (`bill_charge`), or one
    added by hand such as return freight. One added to the goods' stock cost
    clears with them through "Goods Received but Bills not Received"; any other
    is credited to the charge's expense ledger."""

    note = models.ForeignKey(DebitNote, on_delete=models.CASCADE, related_name="charges")
    position = models.PositiveSmallIntegerField()
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    bill_charge = models.ForeignKey(
        PurchaseInvoiceCharge, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    amount = models.DecimalField(**MONEY, validators=[MinValueValidator(0)])
    gst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    in_stock_cost = models.BooleanField(default=False)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item_id}: {self.amount}"


class TdsReturnFiled(models.Model):
    """A quarter whose TDS return is filed (Sidharth, 2026-11-19): its bills'
    TDS can no longer be put right by a TDS Adjustment, and its bills with TDS
    cannot be cancelled. Quarters run April-June, July-September,
    October-December, January-March; `quarter_start` is the first day."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="tds_returns")
    quarter_start = models.DateField()
    filed_on = models.DateField()
    ack_no = models.CharField(max_length=30, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["quarter_start"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "quarter_start"], name="tds_return_once_a_quarter"
            )
        ]

    def __str__(self) -> str:
        return f"TDS return from {self.quarter_start}"


class TdsAdjustment(models.Model):
    """TDS put right after the bills were submitted (Sidharth, 2026-11-19,
    previews 95a-c), made from the TDS Check: a submitted bill is never
    changed, so TDS missed is deducted now (Dr supplier, Cr TDS Payable) and TDS
    deducted in excess is given back (the other way). One supplier, one section;
    its lines name the bills (buying/tds_check.py)."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="tds_adjustments")
    supplier = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="tds_adjustments")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="tds_adjustments")
    number = models.CharField(max_length=30, blank=True)
    adj_date = models.DateField()
    section = models.CharField(max_length=12)
    remarks = models.TextField(blank=True)
    # Signed: + TDS deducted now, - TDS given back.
    total = models.DecimalField(**MONEY, default=Decimal("0"))
    interest = models.DecimalField(**MONEY, default=Decimal("0"))  # for information only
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
        ordering = ["-adj_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "number", condition=~models.Q(number=""), name="tdsa_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft TDS adjustment {self.pk}"


class TdsAdjustmentLine(models.Model):
    """One bill put right: the TDS due on it (worked out again by the TDS
    Check), what the bill and earlier adjustments deducted, and the difference
    taken now (signed). Interest is on TDS deducted late only."""

    adjustment = models.ForeignKey(TdsAdjustment, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    invoice = models.ForeignKey(
        PurchaseInvoice, on_delete=models.PROTECT, related_name="tds_adjustment_lines"
    )
    base = models.DecimalField(**MONEY, default=Decimal("0"))
    rate = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("0"))
    due = models.DecimalField(**MONEY, default=Decimal("0"))
    deducted = models.DecimalField(**MONEY, default=Decimal("0"))
    amount = models.DecimalField(**MONEY, default=Decimal("0"))
    months = models.PositiveSmallIntegerField(default=0)
    interest = models.DecimalField(**MONEY, default=Decimal("0"))

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.invoice_id}: {self.amount}"


class StockCheckRun(models.Model):
    """One Stock Check of a branch that made (or would have made) draft purchase
    orders: the daily run, or a person's "Create Purchase Orders"."""

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="+")
    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name="+")
    made_at = models.DateTimeField(auto_now_add=True)
    # Empty for the daily run.
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    daily = models.BooleanField(default=False)
    short_count = models.PositiveIntegerField(default=0)
    order_count = models.PositiveIntegerField(default=0)
    item_count = models.PositiveIntegerField(default=0)
    # Short items with no supplier to buy from, by name.
    missing = models.JSONField(default=list, blank=True)
    # Suppliers whose draft could not be made, with the reason.
    failed = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["-made_at", "-id"]

    def __str__(self) -> str:
        from django.utils import timezone

        when = timezone.localtime(self.made_at) if self.made_at else None
        name = "Daily Stock Check" if self.daily else "Stock Check"
        return f"{name} {when:%d/%m/%Y %H:%M}" if when else name


class BillReading(models.Model):
    """What the supplier's bill attached to a purchase invoice says, read from
    its e-invoice QR code, its own text or by OCR (buying/bill_reading.py), kept
    so the Bill Check box and Submit compare without reading the file again
    (Sidharth, 2026-11-26, previews 108a/108b). "Mark as Seen" keeps who
    accepted the differences and why."""

    attachment = models.OneToOneField(
        "core.Attachment", on_delete=models.CASCADE, related_name="bill_reading"
    )
    reading = models.JSONField(default=dict)
    read_at = models.DateTimeField(auto_now=True)
    read_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    seen_reason = models.CharField(max_length=300, blank=True)
    seen_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    seen_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"Bill reading of attachment {self.attachment_id}"


class BillCheckSetting(models.Model):
    """The Owner's "Bill Reading" settings (Admin, preview 108c): one row for
    the whole group. Claude reading is shown there but not built yet."""

    WARN, REFUSE = "warn", "refuse"
    ON_DIFFERENCE = [(WARN, "Warn, and ask for a reason"), (REFUSE, "Refuse Submit")]

    ocr = models.BooleanField(default=True)
    on_difference = models.CharField(max_length=6, choices=ON_DIFFERENCE, default=WARN)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    changed_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return "Bill Reading settings"

    @classmethod
    def current(cls) -> "BillCheckSetting":
        return cls.objects.order_by("pk").first() or cls()


class ReminderSchedule(models.Model):
    """Automatic reminders to suppliers for orders with goods still to come
    (Sidharth, 2026-11-27, preview po-reminder/5): one schedule for the whole
    group. Its steps count days from the order's Expected Delivery; then a
    reminder goes every `repeat_days`, up to `repeat_max` more. Sent once a day
    from `send_hour` by the hourly scheduler (buying/auto_reminders.py)."""

    is_on = models.BooleanField(default=False)
    send_hour = models.PositiveSmallIntegerField(default=10, validators=[MaxValueValidator(23)])
    skip_sundays = models.BooleanField(default=True)
    copy_purchaser = models.BooleanField(default=True)
    copy_submitter = models.BooleanField(default=True)
    repeat_days = models.PositiveSmallIntegerField(default=7)
    repeat_max = models.PositiveSmallIntegerField(default=4)
    repeat_template = models.ForeignKey(
        "core.MailTemplate", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    last_run_on = models.DateField(null=True, blank=True)

    def __str__(self) -> str:
        return "Reminder Schedule"

    @classmethod
    def current(cls) -> "ReminderSchedule":
        return cls.objects.order_by("pk").first() or cls.objects.create()


class ReminderStep(models.Model):
    schedule = models.ForeignKey(ReminderSchedule, on_delete=models.CASCADE, related_name="steps")
    position = models.PositiveSmallIntegerField()
    days = models.PositiveSmallIntegerField(default=0)
    before = models.BooleanField(default=False)  # before Expected Delivery, else after
    template = models.ForeignKey(
        "core.MailTemplate", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.days} days {'before' if self.before else 'after'}"


class OrderReminder(models.Model):
    """One reminder about an order's pending goods, sent by hand ("Email
    Supplier") or by the schedule. A failed automatic one (no mailbox, no
    address) is kept with `failed`, so the purchaser is told only once."""

    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="reminders")
    sent_at = models.DateTimeField(auto_now_add=True)
    automatic = models.BooleanField(default=False)
    step = models.PositiveSmallIntegerField(null=True, blank=True)  # automatic: 1, 2, 3…
    template_name = models.CharField(max_length=80, blank=True)
    sent_to = models.JSONField(default=list, blank=True)
    line_count = models.PositiveSmallIntegerField(default=0)
    by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    failed = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["sent_at", "id"]

    def __str__(self) -> str:
        return f"Reminder for {self.order}"


class GstAction(models.Model):
    """What we did about one line of the GSTR-2B reconciliation (Sidharth,
    2026-12-01, preview mockups/gstr-2b/3): accepted (its input credit is
    claimed in `settled_in`'s GSTR-3B), kept pending with a reason, or
    rejected. Kept with who did it and when; "Undo" clears it."""

    ACCEPTED, PENDING, REJECTED = "accepted", "pending", "rejected"
    ACTIONS = [(ACCEPTED, "Accepted"), (PENDING, "Pending"), (REJECTED, "Rejected")]

    action = models.CharField(max_length=10, choices=ACTIONS, blank=True)
    claim = models.DecimalField(**MONEY, null=True, blank=True)  # input credit claimed
    settled_in = models.DateField(null=True, blank=True)  # first of the return month
    reason = models.CharField(max_length=100, blank=True)
    note = models.TextField(blank=True)
    auto = models.BooleanField(default=False)  # accepted on upload as an exact match
    acted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    acted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True


class Gstr2bReturn(models.Model):
    """One GSTR-2B JSON downloaded from the GST portal, for one GSTIN of the
    company and one month. A new upload for the same month updates it."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="gstr2b_returns")
    gstin = models.CharField(max_length=15)
    period = models.DateField()  # first of the month
    file_name = models.CharField(max_length=200, blank=True)
    generated_on = models.DateField(null=True, blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    uploaded_at = models.DateTimeField(null=True, blank=True)
    bills = models.PositiveIntegerField(default=0)
    notes = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-period", "gstin"]
        constraints = [
            models.UniqueConstraint("company", "gstin", "period", name="gstr2b_return_unique")
        ]

    def __str__(self) -> str:
        return f"GSTR-2B {self.gstin} {self.period:%m-%Y}"


class Gstr2bLine(GstAction):
    """One supplier document in a GSTR-2B: an invoice, or a credit or debit
    note, linked to our purchase invoice or debit note when one matches."""

    INVOICE, CREDIT, DEBIT = "invoice", "credit", "debit"
    KINDS = [(INVOICE, "Invoice"), (CREDIT, "Credit Note"), (DEBIT, "Debit Note")]

    ret = models.ForeignKey(Gstr2bReturn, on_delete=models.CASCADE, related_name="lines")
    kind = models.CharField(max_length=10, choices=KINDS, default=INVOICE)
    supplier_gstin = models.CharField(max_length=15)
    supplier_name = models.CharField(max_length=200, blank=True)
    number = models.CharField(max_length=40)
    key = models.CharField(max_length=40)  # the number without capitals, signs or leading zeros
    doc_date = models.DateField(null=True, blank=True)
    taxable = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    cess = models.DecimalField(**MONEY, default=Decimal("0"))
    itc_available = models.BooleanField(default=True)
    itc_reason = models.CharField(max_length=200, blank=True)
    reverse_charge = models.BooleanField(default=False)
    invoice = models.ForeignKey(
        PurchaseInvoice, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    debit_note = models.ForeignKey(
        DebitNote, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    by_hand = models.BooleanField(default=False)  # linked with "Match"
    not_same = models.JSONField(default=list, blank=True)  # "B12"/"N3" kept apart

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                "ret", "kind", "supplier_gstin", "key", name="gstr2b_line_unique"
            )
        ]

    def __str__(self) -> str:
        return f"{self.supplier_gstin} {self.number}"


class GstBillAction(GstAction):
    """The action on one of our bills or debit notes that is not in any GSTR-2B."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    invoice = models.OneToOneField(
        PurchaseInvoice, null=True, blank=True, on_delete=models.CASCADE, related_name="gst_action"
    )
    debit_note = models.OneToOneField(
        DebitNote, null=True, blank=True, on_delete=models.CASCADE, related_name="gst_action"
    )

    def __str__(self) -> str:
        return f"GST action on {self.invoice or self.debit_note}"


class BillOfEntry(models.Model):
    """The customs bill of entry for imported goods (Sidharth, 2026-12-03/04,
    previews mockups/bill-of-entry/1-2), made from a goods receipt in a
    foreign currency. Its lines carry each item's assessable value and the
    duties as assessed. Submit adds the customs duty (BCD, SWS, other) to the
    cost of the receipt's stock still on hand (the rest to "Purchase Price
    Difference"), takes the import IGST as input credit, and credits "Customs
    Duty Payable" (we pay the challan) or the CHA's ledger (the CHA paid).
    No stock moves. A receipt may be cleared on several bills of entry."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]
    HOME, INTO_BOND, EX_BOND = "home", "into_bond", "ex_bond"
    # Into-bond and ex-bond (Sidharth, 2026-12-04, mockups/bonded-warehouse/1-3):
    # goods kept in a customs bonded warehouse and taken out in parts.
    TYPES = [
        (HOME, "Home Consumption"),
        (INTO_BOND, "Into-Bond (Warehousing)"),
        (EX_BOND, "Ex-Bond"),
    ]
    US, CHA = "us", "cha"
    PAID_BY = [(US, "Us, by ICEGATE challan"), (CHA, "Our CHA")]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="bills_of_entry")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="bills_of_entry")
    supplier = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="bills_of_entry")
    receipts = models.ManyToManyField(GoodsReceipt, related_name="bills_of_entry", blank=True)
    # An imported fixed asset comes with no goods receipt: its bill of entry is
    # made from the import bill (Sidharth, 2026-12-07, mockups/fixed-assets/2).
    bills = models.ManyToManyField(PurchaseInvoice, related_name="bills_of_entry", blank=True)
    number = models.CharField(max_length=30, blank=True)  # ours, given on Submit
    boe_no = models.CharField(max_length=20, blank=True)  # the customs bill of entry number
    boe_date = models.DateField(null=True, blank=True)
    port_code = models.CharField(max_length=10, blank=True)
    boe_type = models.CharField(max_length=10, choices=TYPES, default=HOME)
    currency = models.CharField(max_length=3, default="USD")
    customs_rate = models.DecimalField(max_digits=18, decimal_places=9, null=True, blank=True)
    # On FOB (or C&F) terms customs add freight and insurance as a share of the
    # invoice value: 20% and 1.125% when the actual figures are not known
    # (BE 8774919: 2,524.50 x 1.21125 x 94.20 = 2,88,044.82).
    freight_pct = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("0"))
    insurance_pct = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("0"))
    # Or as amounts in the invoice currency, with charges customs add to the
    # value (BE 4354027: invoice 486 + misc 419.30 + freight 97.20 USD, insurance
    # 1.125% of 905.30; 1,012.68 x 96.95 = 98,179.77).
    freight_amount = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    insurance_amount = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    misc_amount = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    paid_by = models.CharField(max_length=5, choices=PAID_BY, default=US)
    cha = models.ForeignKey(
        Ledger, null=True, blank=True, on_delete=models.PROTECT, related_name="cha_bills_of_entry"
    )
    challan_no = models.CharField(max_length=30, blank=True)
    challan_date = models.DateField(null=True, blank=True)
    # Into-bond: the bonded warehouse (its customs code and name) and when the
    # warehousing period ends. Ex-bond: the into-bond bill it takes goods from.
    bonded_warehouse = models.CharField(max_length=120, blank=True)
    bond_ends = models.DateField(null=True, blank=True)
    bond_notice_sent = models.DateField(null=True, blank=True)
    into_bond = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="ex_bonds"
    )
    notes = models.TextField(blank=True)
    assessable_total = models.DecimalField(**MONEY, default=Decimal("0"))
    duty_total = models.DecimalField(**MONEY, default=Decimal("0"))  # BCD + SWS + other
    igst_total = models.DecimalField(**MONEY, default=Decimal("0"))
    # The total paid is rounded to the rupee (Customs Act s. 154A); this is the difference.
    round_off = models.DecimalField(**MONEY, default=Decimal("0"))
    total = models.DecimalField(**MONEY, default=Decimal("0"))  # paid to customs
    # BCD, SWS, other duty and IGST of the lines under an advance licence: worked
    # out as if paid, but not paid and not posted (preview 9).
    duty_saved = models.DecimalField(**MONEY, default=Decimal("0"))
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
        ordering = ["-boe_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "number", condition=~models.Q(number=""), name="boe_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft bill of entry {self.pk}"


class BillOfEntryLine(models.Model):
    """A quantity of a goods receipt line cleared by the bill of entry, with
    its value in the supplier's currency, the assessable value in rupees and
    each duty as assessed. Stock and price difference are set on Submit."""

    entry = models.ForeignKey(BillOfEntry, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    receipt_line = models.ForeignKey(
        GoodsReceiptLine, null=True, blank=True, on_delete=models.PROTECT, related_name="boe_lines"
    )
    # Or a fixed asset line of an import bill (no goods receipt): its duty goes
    # to the asset's Asset Group ledger, adding to its cost.
    bill_line = models.ForeignKey(
        PurchaseInvoiceExpenseLine,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="boe_lines",
    )
    item = models.ForeignKey(
        Item, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    unit = models.ForeignKey(
        Unit, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    # The unit price in the supplier's currency as on the bill of entry (it may
    # differ from the order: BE 6841648 6.276918 against 6.35 ordered).
    fc_rate = models.DecimalField(max_digits=18, decimal_places=6, default=Decimal("0"))
    fc_value = models.DecimalField(**MONEY, default=Decimal("0"))
    assessable = models.DecimalField(**MONEY, default=Decimal("0"))
    bcd_rate = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("0"))
    bcd = models.DecimalField(**MONEY, default=Decimal("0"))
    sws = models.DecimalField(**MONEY, default=Decimal("0"))
    other_duty = models.DecimalField(**MONEY, default=Decimal("0"))
    igst_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))
    stock_difference = models.DecimalField(**MONEY, default=Decimal("0"))
    price_difference = models.DecimalField(**MONEY, default=Decimal("0"))
    # Ex-bond: the into-bond line it clears, the bin the goods go to, and the
    # value they carried out of bond (set on Submit).
    source = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="ex_lines"
    )
    move_to = models.ForeignKey(
        "core.WarehouseLocation", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    moved_value = models.DecimalField(**MONEY, default=Decimal("0"))
    # A fixed asset line: the duty debited to the asset (set on Submit).
    asset_cost = models.DecimalField(**MONEY, default=Decimal("0"))
    # The advance licence import line this line is debited to (preview 9): no
    # duty is paid on it; its quantity and CIF value come off the licence on
    # Submit (ex-bond and home consumption; into-bond only notes it).
    licence_line = models.ForeignKey(
        "AdvanceLicenceImport",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="boe_lines",
    )
    # Or the EPCG licence S.No a fixed asset line is imported against (preview
    # mockups/epcg-licence/5): no duty is paid; the duty saved (BCD, SWS, IGST)
    # goes on the licence and its export obligation on Submit.
    epcg_line = models.ForeignKey(
        "EpcgLicenceImport",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="boe_lines",
    )

    class Meta:
        ordering = ["position"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(licence_line__isnull=True) | models.Q(epcg_line__isnull=True),
                name="boe_line_one_licence",
            ),
            models.CheckConstraint(
                condition=models.Q(epcg_line__isnull=True) | models.Q(bill_line__isnull=False),
                name="boe_line_epcg_is_asset",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(receipt_line__isnull=False, bill_line__isnull=True, item__isnull=False)
                    | models.Q(receipt_line__isnull=True, bill_line__isnull=False)
                ),
                name="boe_line_receipt_or_bill",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_id or self.bill_line_id}: {self.qty}"

    @property
    def label(self) -> str:
        return self.bill_line.label if self.bill_line_id else self.item.name

    @property
    def duty(self) -> Decimal:
        return self.bcd + self.sws + self.other_duty

    @property
    def exempt(self) -> bool:
        """Under an advance or EPCG licence: no duty is paid on it."""
        return bool(self.licence_line_id or self.epcg_line_id)


class SupplierComplaint(models.Model):
    """A complaint to a supplier about a purchase bill's goods (Sidharth,
    2026-12-06, previews mockups/supplier-complaints/1-3, approved): the lines
    with the problem, mailed to the supplier, their replies, and how it was
    settled. Not an accounting entry: nothing is posted. Kept for analysis
    (Supplier Complaints report, Supplier Performance's Quality score)."""

    DRAFT, SENT, REPLIED, RESOLVED, CLOSED = "draft", "sent", "replied", "resolved", "closed"
    STATUSES = [
        (DRAFT, "Draft"),
        (SENT, "Sent"),
        (REPLIED, "Supplier Replied"),
        (RESOLVED, "Resolved"),
        (CLOSED, "Closed"),
    ]
    PRIORITIES = [("low", "Low"), ("normal", "Normal"), ("high", "High")]
    ACTIONS = [
        ("replacement", "Replacement"),
        ("debit_note", "Debit Note"),
        ("take_back", "Take Back Goods"),
        ("rate_reduction", "Rate Reduction"),
        ("explanation", "Explanation Only"),
    ]
    # Outcomes that settle it (status Resolved) and those that close it without.
    SETTLED = [
        ("replaced", "Replaced"),
        ("debit_note", "Debit Note Made"),
        ("returned", "Goods Returned"),
        ("rate_reduced", "Rate Reduced"),
    ]
    UNSETTLED = [
        ("explanation", "Explanation Accepted"),
        ("rejected", "Rejected by Supplier"),
        ("written_off", "Written Off"),
    ]
    OUTCOMES = SETTLED + UNSETTLED

    company = models.ForeignKey(
        Company, on_delete=models.PROTECT, related_name="supplier_complaints"
    )
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    supplier = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="complaints")
    invoice = models.ForeignKey(
        PurchaseInvoice, on_delete=models.PROTECT, related_name="complaints"
    )
    number = models.CharField(max_length=30, blank=True)  # given when sent
    complaint_date = models.DateField()
    # Typed, not a fixed list (Sidharth, 2026-12-06); earlier ones are offered.
    complaint_type = models.CharField(max_length=80)
    priority = models.CharField(max_length=10, choices=PRIORITIES, default="normal")
    action_wanted = models.CharField(max_length=20, choices=ACTIONS, default="replacement")
    reply_by = models.DateField(null=True, blank=True)
    description = models.TextField()
    value_affected = models.DecimalField(**MONEY, default=Decimal("0"))
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    outcome = models.CharField(max_length=20, choices=OUTCOMES, blank=True)
    amount_recovered = models.DecimalField(**MONEY, default=Decimal("0"))
    debit_note = models.ForeignKey(
        "DebitNote", null=True, blank=True, on_delete=models.PROTECT, related_name="complaints"
    )
    purchase_return = models.ForeignKey(
        "PurchaseReturn", null=True, blank=True, on_delete=models.PROTECT, related_name="complaints"
    )
    settled_note = models.CharField(max_length=200, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    sent_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # The last mailing's addresses, for the automatic reminder on the reply date.
    mailed_to = models.CharField(max_length=500, blank=True)
    mailed_cc = models.CharField(max_length=500, blank=True)
    auto_remind = models.BooleanField(default=False)
    reminded_on = models.DateField(null=True, blank=True)  # the automatic reminder went

    class Meta:
        ordering = ["-complaint_date", "-pk"]

    def __str__(self) -> str:
        return self.number or f"Draft complaint {self.pk}"


class SupplierComplaintLine(models.Model):
    """A bill line complained about: how much of it, and what was wrong."""

    complaint = models.ForeignKey(SupplierComplaint, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    invoice_line = models.ForeignKey(
        PurchaseInvoiceLine, on_delete=models.PROTECT, related_name="complaint_lines"
    )
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(
        "core.Batch", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    rate = models.DecimalField(**QTY)  # the bill's rate, before GST
    value = models.DecimalField(**MONEY)
    problem = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item_id}: {self.qty}"


class SupplierComplaintEvent(models.Model):
    """The Follow-up box: mails sent, reminders, the supplier's replies, notes.
    Never changed once made."""

    SENT, MARKED, REMINDER, REPLY, NOTE = "sent", "marked", "reminder", "reply", "note"
    KINDS = [
        (SENT, "Sent to supplier"),
        (MARKED, "Raised with supplier"),
        (REMINDER, "Reminder sent"),
        (REPLY, "Supplier replied"),
        (NOTE, "Note"),
    ]

    complaint = models.ForeignKey(
        SupplierComplaint, on_delete=models.CASCADE, related_name="events"
    )
    kind = models.CharField(max_length=10, choices=KINDS)
    # A reply through the supplier's link: what they chose.
    ANSWERS = [("accept", "We accept, will act"), ("disagree", "We disagree"),
               ("details", "Need more details")]  # fmt: skip
    answer = models.CharField(max_length=10, choices=ANSWERS, blank=True)
    day = models.DateField()
    text = models.TextField(blank=True)
    who = models.CharField(max_length=120, blank=True)  # the supplier's person, for a reply
    by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at", "pk"]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} {self.day}"


class SupplierComplaintLink(models.Model):
    """The private link mailed with a complaint (preview 2): the supplier opens
    it without signing in and replies. Only a hash of the code is kept; each
    mailing makes a new link, valid for 90 days."""

    complaint = models.ForeignKey(SupplierComplaint, on_delete=models.CASCADE, related_name="links")
    token_hash = models.CharField(max_length=64, unique=True)
    mailed_to = models.CharField(max_length=500, blank=True)
    # The address of the app the link was made on, for the automatic reminder's new link.
    site = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    opened_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self) -> str:
        return f"Link for {self.complaint}"


class AdvanceLicence(models.Model):
    """An Advance Licence (Advance Authorisation) of one company (Sidharth,
    2026-12-07, previews mockups/advance-licence/1-3). The licence lets the
    company import set quantities and CIF values free of customs duty (BCD, SWS
    and IGST) until "Import Valid Till", against a promise to export set
    quantities and FOB values by "Export Obligation Till". Bills of entry under
    it use up the imports allowed; export invoices (when Sales has them) will
    count towards the export obligation. Only an Owner adds or changes one."""

    OPEN, CLOSING_APPLIED, CLOSED, LAPSED = "open", "closing_applied", "closed", "lapsed"
    STATUSES = [
        (OPEN, "Open"),
        (CLOSING_APPLIED, "Closing Applied"),
        (CLOSED, "Closed"),
        (LAPSED, "Lapsed"),
    ]
    # "Type of Norm" on the licence (preview 8): the SION, norms fixed for this
    # case by the Norms Committee, or the exporter's own declaration.
    NORM_TYPES = [
        ("self", "No Norms / Self Declaration"),
        ("sion", "SION"),
        ("adhoc", "Ad-hoc Norms"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="advance_licences")
    number = models.CharField(max_length=10)  # the 10-digit DGFT authorisation number
    licence_date = models.DateField()
    issued_by = models.CharField(max_length=80, blank=True)  # the DGFT office
    file_no = models.CharField(max_length=60, blank=True)
    port_code = models.CharField(max_length=6)  # the port of registration
    norms = models.CharField(max_length=80, blank=True)  # the SION number, for a SION licence
    norm_type = models.CharField(max_length=5, choices=NORM_TYPES, default="self")
    amendment_no = models.CharField(max_length=10, blank=True)  # the last amendment sheet applied
    export_rate = models.DecimalField(**QTY, null=True, blank=True)  # rupees per unit of currency
    import_rate = models.DecimalField(**QTY, null=True, blank=True)
    actual_user = models.BooleanField(default=True)
    currency = models.CharField(max_length=3, default="USD")
    # As issued; extensions move them (`AdvanceLicenceExtension`).
    import_till = models.DateField()
    export_till = models.DateField()
    bond = models.CharField(max_length=120, blank=True)  # bond or bank guarantee given
    duty_saved_limit = models.DecimalField(**MONEY, null=True, blank=True)
    status = models.CharField(max_length=16, choices=STATUSES, default=OPEN)
    closing_applied_on = models.DateField(null=True, blank=True)  # the EODC application
    closing_file_no = models.CharField(max_length=60, blank=True)
    closed_on = models.DateField(null=True, blank=True)  # the EODC (closing letter)
    closing_letter_no = models.CharField(max_length=60, blank=True)
    notes = models.TextField(blank=True)
    # The smallest number of days before each end date the Owners were last told
    # (90, 30 or 7), so each reminder rings once.
    import_reminded = models.PositiveSmallIntegerField(null=True, blank=True)
    export_reminded = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["-licence_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", Lower("number"), name="advance_licence_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number


class AdvanceLicenceImport(models.Model):
    """One import item of a licence: what may come in duty free, and which of
    our items it covers."""

    licence = models.ForeignKey(AdvanceLicence, on_delete=models.CASCADE, related_name="imports")
    serial = models.PositiveSmallIntegerField()  # the S.No on the licence
    description = models.CharField(max_length=200)
    hsn = models.CharField(max_length=8, blank=True)
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    value_fc = models.DecimalField(**MONEY)  # CIF allowed in the licence currency
    value_inr = models.DecimalField(**MONEY)
    items = models.ManyToManyField(Item, related_name="+", blank=True)
    # The licence's "Duty Saved" for this line, and its norm (preview 8): the
    # export S.No it goes into, how much of it one unit of that export takes
    # (net), and the wastage % allowed on top.
    duty_saved_inr = models.DecimalField(**MONEY, null=True, blank=True)
    duty_saved_pct = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    export_serial = models.PositiveSmallIntegerField(null=True, blank=True)
    net_per_unit = models.DecimalField(**QTY, null=True, blank=True)
    wastage_pct = models.DecimalField(max_digits=7, decimal_places=3, null=True, blank=True)

    class Meta:
        ordering = ["serial", "id"]

    def __str__(self) -> str:
        return f"{self.serial} {self.description}"


class AdvanceLicenceExport(models.Model):
    """One export item of a licence: what must go out, by quantity and FOB value."""

    licence = models.ForeignKey(AdvanceLicence, on_delete=models.CASCADE, related_name="exports")
    serial = models.PositiveSmallIntegerField()
    description = models.CharField(max_length=200)
    hsn = models.CharField(max_length=8, blank=True)
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    value_fc = models.DecimalField(**MONEY)  # FOB to earn in the licence currency
    value_inr = models.DecimalField(**MONEY)
    items = models.ManyToManyField(Item, related_name="+", blank=True)

    class Meta:
        ordering = ["serial", "id"]

    def __str__(self) -> str:
        return f"{self.serial} {self.description}"


class AdvanceLicenceExtension(models.Model):
    """A DGFT letter moving "Import Valid Till" or "Export Obligation Till"."""

    IMPORT, EXPORT = "import", "export"
    WHAT = [(IMPORT, "Import Valid Till"), (EXPORT, "Export Obligation Till")]

    licence = models.ForeignKey(AdvanceLicence, on_delete=models.CASCADE, related_name="extensions")
    date = models.DateField()
    what = models.CharField(max_length=6, choices=WHAT)
    letter_no = models.CharField(max_length=60, blank=True)
    new_date = models.DateField()
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["date", "id"]

    def __str__(self) -> str:
        return f"{self.get_what_display()} to {self.new_date}"


class EpcgLicence(models.Model):
    """An EPCG licence (Export Promotion Capital Goods authorisation) of one
    company (Sidharth, 2026-12-07/08, previews mockups/epcg-licence/1-4): the
    machines on it come in free of customs duty (BCD, SWS and IGST), against a
    promise to export 6 times the duty saved within 6 years (half in years 1-4,
    "Block 1", half in years 5-6), over and above the "Annual Average" of
    exports. Only the company's own exports of the listed products count. Only
    an Owner adds or changes one."""

    OPEN, CLOSING_APPLIED, CLOSED, LAPSED = "open", "closing_applied", "closed", "lapsed"
    STATUSES = [
        (OPEN, "Open"),
        (CLOSING_APPLIED, "Closing Applied"),
        (CLOSED, "Closed"),
        (LAPSED, "Lapsed"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="epcg_licences")
    number = models.CharField(max_length=10)  # the 10-digit DGFT authorisation number
    licence_date = models.DateField()
    issued_by = models.CharField(max_length=80, blank=True)  # the DGFT office
    file_no = models.CharField(max_length=60, blank=True)
    port_code = models.CharField(max_length=6)  # the port of registration
    customs_registration = models.CharField(max_length=120, blank=True)
    notification = models.CharField(max_length=80, blank=True)  # the customs notification
    # As issued; extensions move them (`EpcgLicenceExtension`).
    import_till = models.DateField()
    obligation_years = models.PositiveSmallIntegerField(default=6)
    obligation_till = models.DateField()
    block_years = models.PositiveSmallIntegerField(default=4)  # Block 1: years 1-4
    annual_average = models.DecimalField(**MONEY, null=True, blank=True)
    currency = models.CharField(max_length=3, default="USD")
    fob_inr = models.DecimalField(**MONEY, null=True, blank=True)  # the obligation on the licence
    fob_fc = models.DecimalField(**MONEY, null=True, blank=True)
    duty_saved_limit = models.DecimalField(**MONEY, null=True, blank=True)
    bond = models.CharField(max_length=120, blank=True)
    install_at = models.CharField(max_length=300, blank=True)  # the supporting manufacturer
    status = models.CharField(max_length=16, choices=STATUSES, default=OPEN)
    block_report_on = models.DateField(null=True, blank=True)  # the online report after block 1
    closing_applied_on = models.DateField(null=True, blank=True)  # the EODC application
    closing_file_no = models.CharField(max_length=60, blank=True)
    closed_on = models.DateField(null=True, blank=True)
    closing_letter_no = models.CharField(max_length=60, blank=True)
    notes = models.TextField(blank=True)
    # The smallest number of days before each end date the Owners were last
    # told (180, 90 or 30), so each reminder rings once.
    import_reminded = models.PositiveSmallIntegerField(null=True, blank=True)
    block_reminded = models.PositiveSmallIntegerField(null=True, blank=True)
    obligation_reminded = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["-licence_date", "-id"]
        constraints = [
            models.UniqueConstraint("company", Lower("number"), name="epcg_licence_number_unique")
        ]

    def __str__(self) -> str:
        return self.number


class EpcgLicenceImport(models.Model):
    """One capital good on the licence: what may come in duty free."""

    licence = models.ForeignKey(EpcgLicence, on_delete=models.CASCADE, related_name="imports")
    serial = models.PositiveSmallIntegerField()  # the S.No on the licence
    description = models.CharField(max_length=300)
    hsn = models.CharField(max_length=8, blank=True)
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    duty_saved_inr = models.DecimalField(**MONEY, null=True, blank=True)

    class Meta:
        ordering = ["serial", "id"]

    def __str__(self) -> str:
        return f"{self.serial} {self.description}"


class EpcgLicenceProduct(models.Model):
    """One export product on the licence. Our items count by their HSN code
    (all 8 digits, as on the licence)."""

    licence = models.ForeignKey(EpcgLicence, on_delete=models.CASCADE, related_name="products")
    serial = models.PositiveSmallIntegerField()
    description = models.CharField(max_length=300)
    hsn = models.CharField(max_length=8)

    class Meta:
        ordering = ["serial", "id"]

    def __str__(self) -> str:
        return f"{self.serial} {self.description}"


class EpcgLicenceExtension(models.Model):
    """A DGFT letter moving "Import Valid Till", the end of Block 1, or the end
    of the export obligation period."""

    IMPORT, BLOCK, OBLIGATION = "import", "block", "obligation"
    WHAT = [
        (IMPORT, "Import Valid Till"),
        (BLOCK, "Block 1 Ends"),
        (OBLIGATION, "Obligation Ends"),
    ]

    licence = models.ForeignKey(EpcgLicence, on_delete=models.CASCADE, related_name="extensions")
    date = models.DateField()
    what = models.CharField(max_length=10, choices=WHAT)
    letter_no = models.CharField(max_length=60, blank=True)
    new_date = models.DateField()
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["date", "id"]

    def __str__(self) -> str:
        return f"{self.get_what_display()} to {self.new_date}"


class EpcgInstallation(models.Model):
    """The installation certificate of one machine bought under an EPCG
    licence (preview mockups/epcg-licence/5): due 6 months from its bill of
    entry (imported) or bill (Indian), unless DGFT extends it; typed on the
    licence page. One per bill of entry line or bill line."""

    boe_line = models.OneToOneField(
        BillOfEntryLine,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="epcg_installation",
    )
    bill_line = models.OneToOneField(
        PurchaseInvoiceExpenseLine,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="epcg_installation",
    )
    extended_till = models.DateField(null=True, blank=True)
    certificate_from = models.CharField(max_length=120, blank=True)  # Chartered Engineer, ...
    certificate_date = models.DateField(null=True, blank=True)
    sent_on = models.DateField(null=True, blank=True)  # sent to DGFT
    # The smallest number of days before it was due the Owners were last told
    # (30 or 7), so each reminder rings once.
    reminded = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(boe_line__isnull=False, bill_line__isnull=True)
                | models.Q(boe_line__isnull=True, bill_line__isnull=False),
                name="epcg_installation_boe_or_bill",
            )
        ]

    def __str__(self) -> str:
        return f"Installation {self.boe_line_id or self.bill_line_id}"


class Payment(models.Model):
    """Money paid to one supplier from a bank or cash ledger, set against its
    open bills (Sidharth, 2026-12-10, previews mockups/payment-voucher/1-3,
    approved). Dr the supplier, Cr the bank. What is paid over the ticked
    bills is "On Account", an advance. Many suppliers ticked on Accounts
    Payable make one payment each, never one combined voucher.

    The UTR (or cheque number) is filled in later, once the bank has paid; it
    can be set after Submit. Submit and Cancel are the Owner's."""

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

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="payments")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="payments")
    supplier = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="payments")
    paid_from = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="payments_out")
    bank_account = models.ForeignKey(
        "core.PartyBankAccount",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="payments",
    )
    number = models.CharField(max_length=30, blank=True)
    pay_date = models.DateField()
    mode = models.CharField(max_length=8, choices=MODES, default="neft")
    reference = models.CharField(max_length=40, blank=True)  # UTR or cheque number
    cheque_date = models.DateField(null=True, blank=True)
    narration = models.TextField(blank=True)
    on_account = models.DecimalField(**MONEY, default=Decimal("0"))
    # Earlier "On Account" advances used on this voucher's bills (2026-12-12,
    # preview advances-forex/1): `total` is what the bank pays, bills less this.
    advance_used = models.DecimalField(**MONEY, default=Decimal("0"))
    total = models.DecimalField(**MONEY, default=Decimal("0"))
    # A supplier with a foreign currency ledger is paid in it (2026-12-12,
    # preview advances-forex/1): each bill at its own booked rate, the bank at
    # `exchange_rate` (rupees per unit, from the bank's debit advice); the
    # difference is "Exchange Gain or Loss" (`exchange_difference`, + a loss).
    # `total` stays the rupees the bank pays, bank charges included.
    currency = models.CharField(max_length=3, default="INR")
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=9, null=True, blank=True)
    fc_on_account = models.DecimalField(**MONEY, default=Decimal("0"))
    fc_total = models.DecimalField(**MONEY, default=Decimal("0"))  # paid now, in the currency
    bank_charges = models.DecimalField(**MONEY, default=Decimal("0"))
    exchange_difference = models.DecimalField(**MONEY, default=Decimal("0"))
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
    # When the payment went into a bank upload file (buying/bank_file.py), so it
    # is not put in a second file by mistake.
    bank_file_at = models.DateTimeField(null=True, blank=True)
    bank_file_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-pay_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "number", condition=~models.Q(number=""), name="payment_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft payment {self.pk}"


class PaymentAdvanceUse(models.Model):
    """An earlier payment's "On Account" advance used on this payment's bills
    (Sidharth, 2026-12-12, preview mockups/advances-forex/1). It posts nothing:
    the advance was debited to the supplier when it was paid; this only
    settles the bills bill-wise."""

    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="advances_used")
    position = models.PositiveSmallIntegerField()
    advance = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="advance_uses")
    amount = models.DecimalField(**MONEY, validators=[MinValueValidator(Decimal("0.01"))])
    # In a foreign currency: the amount used in it; `amount` is its rupees at
    # the advance's own rate.
    fc_amount = models.DecimalField(**MONEY, null=True, blank=True)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.advance_id} used on {self.payment_id}: {self.amount}"


class PaymentLine(models.Model):
    """One bill paid, in full or in part: a purchase invoice, or an opening
    bill from the old books."""

    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    invoice = models.ForeignKey(
        PurchaseInvoice,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="payment_lines",
    )
    opening_bill = models.ForeignKey(
        "core.LedgerOpeningBill",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="payment_lines",
    )
    amount = models.DecimalField(**MONEY)
    # In a foreign currency: what is paid in it, and the bill's own booked rate
    # that gives `amount` in rupees.
    fc_amount = models.DecimalField(**MONEY, null=True, blank=True)
    rate = models.DecimalField(max_digits=18, decimal_places=9, null=True, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(invoice__isnull=False, opening_bill__isnull=True)
                | models.Q(invoice__isnull=True, opening_bill__isnull=False),
                name="payment_line_one_bill",
            )
        ]

    def __str__(self) -> str:
        return f"{self.invoice_id or self.opening_bill_id}: {self.amount}"


class PaymentOrder(models.Model):
    """Part of a payment's advance paid against one of the supplier's purchase
    orders (Sidharth, 2026-12-26, preview mockups/order-advances/1). The
    payment's `on_account` holds it with any untagged advance; the purchase
    invoice billing that order adjusts it on Submit (PurchaseInvoiceAdvance).
    Posts nothing of its own: the advance was debited to the supplier when
    paid. Can be changed after Submit (Owner, "Tag to Order") until used."""

    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="orders")
    position = models.PositiveSmallIntegerField()
    order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="advances")
    amount = models.DecimalField(**MONEY, validators=[MinValueValidator(Decimal("0.01"))])
    # A foreign currency supplier: the amount in its currency; `amount` is its
    # rupees at the payment's bank rate.
    fc_amount = models.DecimalField(**MONEY, null=True, blank=True)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.payment_id} for {self.order_id}: {self.amount}"


class PurchaseInvoiceAdvance(models.Model):
    """An advance tagged to one of the bill's purchase orders, adjusted on the
    bill (Sidharth, 2026-12-26, preview mockups/order-advances/1: all that is
    left, up to the bill, can be lowered). On a draft a row is the person's
    choice (0 = not now); a tag with no row is filled in full at Submit.
    `amount` is what it settles of the bill (rupees at the bill's rate),
    `advance_amount` what it uses of the advance (rupees at the advance's
    rate); a difference is exchange gain or loss, posted with the bill."""

    invoice = models.ForeignKey(
        PurchaseInvoice, on_delete=models.CASCADE, related_name="order_advances"
    )
    position = models.PositiveSmallIntegerField()
    advance = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="invoice_uses")
    order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(**MONEY, default=Decimal("0"))
    advance_amount = models.DecimalField(**MONEY, default=Decimal("0"))
    fc_amount = models.DecimalField(**MONEY, null=True, blank=True)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.advance_id} on {self.invoice_id}: {self.amount}"


class AdvanceReceipt(models.Model):
    """Part of a goods receipt line taken against a bill made before the goods
    came (Sidharth, 2026-12-11, preview service-po/3): its value clears "Bills
    Received but Goods not Received" and its GST moves from "Input GST on Goods
    not Received" to input GST. Kept so a cancel can put it back."""

    receipt_line = models.ForeignKey(
        GoodsReceiptLine, on_delete=models.CASCADE, related_name="advance_parts"
    )
    bill_line = models.ForeignKey(
        PurchaseInvoiceExpenseLine, on_delete=models.PROTECT, related_name="advance_parts"
    )
    qty = models.DecimalField(**QTY)
    value = models.DecimalField(**MONEY)
    cgst = models.DecimalField(**MONEY, default=Decimal("0"))
    sgst = models.DecimalField(**MONEY, default=Decimal("0"))
    igst = models.DecimalField(**MONEY, default=Decimal("0"))

    def __str__(self) -> str:
        return f"{self.receipt_line_id} <- {self.bill_line_id}: {self.qty}"


class TdsPayment(models.Model):
    """TDS paid to the government for a month (Sidharth, 2026-12-12, preview
    mockups/tds-payments/1, "ok for tds"): Dr TDS Payable per section, Cr the
    bank. The challan is made and paid on the income tax portal (e-Pay Tax);
    its BSR code, date and serial number are filled in later, typed or from
    the downloaded challans (buying/tds_payments.py). Submit and Cancel are the
    Owner's, as for payments."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="tds_payments")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="tds_payments")
    number = models.CharField(max_length=30, blank=True)
    month = models.DateField()  # the first of the month the TDS was deducted in
    pay_date = models.DateField()
    paid_from = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="tds_payments")
    interest = models.DecimalField(**MONEY, default=Decimal("0"))
    total = models.DecimalField(**MONEY, default=Decimal("0"))
    narration = models.TextField(blank=True)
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
        ordering = ["-month", "-pay_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "number", condition=~models.Q(number=""), name="tdsp_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft TDS payment {self.pk}"


class TdsPaymentLine(models.Model):
    """One section paid, with its challan (filled in once paid)."""

    payment = models.ForeignKey(TdsPayment, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    section = models.CharField(max_length=12)
    amount = models.DecimalField(**MONEY, validators=[MinValueValidator(Decimal("0.01"))])
    bsr_code = models.CharField(max_length=7, blank=True)
    challan_date = models.DateField(null=True, blank=True)
    challan_serial = models.CharField(max_length=5, blank=True)

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.section}: {self.amount}"


class TdsChallanDownload(models.Model):
    """One Challan Status Inquiry (CSI) file brought in for the company's TAN:
    downloaded through Sandbox with the OTP, or uploaded (Sidharth, 2026-12-12,
    preview mockups/tds-payments/1 part B). The file is kept as it came."""

    SANDBOX, UPLOAD = "sandbox", "upload"
    SOURCES = [(SANDBOX, "Downloaded"), (UPLOAD, "Uploaded")]

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="tds_downloads")
    source = models.CharField(max_length=8, choices=SOURCES)
    date_from = models.DateField()
    date_to = models.DateField()
    mobile = models.CharField(max_length=10, blank=True)
    text = models.TextField()
    made_at = models.DateTimeField(auto_now_add=True)
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True
    )

    class Meta:
        ordering = ["-made_at"]

    def __str__(self) -> str:
        return f"CSI {self.date_from} to {self.date_to}"


class TdsChallan(models.Model):
    """A challan the government has for the company's TAN, read from a CSI file,
    and the TDS Payment section it was matched to (its challan details filled in
    from here)."""

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="tds_challans")
    bsr_code = models.CharField(max_length=7)
    challan_date = models.DateField()
    challan_serial = models.CharField(max_length=5)
    amount = models.DecimalField(**MONEY)
    major_head = models.CharField(max_length=4, blank=True)
    minor_head = models.CharField(max_length=3, blank=True)
    line = models.ForeignKey(
        TdsPaymentLine, on_delete=models.SET_NULL, null=True, blank=True, related_name="challans"
    )
    download = models.ForeignKey(
        TdsChallanDownload, on_delete=models.SET_NULL, null=True, related_name="challans"
    )
    raw = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-challan_date", "-challan_serial"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "bsr_code", "challan_date", "challan_serial"],
                name="tds_challan_once",
            )
        ]

    def __str__(self) -> str:
        return f"{self.bsr_code} {self.challan_date:%d%m%Y} {self.challan_serial}"


class TracesLogin(models.Model):
    """That the company's TRACES login is saved with Sandbox, which keeps the
    password (MyERP never stores it) and signs in to TRACES for the certificate
    jobs (Sidharth, 2026-12-12, preview mockups/tds-payments/1 part C)."""

    company = models.OneToOneField(Company, on_delete=models.CASCADE, related_name="traces_login")
    tan = models.CharField(max_length=10)
    saved_at = models.DateTimeField(auto_now=True)
    saved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True
    )

    def __str__(self) -> str:
        return f"TRACES login {self.tan}"


class CertificateJob(models.Model):
    """One request to TRACES (through Sandbox) for a quarter's Form 131
    certificates. Waits while TRACES makes them; checked every hour."""

    WAITING = ("created", "queued", "in_progress")
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="certificate_jobs")
    quarter_start = models.DateField()
    job_id = models.CharField(max_length=60)
    status = models.CharField(max_length=20, default="created")
    message = models.CharField(max_length=300, blank=True)
    made_at = models.DateTimeField(auto_now_add=True)
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True
    )
    checked_at = models.DateTimeField(null=True, blank=True)
    taken_in = models.BooleanField(default=False)

    class Meta:
        ordering = ["-made_at"]

    def __str__(self) -> str:
        return f"Form 131 {self.quarter_start:%m-%Y} {self.status}"


class Form131(models.Model):
    """One supplier's Form 131 (earlier Form 16A) for a quarter, as TRACES made
    it, and when it was emailed to the supplier."""

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="form131s")
    quarter_start = models.DateField()
    pan = models.CharField(max_length=10)
    supplier = models.ForeignKey(
        Ledger, on_delete=models.SET_NULL, null=True, blank=True, related_name="form131s"
    )
    job = models.ForeignKey(CertificateJob, on_delete=models.SET_NULL, null=True, related_name="+")
    file_name = models.CharField(max_length=120)
    pdf = models.BinaryField()
    amount = models.DecimalField(**MONEY, null=True, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    mailed_at = models.DateTimeField(null=True, blank=True)
    mailed_to = models.CharField(max_length=300, blank=True)
    mailed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, related_name="+", null=True
    )

    class Meta:
        ordering = ["quarter_start", "pan"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "quarter_start", "pan"], name="form131_once_a_quarter"
            )
        ]

    def __str__(self) -> str:
        return f"Form 131 {self.pan} {self.quarter_start:%m-%Y}"


class QualityCheckFields(models.Model):
    """A check copied from a Quality Check List (core.QualityCheck) onto an
    entry, so a later change of the list leaves the entry as it was, and its
    answer."""

    position = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=10)
    description = models.CharField(max_length=200, blank=True)
    min_value = models.DecimalField(**QTY, null=True, blank=True)
    max_value = models.DecimalField(**QTY, null=True, blank=True)
    unit = models.CharField(max_length=20, blank=True)
    choices = models.CharField(max_length=300, blank=True)
    must_pass = models.BooleanField(default=False)
    photo = models.BooleanField(default=False)
    # The answer: Pass / Fail, a reading, a choice; `passed` is worked out on save.
    passed = models.BooleanField(null=True, blank=True)
    reading = models.DecimalField(**QTY, null=True, blank=True)
    answer = models.CharField(max_length=100, blank=True)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        abstract = True
        ordering = ["position"]

    def __str__(self) -> str:
        return self.name


class GoodsReceiptCheck(QualityCheckFields):
    """One of the company's "Receipt Checks" (Admin > Quality Settings), answered
    on a goods receipt while unloading (Sidharth, 2026-12-12, mockups/quality-
    receiving/2): vehicle clean, seal intact, no pests, cartons dry."""

    receipt = models.ForeignKey(
        GoodsReceipt, on_delete=models.CASCADE, related_name="receipt_checks"
    )

    class Meta(QualityCheckFields.Meta):
        pass


class QualityInspection(models.Model):
    """Entry > Quality > Quality Inspection (Sidharth, 2026-12-12, mockups/
    quality-receiving/3): the checks on one batch received on a goods receipt,
    for an item ticked "Quality check on receipt". Made as a draft when the
    receipt is submitted; its checks are copied from the item's list (else its
    group's) and the supplier's extra checks. Submit passes the batch (Released)
    or rejects it (Rejected). Moves no stock and posts nothing."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]
    PASS, SOME, REJECT = "pass", "some", "reject"
    RESULTS = [
        (PASS, "Pass Whole Batch"),
        (SOME, "Pass, Reject Some Bags"),
        (REJECT, "Reject Whole Batch"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    number = models.CharField(max_length=30, blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.PROTECT, related_name="inspections")
    receipt_line = models.ForeignKey(
        GoodsReceiptLine, on_delete=models.PROTECT, related_name="inspections"
    )
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    # None for an item that keeps no batches: the result is recorded, nothing is held.
    batch = models.ForeignKey(
        "core.Batch", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    supplier = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="+")
    # In the item's stock unit, and the packages it came in.
    qty = models.DecimalField(**QTY, default=Decimal("0"))
    package_count = models.PositiveIntegerField(default=0)
    # The packages picked to open (core.Package ids).
    sample = models.JSONField(default=list, blank=True)
    check_list_name = models.CharField(max_length=210, blank=True)
    # Who may submit (the list's "Checked By (Role)"); empty: anyone with Quality rights.
    checked_by_role = models.ForeignKey(
        "accounts.Role", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    inspection_date = models.DateField()
    result = models.CharField(max_length=8, choices=RESULTS, blank=True)
    remarks = models.CharField(max_length=300, blank=True)
    # "Pass, Reject Some Bags": the bags rejected (core.Package ids), held on Submit.
    rejected = models.JSONField(default=list, blank=True)
    # An Owner released it though a "must pass" check failed, and why.
    released_anyway = models.BooleanField(default=False)
    anyway_reason = models.CharField(max_length=200, blank=True)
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
        ordering = ["-inspection_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "number", condition=~models.Q(number=""), name="qi_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft quality inspection {self.pk}"


class QualityInspectionCheck(QualityCheckFields):
    """One check of an inspection. A check made on each package opened keeps one
    reading or Pass / Fail per package in `readings` ({package id: value})."""

    inspection = models.ForeignKey(
        QualityInspection, on_delete=models.CASCADE, related_name="checks"
    )
    # Where it came from: the item's (or group's) list, or the supplier's extras.
    source = models.CharField(max_length=110, blank=True)
    each_package = models.BooleanField(default=False)
    readings = models.JSONField(default=dict, blank=True)

    class Meta(QualityCheckFields.Meta):
        pass


class TransactionCertificate(models.Model):
    """A Transaction Certificate (TC) for certified goods we bought (Sidharth,
    2026-12-24, previews mockups/transaction-certificates/1-2, approved "Seems
    ok"): the seller's certification body issues it after the sale, under one
    standard (NPOP / EU / NOP Organic), with its own number and date. One
    certificate can cover many of the supplier's bills and many batches; each
    covered batch line says how much of it the certificate names. Not an
    accounting entry: nothing is posted, so it can be added or corrected at any
    time. Shown on the batch's page and its trace."""

    company = models.ForeignKey(
        Company, on_delete=models.PROTECT, related_name="transaction_certificates"
    )
    supplier = models.ForeignKey(
        Ledger, on_delete=models.PROTECT, related_name="transaction_certificates"
    )
    number = models.CharField(max_length=60)
    tc_date = models.DateField()
    standard = models.ForeignKey(
        "core.Certification", on_delete=models.PROTECT, related_name="transaction_certificates"
    )
    # One supplier may use several bodies (Sidharth, 2026-12-24): picked each time.
    body = models.ForeignKey(
        "core.CertificationBody",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="transaction_certificates",
    )
    invoices = models.ManyToManyField(
        PurchaseInvoice, related_name="transaction_certificates", blank=True
    )
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-tc_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "supplier", Lower("number"), name="tc_number_unique_per_supplier"
            )
        ]

    def __str__(self) -> str:
        return self.number


class TransactionCertificateLine(models.Model):
    """A batch (or, for an item without batches, a bill line) the certificate
    covers, and how much of it the certificate names: never more than billed."""

    certificate = models.ForeignKey(
        TransactionCertificate, on_delete=models.CASCADE, related_name="lines"
    )
    position = models.PositiveSmallIntegerField()
    invoice_line = models.ForeignKey(
        PurchaseInvoiceLine, on_delete=models.PROTECT, related_name="certificate_lines"
    )
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(
        "core.Batch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="certificate_lines",
    )
    billed_qty = models.DecimalField(**QTY)
    qty = models.DecimalField(**QTY, validators=[MinValueValidator(Decimal("0.000001"))])

    class Meta:
        ordering = ["position"]

    def __str__(self) -> str:
        return f"{self.item_id}: {self.qty}"
