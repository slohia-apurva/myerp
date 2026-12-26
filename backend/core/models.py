import re
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.functions import Lower

from core import india, modules

# A bank's SWIFT (BIC) code: 8 or 11 characters.
SWIFT_RE = r"[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?"


class Currency(models.Model):
    """A currency the tenant deals in, e.g. USD. INR is the base currency of
    every company; others are used only when a company turns on multiple
    currencies."""

    code = models.CharField(max_length=3, unique=True)
    name = models.CharField(max_length=60)
    symbol = models.CharField(max_length=5, blank=True)

    class Meta:
        ordering = ["code"]
        verbose_name_plural = "currencies"

    def __str__(self) -> str:
        return self.code


class Company(models.Model):
    """A legal entity inside a tenant, e.g. Apurvam Organics LLP.

    Each company keeps its own books, numbering and GST registration. Create
    companies with `core.companies.create_company`, which also adds the head
    office branch and the standard ledger groups.
    """

    PROPRIETORSHIP, PARTNERSHIP, LLP = "proprietorship", "partnership", "llp"
    PRIVATE, PUBLIC, OPC = "private_limited", "public_limited", "opc"
    ENTITY_TYPES = [
        (PROPRIETORSHIP, "Proprietorship"),
        (PARTNERSHIP, "Partnership firm"),
        (LLP, "LLP"),
        (PRIVATE, "Private limited company"),
        (PUBLIC, "Public limited company"),
        (OPC, "One person company"),
    ]
    REGISTERED_WITH_MCA = (LLP, PRIVATE, PUBLIC, OPC)

    name = models.CharField(max_length=200)
    entity_type = models.CharField(max_length=20, choices=ENTITY_TYPES, blank=True)
    # CIN for companies, LLPIN for LLPs (both from the MCA).
    cin = models.CharField(max_length=21, blank=True)
    incorporation_date = models.DateField(null=True, blank=True)
    tan = models.CharField(max_length=10, blank=True, validators=[india.validate_tan])
    # Short code used in document numbers, e.g. AOL/PO/2026-27/0001.
    abbr = models.CharField(max_length=10, unique=True)
    gstin = models.CharField(max_length=15, blank=True, validators=[india.validate_gstin])
    pan = models.CharField(max_length=10, blank=True, validators=[india.validate_pan])
    state_code = models.CharField(max_length=2, validators=[india.validate_state_code])
    address = models.TextField(blank=True)
    pincode = models.CharField(max_length=6, blank=True)
    city = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=20, blank=True, validators=[india.validate_phone])
    email = models.EmailField(blank=True)
    contact_person = models.CharField(max_length=100, blank=True)
    # Indian companies close their books on 31 March, so the year starts in April.
    fiscal_year_start_month = models.PositiveSmallIntegerField(
        default=4, validators=[MinValueValidator(1), MaxValueValidator(12)]
    )
    base_currency = models.CharField(max_length=3, default="INR", editable=False)
    # Exports, imports, EEFC accounts: ledgers and bills in other currencies.
    multi_currency = models.BooleanField(default=False)
    # Module codes this company uses (core.modules); Accounts is always on.
    modules = models.JSONField(default=modules.all_modules)
    # "Books beginning from": opening balances are as at the start of this day.
    books_start = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)
    # The terms and conditions a new purchase order (or, later, sales document)
    # starts with when its party has no set of its own.
    purchase_terms = models.ForeignKey(
        "TermsSet", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    sales_terms = models.ForeignKey(
        "TermsSet", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # A small Lord Ganesha image at the top centre of the first page of every printout
    # (core/print_mark.py). The company may upload its own image instead.
    print_ganesha = models.BooleanField("print Lord Ganesha image", default=False)
    print_image = models.BinaryField(null=True, blank=True, editable=False)
    print_image_type = models.CharField(max_length=20, blank=True, editable=False)
    # Payment details printed on sales orders (Sidharth, 2026-11-25): one of the
    # company's bank ledgers (bank name, account number, IFSC), and a UPI ID for
    # the "Scan to pay" QR code (core/payment.py).
    payment_ledger = models.ForeignKey(
        "Ledger", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    upi_id = models.CharField("UPI ID", max_length=100, blank=True)
    # Exports (Sidharth, 2026-12-17, mockups/export-docs/1): the company claims RoDTEP
    # on its exports; the export invoice's declaration and the customs agent's
    # Shipping Instructions say so.
    claim_rodtep = models.BooleanField("claim RoDTEP on exports", default=False)
    # The checks before any production starts (Sidharth, 2026-12-12, preview 10c): one per line,
    # copied onto each Manufacturing Order with the BOM version's own Cleaning Notes.
    cleaning_checklist = models.TextField("pre-production cleaning", blank=True)
    # Entry types (core.attachments.LABELS) that cannot be submitted without at
    # least one attachment, e.g. ["goods_receipt", "purchase_invoice"].
    attachments_required = models.JSONField("attachment needed to submit", default=list, blank=True)
    # Daily Stock Check (Sidharth, 2026-11-21): every morning at this hour (India
    # time) each stock branch is checked and draft purchase orders are made for
    # what runs short (buying/planning.py, `manage.py run_scheduled`).
    daily_stock_check = models.BooleanField(default=False)
    # Admin > Quality Settings (Sidharth, 2026-12-12, mockups/quality-receiving/1):
    # the checks the store keeper answers on every goods receipt of this company
    # (vehicle, seal, pests, wet cartons). Empty: none.
    receipt_check_list = models.ForeignKey(
        "QualityCheckList", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    daily_stock_check_hour = models.PositiveSmallIntegerField(default=7)
    # TDS on purchase of goods (194Q): for a buyer whose turnover last year was
    # above the limit (Rs 10 crore). Bills then deduct it on goods.
    deduct_194q = models.BooleanField("deduct TDS on purchase of goods (194Q)", default=False)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "companies"
        # No duplicates (core/duplicates.py): names ignore capitals; GSTIN
        # and PAN, when given, belong to one company only.
        constraints = [
            models.UniqueConstraint(Lower("name"), name="company_name_unique"),
            models.UniqueConstraint(
                "gstin", condition=~models.Q(gstin=""), name="company_gstin_unique"
            ),
            models.UniqueConstraint("pan", condition=~models.Q(pan=""), name="company_pan_unique"),
        ]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        if not self.abbr:
            self.abbr = _free_abbr(self.name, exclude=self.pk)
        if self.books_start is None:
            self.books_start = fiscal_year_start(date.today(), self.fiscal_year_start_month)
        super().save(*args, **kwargs)

    def clean(self):
        self.gstin = self.gstin.strip().upper()
        self.pan = self.pan.strip().upper()
        self.abbr = self.abbr.strip().upper()
        for field in ("cin", "tan"):
            setattr(self, field, getattr(self, field).strip().upper())
        if self.cin:
            if self.entity_type == self.LLP:
                check = india.validate_llpin
            elif self.entity_type in self.REGISTERED_WITH_MCA:
                check = india.validate_cin
            else:
                raise ValidationError(
                    {"cin": "Only companies and LLPs have a CIN or LLPIN; pick the type first."}
                )
            try:
                check(self.cin)
            except ValidationError as exc:
                raise ValidationError({"cin": exc.messages}) from exc
        if self.gstin:
            if not self.pan:
                self.pan = self.gstin[2:12]
            elif self.gstin[2:12] != self.pan:
                raise ValidationError({"pan": "The PAN must match the one inside the GSTIN."})
            if self.state_code and self.gstin[:2] != self.state_code:
                raise ValidationError({"gstin": "This GSTIN belongs to a different state."})
        if self.abbr and not re.fullmatch(r"[A-Z0-9]{2,10}", self.abbr):
            raise ValidationError({"abbr": "Use 2 to 10 letters or digits, e.g. AOL."})
        if self.pincode and not re.fullmatch(r"[1-9][0-9]{5}", self.pincode):
            raise ValidationError({"pincode": "A PIN code is 6 digits."})


class FiscalYear(models.Model):
    """A company's financial year, in whole months, split into monthly periods
    that can be locked (spec 01, "Fiscal year / period"). Years of one company
    never overlap. Never deleted, only made inactive."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="fiscal_years")
    name = models.CharField(max_length=20)  # e.g. 2026-27
    start_date = models.DateField()
    end_date = models.DateField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["company", "start_date"]
        constraints = [
            models.UniqueConstraint(Lower("name"), "company", name="fiscal_year_name_unique"),
            models.UniqueConstraint(fields=["company", "start_date"], name="fiscal_year_start"),
        ]

    def __str__(self) -> str:
        return self.name


class FiscalPeriod(models.Model):
    """One month of a fiscal year. While locked, nothing posts into it."""

    year = models.ForeignKey(FiscalYear, on_delete=models.CASCADE, related_name="periods")
    start_date = models.DateField()
    end_date = models.DateField()
    is_locked = models.BooleanField(default=False)

    class Meta:
        ordering = ["start_date"]
        constraints = [models.UniqueConstraint(fields=["year", "start_date"], name="period_start")]

    def __str__(self) -> str:
        return f"{self.start_date:%b %Y}"


def fiscal_year_start(day: date, start_month: int) -> date:
    """First day of the financial year that `day` falls in."""
    year = day.year if day.month >= start_month else day.year - 1
    return date(year, start_month, 1)


def _free_abbr(name: str, exclude=None) -> str:
    """Initials of the name (Apurvam Organics LLP -> AOL), made unique."""
    words = re.findall(r"[A-Za-z0-9]+", name)
    base = "".join(w[0] for w in words).upper()[:8] or "CO"
    if len(base) < 2:
        base = (words[0][:3] if words else "CO").upper()
    taken = set(Company.objects.exclude(pk=exclude).values_list("abbr", flat=True))
    abbr, n = base, 2
    while abbr in taken:
        abbr, n = f"{base}{n}", n + 1
    return abbr


class Branch(models.Model):
    """A place a company does business from: head office, factory, depot,
    shop. Every voucher, GL row and stock row will carry a branch (rule 19).

    A branch in another state has its own GSTIN under the company's PAN.
    """

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="branches")
    name = models.CharField(max_length=100)
    state_code = models.CharField(max_length=2, validators=[india.validate_state_code])
    gstin = models.CharField(max_length=15, blank=True, validators=[india.validate_gstin])
    address = models.TextField(blank=True)
    pincode = models.CharField(max_length=6, blank=True)
    city = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=20, blank=True, validators=[india.validate_phone])
    email = models.EmailField(blank=True)
    contact_person = models.CharField(max_length=100, blank=True)
    is_head_office = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    # The address picked first on documents; each can be changed per document.
    default_billing = models.BooleanField(default=False)
    default_ship_to = models.BooleanField(default=False)
    default_ship_from = models.BooleanField(default=False)
    # Every branch holds stock (it is a warehouse, with racks, bins and areas) unless ticked
    # "No stock". A stock-holding branch always has a default store (WarehouseLocation.is_default).
    no_stock = models.BooleanField(default=False)

    class Meta:
        ordering = ["-is_head_office", "name"]
        verbose_name_plural = "branches"
        constraints = [
            *(
                models.UniqueConstraint(
                    fields=["company"],
                    condition=models.Q(**{flag: True}),
                    name=f"one_{flag}_per_company",
                )
                for flag in ("default_billing", "default_ship_to", "default_ship_from")
            ),
            models.UniqueConstraint(
                "company", Lower("name"), name="branch_name_unique_per_company"
            ),
            models.UniqueConstraint(
                fields=["company"],
                condition=models.Q(is_head_office=True),
                name="one_head_office_per_company",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self):
        self.gstin = self.gstin.strip().upper()
        if self.gstin:
            if self.state_code and self.gstin[:2] != self.state_code:
                raise ValidationError({"gstin": "This GSTIN belongs to a different state."})
            if self.company.pan and self.gstin[2:12] != self.company.pan:
                raise ValidationError({"gstin": "A branch GSTIN must be under the company's PAN."})
        if self.pincode and not re.fullmatch(r"[1-9][0-9]{5}", self.pincode):
            raise ValidationError({"pincode": "A PIN code is 6 digits."})
        if self.is_head_office and not self.is_active:
            raise ValidationError({"is_active": "The head office cannot be deactivated."})
        if not self.is_active and (
            self.default_billing or self.default_ship_to or self.default_ship_from
        ):
            raise ValidationError(
                {"is_active": "Move this branch's default addresses before closing it."}
            )


class WarehouseLocation(models.Model):
    """A place inside a warehouse branch. An area is a named zone of the
    warehouse (finished goods, receiving, despatch...) that stock can sit in;
    a rack stands in an area or straight in the warehouse and holds bins; a
    bin is a physical storage location on a rack (Sidharth, 2026-11-19: "the
    Finished Goods area in Sankrail-2 will have 5 racks with bins under
    them"). Stock entries point at a bin or an area."""

    RACK, BIN, AREA = "rack", "bin", "area"
    KINDS = [(RACK, "Rack"), (BIN, "Bin"), (AREA, "Area")]
    PURPOSES = [
        ("receiving", "Receiving"),
        ("storage", "Storage"),
        ("production", "Production"),
        ("quality", "Quality check"),
        ("quarantine", "Quarantine"),
        ("packing", "Packing"),
        ("despatch", "Despatch"),
        ("other", "Other"),
        # Made by the system for each branch goods are sent to by stock
        # transfer (stock.transfers): never picked, never typed.
        ("transit", "In transit"),
        # Made by the system for each branch whose imports go into a customs
        # bonded warehouse (buying.bills_of_entry): goods there are ours but
        # cannot be used until an ex-bond bill of entry clears them.
        ("bonded", "In customs bond"),
    ]

    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="locations")
    kind = models.CharField(max_length=4, choices=KINDS)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )  # a bin's rack, or the area a rack stands in
    name = models.CharField(max_length=60)
    purpose = models.CharField(max_length=12, choices=PURPOSES, blank=True)  # areas only
    notes = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)
    # The branch's default store: the area stock goes to when no other place is chosen.
    is_default = models.BooleanField(default=False)

    class Meta:
        ordering = ["branch_id", "kind", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["branch"],
                condition=models.Q(is_default=True),
                name="one_default_store_per_branch",
            ),
            models.UniqueConstraint(
                "branch",
                "kind",
                Lower("name"),
                condition=models.Q(kind__in=["rack", "area"]),
                name="location_name_unique_in_branch",
            ),
            models.UniqueConstraint(
                "parent",
                Lower("name"),
                condition=models.Q(kind="bin"),
                name="bin_name_unique_in_rack",
            ),
        ]

    def __str__(self) -> str:
        """The bin or area alone, as it reads on every screen and print (Sidharth,
        2026-11-18: "only the bin number")."""
        return self.name


class SharedPremises(models.Model):
    """Two branches of different companies of the group at one address: the
    same warehouse, racks and bins (Sidharth, 2026-12-04). Stock one company
    sells to the other "in place" stays in the same bins: a bin here is the
    bin with the same area, rack and bin names there (core/group_companies.py).
    Set by an Owner; kept once, with the lower branch id first."""

    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    partner = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["branch_id", "partner_id"]
        constraints = [
            models.UniqueConstraint("branch", "partner", name="shared_premises_once"),
            models.CheckConstraint(
                condition=models.Q(branch__lt=models.F("partner")),
                name="shared_premises_lower_first",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.branch} = {self.partner}"


class Certificate(models.Model):
    """A licence, registration or certificate the company must keep valid:
    FSSAI licence, organic (NPOP) scope certificate, ISO / FSSC 22000, LUT,
    factory licence, pollution consent. Kept on its own list so renewals can
    be reminded. Never deleted: a renewed certificate is a new row and the
    old one stays as history."""

    FSSAI, UDYAM, IEC, ORGANIC, ISO, FSSC, LUT, RCMC, FACTORY, POLLUTION, TRADE, OTHER = (
        "fssai",
        "udyam",
        "iec",
        "organic",
        "iso",
        "fssc",
        "lut",
        "rcmc",
        "factory",
        "pollution",
        "trade",
        "other",
    )
    KINDS = [
        (FSSAI, "FSSAI licence / registration"),
        (UDYAM, "Udyam (MSME) registration"),
        (IEC, "IEC (importer-exporter code)"),
        (ORGANIC, "Organic certificate (NPOP / NOP / EU)"),
        (ISO, "ISO certificate"),
        (FSSC, "FSSC 22000"),
        (LUT, "LUT for exports"),
        (RCMC, "RCMC (export promotion council)"),
        (FACTORY, "Factory licence"),
        (POLLUTION, "Pollution control consent"),
        (TRADE, "Shop / trade licence"),
        (OTHER, "Other"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="certificates")
    # Premises-wise licences (FSSAI, factory) belong to a branch; blank = whole company.
    branch = models.ForeignKey(
        Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="certificates"
    )
    kind = models.CharField(max_length=20, choices=KINDS)
    name = models.CharField(max_length=100, blank=True)  # e.g. "ISO 9001:2015"
    number = models.CharField(max_length=60)
    issued_by = models.CharField(max_length=100, blank=True)
    valid_from = models.DateField(null=True, blank=True)
    # Renewal (expiry) date; blank for certificates that do not lapse.
    valid_until = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["kind", "-valid_until"]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} {self.number}"

    def clean(self):
        self.number = self.number.strip()
        check = {
            self.FSSAI: india.validate_fssai,
            self.UDYAM: india.validate_udyam,
            self.IEC: india.validate_iec,
        }
        if self.kind in (self.UDYAM, self.IEC):
            self.number = self.number.upper()
        if self.kind in check:
            try:
                check[self.kind](self.number)
            except ValidationError as exc:
                raise ValidationError({"number": exc.messages}) from exc
        if self.kind == self.OTHER and not self.name.strip():
            raise ValidationError({"name": "Say what this certificate is."})
        if self.valid_from and self.valid_until and self.valid_until < self.valid_from:
            raise ValidationError({"valid_until": "The renewal date is before the start date."})
        if self.branch_id and self.branch.company_id != self.company_id:
            raise ValidationError({"branch": "That branch belongs to another company."})


class LedgerGroup(models.Model):
    """A node in a company's chart of accounts, Tally style (decision 0005).

    Groups nest to any depth. Nature comes from the primary group at the top
    and is copied down so reports need not walk the tree. Ledgers (next
    piece) sit under groups; only ledgers take postings.
    """

    ASSET, LIABILITY, INCOME, EXPENSE = "asset", "liability", "income", "expense"
    NATURES = [
        (ASSET, "Asset"),
        (LIABILITY, "Liability"),
        (INCOME, "Income"),
        (EXPENSE, "Expense"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="ledger_groups")
    name = models.CharField(max_length=100)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )
    nature = models.CharField(max_length=10, choices=NATURES)
    # Sales, Purchase, Direct Incomes/Expenses: shown in the trading account
    # above gross profit.
    affects_gross_profit = models.BooleanField(default=False)
    # Standard groups have a fixed code that posting rules use to find them,
    # e.g. sundry_debtors; groups people add have none.
    code = models.SlugField(max_length=50, blank=True)
    is_standard = models.BooleanField(default=False)
    sequence = models.PositiveSmallIntegerField(default=100)
    # Where a standard group is reported under Schedule III of the Companies
    # Act (decision 0015); groups people add are reported with their parent.
    schedule_iii = models.CharField(max_length=150, blank=True)
    # Groups are never deleted, only disabled (Sidharth, 12 Nov 2026).
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sequence", "name"]
        constraints = [
            models.UniqueConstraint(
                "company", Lower("name"), name="ledger_group_name_unique_per_company"
            ),
            models.UniqueConstraint(
                fields=["company", "code"],
                condition=~models.Q(code=""),
                name="ledger_group_code_unique_per_company",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def is_under(self, codes) -> bool:
        """This group or one above it has one of these standard codes."""
        group = self
        while group is not None:
            if group.code in codes:
                return True
            group = group.parent
        return False

    def is_bank_group(self) -> bool:
        return self.is_under(BANK_GROUP_CODES)

    def descendant_ids(self) -> set[int]:
        found, frontier = set(), {self.pk}
        while frontier:
            frontier = set(
                LedgerGroup.objects.filter(parent_id__in=frontier).values_list("pk", flat=True)
            )
            found |= frontier
        return found


BANK_GROUP_CODES = ("bank_accounts", "bank_od")
# Ledgers under these keep balances bill by bill unless told otherwise.
BILL_WISE_GROUP_CODES = ("sundry_debtors", "sundry_creditors")
DR, CR = "dr", "cr"
SIDES = [(DR, "Dr"), (CR, "Cr")]


class Ledger(models.Model):
    """An account that takes postings, e.g. HDFC Current A/c or Freight
    Inward. Every ledger sits under a group and takes its nature from it.

    Ledgers are never deleted (Sidharth, 5 Nov 2026), only deactivated, so
    history always resolves.

    The opening balance is entered on the ledger, as in Tally, as at the
    company's books_start. A bill-wise ledger (customers, suppliers) also
    lists the open bills that make up that balance. See decision 0013.
    """

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="ledgers")
    group = models.ForeignKey(LedgerGroup, on_delete=models.PROTECT, related_name="ledgers")
    name = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True)
    notes = models.CharField(max_length=300, blank=True)
    # For ledgers under Bank Accounts or Bank OD A/c.
    bank_name = models.CharField(max_length=100, blank=True)
    account_number = models.CharField(max_length=34, blank=True)
    ifsc = models.CharField(max_length=11, blank=True)
    bank_branch = models.CharField(max_length=100, blank=True)
    # For payments from abroad: printed on export sales orders and invoices
    # (Sidharth, 2026-12-17).
    swift_code = models.CharField(max_length=11, blank=True)
    # Exports (Sidharth, 2026-12-17, mockups/export-docs/1): the bank's AD code (the
    # authorised dealer code customs and the shipping bill need), and the bank abroad
    # that receives foreign currency for it, printed for buyers who pay by wire.
    ad_code = models.CharField("AD code", max_length=14, blank=True)
    correspondent_bank = models.CharField(max_length=100, blank=True)
    correspondent_swift = models.CharField(max_length=11, blank=True)
    correspondent_account = models.CharField(max_length=34, blank=True)
    opening_amount = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0"), validators=[MinValueValidator(0)]
    )
    opening_side = models.CharField(max_length=2, choices=SIDES, default=DR)
    bill_wise = models.BooleanField(default=False)
    # Blank means the base currency (INR). For a foreign currency ledger the
    # opening balance is also kept in that currency, at the rate given;
    # opening_amount stays the INR value the books carry.
    currency = models.ForeignKey(
        Currency, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    opening_fc_amount = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0"), validators=[MinValueValidator(0)]
    )
    opening_rate = models.DecimalField(max_digits=18, decimal_places=9, null=True, blank=True)
    # A customer or supplier ledger belongs to a party shared by the whole
    # group (decision 0020); balances, bills and the credit limit stay here.
    party = models.ForeignKey(
        "Party", null=True, blank=True, on_delete=models.PROTECT, related_name="ledgers"
    )
    # Which side of the party this ledger is: a firm that is both customer and
    # supplier may have one ledger under Sundry Debtors and one under Sundry
    # Creditors in the same company (Sidharth, 2026-11-11). Set from the group.
    party_side = models.CharField(
        max_length=8,
        blank=True,
        choices=[("customer", "Customer"), ("supplier", "Supplier")],
    )
    credit_limit = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0"), validators=[MinValueValidator(0)]
    )  # 0 = no limit
    # A customer's Minimum Order Value, before GST (Sidharth, 2026-11-25): a sales
    # order whose items come to less is put On Hold on Submit. 0 = no minimum.
    min_order_value = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0"), validators=[MinValueValidator(0)]
    )
    # A customer's Invoice Discount (Sidharth, 2026-12-22, preview
    # mockups/invoice-discount/1): a % taken off the items before GST on every Sales
    # Order and Sales Invoice (not off charges, nor items ticked "No Invoice
    # Discount"). Sales are booked net of it. 0 = none.
    invoice_discount_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    # Each company has its own salesman (customers) or purchaser (suppliers),
    # from the Salesmen and Purchasers list.
    salesman = models.ForeignKey(
        "core.SalesPerson",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="ledgers",
    )
    # The transporter this company usually sends a customer's goods with, or brings a
    # supplier's goods with (none for a supplier: "By Supplier").
    preferred_transporter = models.ForeignKey(
        "shipping.CourierAccount",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="preferred_by",
    )
    # A ledger the posting rules use (posting/accounts.py), such as "grni" for Goods
    # Received but Bills not Received. Blank for ledgers people add.
    system_code = models.CharField(max_length=40, blank=True, editable=False)
    # The TDS section (central list, e.g. "194I(b)") a bill line booked to this
    # expense ledger deducts under. Blank: no TDS unless chosen on the bill.
    tds_section = models.CharField("TDS section", max_length=12, blank=True)
    # This company sends this supplier no automatic reminders (buying/auto_reminders.py),
    # or this customer no automatic collection mails (selling/collection_agent.py).
    no_auto_reminders = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                "company", Lower("name"), name="ledger_name_unique_per_company"
            ),
            models.UniqueConstraint(
                fields=["company", "system_code"],
                condition=~models.Q(system_code=""),
                name="system_ledger_once_per_company",
            ),
            models.UniqueConstraint(
                fields=["company", "party", "party_side"],
                condition=models.Q(party__isnull=False),
                name="one_ledger_per_party_side_per_company",
            ),
            models.UniqueConstraint(
                "company",
                Lower("account_number"),
                condition=~models.Q(account_number=""),
                name="bank_account_unique_per_company",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def nature(self) -> str:
        return self.group.nature

    def clean(self):
        self.ifsc = self.ifsc.strip().upper()
        self.swift_code = self.swift_code.strip().upper()
        self.correspondent_swift = self.correspondent_swift.strip().upper()
        self.ad_code = self.ad_code.strip()
        self.account_number = self.account_number.strip()
        if self.group.company_id != self.company_id:
            raise ValidationError({"group": "Choose a group of this company."})
        if self.ifsc and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", self.ifsc):
            raise ValidationError({"ifsc": "An IFSC is 11 characters like HDFC0001234."})
        if self.swift_code and not re.fullmatch(
            r"[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?", self.swift_code
        ):
            raise ValidationError(
                {"swift_code": "A SWIFT code is 8 or 11 characters like HDFCINBB or HDFCINBBXXX."}
            )
        if self.correspondent_swift and not re.fullmatch(SWIFT_RE, self.correspondent_swift):
            raise ValidationError(
                {"correspondent_swift": "A SWIFT code is 8 or 11 characters like CITIUS33."}
            )
        if self.ad_code and not re.fullmatch(r"[0-9]{7}|[0-9]{14}", self.ad_code):
            raise ValidationError(
                {"ad_code": "An AD code is 7 or 14 digits, as the bank gives it."}
            )

    @property
    def opening_signed(self) -> Decimal:
        """Debit positive, credit negative."""
        return self.opening_amount if self.opening_side == DR else -self.opening_amount


class LedgerOpeningBill(models.Model):
    """A bill still open on the day the books begin, e.g. an unpaid sales
    invoice from the old system. Together they make up a bill-wise ledger's
    opening balance; receipts and payments will later be set against them."""

    ledger = models.ForeignKey(Ledger, on_delete=models.CASCADE, related_name="opening_bills")
    ref = models.CharField(max_length=50)
    bill_date = models.DateField()
    due_date = models.DateField(null=True, blank=True)
    amount = models.DecimalField(
        max_digits=18, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    side = models.CharField(max_length=2, choices=SIDES)
    # Foreign currency ledgers: the bill in its own currency and the rate
    # that gives `amount` in INR.
    fc_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    rate = models.DecimalField(max_digits=18, decimal_places=9, null=True, blank=True)

    class Meta:
        ordering = ["bill_date", "id"]
        constraints = [
            models.UniqueConstraint("ledger", Lower("ref"), name="opening_bill_ref_unique"),
        ]

    def __str__(self) -> str:
        return self.ref

    @property
    def signed(self) -> Decimal:
        return self.amount if self.side == DR else -self.amount


class CreditTerm(models.Model):
    """How a customer pays or a supplier is paid: "30 days", "50% advance,
    50% on delivery". A term is split into parts, each a share of the bill
    falling due at an event (order, dispatch, delivery, bill date) plus some
    days. The parts add up to 100%. Never deleted, only made inactive, so
    old parties and documents keep their terms. One list for the whole
    group of companies. See decisions 0019 and 0020."""

    name = models.CharField(max_length=80)
    is_active = models.BooleanField(default=True)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="credit_term_name_unique")]

    def __str__(self) -> str:
        return self.name


