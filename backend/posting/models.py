"""The two ledgers every balance comes from (design rule 1): GL entries and
stock moves. Rows are written only by `posting.service` and never changed
or deleted (rule 2); a cancel writes the exact reversal. The database
refuses updates and deletes, and refuses a voucher whose GL rows do not
balance (migration 0001)."""

from decimal import Decimal

from django.db import models
from django.db.models import Q


class VoucherRef(models.Model):
    """Which document a row came from. `voucher_type` is a short code such as
    "goods_receipt"; `voucher_id` that document's id; `voucher_no` its number
    as printed."""

    voucher_type = models.CharField(max_length=30)
    voucher_id = models.PositiveBigIntegerField()
    voucher_no = models.CharField(max_length=40)
    # A row written by cancelling the voucher: the exact reverse of an original row.
    is_reversal = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        abstract = True


class GLEntry(VoucherRef):
    """One line of a voucher in the general ledger: a debit or a credit to one
    ledger, in rupees."""

    company = models.ForeignKey("core.Company", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("core.Branch", on_delete=models.PROTECT, related_name="+")
    date = models.DateField()
    ledger = models.ForeignKey("core.Ledger", on_delete=models.PROTECT, related_name="gl_entries")
    debit = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    credit = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    remarks = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["date", "id"]
        verbose_name = "GL entry"
        verbose_name_plural = "GL entries"
        indexes = [
            models.Index(fields=["company", "ledger", "date"]),
            models.Index(fields=["voucher_type", "voucher_id"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(Q(debit__gt=0) & Q(credit=0)) | (Q(credit__gt=0) & Q(debit=0)),
                name="gl_entry_one_side",
            ),
        ]

    def __str__(self) -> str:
        side = f"Dr {self.debit}" if self.debit else f"Cr {self.credit}"
        return f"{self.voucher_no}: {self.ledger_id} {side}"


class StockMove(VoucherRef):
    """One movement of an item into (+qty) or out of (-qty) a place in a
    warehouse (a bin or an area of a branch), with its batch. `value` is the
    signed rupee value it moved at: the given rate for a receipt, the FIFO cost
    of the lots used for an issue. A move that is not valued (goods a customer
    owns) has value 0 and touches no lot and no GL."""

    company = models.ForeignKey("core.Company", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("core.Branch", on_delete=models.PROTECT, related_name="+")
    location = models.ForeignKey(
        "core.WarehouseLocation", on_delete=models.PROTECT, related_name="stock_moves"
    )
    item = models.ForeignKey("core.Item", on_delete=models.PROTECT, related_name="stock_moves")
    batch = models.ForeignKey(
        "core.Batch", null=True, blank=True, on_delete=models.PROTECT, related_name="stock_moves"
    )
    date = models.DateField()
    qty = models.DecimalField(max_digits=18, decimal_places=6)
    rate = models.DecimalField(max_digits=18, decimal_places=6, default=Decimal("0"))
    value = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    valued = models.BooleanField(default=True)
    # Whose goods these are when they are not ours: a customer's own goods taken
    # in by a Stock Receipt (quantity only, never valued). Kept apart per owner.
    owner = models.ForeignKey(
        "core.Party", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["date", "id"]
        indexes = [
            models.Index(fields=["company", "item", "branch", "date"]),
            models.Index(fields=["item", "location", "batch"]),
            models.Index(fields=["voucher_type", "voucher_id"]),
        ]
        constraints = [
            models.CheckConstraint(condition=~Q(qty=0), name="stock_move_not_zero"),
        ]

    def __str__(self) -> str:
        return f"{self.voucher_no}: {self.item_id} {self.qty}"


class StockLot(models.Model):
    """A FIFO lot (decision 0002): what one valued receipt brought into a
    branch, and how much of it is left. Issues use the oldest lots first. This
    is working state kept beside the ledger, so it does change."""

    company = models.ForeignKey("core.Company", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("core.Branch", on_delete=models.PROTECT, related_name="+")
    item = models.ForeignKey("core.Item", on_delete=models.PROTECT, related_name="+")
    date = models.DateField()
    rate = models.DecimalField(max_digits=18, decimal_places=6)
    qty_in = models.DecimalField(max_digits=18, decimal_places=6)
    value_in = models.DecimalField(max_digits=18, decimal_places=2)
    qty_left = models.DecimalField(max_digits=18, decimal_places=6)
    value_left = models.DecimalField(max_digits=18, decimal_places=2)
    move = models.OneToOneField(StockMove, on_delete=models.PROTECT, related_name="lot")

    class Meta:
        ordering = ["date", "id"]
        indexes = [models.Index(fields=["item", "branch", "date"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(qty_left__gte=0) & Q(qty_left__lte=models.F("qty_in")),
                name="stock_lot_left_in_range",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.item_id} {self.date}: {self.qty_left} of {self.qty_in} @ {self.rate}"


class StockLotUse(models.Model):
    """How much of a lot an issue used, so a cancel can put it back."""

    move = models.ForeignKey(StockMove, on_delete=models.PROTECT, related_name="lot_uses")
    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, related_name="uses")
    qty = models.DecimalField(max_digits=18, decimal_places=6)
    value = models.DecimalField(max_digits=18, decimal_places=2)

    def __str__(self) -> str:
        return f"{self.qty} of lot {self.lot_id}"


class StockRevaluation(VoucherRef):
    """A change in the value of stock already received, with no change in its
    quantity: the supplier billed a different rate than the goods receipt
    took (rule 11). It changes the lot's value left, so later issues cost the
    corrected rate. `qty_left` is the lot's quantity when it was written; a
    cancel is refused once the lot has been issued since."""

    company = models.ForeignKey("core.Company", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("core.Branch", on_delete=models.PROTECT, related_name="+")
    item = models.ForeignKey("core.Item", on_delete=models.PROTECT, related_name="+")
    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, related_name="revaluations")
    date = models.DateField()
    value = models.DecimalField(max_digits=18, decimal_places=2)
    qty_left = models.DecimalField(max_digits=18, decimal_places=6)

    class Meta:
        ordering = ["date", "id"]
        indexes = [models.Index(fields=["voucher_type", "voucher_id"])]
        constraints = [
            models.CheckConstraint(condition=~Q(value=0), name="stock_revaluation_not_zero"),
        ]

    def __str__(self) -> str:
        return f"{self.voucher_no}: lot {self.lot_id} {self.value}"


class StockRecost(models.Model):
    """A later issue costed again (Sidharth, 2026-12-11, preview
    mockups/cost-follows-goods/2): a valued receipt was entered with a date
    before an issue of the same item and branch that, oldest first, should
    have taken it. The issue's lots are changed (StockRecostSwap) and the
    difference in its cost is posted as voucher "stock_recost", dated the
    issue's own date, to the ledger that booked the issue."""

    company = models.ForeignKey("core.Company", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("core.Branch", on_delete=models.PROTECT, related_name="+")
    number = models.CharField(max_length=40)
    date = models.DateField()
    item = models.ForeignKey("core.Item", on_delete=models.PROTECT, related_name="+")
    # The late receipt that caused it.
    cause_type = models.CharField(max_length=30)
    cause_id = models.PositiveBigIntegerField()
    cause_no = models.CharField(max_length=40)
    # The issue costed again.
    issue = models.ForeignKey(StockMove, on_delete=models.PROTECT, related_name="recosts")
    cost_was = models.DecimalField(max_digits=18, decimal_places=2)
    cost_now = models.DecimalField(max_digits=18, decimal_places=2)
    booked_to = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["date", "id"]
        indexes = [models.Index(fields=["cause_type", "cause_id"])]

    def __str__(self) -> str:
        return f"{self.number}: {self.issue_id} {self.cost_was} → {self.cost_now}"


class StockRecostSwap(models.Model):
    """Part of an issue moved from a newer lot (given back) to an older one
    (taken instead), so a cancel can put it back."""

    recost = models.ForeignKey(StockRecost, on_delete=models.PROTECT, related_name="swaps")
    from_lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, related_name="+")
    to_lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(max_digits=18, decimal_places=6)
    value_back = models.DecimalField(max_digits=18, decimal_places=2)
    value_taken = models.DecimalField(max_digits=18, decimal_places=2)

    def __str__(self) -> str:
        return f"{self.qty} from lot {self.from_lot_id} to lot {self.to_lot_id}"


class CostFollow(models.Model):
    """Where part of a change in a receipt's value went (Sidharth, 2026-12-11,
    preview mockups/cost-follows-goods/1): stock still held (`lot`, in any bin
    or branch) or an issue that used the goods (`move`), and the ledger it was
    booked to. Written by the document that changed the value (a bill at
    another rate, customs duty, a supplementary bill, a debit note), for its
    "Where The Extra Cost Went" box and to take it back on a cancel."""

    voucher_type = models.CharField(max_length=30)
    voucher_id = models.PositiveBigIntegerField()
    lot = models.ForeignKey(
        StockLot, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    move = models.ForeignKey(
        StockMove, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    ledger = models.ForeignKey("core.Ledger", on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(max_digits=18, decimal_places=6)
    value = models.DecimalField(max_digits=18, decimal_places=2)

    class Meta:
        indexes = [models.Index(fields=["voucher_type", "voucher_id"])]

    def __str__(self) -> str:
        return f"{self.voucher_type} {self.voucher_id}: {self.value} to {self.ledger_id}"


# Accounts vouchers that move money between ledgers only -------------------------------------


class ContraEntry(models.Model):
    """Money moved between our own bank and cash ledgers (Sidharth, 2026-12-25,
    previews mockups/accounts-layout/6 and 8, approved): cash put into the bank,
    cash drawn out, one bank account to another. Dr "To", Cr "From". No party,
    no GST, no stock. Submit and Cancel are the Owner's; a submitted entry is
    cancelled, never changed."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]
    MODES = [
        ("deposit", "Cash Deposit"),
        ("withdrawal", "Cash Withdrawal"),
        ("transfer", "Bank Transfer"),
        ("cheque", "Cheque"),
    ]

    company = models.ForeignKey("core.Company", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("core.Branch", on_delete=models.PROTECT, related_name="+")
    number = models.CharField(max_length=30, blank=True)
    entry_date = models.DateField()
    mode = models.CharField(max_length=10, choices=MODES, default="deposit")
    from_ledger = models.ForeignKey("core.Ledger", on_delete=models.PROTECT, related_name="+")
    to_ledger = models.ForeignKey("core.Ledger", on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    reference = models.CharField(max_length=40, blank=True)  # slip, UTR or cheque number
    narration = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    cancel_reason = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        "accounts.User", null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-entry_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "number", condition=~Q(number=""), name="contra_number_unique"
            ),
            models.CheckConstraint(condition=Q(amount__gt=0), name="contra_amount_positive"),
        ]

    def __str__(self) -> str:
        return self.number or f"Draft contra {self.pk}"


class JournalEntry(models.Model):
    """An adjustment between ledgers (Sidharth, 2026-12-25, previews
    mockups/accounts-layout/5 and 7, approved): lines of one ledger each with a
    Dr or a Cr, the two sides equal. A customer or supplier line may be set
    against one of its open bills ("Against"), else it is "On Account". Bank and
    cash ledgers are not offered (Payment, Receipt, Contra), nor stock ledgers
    (only stock entries move stock). Submit and Cancel are the Owner's; a
    submitted entry is cancelled, never changed."""

    DRAFT, SUBMITTED, CANCELLED = "draft", "submitted", "cancelled"
    STATUSES = [(DRAFT, "Draft"), (SUBMITTED, "Submitted"), (CANCELLED, "Cancelled")]

    company = models.ForeignKey("core.Company", on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey("core.Branch", on_delete=models.PROTECT, related_name="+")
    number = models.CharField(max_length=30, blank=True)
    entry_date = models.DateField()
    reference = models.CharField(max_length=60, blank=True)
    narration = models.TextField(blank=True)
    total = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    cancel_reason = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        "accounts.User", null=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-entry_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                "company", "number", condition=~Q(number=""), name="journal_number_unique"
            )
        ]

    def __str__(self) -> str:
        return self.number or f"Draft journal {self.pk}"


class JournalLine(models.Model):
    """One line of a journal entry: a ledger, a Dr or a Cr (never both), a note,
    and for a customer or supplier ledger the bill it settles (one of a purchase
    invoice, a sales invoice or an opening bill), else On Account."""

    entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveIntegerField(default=0)
    ledger = models.ForeignKey("core.Ledger", on_delete=models.PROTECT, related_name="+")
    debit = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    credit = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0"))
    note = models.CharField(max_length=200, blank=True)
    purchase_invoice = models.ForeignKey(
        "buying.PurchaseInvoice",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="journal_lines",
    )
    sales_invoice = models.ForeignKey(
        "selling.SalesInvoice",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="journal_lines",
    )
    opening_bill = models.ForeignKey(
        "core.LedgerOpeningBill",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="journal_lines",
    )

    class Meta:
        ordering = ["position", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(debit__gt=0, credit=0) | Q(debit=0, credit__gt=0)),
                name="journal_line_one_side",
            )
        ]

    def __str__(self) -> str:
        return f"{self.ledger_id} Dr {self.debit} Cr {self.credit}"