class PriceList(models.Model):
    """A named set of rates for items, for selling or for buying (Sidharth,
    2026-11-14). Each line starts on a date and an item can have a lower rate
    for bigger quantities. A customer picks one (`Party.price_list`) and may
    have rates of its own for single items (PartyItemPrice). Never deleted,
    only disabled. Rates are before GST."""

    SELLING, BUYING = "selling", "buying"
    KINDS = [(SELLING, "Selling"), (BUYING, "Buying")]

    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=7, choices=KINDS, default=SELLING)
    # Blank means the base currency (INR), as on a ledger.
    currency = models.ForeignKey(
        Currency, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    is_active = models.BooleanField(default=True)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="price_list_name_unique")]

    def __str__(self) -> str:
        return self.name


class TermsSet(models.Model):
    """A named set of terms and conditions printed on orders (Sidharth,
    2026-11-14), for purchase or for sales. A company has a default set of
    each kind (`Company.purchase_terms`); a supplier or customer may carry its
    own (`Party.purchase_terms`), which wins. The document copies the text,
    which can then be changed for that one document. A line ending in ":"
    prints as a heading. One list for the group; never deleted, only disabled."""

    PURCHASE, SALES = "purchase", "sales"
    KINDS = [(PURCHASE, "Purchase"), (SALES, "Sales")]

    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=10, choices=KINDS)
    text = models.TextField()
    is_active = models.BooleanField(default=True)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="terms_set_name_unique")]

    def __str__(self) -> str:
        return self.name


class MailTemplate(models.Model):
    """The wording of a mail sent from an entry (Sidharth, 2026-11-27): the
    subject, the words before the lines grid and the words after it, with
    fields like {PO No} filled in when the mail is made. "Used For" decides
    which grid the mail carries and when the template is offered; one
    template of each use is the default. One list for the whole group of
    companies; never deleted, only disabled. See core/mail_templates.py."""

    PURCHASE_ORDER, SHORT_EXCESS, REMINDER = "purchase_order", "short_excess", "reminder"
    PARTY_VERIFICATION = "party_verification"
    PAYMENT_REMINDER = "payment_reminder"
    USES = [
        (PURCHASE_ORDER, "Purchase Order"),
        (SHORT_EXCESS, "Short / Excess Supply"),
        (REMINDER, "Reminder for Pending Supply"),
        (PARTY_VERIFICATION, "Party Verification"),
        (PAYMENT_REMINDER, "Payment Reminder to Customer"),
    ]

    name = models.CharField(max_length=80)
    used_for = models.CharField(max_length=20, choices=USES)
    subject = models.CharField(max_length=200)
    opening = models.TextField()
    closing = models.TextField(blank=True)
    # Attach the use's document (the order, or the goods receipt) by default.
    attach = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    notes = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="mail_template_name_unique"),
            models.UniqueConstraint(
                "used_for", condition=models.Q(is_default=True), name="mail_template_one_default"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class PriceLine(models.Model):
    """One rate: an item in one of its units, from a quantity, from a date.
    The rate in force is the latest one started, for the biggest From Qty not
    above the quantity ordered. No conversion between units."""

    item = models.ForeignKey("Item", on_delete=models.CASCADE, related_name="+")
    unit = models.ForeignKey("Unit", on_delete=models.PROTECT, related_name="+")
    min_qty = models.DecimalField(
        max_digits=18, decimal_places=6, default=Decimal("1"), validators=[MinValueValidator(0)]
    )
    rate = models.DecimalField(max_digits=18, decimal_places=6, validators=[MinValueValidator(0)])
    from_date = models.DateField()
    # The last day the rate holds (Sidharth, 2026-12-08); blank means no end. Past
    # it, an order gets rate 0 and cannot be submitted until a new price is added.
    valid_upto = models.DateField(null=True, blank=True)

    class Meta:
        abstract = True


class PriceListLine(PriceLine):
    price_list = models.ForeignKey(PriceList, on_delete=models.CASCADE, related_name="lines")

    class Meta:
        ordering = ["item__name", "unit_id", "min_qty", "from_date"]
        constraints = [
            models.UniqueConstraint(
                fields=["price_list", "item", "unit", "min_qty", "from_date"],
                name="price_list_line_once",
            )
        ]

    def __str__(self) -> str:
        return f"{self.item} {self.rate} from {self.from_date}"


class PartyItemPrice(PriceLine):
    """A customer's own rate for one item. Where a customer has any for an
    item, only those are used for it; its price list covers the rest."""

    party = models.ForeignKey("Party", on_delete=models.CASCADE, related_name="item_prices")
    item = models.ForeignKey("Item", on_delete=models.CASCADE, related_name="party_prices")
    # What a customer pays us (selling) or a supplier charges us (buying): kept
    # apart, so a firm that is both has separate sale and purchase rates.
    side = models.CharField(max_length=7, choices=PriceList.KINDS, default=PriceList.SELLING)

    class Meta:
        ordering = ["item__name", "unit_id", "min_qty", "from_date"]
        constraints = [
            models.UniqueConstraint(
                fields=["party", "side", "item", "unit", "min_qty", "from_date"],
                name="party_item_price_side_once",
            )
        ]

    def __str__(self) -> str:
        return f"{self.party} / {self.item} {self.rate}"


class Unit(models.Model):
    """A unit of measure (Packet, Carton, Kg ...): one list for the whole
    group of companies, picked by items. Never deleted, only made inactive,
    so items and documents that use a unit keep it."""

    name = models.CharField(max_length=40)
    short_name = models.CharField(max_length=10)
    # The unit quantity code (UQC) GST returns and e-invoices expect.
    gst_code = models.CharField(max_length=3, blank=True)
    whole_numbers = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="unit_name_unique"),
            models.UniqueConstraint(Lower("short_name"), name="unit_short_name_unique"),
        ]

    def __str__(self) -> str:
        return self.name


class ItemGroup(models.Model):
    """A node in the group's tree of item groups (Raw material > Spices >
    Whole spices...), shared by every company like the item catalogue. Groups
    nest to any depth; an item sits in one group. Never deleted, only made
    inactive."""

    name = models.CharField(max_length=100)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )
    notes = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)
    # The checks of its items ticked "Quality check on receipt" that have no list of
    # their own; a sub-group without one uses the group above it (core/quality.py).
    qc_check_list = models.ForeignKey(
        "QualityCheckList", null=True, blank=True, on_delete=models.PROTECT, related_name="groups"
    )

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="item_group_name_unique")]

    def __str__(self) -> str:
        return self.name


class ItemGroupAccount(models.Model):
    """The accounts the items of a main (top-level) item group post to, one row
    per company. Sub-groups and their items use their main group's row (Sidharth,
    2026-11-14); a perpetual-inventory posting (decision 0017) reads them."""

    group = models.ForeignKey(ItemGroup, on_delete=models.CASCADE, related_name="accounts")
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    stock_ledger = models.ForeignKey(
        "Ledger", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # Cost of goods sold and expense are one ledger: stock sold, used inside the company,
    # written off, and non-stock purchases all post here (Sidharth, 2026-11-14).
    cogs_ledger = models.ForeignKey(
        "Ledger", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # Where sales invoices book the group's items (Sidharth, 2026-11-20, preview 14a).
    sales_ledger = models.ForeignKey(
        "Ledger", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # Where sales invoices and credit notes book the group's items whose Item Type is
    # Service, job work included (Sidharth, 2026-12-26, preview
    # mockups/service-sales-ledger/1). Blank: they go to the Sales Ledger.
    services_sales_ledger = models.ForeignKey(
        "Ledger", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["group", "company"], name="item_group_account_once")
        ]

    def __str__(self) -> str:
        return f"{self.group} / {self.company}"


class ItemAccount(models.Model):
    """An item's own expense account in one company (Sidharth, 2026-11-16,
    preview 82): a purchase bill without goods receipt books the item here.
    With no row, the item's main group's COGS/Expense ledger is used."""

    item = models.ForeignKey("Item", on_delete=models.CASCADE, related_name="accounts")
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    expense_ledger = models.ForeignKey("Ledger", on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["item", "company"], name="item_account_once")
        ]

    def __str__(self) -> str:
        return f"{self.item} / {self.company}"


class Brand(models.Model):
    """A brand name items are sold under, picked on the item's General tab.
    One list shared by every company in the group. Never deleted, only made
    inactive."""

    name = models.CharField(max_length=100)
    notes = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="brand_name_unique")]

    def __str__(self) -> str:
        return self.name


class Origin(models.Model):
    """Where an item's goods come from (Darjeeling, Assam, ...), picked on the
    item's General section to sort items and reports by origin (Sidharth,
    2026-12-24). One list shared by every company in the group. Never
    deleted, only made inactive."""

    name = models.CharField(max_length=100)
    notes = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="origin_name_unique")]

    def __str__(self) -> str:
        return self.name


class Certification(models.Model):
    """A certification an item can carry (NPOP Organic, Fairtrade, ...): one tick
    box each in the item's "Certifications" section, for reports (Sidharth,
    2026-12-24). Not the company's own licences (Certificate). One list shared
    by every company in the group. Never deleted, only made inactive."""

    name = models.CharField(max_length=100)
    notes = models.CharField(max_length=200, blank=True)
    # Goods bought under it come with a Transaction Certificate from the
    # seller's certification body (organic NPOP / EU / NOP; Sidharth,
    # 2026-12-24): its bills wait in "Bills Waiting for TC" until one is entered.
    needs_tc = models.BooleanField("needs transaction certificate", default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="certification_name_unique")]

    def __str__(self) -> str:
        return self.name


class CertificationBody(models.Model):
    """A certification body that issues Transaction Certificates (OneCert,
    Control Union, ...), picked on each certificate: one supplier may use
    several (Sidharth, 2026-12-24). One list shared by every company in the
    group. Never deleted, only made inactive."""

    name = models.CharField(max_length=100)
    notes = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="certification_body_name_unique")
        ]

    def __str__(self) -> str:
        return self.name


class SalesPerson(models.Model):
    """A salesman (picked on customers), purchaser (picked on suppliers) or
    stores person (picked on goods receipts), with or without a MyERP sign-in
    (Sidharth, 2026-11-16, preview 83; Masters > People). One list shared by
    every company in the group. Never deleted, only disabled."""

    name = models.CharField(max_length=100)
    is_salesman = models.BooleanField("salesman", default=False)
    is_purchaser = models.BooleanField("purchaser", default=False)
    # Stores: receives goods and checks quality; picked as "Received By" and
    # "QC By" on a Goods Receipt (Sidharth, 2026-11-17, preview 88).
    is_stores = models.BooleanField("stores", default=False)
    # The stores (branches) a Stores person looks after: their Warehouse home page
    # shows these (Sidharth, 2026-12-09, preview mockups/role-dashboards/4).
    stores = models.ManyToManyField("Branch", blank=True, related_name="+")
    mobile = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    # Only when the person also signs in to MyERP.
    user = models.OneToOneField(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sales_person",
    )
    notes = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="sales_person_name_unique"),
        ]

    def __str__(self) -> str:
        return self.name


class SalesPersonTerm(models.Model):
    """A salesman's commission rate and monthly sales target from a date
    (Sidharth, 2026-12-16, preview mockups/salesman-sales-commission/2): dated, so
    a change applies from its date and older months keep the old figures. Read by
    Reports › Sales › Salesman-wise Sales and Commission; nothing is posted."""

    person = models.ForeignKey(SalesPerson, on_delete=models.CASCADE, related_name="terms")
    from_date = models.DateField()
    commission_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    monthly_target = models.DecimalField(max_digits=18, decimal_places=2, default=0)

    class Meta:
        ordering = ["person", "from_date"]
        constraints = [
            models.UniqueConstraint(fields=["person", "from_date"], name="sales_person_term_once"),
        ]

    def __str__(self) -> str:
        return f"{self.person} from {self.from_date}"


PACKAGE_TYPES = [
    ("bag", "Bag"),
    ("box", "Box"),
    ("carton", "Carton"),
    ("drum", "Drum"),
    ("bale", "Bale"),
    ("chest", "Chest"),
    ("jar", "Jar"),
    ("pallet", "Pallet"),
]


class Item(models.Model):
    """A product, material or service, in one catalogue shared by every
    company in the group. Stock is held in the item's stock unit; each item
    also has a chain of other units (packet, inner box, carton, pallet) with
    size, weight and barcode (see ItemUnit and spec 00, "Item units of
    measure"). Never deleted, only made inactive."""

    GOODS, SERVICE = "goods", "service"
    TYPES = [(GOODS, "Goods"), (SERVICE, "Service")]
    MANUFACTURE, PURCHASE, CUSTOMER_PROVIDED = "manufacture", "purchase", "customer_provided"
    # Bought for one customer, billed to them and kept as their stock (CA stock): the
    # Bill and Hold item (Sidharth, 2026-12-08). Planning buys it like Purchase.
    PURCHASE_FOR_CUSTOMER = "purchase_customer"
    REQUEST_TYPES = [
        (MANUFACTURE, "Manufacture"),
        (PURCHASE, "Purchase"),
        (PURCHASE_FOR_CUSTOMER, "Purchase for Customer (Bill and Hold)"),
        (CUSTOMER_PROVIDED, "Customer Provided"),
    ]
    DAYS, MONTHS = "days", "months"
    PERIODS = [(DAYS, "Days"), (MONTHS, "Months")]

    item_number = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=120)
    item_type = models.CharField(max_length=10, choices=TYPES, default=GOODS)
    stock_unit = models.ForeignKey("Unit", on_delete=models.PROTECT, related_name="stock_items")
    hsn = models.CharField(max_length=8, blank=True)
    # A service that keeps stock (job work) also has the goods code that goes on
    # the delivery challan and e-way bill; `hsn` stays the service (SAC) code for
    # the invoice and e-invoice. Blank unless item_type is service and maintain_stock.
    delivery_hsn = models.CharField(max_length=8, blank=True)
    # The goods' name on the delivery challan and e-way bill of a job-work item
    # (Sidharth, 2026-12-19): filled from the item name on a new item, then edited.
    # Blank: the item name.
    delivery_description = models.CharField(max_length=200, blank=True)
    sales_description = models.TextField(blank=True)
    # The customs wording on export documents (Sidharth, 2026-12-17): "Indian Black
    # Tea (Assam CTC) in 2 g paper tubes". Blank: the sales name.
    export_description = models.TextField(blank=True)
    sales_unit = models.ForeignKey(
        "Unit", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    purchase_description = models.TextField(blank=True)
    purchase_unit = models.ForeignKey(
        "Unit", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    item_group = models.ForeignKey(
        "ItemGroup", null=True, blank=True, on_delete=models.PROTECT, related_name="items"
    )
    brand = models.ForeignKey(
        "Brand", null=True, blank=True, on_delete=models.PROTECT, related_name="items"
    )
    origin = models.ForeignKey(
        "Origin", null=True, blank=True, on_delete=models.PROTECT, related_name="items"
    )
    certifications = models.ManyToManyField("Certification", blank=True, related_name="items")
    # Sales tab: printed on the pack. Best before is a period counted from the
    # manufacturing date, so a manufacturing order can work out the date.
    mrp = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    # Unit Selling Price, printed as typed (Sidharth, 2026-12-18): "Rs. 1.65/g".
    usp = models.CharField(max_length=60, blank=True, default="")
    best_before_value = models.PositiveIntegerField(null=True, blank=True)
    best_before_unit = models.CharField(max_length=6, choices=PERIODS, default=DAYS)
    batch_no = models.CharField(max_length=60, blank=True)
    # Made on top of a shortage when the item has no Max Stock or Min Order Qty,
    # for the retention samples (Sidharth, 2026-12-08), in the stock unit.
    retention_sample_qty = models.DecimalField(
        max_digits=18, decimal_places=6, null=True, blank=True
    )
    # Purchase section: the supplier's lead time and the least a purchase may be,
    # in the item's stock unit. Safety stock and the level to refill to are set
    # per branch (ItemPlan, "Stock Planning", Sidharth 2026-11-21).
    lead_time_days = models.PositiveIntegerField(null=True, blank=True)
    min_order_qty = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    # The supplier a shortage is bought from unless changed on the stock check.
    preferred_supplier = models.ForeignKey(
        "Party", null=True, blank=True, on_delete=models.PROTECT, related_name="preferred_items"
    )
    # Whose goods a "Customer Provided" item is (Sidharth, 2026-11-23, preview
    # 18): tagged once here; every entry takes the customer from its items.
    customer = models.ForeignKey(
        "Party", null=True, blank=True, on_delete=models.PROTECT, related_name="provided_items"
    )
    # Bill and Hold (Sidharth, 2026-12-01, mockups/bill-and-hold): a purchased
    # item bought only for one customer, billed to them and kept at our factory
    # as their "Customer Provided" item. Its bags and prints carry both codes.
    customer_item = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="bought_as"
    )
    # Stock Report (Sidharth, 2026-12-05, mockups/customer-stock-report): a
    # white-label pack we buy and own, packed for one customer, whose stock that
    # customer is mailed. Reports and mails only: nothing in buying, costing or
    # sales reads it. A "Customer Provided" item uses `customer` instead.
    stock_report_customer = models.ForeignKey(
        "Party", null=True, blank=True, on_delete=models.PROTECT, related_name="report_items"
    )
    batch_tracked = models.BooleanField(default=False)
    qc_required = models.BooleanField(default=False)
    # Its own receiving checks; empty uses its item group's (core/quality.py).
    qc_check_list = models.ForeignKey(
        "QualityCheckList", null=True, blank=True, on_delete=models.PROTECT, related_name="items"
    )
    # "Main Fulfilment": how a shortage of the item is filled (bought, made or
    # given by the customer); each branch line of Stock Planning starts from it.
    default_request_type = models.CharField(max_length=20, choices=REQUEST_TYPES, blank=True)

    maintain_stock = models.BooleanField(default=True)
    allow_purchase = models.BooleanField(default=True)
    allow_sales = models.BooleanField(default=True)
    # A service billed as an extra on purchases (Sidharth, 2026-11-14): freight
    # inward, packing and forwarding, insurance, loading. Offered in the
    # "Charges" section of a purchase order, which starts each line's "Add to
    # Stock Cost" from here. A charge not added to stock cost goes to the
    # expense account of the item's group.
    purchase_charge = models.BooleanField(default=False)
    # A service billed to customers as an extra (freight outward, packing):
    # offered in the "Charges" section of a sales order.
    sales_charge = models.BooleanField(default=False)
    NO_STOCK_COST, BY_QTY, BY_VALUE = "no", "qty", "value"
    STOCK_COST = [(NO_STOCK_COST, "No"), (BY_QTY, "By Quantity"), (BY_VALUE, "By Value")]
    add_to_stock = models.CharField(max_length=5, choices=STOCK_COST, default=BY_VALUE)
    # Offered to every customer and supplier even when theirs has a Products list.
    offer_to_all = models.BooleanField(default=False)
    # Items on which no commission is given (Sidharth, 2026-12-04,
    # mockups/item-commission): left out when salesman or purchaser commission
    # is worked out. Tracking only for now; nothing calculates commission yet.
    no_salesman_commission = models.BooleanField(default=False)
    no_purchaser_commission = models.BooleanField(default=False)
    # Left out of the customer's Invoice Discount on a mixed bill (Sidharth,
    # 2026-12-22, preview mockups/invoice-discount/1): its lines keep their full value.
    no_invoice_discount = models.BooleanField(default=False)
    # The TDS section a purchase of this item deducts under (e.g. 194C for an
    # AMC). Blank: goods go by 194Q when the company deducts it, services
    # deduct none unless chosen on the bill.
    tds_section = models.CharField("TDS section", max_length=12, blank=True)
    # GST reverse charge on buying this service (Sidharth, 2026-12-01, preview
    # mockups/reverse-charge/1): we pay its GST to the government instead of the
    # supplier. A bill without goods receipt follows it (buying/reverse_charge.py).
    RCM_NO, RCM_ALWAYS, RCM_UNLESS_FORWARD, RCM_NON_COMPANY = (
        "",
        "always",
        "unless_forward",
        "non_company",
    )
    REVERSE_CHARGES = [
        (RCM_NO, "No"),
        (RCM_ALWAYS, "Yes, always"),
        (RCM_UNLESS_FORWARD, "Yes, unless the supplier charges GST on his bill"),
        (RCM_NON_COMPANY, "Yes, when the supplier is not a company"),
    ]
    reverse_charge = models.CharField(
        max_length=15, choices=REVERSE_CHARGES, blank=True, default=RCM_NO
    )
    # GST on buying this item cannot be claimed back (blocked credit, CGST
    # section 17(5): staff food, gifts, club fees…; Sidharth 2026-12-24, preview
    # mockups/gst-not-eligible/1-2). Its GST on purchase bills is added to its
    # cost (expense ledger, stock value or asset) instead of Input GST, under
    # reverse charge too (it replaced the old "reverse charge input credit").
    gst_not_eligible = models.BooleanField("not eligible for GST input", default=False)
    notes = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="item_name_unique")]

    def __str__(self) -> str:
        return self.name

    @property
    def planned_as(self) -> str:
        """The Main Fulfilment as stock planning reads it: an item bought for one
        customer is bought like any other."""
        t = self.default_request_type
        return self.PURCHASE if t == self.PURCHASE_FOR_CUSTOMER else t


class ItemPlan(models.Model):
    """Stock planning of an item at one branch (Sidharth, 2026-11-21): how the
    branch fills a shortage (buy, make, transfer from another branch of the same
    company, or the customer's own goods), the safety stock it must not fall
    below, and the level a refill brings it back up to. Quantities are in the
    item's stock unit. A branch with no line is not checked for the item."""

    PURCHASE, MANUFACTURE, TRANSFER = "purchase", "manufacture", "transfer"
    CUSTOMER_PROVIDED = "customer_provided"
    FULFILMENTS = [
        (PURCHASE, "Purchase"),
        (MANUFACTURE, "Manufacture"),
        (TRANSFER, "Transfer"),
        (CUSTOMER_PROVIDED, "Customer Provided"),
    ]

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="plans")
    branch = models.ForeignKey("Branch", on_delete=models.PROTECT, related_name="item_plans")
    fulfilment = models.CharField(max_length=20, choices=FULFILMENTS)
    transfer_from = models.ForeignKey(
        "Branch", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    transfer_days = models.PositiveIntegerField(null=True, blank=True)
    safety_qty = models.DecimalField(max_digits=18, decimal_places=6)
    order_up_to = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)

    class Meta:
        ordering = ["branch__company__name", "branch__name"]
        constraints = [
            models.UniqueConstraint(fields=["item", "branch"], name="item_plan_one_per_branch")
        ]

    def __str__(self) -> str:
        return f"{self.item} at {self.branch}"


USED_FOR = [
    ("purchase", "Purchase"),
    ("sales", "Sales"),
    ("stock", "Stock"),
    ("production", "Production"),
]


def validate_used_for(value):
    allowed = {code for code, _ in USED_FOR}
    if (
        not isinstance(value, list)
        or any(v not in allowed for v in value)
        or len(set(value)) != len(value)
    ):
        raise ValidationError("Pick from purchase, sales, stock and production, each once.")


class Batch(models.Model):
    """A batch (lot) of a batch-tracked item, with its manufacturing date,
    expiry and quality status (design rule 12). Made in the Batches master or
    right on a goods receipt line; its number is unique for the item. Never
    deleted, only made inactive."""

    QUARANTINE, RELEASED, REJECTED = "quarantine", "released", "rejected"
    STATUSES = [(QUARANTINE, "Quarantine"), (RELEASED, "Released"), (REJECTED, "Rejected")]

    item = models.ForeignKey("Item", on_delete=models.PROTECT, related_name="batches")
    number = models.CharField(max_length=60)
    supplier_batch_no = models.CharField(max_length=60, blank=True)
    mfg_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default=RELEASED)
    notes = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["item__name", "number"]
        verbose_name_plural = "batches"
        constraints = [
            models.UniqueConstraint("item", Lower("number"), name="batch_number_unique_per_item")
        ]

    def __str__(self) -> str:
        return self.number

    def clean(self):
        if self.mfg_date and self.expiry_date and self.expiry_date < self.mfg_date:
            raise ValidationError({"expiry_date": ["The expiry cannot be before the mfg date."]})


class Package(models.Model):
    """One bag, box or drum of stock with its own number (PK-000241, one series
    for the whole group), made when a goods receipt is submitted, so it can be
    found in its bin, traced when it is issued, and later carry a barcode
    sticker (Sidharth, 2026-11-15). Stock and the books stay in the item's
    stock unit; a package only says where it is.
    Never deleted: a cancelled receipt marks its packages "Cancelled"."""

    IN_STOCK, PART_USED, USED_UP, CANCELLED = "in_stock", "part_used", "used_up", "cancelled"
    STATUSES = [
        (IN_STOCK, "In stock"),
        (PART_USED, "Part used"),
        (USED_UP, "Used up"),
        (CANCELLED, "Cancelled"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    seq = models.PositiveIntegerField()
    number = models.CharField(max_length=20)
    kind = models.CharField(max_length=10, choices=PACKAGE_TYPES)
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(
        Batch, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    location = models.ForeignKey(WarehouseLocation, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(max_digits=18, decimal_places=6)  # in the stock unit
    left_qty = models.DecimalField(max_digits=18, decimal_places=6)
    status = models.CharField(max_length=10, choices=STATUSES, default=IN_STOCK)
    # Rejected by a quality inspection while the rest of its batch passed: never
    # picked, issued or moved; only a Purchase Return takes it (2026-12-12).
    quality_held = models.BooleanField(default=False)
    # Where it came from, e.g. ("goods_receipt", 12); "n of m" on that entry.
    voucher_type = models.CharField(max_length=30)
    voucher_id = models.PositiveBigIntegerField()
    voucher_number = models.CharField(max_length=40)
    position = models.PositiveIntegerField()
    of_count = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["seq"]
        # One series for the whole group (core.package_numbers); a bag sold to
        # another group company keeps its number there, and may come back, so a
        # number can stand on more than one row, one per stay.
        indexes = [
            models.Index(fields=["voucher_type", "voucher_id"]),
            models.Index(fields=["seq"], name="package_seq"),
        ]

    def __str__(self) -> str:
        return self.number


class ItemUnit(models.Model):
    """One unit of an item. The stock unit's row holds 1; every other row
    says how many of another row's unit it contains, and `factor` (how many
    stock units it is) is worked out from that chain, never typed."""

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="units")
    unit = models.ForeignKey("Unit", on_delete=models.PROTECT, related_name="+")
    contains_qty = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    contains_unit = models.ForeignKey(
        "Unit", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    factor = models.DecimalField(max_digits=18, decimal_places=6)
    length_cm = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    breadth_cm = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    height_cm = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    net_kg = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    gross_kg = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    barcode = models.CharField(max_length=30, blank=True)
    whole_numbers = models.BooleanField(default=True)
    used_for = models.JSONField(default=list, blank=True, validators=[validate_used_for])

    class Meta:
        ordering = ["factor", "id"]
        constraints = [
            models.UniqueConstraint(fields=["item", "unit"], name="item_unit_once"),
            models.UniqueConstraint(
                "barcode",
                condition=~models.Q(barcode=""),
                name="item_unit_barcode_unique",
            ),
        ]

    def __str__(self) -> str:
        return str(self.unit)


class ItemGstRate(models.Model):
    """An item's GST rate from a date. Rates change with the law, so a new
    rate is a new row with its own "from" date; old rows stay, and a bill
    takes the rate whose date is the latest on or before the bill date."""

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="gst_rates")
    valid_from = models.DateField()
    rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(Decimal(0)), MaxValueValidator(Decimal(100))],
    )

    class Meta:
        ordering = ["valid_from"]
        constraints = [
            models.UniqueConstraint(fields=["item", "valid_from"], name="item_gst_rate_date_once")
        ]

    def __str__(self) -> str:
        return f"{self.rate.normalize():f}% from {self.valid_from:%d-%m-%Y}"


class CreditTermPart(models.Model):
    ORDER, DISPATCH, DELIVERY, BILL = "order", "dispatch", "delivery", "bill"
    EVENTS = [
        (ORDER, "With the order (advance)"),
        (DISPATCH, "Before dispatch"),
        (DELIVERY, "On delivery"),
        (BILL, "After the bill date"),
    ]

    term = models.ForeignKey(CreditTerm, on_delete=models.CASCADE, related_name="parts")
    percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01")), MaxValueValidator(Decimal("100"))],
    )
    event = models.CharField(max_length=10, choices=EVENTS)
    days = models.PositiveSmallIntegerField(default=0)  # days after the event

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return describe_part(self.percent, self.event, self.days)


def describe_part(percent, event: str, days: int) -> str:
    share = format(Decimal(percent).normalize(), "f")
    if event == CreditTermPart.BILL:
        when = f"{days} days after the bill" if days else "on the bill date"
    else:
        label = {
            CreditTermPart.ORDER: "advance with the order",
            CreditTermPart.DISPATCH: "before dispatch",
            CreditTermPart.DELIVERY: "on delivery",
        }[event]
        when = f"{label} + {days} days" if days else label
    return f"{share}% {when}"


class Party(models.Model):
    """A customer or supplier, shared by every company in the group: GST
    registration, addresses, contacts and credit terms. Each company that
    deals with the party has its own ledger for it under Sundry Debtors or
    Sundry Creditors (Ledger.party), which holds that company's balance,
    bills, credit limit and salesman or purchaser. Decisions 0018 and 0020."""

    REGULAR, COMPOSITION, UNREGISTERED = "regular", "composition", "unregistered"
    CONSUMER, OVERSEAS, SEZ = "consumer", "overseas", "sez"
    GST_TYPES = [
        (REGULAR, "Registered (regular)"),
        (COMPOSITION, "Registered (composition)"),
        (UNREGISTERED, "Unregistered business"),
        (CONSUMER, "Consumer"),
        (SEZ, "SEZ unit or developer"),
        (OVERSEAS, "Overseas"),
    ]
    NEEDS_GSTIN = (REGULAR, COMPOSITION, SEZ)

    name = models.CharField(max_length=150, default="")
    gst_type = models.CharField(max_length=15, choices=GST_TYPES, default=UNREGISTERED)
    gstin = models.CharField(max_length=15, blank=True, validators=[india.validate_gstin])
    pan = models.CharField(max_length=10, blank=True, validators=[india.validate_pan])
    # The TAN a customer deducts TDS under: it finds the customer's lines in our
    # Form 26AS (selling.tds_customers). Filled from 26AS when the name matches.
    tan = models.CharField(max_length=10, blank=True, validators=[india.validate_tan])
    # The state of the party's main (billing) address; it decides the place of
    # supply. Blank for overseas parties.
    state_code = models.CharField(max_length=2, blank=True, validators=[india.validate_state_code])
    country = models.CharField(max_length=60, default="India")
    # An overseas party's own tax number (EU/UK VAT number, ABN, Norwegian
    # organisation number, LEI, US EIN, Chinese USCC...), as the party gives it.
    # "Fetch details" checks it in a free register where there is one
    # (core.foreign_lookup). Blank for Indian parties, which have the GSTIN.
    tax_number = models.CharField(max_length=40, blank=True)
    # Supplier > Quality (Sidharth, 2026-12-12): checks added to every checked item
    # this supplier sends (a new supplier on trial, past complaints), until a date.
    qc_extra_checks = models.ForeignKey(
        "QualityCheckList", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    qc_extra_until = models.DateField(null=True, blank=True)
    credit_term = models.ForeignKey(
        CreditTerm, null=True, blank=True, on_delete=models.PROTECT, related_name="parties"
    )
    # The rates a customer is sold at (a Selling list); its own item prices win.
    price_list = models.ForeignKey(
        PriceList, null=True, blank=True, on_delete=models.PROTECT, related_name="parties"
    )
    # The rates a supplier sells to us at (a Buying list); its own item prices win.
    buying_price_list = models.ForeignKey(
        PriceList, null=True, blank=True, on_delete=models.PROTECT, related_name="suppliers"
    )
    # Its own terms and conditions; else the company's default set.
    purchase_terms = models.ForeignKey(
        TermsSet, null=True, blank=True, on_delete=models.PROTECT, related_name="suppliers"
    )
    sales_terms = models.ForeignKey(
        TermsSet, null=True, blank=True, on_delete=models.PROTECT, related_name="customers"
    )
    # Given automatically the first time a company deals with the party as a
    # customer (Sundry Debtors) or a supplier (Sundry Creditors); one party
    # can be both. Unique across the group. Decision 0021.
    customer_number = models.CharField(max_length=20, blank=True)
    vendor_number = models.CharField(max_length=20, blank=True)
    # TDS (as a supplier): the deductee type sets the rate (blank: read from the
    # PAN's 4th letter), and the section used for a line whose item or ledger
    # names none.
    COMPANY, FIRM, INDIVIDUAL, OTHERS = "company", "firm", "individual", "others"
    DEDUCTEE_TYPES = [
        (COMPANY, "Company"),
        (FIRM, "Firm or LLP"),
        (INDIVIDUAL, "Individual or HUF"),
        (OTHERS, "Others"),
    ]
    deductee_type = models.CharField(max_length=10, choices=DEDUCTEE_TYPES, blank=True)
    # A transporter who owns ten or fewer goods carriages and has given the
    # declaration with its PAN (section 194C(6), now 393(4)): no TDS on its
    # freight bills under 194C; the TDS return shows code "T".
    transporter_declaration = models.BooleanField(default=False)
    # A goods transport agency that charges GST on its own bill (forward charge,
    # 12% or 18%): its bills are normal bills, not reverse charge.
    forward_charge = models.BooleanField(default=False)
    # Suppliers who handle our exports (Sidharth, 2026-12-17): the customs agent (CHA)
    # who files the shipping bill and the freight forwarder who books the ship. Only
    # these are offered on an export invoice.
    customs_agent = models.BooleanField(default=False)
    freight_forwarder = models.BooleanField(default=False)
    # Export (overseas customers; Sidharth, 2026-12-17, mockups/export-docs/1): filled
    # once, they fill each order and print on the export documents.
    INCOTERMS = [
        ("EXW", "EXW · Ex Works"),
        ("FCA", "FCA · Free Carrier"),
        ("CPT", "CPT · Carriage Paid To"),
        ("CIP", "CIP · Carriage And Insurance Paid To"),
        ("DAP", "DAP · Delivered At Place"),
        ("DPU", "DPU · Delivered At Place Unloaded"),
        ("DDP", "DDP · Delivered Duty Paid"),
        ("FAS", "FAS · Free Alongside Ship"),
        ("FOB", "FOB · Free On Board"),
        ("CFR", "CFR · Cost And Freight"),
        ("CIF", "CIF · Cost, Insurance And Freight"),
    ]
    ADVANCE, DP, DA, LC, OPEN = "advance", "dp", "da", "lc", "open"
    EXPORT_PAYMENTS = [
        (ADVANCE, "Full advance"),
        (DP, "D/P · documents against payment"),
        (DA, "D/A · documents against acceptance"),
        (LC, "Letter of credit"),
        (OPEN, "Open account"),
    ]
    EXPORT_DOCUMENTS = [
        ("origin", "Certificate of origin"),
        ("phyto", "Phytosanitary certificate"),
        ("health", "Health certificate"),
        ("insurance", "Insurance certificate"),
    ]
    export_currency = models.ForeignKey(
        Currency, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    incoterm = models.CharField(max_length=3, choices=INCOTERMS, blank=True)
    incoterm_place = models.CharField(max_length=60, blank=True)  # CIF "Hamburg"
    # "30% advance, balance D/P": the advance share, then how the rest is paid; days for
    # D/A, a usance LC or open account.
    advance_percent = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    export_payment = models.CharField(max_length=8, choices=EXPORT_PAYMENTS, blank=True)
    export_payment_days = models.PositiveSmallIntegerField(null=True, blank=True)
    # Central port codes (tenancy.Port), kept as text: the list is in the platform database.
    port_of_discharge = models.CharField(max_length=6, blank=True)
    final_destination = models.CharField(max_length=60, blank=True)
    # The bill of lading's consignee: blank = the buyer; else e.g. "To Order of Deutsche Bank AG".
    bl_consignee = models.CharField("consignee on bill of lading", max_length=150, blank=True)
    bl_originals = models.PositiveSmallIntegerField(default=3)
    # The buyer's bank, where documents go for collection (D/P, D/A).
    buyer_bank = models.TextField(blank=True)  # name and address
    buyer_bank_swift = models.CharField(max_length=11, blank=True)
    # Printed on cartons and documents; {order} and {cartons} fill in per shipment.
    shipping_marks = models.TextField(blank=True)
    export_documents = models.JSONField(default=list, blank=True)
    # Export Declarations this buyer asks for (ids; mockups/export-docs/8).
    export_declarations = models.JSONField(default=list, blank=True)

    class Meta:
        verbose_name_plural = "parties"
        constraints = [
            models.UniqueConstraint(Lower("name"), name="party_name_unique"),
            models.UniqueConstraint(
                "gstin", condition=~models.Q(gstin=""), name="party_gstin_unique"
            ),
            models.UniqueConstraint(
                "country",
                "tax_number",
                condition=~models.Q(tax_number=""),
                name="party_tax_number_unique",
            ),
            models.UniqueConstraint(
                "customer_number",
                condition=~models.Q(customer_number=""),
                name="party_customer_number_unique",
            ),
            models.UniqueConstraint(
                "vendor_number",
                condition=~models.Q(vendor_number=""),
                name="party_vendor_number_unique",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self):
        self.gstin = self.gstin.strip().upper()
        self.pan = self.pan.strip().upper()
        self.country = self.country.strip() or "India"
        self.tax_number = " ".join(self.tax_number.split()).upper()
        if self.gst_type == self.OVERSEAS:
            if self.country.lower() == "india":
                raise ValidationError({"country": "Give the country of an overseas party."})
            if self.gstin:
                raise ValidationError({"gstin": "An overseas party has no GSTIN."})
            if self.tax_number and self.country.lower() == "china":
                from core.foreign_lookup import validate_uscc

                try:
                    validate_uscc(self.tax_number)
                except ValidationError as exc:
                    raise ValidationError({"tax_number": exc.messages}) from exc
            self.state_code = ""
            return
        self.tax_number = ""
        if self.country.lower() != "india":
            raise ValidationError(
                {"country": "Choose Overseas as the GST type for a party abroad."}
            )
        self.country = "India"
        if self.gst_type in self.NEEDS_GSTIN:
            if not self.gstin:
                raise ValidationError({"gstin": "A registered party needs its GSTIN."})
        elif self.gstin:
            raise ValidationError(
                {"gst_type": "This party has a GSTIN; choose a registered GST type."}
            )
        if self.gstin:
            if not self.pan:
                self.pan = self.gstin[2:12]
            elif self.gstin[2:12] != self.pan:
                raise ValidationError({"pan": "The PAN must match the one inside the GSTIN."})
            if not self.state_code:
                self.state_code = self.gstin[:2]
            elif self.gstin[:2] != self.state_code:
                raise ValidationError({"gstin": "This GSTIN belongs to a different state."})
        if not self.state_code:
            raise ValidationError({"state_code": "Choose the party's state."})


class PartyAddress(models.Model):
    """One of a party's addresses: its office, a godown, a shop. Documents
    pick the default billing and shipping addresses first."""

    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="addresses")
    label = models.CharField(max_length=60)  # e.g. "Head office", "Bhiwandi godown"
    address = models.TextField()
    pincode = models.CharField(max_length=10, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state_code = models.CharField(max_length=2, blank=True, validators=[india.validate_state_code])
    country = models.CharField(max_length=60, default="India")
    # A party registered in several states has a GSTIN per state.
    gstin = models.CharField(max_length=15, blank=True, validators=[india.validate_gstin])
    is_billing = models.BooleanField(default=False)
    is_shipping = models.BooleanField(default=False)
    # An overseas buyer's default notify party on export documents (Sidharth 2026-12-23);
    # an export sales order may pick another of its addresses.
    is_notify = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return self.label


# What a contact is for; automated emails go to the contacts of the right type.
# "Main" is the `is_primary` tick (one per party); these are the other types.
# To add a type, add a line here and in `CONTACT_KINDS` in frontend Parties.tsx.
CONTACT_KINDS = [
    ("accounts", "Accounting"),
    ("shipping", "Shipping"),
    ("purchase", "Purchase"),
    ("sales", "Sales"),
]


def validate_contact_kinds(value):
    codes = [code for code, _ in CONTACT_KINDS]
    if (
        not isinstance(value, list)
        or any(k not in codes for k in value)
        or len(set(value)) != len(value)
    ):
        raise ValidationError(
            "Choose from: " + ", ".join(label for _, label in CONTACT_KINDS) + "."
        )


def phone_key(phone: str) -> str:
    """A phone number reduced to compare: digits only, an Indian number
    without +91 or the leading 0 ("+91 98200 12345" = "098200-12345")."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    return digits


class Contact(models.Model):
    """One person, kept once and linked to every customer or supplier they
    deal for (Sidharth, 2026-12-11, mockups/shared-contacts): a name, phone or
    email changed once changes on every party. A phone belongs to one contact
    only; an email may be a firm's shared mailbox (accounts@) and "Other
    Phone" an office line, so those may repeat. The party's
    own link (PartyContact) holds the designation and contact types there."""

    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=20, blank=True, validators=[india.validate_phone])
    phone_key = models.CharField(max_length=20, blank=True, editable=False)
    email = models.EmailField(blank=True)
    other_phone = models.CharField(max_length=20, blank=True, validators=[india.validate_phone])
    notes = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(
                "phone_key", condition=~models.Q(phone_key=""), name="contact_phone_unique"
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        self.phone_key = phone_key(self.phone)
        super().save(*args, **kwargs)
        # Each party's link keeps a copy of the name, phone and email, so mails,
        # prints and searches read them as before; it follows the contact.
        self.links.exclude(name=self.name, phone=self.phone, email=self.email).update(
            name=self.name, phone=self.phone, email=self.email
        )


class PartyContact(models.Model):
    """A person to deal with at a customer or supplier: the owner, the
    purchase manager, accounts. One can be ticked as the main contact, and
    each can be of several types (see CONTACT_KINDS). The person is a shared
    Contact; name, phone and email here are copies of it, kept in step by
    Contact.save. Designation and types are this party's own."""

    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="contacts")
    contact = models.ForeignKey(
        Contact, null=True, blank=True, on_delete=models.PROTECT, related_name="links"
    )
    name = models.CharField(max_length=100)
    designation = models.CharField(max_length=60, blank=True)  # e.g. "Purchase manager"
    phone = models.CharField(max_length=20, blank=True, validators=[india.validate_phone])
    email = models.EmailField(blank=True)
    is_primary = models.BooleanField(default=False)
    kinds = models.JSONField(default=list, blank=True, validators=[validate_contact_kinds])

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["party", "contact"], name="party_contact_once"),
        ]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        if self.contact_id is None:
            from core.contacts import link_for_new

            link_for_new(self)
        super().save(*args, **kwargs)


class PartyBankAccount(models.Model):
    """A supplier's bank account, for paying it (Sidharth, 2026-12-08, preview
    mockups/supplier-bank/3). One may be the Main one. Bank and branch come
    only from the IFSC (core.ifsc), never typed. A party saves without any;
    Party Verification lists those missing and its mail asks for them."""

    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="bank_accounts")
    holder_name = models.CharField(max_length=150)
    account_number = models.CharField(max_length=34)
    ifsc = models.CharField(max_length=11)
    bank_name = models.CharField(max_length=100, blank=True)
    branch = models.CharField(max_length=200, blank=True)
    is_main = models.BooleanField(default=False)
    # "Verify Account" (Sandbox, paid per check): the bank's name for the
    # account replaces the holder name and locks it; the name typed before is
    # kept to show. A changed number or IFSC is a new, unverified account.
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    typed_name = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                "party", Lower("account_number"), name="party_bank_account_unique"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.bank_name} …{self.account_number[-4:]}"

    def clean(self):
        self.holder_name = " ".join(self.holder_name.split())
        self.account_number = "".join(self.account_number.split())
        self.ifsc = self.ifsc.strip().upper()
        if self.account_number and not re.fullmatch(r"[0-9A-Za-z]{6,34}", self.account_number):
            raise ValidationError(
                {"account_number": "An account number is 6 to 34 letters and digits."}
            )
        if self.ifsc and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", self.ifsc):
            raise ValidationError({"ifsc": "An IFSC is 11 characters like HDFC0001234."})


class PartyProduct(models.Model):
    """An item a customer may be sold, or a supplier may be bought from. A
    party with no rows can deal in any item; with rows, only these (plus
    items ticked "Offer to all"). Prices are not kept here."""

    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="products")
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="party_products")

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["party", "item"], name="party_product_once"),
        ]

    def __str__(self) -> str:
        return f"{self.party} / {self.item}"


class PartyItemName(models.Model):
    """What a customer or supplier calls one of our items: their own name and/or
    code (Sidharth, 2026-11-14). Kept on the item and shown, read only, on the
    party's Products tab. A party's code belongs to one item only, so a scanned
    code always finds one item."""

    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="party_names")
    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="item_names")
    name = models.CharField(max_length=120, blank=True)
    code = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["item", "party"], name="party_item_name_once"),
            models.UniqueConstraint(
                "party",
                Lower("code"),
                condition=~models.Q(code=""),
                name="party_item_code_once",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.party} / {self.item}"


class PartyDocument(models.Model):
    """A paper kept for a customer or supplier: its GST registration, FSSAI
    licence, agreement, cancelled cheque. Like a company's licences it has a
    renewal date (`valid_until`), is never deleted (disable it; a renewal is a
    new row) and may carry attached files (PartyDocumentFile)."""

    KINDS = [
        ("gst", "GST registration certificate"),
        ("pan", "PAN card"),
        ("fssai", "FSSAI licence"),
        ("udyam", "MSME / Udyam registration"),
        ("agreement", "Agreement or contract"),
        ("bank", "Cancelled cheque or bank proof"),
        ("other", "Other"),
    ]

    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="documents")
    kind = models.CharField(max_length=20, choices=KINDS)
    name = models.CharField(max_length=100, blank=True)  # for "Other", or a note such as "Form B"
    number = models.CharField(max_length=60, blank=True)
    issued_by = models.CharField(max_length=100, blank=True)
    # One of the party's addresses, for papers issued per premises; blank = the whole party.
    address_label = models.CharField(max_length=60, blank=True)
    valid_from = models.DateField(null=True, blank=True)
    valid_until = models.DateField(null=True, blank=True)  # renewal date; blank = never lapses
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["kind", "-valid_until", "id"]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} {self.number}".strip()

    def clean(self):
        self.number = self.number.strip()
        self.name = " ".join(self.name.split())
        if self.kind == "other" and not self.name:
            raise ValidationError({"name": ["Give a name for this document."]})
        if self.kind == "pan":
            self.number = self.number.upper()
            if self.number and not india.PAN_RE.fullmatch(self.number):
                raise ValidationError({"number": ["That is not a valid PAN."]})
        if self.valid_from and self.valid_until and self.valid_until < self.valid_from:
            raise ValidationError(
                {"valid_until": ["The renewal date cannot be before the start date."]}
            )


class PartyDocumentFile(models.Model):
    """A file attached to a party document, kept in the tenant's own database
    (so it is backed up, and isolated, with the rest of the books)."""

    MAX_SIZE = 10 * 1024 * 1024
    document = models.ForeignKey(PartyDocument, on_delete=models.CASCADE, related_name="files")
    filename = models.CharField(max_length=200)
    content_type = models.CharField(max_length=100, blank=True)
    size = models.PositiveIntegerField()
    data = models.BinaryField()
    uploaded_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return self.filename


class NumberSeries(models.Model):
    """A running number handed out as PREFIX + zero-padded count, e.g.
    CUST-00012. One row per kind of record (`customer`, `vendor`), shared by
    every company in the group. Use core.numbering.next_number()."""

    key = models.CharField(max_length=30, unique=True)
    prefix = models.CharField(max_length=10, blank=True)
    width = models.PositiveSmallIntegerField(default=5)
    last = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name_plural = "number series"

    def __str__(self) -> str:
        return self.key


class NumberFormat(models.Model):
    """One number series of a kind of document of a company: PREFIX + zero-
    padded count, e.g. AO/SI/2627/00001. `{YY}` in the prefix becomes the
    fiscal year (2627) and `{FY}` its name (2026-27). Each year has its own
    counter, so a series restarts at 0001 in a new year (spec 01).

    A kind of document has one Default series (rule "") and any number of
    series with a rule (Sidharth, 2026-12-18, mockups/number-series/1): at
    Submit the first active series whose rule fits the entry, in `position`
    order, gives the number, else the Default. Nobody picks a series on the
    entry. Use core.numbering.next_document_number()."""

    DEFAULT, BRANCH, EXPORT, PARTY, ITEM_GROUP = "", "branch", "export", "party", "item_group"
    RULES = [
        (DEFAULT, "Everything else"),
        (BRANCH, "Branch is"),
        (EXPORT, "Export (party outside India)"),
        (PARTY, "Customer or supplier is"),
        (ITEM_GROUP, "Every line's item is in item group"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="number_formats")
    doc_type = models.CharField(max_length=30)
    name = models.CharField(max_length=60, blank=True)
    rule = models.CharField(max_length=20, choices=RULES, default=DEFAULT, blank=True)
    branch = models.ForeignKey(
        Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="number_formats"
    )
    party = models.ForeignKey(
        "Party", null=True, blank=True, on_delete=models.PROTECT, related_name="number_formats"
    )
    item_group = models.ForeignKey(
        ItemGroup, null=True, blank=True, on_delete=models.PROTECT, related_name="number_formats"
    )
    # Rules are tried from the lowest position up; the Default comes last.
    position = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    prefix = models.CharField(max_length=20)
    width = models.PositiveSmallIntegerField(default=5)

    class Meta:
        ordering = ["company", "doc_type", "position", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "doc_type"],
                condition=models.Q(rule=""),
                name="number_format_one_default",
            ),
            models.UniqueConstraint(
                fields=["company", "doc_type", "branch"],
                condition=models.Q(rule="branch"),
                name="number_format_one_per_branch",
            ),
            models.UniqueConstraint(
                "company", "doc_type", Lower("name"), name="number_format_name_unique"
            ),
            # Two series must never hand out the same number.
            models.UniqueConstraint("company", Lower("prefix"), name="number_format_prefix_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.doc_type} ({self.name or 'Default'})"


class NumberCounter(models.Model):
    """The last number handed out by a format in one fiscal year."""

    format = models.ForeignKey(NumberFormat, on_delete=models.CASCADE, related_name="counters")
    year = models.ForeignKey(FiscalYear, on_delete=models.PROTECT, related_name="number_counters")
    last = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["format", "year"], name="number_counter_per_year"),
        ]

    def __str__(self) -> str:
        return f"{self.format} {self.year}: {self.last}"


class Notification(models.Model):
    """A message for one person, shown under the bell in the top menu: for
    example an over-receipt on a goods receipt, for the Purchase team and the
    Owner (Sidharth, 2026-11-07)."""

    user = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="notifications"
    )
    company = models.ForeignKey(
        Company, null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    title = models.CharField(max_length=150)
    body = models.TextField(blank=True)
    link = models.CharField(max_length=200, blank=True)  # a screen, e.g. #/companies/1/...
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "read_at"])]

    def __str__(self) -> str:
        return self.title


class Attachment(models.Model):
    """A file kept with an entry (a purchase order, a goods receipt…): the
    supplier's challan, the lorry receipt, a photo of the cartons. Every entry
    screen has an "Attachments" section (Sidharth, 2026-11-15); files may be
    added after Submit too. Kept in the tenant's own database, like party
    documents."""

    MAX_SIZE = 10 * 1024 * 1024
    KINDS = [
        ("challan", "Supplier's challan"),
        ("invoice", "Supplier's invoice"),
        ("lr", "Lorry receipt (LR)"),
        ("eway", "E-way bill"),
        ("photo", "Photo"),
        ("quotation", "Quotation"),
        ("coa", "Certificate of analysis"),
        ("einvoice", "e-Invoice"),
        ("other", "Other"),
    ]

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="+")
    record_type = models.CharField(max_length=30)  # as in the audit log, e.g. "goods_receipt"
    record_id = models.PositiveBigIntegerField()
    kind = models.CharField(max_length=10, choices=KINDS, default="other")
    filename = models.CharField(max_length=200)
    content_type = models.CharField(max_length=100, blank=True)
    size = models.PositiveIntegerField()
    data = models.BinaryField()
    added_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Who added it when no person did: "GST Portal" for the e-invoice and
    # e-way bill PDFs fetched from the portal (core/gst_portal.py).
    source = models.CharField(max_length=30, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        indexes = [models.Index(fields=["record_type", "record_id"])]

    def __str__(self) -> str:
        return self.filename


class RecordShare(models.Model):
    """An entry shared with a person (Sidharth, 2026-12-08, preview
    mockups/role-dashboards/2): the "Share With" box on every screen. The person
    then counts it as their own on their home page and gets a bell notice.
    Sharing only shows; it never lets anyone change what their role may not."""

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="+")
    record_type = models.CharField(max_length=30)  # as for attachments, e.g. "sales_order"
    record_id = models.PositiveBigIntegerField()
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="+")
    shared_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    shared_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        indexes = [
            models.Index(fields=["record_type", "record_id"]),
            models.Index(fields=["user", "record_type"]),
        ]
        constraints = [
            models.UniqueConstraint("record_type", "record_id", "user", name="record_share_once")
        ]

    def __str__(self) -> str:
        return f"{self.record_type} {self.record_id} with {self.user_id}"


class MailAccount(models.Model):
    """The company's own mailbox that MyERP sends mail from (Sidharth,
    2026-11-15): one shared mailbox, such as purchase@…, on Google Workspace
    or any provider that allows sending by SMTP. The password (for Google, an
    "app password") is kept locked with the server's key (core/secrets.py)
    and never sent back to a screen."""

    company = models.OneToOneField(Company, on_delete=models.CASCADE, related_name="mail_account")
    from_name = models.CharField(max_length=100, blank=True)  # e.g. "Apurvam Purchase"
    address = models.EmailField()
    host = models.CharField(max_length=100, default="smtp.gmail.com")
    port = models.PositiveIntegerField(default=587)
    username = models.CharField(max_length=150, blank=True)  # blank: the address
    password = models.TextField(blank=True)  # locked
    updated_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)
    last_test_ok_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return self.address


class GstPortalLogin(models.Model):
    """A GSTIN's API login for the government e-invoice and e-way bill portals
    (Admin › GST Portal Access, Sidharth 2026-12-01). The API user is made by
    the taxpayer on einvoice1.gst.gov.in (and the e-way bill portal) with our
    GSP as the provider; MyERP reaches the portal through that GSP
    (core/gst_portal.py). One per GSTIN: the company's own and each branch's.
    Passwords are kept locked with the server's key (core/secrets.py) and
    never sent back to a screen. The e-way bill login is needed only where it
    differs from the e-invoice one."""

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="gst_logins")
    gstin = models.CharField(max_length=15, unique=True)
    username = models.CharField(max_length=60)
    password = models.TextField()  # locked
    eway_username = models.CharField(max_length=60, blank=True)
    eway_password = models.TextField(blank=True)  # locked
    updated_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)
    last_test_ok_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["gstin"]

    def __str__(self) -> str:
        return self.gstin


class GstApiCall(models.Model):
    """One call MyERP made to the GSP for the GST portals (core/gst_portal.py),
    kept to track usage against the GSP's bill (Sidharth, 2026-12-01). Shown by
    month and kind on Admin › GST Portal Access. Never changed."""

    KINDS = [
        ("gsp_sign_in", "GSP sign in"),
        ("portal_sign_in", "Portal sign in"),
        ("make_einvoice", "Make e-invoice"),
        ("get_einvoice", "Fetch e-invoice"),
        ("get_eway", "Fetch e-way bill"),
        ("eway_pdf", "e-Way bill PDF"),
        ("einvoice_pdf", "e-Invoice PDF"),
        ("update_eway", "Update vehicle"),
        ("update_transporter", "Update transporter"),
        ("extend_eway", "Extend e-way bill"),
        ("cancel_eway", "Cancel e-way bill"),
        ("cancel_einvoice", "Cancel e-invoice"),
        ("gstin_lookup", "GSTIN lookup"),
        ("bank_verify", "Bank account check"),
        ("csi_otp", "Challan download OTP"),
        ("csi_download", "Challan download"),
        ("traces_login", "TRACES login saved"),
        ("form131_job", "Form 131 request"),
        ("form131_status", "Form 131 check"),
    ]

    company = models.ForeignKey(
        Company, null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    gstin = models.CharField(max_length=15, blank=True)
    kind = models.CharField(max_length=20, choices=KINDS)
    ok = models.BooleanField(default=True)
    message = models.CharField(max_length=300, blank=True)
    record = models.CharField(max_length=60, blank=True)  # e.g. the invoice number
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self) -> str:
        return f"{self.kind} {self.at:%Y-%m-%d %H:%M}"


class ImportJob(models.Model):
    """A file being imported in steps (Sidharth, 2026-11-26: big files with a
    progress bar). "Check file" reads it once and keeps its sheets here; the
    screen then asks for one step at a time: compare a slice of rows with
    MyERP, then check and save the rows that change, a few at a time, so no
    request runs long however big the file. One per person at a time."""

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="+")
    master = models.CharField(max_length=40)
    company = models.ForeignKey(
        Company, null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    file_name = models.CharField(max_length=200, blank=True)
    # The file's sheets as read, gzip-compressed JSON: [[title, rows], ...].
    tables = models.BinaryField()
    rows = models.PositiveIntegerField(default=0)  # rows on the main sheet
    compared = models.PositiveIntegerField(default=0)  # rows compared so far
    # Row numbers (as Excel shows them) that add or change a record, in order.
    todo = models.JSONField(default=list)
    done = models.PositiveIntegerField(default=0)  # how many of `todo` are saved
    # new / changed / same counts and the first changes, for the screen.
    summary = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.master} import {self.pk}"


class PartyVerification(models.Model):
    """Where a customer or supplier stands in checking its details with it
    (Sidharth, 2026-12-03, preview mockups/party-verification): it is mailed its
    own details in Excel, confirms or corrects them and sends the file back, or
    is called. A party with no row has not been sent anything yet. One row per
    party, shared by every company; the company that sent the mail is kept for
    the reminders. See core/party_verification.py."""

    NOT_SENT, QUEUED, SENT = "not_sent", "queued", "sent"
    REPLIED, TO_CALL, VERIFIED, ON_HOLD = "replied", "to_call", "verified", "on_hold"
    STATUSES = [
        (NOT_SENT, "Not Sent"),
        (QUEUED, "Queued To Send"),
        (SENT, "Sent, Waiting"),
        (REPLIED, "Replied, To Check"),
        (TO_CALL, "No Reply, To Call"),
        (VERIFIED, "Verified"),
        (ON_HOLD, "On Hold"),
    ]

    party = models.OneToOneField(Party, on_delete=models.CASCADE, related_name="verification")
    status = models.CharField(max_length=10, choices=STATUSES, default=NOT_SENT)
    # Written into the Excel file (hidden), so a returned file finds its party.
    token = models.CharField(max_length=32, unique=True)
    company = models.ForeignKey(
        Company, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    queued_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    sent_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    sent_to = models.JSONField(default=list, blank=True)
    reminders = models.PositiveSmallIntegerField(default=0)
    last_mail_at = models.DateTimeField(null=True, blank=True)
    failed = models.CharField(max_length=200, blank=True)  # why the last mail did not go
    replied_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    held_at = models.DateTimeField(null=True, blank=True)
    # Why the party is On Hold: "" its details are not verified, "payment" the
    # Owner held it for long-overdue bills (Collections, selling/collection_hold.py),
    # and the status to go back to when that hold is lifted.
    held_for = models.CharField(max_length=10, blank=True)
    status_before_hold = models.CharField(max_length=10, blank=True)
    last_note = models.CharField(max_length=300, blank=True)

    def __str__(self) -> str:
        return f"{self.party} · {self.get_status_display()}"


class PartyVerificationNote(models.Model):
    """A call, a note or a change of status in a party's verification, newest
    first on its screen; never changed or deleted."""

    CALL, NOTE, STATUS = "call", "note", "status"
    KINDS = [(CALL, "Call"), (NOTE, "Note"), (STATUS, "Status")]

    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="verification_notes")
    at = models.DateTimeField(auto_now_add=True)
    by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    kind = models.CharField(max_length=10, choices=KINDS, default=NOTE)
    spoke_to = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    text = models.TextField(blank=True)

    class Meta:
        ordering = ["-at", "-id"]

    def __str__(self) -> str:
        return f"{self.get_kind_display()}: {self.text[:40]}"


class PartyVerificationReply(models.Model):
    """A returned verification file (Sidharth, 2026-12-03, preview
    mockups/party-verification/3): the file as received, and what it asks to
    change. A person ticks the changes to use and applies them, which marks the
    party verified. See core/party_replies.py."""

    PENDING, APPLIED = "pending", "applied"
    STATUSES = [(PENDING, "To Check"), (APPLIED, "Applied")]

    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="verification_replies")
    received_at = models.DateTimeField(auto_now_add=True)
    received_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    file_name = models.CharField(max_length=200)
    data = models.BinaryField()
    # [{"key", "area", "label", "old", "new", ...}], as read from the file
    changes = models.JSONField(default=list, blank=True)
    checked_by = models.CharField(max_length=100, blank=True)
    confirmed = models.BooleanField(default=False)  # "Yes, checked" picked
    status = models.CharField(max_length=10, choices=STATUSES, default=PENDING)
    applied_at = models.DateTimeField(null=True, blank=True)
    applied_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    applied = models.JSONField(default=list, blank=True)  # the keys used

    class Meta:
        ordering = ["-received_at", "-id"]

    def __str__(self) -> str:
        return f"{self.party} · {self.file_name}"


class VerificationSettings(models.Model):
    """The group's rules for chasing parties that have not replied (one row)."""

    remind_first = models.PositiveSmallIntegerField(default=7, validators=[MinValueValidator(1)])
    remind_second = models.PositiveSmallIntegerField(default=14, validators=[MinValueValidator(1)])
    to_call_days = models.PositiveSmallIntegerField(default=15, validators=[MinValueValidator(1)])
    auto_hold = models.BooleanField(default=True)
    hold_days = models.PositiveSmallIntegerField(default=21, validators=[MinValueValidator(1)])
    # Verified parties are asked again after this many months; blank = never.
    reverify_months = models.PositiveSmallIntegerField(
        null=True, blank=True, default=12, validators=[MinValueValidator(1)]
    )
    # Mails a run of the hourly scheduler may send, so the mailbox is not blocked.
    per_hour = models.PositiveSmallIntegerField(
        default=200, validators=[MinValueValidator(1), MaxValueValidator(1000)]
    )

    def __str__(self) -> str:
        return "Verification Settings"

    @classmethod
    def current(cls) -> "VerificationSettings":
        return cls.objects.order_by("pk").first() or cls.objects.create()


class MigrationLink(models.Model):
    """Which MyERP record a record of the program a customer left became
    (Migration Tools): ERPNext's Customer "Fresh Mart" is party 412. Imports
    find their records again by it, so running one twice changes nothing, and
    later imports (the entries) find the party an ERPNext entry names."""

    source = models.CharField(max_length=20)  # "erpnext"
    doctype = models.CharField(max_length=60)  # ERPNext's own: "Customer", "Supplier"
    name = models.CharField(max_length=200)  # its ID there
    record_type = models.CharField(max_length=40)  # "party"
    record_id = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source", "doctype", "name"], name="migration_link_unique"
            )
        ]

    def __str__(self) -> str:
        return f"{self.source} {self.doctype} {self.name}"


class ErpnextEntry(models.Model):
    """A submitted ERPNext entry brought across as it was posted (Sidharth chose
    "faithful copies", 2026-12-02; preview mockups/erpnext-entries/2): ERPNext's
    own number and date, the party and bill, its item lines, and exactly the
    ledger and stock lines ERPNext posted, values included. Read only: it can
    be cancelled (Remove This Month), never changed. Posts through the posting
    engine like any entry, so ledgers, stock and batches show it."""

    POSTED, CANCELLED = "posted", "cancelled"
    STATUSES = [(POSTED, "Posted"), (CANCELLED, "Cancelled")]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="erpnext_entries")
    # The branch its ledger lines post in; stock lines post in their own store's branch.
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="erpnext_entries")
    doctype = models.CharField(max_length=60)  # ERPNext's: "Purchase Invoice", "Stock Entry"
    purpose = models.CharField(max_length=60, blank=True)  # a Stock Entry's: "Manufacture"
    number = models.CharField(max_length=140)
    posting_date = models.DateField()
    party = models.ForeignKey(
        "Party", null=True, blank=True, on_delete=models.PROTECT, related_name="erpnext_entries"
    )
    party_name = models.CharField(max_length=150, blank=True)
    bill_no = models.CharField(max_length=140, blank=True)
    bill_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    grand_total = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    remarks = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default=POSTED)
    cancel_reason = models.CharField(max_length=200, blank=True)
    imported_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    imported_at = models.DateTimeField(auto_now_add=True)
    # The month import that brought it (None for one made otherwise).
    month = models.ForeignKey(
        "ErpnextMonth", null=True, blank=True, on_delete=models.PROTECT, related_name="entries"
    )

    class Meta:
        constraints = [
            # A month taken out again (cancelled) can be imported once more.
            models.UniqueConstraint(
                fields=["company", "doctype", "number"],
                condition=models.Q(status="posted"),
                name="erpnext_entry_unique",
            )
        ]

    def __str__(self) -> str:
        return self.number


class ErpnextEntryItem(models.Model):
    """An item line as ERPNext showed it (for reading; the stock lines post)."""

    entry = models.ForeignKey(ErpnextEntry, on_delete=models.CASCADE, related_name="items")
    item = models.ForeignKey(
        Item, null=True, blank=True, on_delete=models.PROTECT, related_name="erpnext_lines"
    )
    item_code = models.CharField(max_length=140, blank=True)
    item_name = models.CharField(max_length=200, blank=True)
    batch = models.ForeignKey(
        "Batch", null=True, blank=True, on_delete=models.PROTECT, related_name="erpnext_lines"
    )
    qty = models.DecimalField(max_digits=18, decimal_places=6, default=0)
    unit = models.CharField(max_length=40, blank=True)
    rate = models.DecimalField(max_digits=18, decimal_places=6, default=0)
    amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    tax_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return self.item_code or self.item_name


class ErpnextEntryLedgerLine(models.Model):
    """A GL line exactly as ERPNext posted it. `against` is the bill it settles
    (ERPNext's against voucher), for bill-wise balances."""

    entry = models.ForeignKey(ErpnextEntry, on_delete=models.CASCADE, related_name="gl_lines")
    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="erpnext_lines")
    debit = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    credit = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    remarks = models.CharField(max_length=250, blank=True)
    against = models.CharField(max_length=140, blank=True)
    account = models.CharField(max_length=140, blank=True)  # ERPNext's account, for the check

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return str(self.ledger_id)


class ErpnextEntryStockLine(models.Model):
    """A stock ledger line exactly as ERPNext posted it: signed quantity (+ in,
    - out) and signed value."""

    entry = models.ForeignKey(ErpnextEntry, on_delete=models.CASCADE, related_name="stock_lines")
    item = models.ForeignKey(Item, on_delete=models.PROTECT, related_name="erpnext_stock_lines")
    location = models.ForeignKey(
        WarehouseLocation, on_delete=models.PROTECT, related_name="erpnext_stock_lines"
    )
    batch = models.ForeignKey(
        "Batch", null=True, blank=True, on_delete=models.PROTECT, related_name="erpnext_stock_lines"
    )
    qty = models.DecimalField(max_digits=18, decimal_places=6)
    value = models.DecimalField(max_digits=18, decimal_places=2)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return str(self.item_id)


class ErpnextMonth(models.Model):
    """One month of ERPNext entries brought across by Admin › Migration Tools ›
    Entries From ERPNext (preview mockups/erpnext-entries/1, approved
    2026-12-03): checked, then imported step by step, oldest month first, and
    compared with ERPNext's own trial balance and stock balance at the month
    end. Only the latest month can be taken out again ("Remove This Month")."""

    IMPORTING, STOPPED, IMPORTED, REMOVING, REMOVED = (
        "importing",
        "stopped",
        "imported",
        "removing",
        "removed",
    )
    STATUSES = [
        (IMPORTING, "Importing"),
        (STOPPED, "Stopped"),
        (IMPORTED, "Imported"),
        (REMOVING, "Removing"),
        (REMOVED, "Removed"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="erpnext_months")
    month = models.DateField()  # its first day
    status = models.CharField(max_length=10, choices=STATUSES, default=IMPORTING)
    file_name = models.CharField(max_length=200, blank=True)
    # The checked entries, every name already found (core.erpnext_months), and
    # ERPNext's own balances at the month end; the import works through them.
    data = models.JSONField(default=dict)
    total = models.PositiveIntegerField(default=0)
    done = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True)  # why the import stopped
    check_result = models.JSONField(default=dict)  # the month-end comparison
    created_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["month", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["company", "month"],
                condition=~models.Q(status="removed"),
                name="erpnext_month_once",
            )
        ]

    def __str__(self) -> str:
        return f"{self.month:%B %Y}"


class ReportSchedule(models.Model):
    """A report mailed on a schedule (Sidharth, 2026-12-05/06, previews
    mockups/report-schedules): "Schedule Email…" in a report's Actions menu
    keeps the report's filters, a period that moves with each mail, how often
    it goes, who gets it and from which company's mailbox. Any number of
    schedules per report and per customer. The hourly scheduler sends the due
    ones (core/report_schedules.py); each mail is made with the rights of the
    person who made the schedule, checked again every time."""

    DAILY, WEEKLY, MONTHLY, QUARTERLY, YEARLY = "daily", "weekly", "monthly", "quarterly", "yearly"
    FREQUENCIES = [
        (DAILY, "Daily"),
        (WEEKLY, "Weekly"),
        (MONTHLY, "Monthly"),
        (QUARTERLY, "Quarterly"),
        (YEARLY, "Yearly"),
    ]
    PDF, EXCEL, BOTH = "pdf", "excel", "both"
    ATTACH = [(PDF, "PDF"), (EXCEL, "Excel"), (BOTH, "Both")]

    name = models.CharField(max_length=120)
    report = models.CharField(max_length=60)  # a key in core/report_kinds.py
    # The company the report is for; blank for a report of the whole group.
    company = models.ForeignKey(
        Company, null=True, blank=True, on_delete=models.CASCADE, related_name="+"
    )
    params = models.JSONField(default=dict, blank=True)  # the screen's filters, no dates
    period = models.CharField(max_length=20)
    fixed_from = models.DateField(null=True, blank=True)
    fixed_to = models.DateField(null=True, blank=True)
    frequency = models.CharField(max_length=10, choices=FREQUENCIES, default=DAILY)
    weekday = models.PositiveSmallIntegerField(default=0)  # Monday 0 … Sunday 6
    month_day = models.PositiveSmallIntegerField(default=1)  # 0: the last day
    month = models.PositiveSmallIntegerField(default=4)  # for Yearly
    hour = models.PositiveSmallIntegerField(default=9, validators=[MaxValueValidator(23)])
    # [{"kind": "user"|"role"|"contact"|"email", "id": …, "email": …, "label": …}]
    send_to = models.JSONField(default=list, blank=True)
    send_from = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+")
    attach = models.CharField(max_length=5, choices=ATTACH, default=PDF)
    skip_empty = models.BooleanField(default=True)
    paused = models.BooleanField(default=False)
    made_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="+")
    made_at = models.DateTimeField(auto_now_add=True)
    next_due_at = models.DateTimeField(null=True, blank=True)
    last_sent_at = models.DateTimeField(null=True, blank=True)
    last_status = models.CharField(max_length=10, blank=True)  # sent, skipped, failed
    last_note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["name", "id"]
        indexes = [models.Index(fields=["paused", "next_due_at"])]

    def __str__(self) -> str:
        return self.name


class ReportMail(models.Model):
    """One run of a schedule: sent, skipped (empty report) or failed, with why."""

    SENT, SKIPPED, FAILED, TEST = "sent", "skipped", "failed", "test"

    schedule = models.ForeignKey(ReportSchedule, on_delete=models.CASCADE, related_name="mails")
    at = models.DateTimeField()
    period = models.CharField(max_length=60)
    to = models.JSONField(default=list, blank=True)  # the addresses it went to
    rows = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-at", "-id"]

    def __str__(self) -> str:
        return f"{self.schedule} {self.at:%d-%m-%Y %H:%M} {self.status}"


class QualityCheckList(models.Model):
    """Masters > Quality Check Lists (Sidharth, 2026-12-12, mockups/quality-
    receiving/1): a named list of checks made on goods received. An item ticked
    "Quality check on receipt" uses its own list or its item group's; a supplier
    may add extra checks; the company's "Receipt Checks" list is answered on every
    goods receipt. One list for the whole group. Only an Owner adds or changes
    one. Never deleted, only disabled."""

    ROOT, ALL, FIXED, PERCENT = "root", "all", "fixed", "percent"
    SAMPLES = [
        (ROOT, "√n + 1 (n = packages received)"),
        (ALL, "All packages"),
        (FIXED, "A fixed number"),
        (PERCENT, "A share of the packages (%)"),
    ]

    name = models.CharField(max_length=100)
    sample_rule = models.CharField(max_length=8, choices=SAMPLES, default=ROOT)
    # The number (FIXED) or per cent (PERCENT) of packages to open.
    sample_value = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    # Who may submit the inspection; empty: anyone with Quality rights.
    checked_by_role = models.ForeignKey(
        "accounts.Role", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    notes = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="quality_check_list_name_unique")
        ]

    def __str__(self) -> str:
        return self.name


class QualityCheck(models.Model):
    """One check of a Quality Check List: how it is checked and what passes."""

    PASS_FAIL, READING, CHOICE, DOCUMENT = "pass_fail", "reading", "choice", "document"
    KINDS = [
        (PASS_FAIL, "Pass / Fail"),
        (READING, "Reading"),
        (CHOICE, "Choice"),
        (DOCUMENT, "Document"),
    ]

    check_list = models.ForeignKey(
        QualityCheckList, on_delete=models.CASCADE, related_name="checks"
    )
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=10, choices=KINDS, default=PASS_FAIL)
    # How to check it, shown under the name ("Moisture meter, top and middle of bag").
    description = models.CharField(max_length=200, blank=True)
    # A reading passes from min to max, both included; either may be empty.
    min_value = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    max_value = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    unit = models.CharField(max_length=20, blank=True)
    # A choice check's answers, comma separated; the first one passes.
    choices = models.CharField(max_length=300, blank=True)
    each_package = models.BooleanField(default=False)
    must_pass = models.BooleanField(default=False)
    photo = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return self.name


class ExportDeclaration(models.Model):
    """Masters > ImExp > Export Declarations (Sidharth, 2026-12-17, previews
    mockups/export-docs/8-9): a page of our own wording, written once, with
    blanks such as {invoice_no} filled from the invoice. "Print With" decides
    when it prints from an export invoice ("Print ▾ › Declarations"); a
    customer's Export box ticks the ones that buyer asks for. One list for the
    whole group; never deleted, only disabled."""

    CUSTOMS, BUYER, BOTH = "customs", "buyer", "both"
    ADDRESSED = [(CUSTOMS, "Customs"), (BUYER, "Buyer"), (BOTH, "Buyer / Customs")]
    ALWAYS, ASKED, FACTORY, LICENCE, COUNTRIES = (
        "always",
        "asked",
        "factory",
        "licence",
        "countries",
    )
    PRINT_WITH = [
        (ALWAYS, "Every export invoice"),
        (ASKED, "When the customer asks"),
        (FACTORY, "When factory stuffed"),
        (LICENCE, "When a line is under a licence"),
        (COUNTRIES, "For chosen countries"),
    ]
    NONE, ITEMS, BATCHES = "none", "items", "batches"
    TABLES = [
        (NONE, "No items table"),
        (ITEMS, "Description, HS Code, Qty"),
        (BATCHES, "Description, HS Code, Qty, Batch"),
    ]
    SIGNER, BLANK = "signer", "blank"
    SIGNED_BY = [
        (SIGNER, "Authorised Signatory (person who prints)"),
        (BLANK, "Authorised Signatory (name left blank)"),
    ]

    name = models.CharField(max_length=100)
    addressed_to = models.CharField(max_length=10, choices=ADDRESSED, default=CUSTOMS)
    print_with = models.CharField(max_length=10, choices=PRINT_WITH, default=ASKED)
    # For "For chosen countries": country names, one per line.
    countries = models.TextField(blank=True)
    text = models.TextField()
    items_table = models.CharField(max_length=10, choices=TABLES, default=ITEMS)
    signed_by = models.CharField(max_length=10, choices=SIGNED_BY, default=SIGNER)
    copies = models.PositiveSmallIntegerField(default=1)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="export_declaration_name_unique")
        ]

    def __str__(self) -> str:
        return self.name
