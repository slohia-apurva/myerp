from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Lower

slug_validator = RegexValidator(
    r"^[a-z][a-z0-9-]{1,38}[a-z0-9]$",
    "Use 3-40 lowercase letters, digits or hyphens, starting with a letter.",
)


class Tenant(models.Model):
    """A customer: one group of companies with its own database and users.

    Lives in the platform database. Everything the tenant owns (companies,
    users, masters, ledgers) lives in the tenant's own database.
    """

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    slug = models.CharField(max_length=40, unique=True, validators=[slug_validator])
    name = models.CharField(max_length=200)
    db_name = models.CharField(max_length=63, unique=True)
    # Blank host/port = same PostgreSQL server as the platform database.
    # A large tenant moves to its own server by filling these in.
    db_host = models.CharField(max_length=255, blank=True)
    db_port = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    # Admin > Migration Tools (imports from ERPNext and the like): on while a
    # customer moves its data in, unticked by platform admins after cutover
    # (Sidharth, 2026-11-21).
    migration_tools = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # The day the customer starts on MyERP: monthly or yearly billing will
    # count from it (Sidharth, 2026-12-01). Blank only on customers added
    # before the Owner Console.
    start_date = models.DateField(null=True, blank=True)

    # The customer's main contact, shown and searched on the Owner Console.
    contact_name = models.CharField(max_length=150, blank=True)
    contact_email = models.EmailField(blank=True)
    contact_mobile = models.CharField(max_length=20, blank=True)

    # The customer's company details, for MyERP's own invoices and KYC.
    CONSTITUTIONS = [
        ("proprietorship", "Proprietorship"),
        ("partnership", "Partnership firm"),
        ("llp", "LLP"),
        ("private_limited", "Private limited company"),
        ("public_limited", "Public limited company"),
        ("opc", "One person company"),
        ("other", "Other (trust, society, HUF)"),
    ]
    legal_name = models.CharField(max_length=200, blank=True)
    constitution = models.CharField(max_length=20, choices=CONSTITUTIONS, blank=True)
    gstin = models.CharField(max_length=15, blank=True)
    pan = models.CharField(max_length=10, blank=True)
    cin = models.CharField(max_length=21, blank=True)  # CIN, or LLPIN for an LLP
    billing_email = models.EmailField(blank=True)
    address = models.CharField(max_length=300, blank=True)
    pincode = models.CharField(max_length=6, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state_code = models.CharField(max_length=2, blank=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self) -> str:
        return self.slug

    @property
    def db_alias(self) -> str:
        return "tenant_" + self.slug.replace("-", "_")


class HsnCode(models.Model):
    """An HSN (goods) or SAC (services) code with its description. One central
    list for every tenant (decision: global masters live in the platform
    database), searched as people type an item's HSN and read-only to them.
    Loaded with `manage.py import_hsn`. The GST rate belongs to a separate
    dated master."""

    hsn_code = models.CharField(max_length=8, unique=True)
    description = models.CharField(max_length=500)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["hsn_code"]

    def __str__(self) -> str:
        return f"{self.hsn_code} {self.description}"

    def clean(self):
        if not self.hsn_code.isdigit() or len(self.hsn_code) not in (2, 4, 6, 8):
            raise ValidationError({"hsn_code": "An HSN code is 2, 4, 6 or 8 digits."})


class State(models.Model):
    """A GST state or union territory. One central list for every tenant."""

    code = models.CharField(max_length=2, unique=True)
    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.code} {self.name}"


class Country(models.Model):
    """A country (ISO 3166-1 alpha-2 code). One central list for every tenant."""

    code = models.CharField(max_length=2, unique=True)
    name = models.CharField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "countries"

    def __str__(self) -> str:
        return self.name


class Port(models.Model):
    """A sea port, airport, inland container depot or land border post that goods
    are shipped from or to (Sidharth, 2026-12-17, export documents). One central
    list for every tenant. Indian ports carry their customs code (INCCU1 Kolkata
    Sea, INDEL4 Delhi Air); others their UN/LOCODE (DEHAM Hamburg). Both start
    with the country's 2-letter code."""

    SEA, AIR, ICD, LAND = "sea", "air", "icd", "land"
    KINDS = [
        (SEA, "Sea port"),
        (AIR, "Airport"),
        (ICD, "Inland container depot"),
        (LAND, "Land border"),
    ]

    code = models.CharField(max_length=6, unique=True)
    name = models.CharField(max_length=100)
    country = models.ForeignKey(Country, on_delete=models.PROTECT, related_name="ports")
    kind = models.CharField(max_length=4, choices=KINDS, default=SEA)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.code} · {self.name}"


class PinCode(models.Model):
    """An Indian PIN code with its city and state. One central list for every
    tenant; typing a PIN on a party form fills the state from it. Loaded with
    `manage.py import_pins`."""

    pin = models.CharField(max_length=6, unique=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.ForeignKey(State, null=True, blank=True, on_delete=models.PROTECT)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["pin"]

    def __str__(self) -> str:
        return f"{self.pin} {self.city}"


class CourierPin(models.Model):
    """Whether a carrier delivers to a PIN code, and its out-of-delivery-area
    (ODA) flag. One row per carrier and PIN, so lists from other couriers sit
    beside the first and are merged by PIN."""

    carrier = models.ForeignKey("Carrier", on_delete=models.PROTECT, related_name="pins")
    pin = models.ForeignKey(PinCode, on_delete=models.CASCADE, related_name="couriers")
    oda = models.BooleanField(null=True, blank=True)  # blank = not known
    dispatch_center = models.CharField(max_length=120, blank=True)
    origin_center = models.CharField(max_length=120, blank=True)
    return_center = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["carrier__name", "pin_id"]
        constraints = [
            models.UniqueConstraint(fields=["carrier", "pin"], name="one_row_per_courier_pin")
        ]

    def __str__(self) -> str:
        return f"{self.carrier} {self.pin_id}"


class GstRate(models.Model):
    """A GST rate (0, 5, 18...) offered when setting an item's rate. One central
    list for every tenant, read-only to them, like HSN codes. Items keep their
    own dated history of which rate applied from when (core.ItemGstRate); this
    list only says which rates exist. Never deleted, only disabled."""

    rate = models.DecimalField(max_digits=5, decimal_places=2, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["rate"]

    def __str__(self) -> str:
        return self.label

    @property
    def label(self) -> str:
        return f"GST {self.rate.normalize():f}%"


class GstUnit(models.Model):
    """A GST unit quantity code (UQC: KGS, NOS, PCS ...) as GST returns and
    e-invoices accept it. One central list for every tenant, kept by platform
    admins (Sidharth, 2026-11-23); each tenant unit picks its code from it
    (core.Unit.gst_code). Never deleted, only disabled."""

    code = models.CharField(max_length=3, unique=True)
    name = models.CharField(max_length=60)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.code} ({self.name})"


class TdsSection(models.Model):
    """A TDS section (194C, 194J(b), 194Q...) with its rates and limits from a
    date. One central dated list for every tenant, read-only to them, like GST
    rates: a change in the law is a new row with its own "from" date, and a
    bill uses the row in force on its date. Tenants keep only the code (on a
    supplier, item, ledger or bill line). Rates are percentages; limits are
    rupees and blank when the section has none."""

    code = models.CharField(max_length=12)
    name = models.CharField(max_length=120)
    # The Income-tax Act 2025's reference for the same payment, when known.
    new_code = models.CharField(max_length=40, blank=True)
    # The code the challan and the TDS return ask for (Income-tax Act 2025);
    # a second one for an individual or HUF where the Act gives one (194C).
    payment_code = models.CharField(max_length=12, blank=True)
    payment_code_individual = models.CharField(max_length=12, blank=True)
    valid_from = models.DateField()
    rate_other = models.DecimalField(max_digits=6, decimal_places=3)  # company, firm, others
    rate_individual = models.DecimalField(max_digits=6, decimal_places=3)  # individual, HUF
    rate_no_pan = models.DecimalField(max_digits=6, decimal_places=3)
    bill_limit = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    year_limit = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    # TDS only on what the year passes the limit by (194Q), not on the whole year.
    above_limit_only = models.BooleanField(default=False)
    # Purchase of goods (194Q): used for goods only when the company ticks it.
    for_goods = models.BooleanField(default=False)
    # Interest for deducting late, % a month or part of one, from the date TDS
    # was due to be deducted to the date it is (shown on a TDS Adjustment).
    late_interest = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("1"))
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code", "-valid_from"]
        constraints = [
            models.UniqueConstraint(fields=["code", "valid_from"], name="tds_section_once_a_date")
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.name}"


class GstRule(models.Model):
    """A GST compliance limit from a date (Sidharth, 2026-12-16, preview
    mockups/einvoice-eway-status/1: "rules come from dated settings, not code").
    One central dated list for every tenant, read-only to them, like GST rates: a
    change in the law is a new row with its own "from" date.

    eway_limit: an e-way bill is needed for goods worth more than this (rupees);
    irn_days: an e-invoice must be reported within these days of the invoice
    (for a turnover of ₹10 crore or more); irn_cancel_hours: an IRN can be
    cancelled on the portal only within these hours of being made.

    Also one Income-tax limit kept the same way (Receipt entry, 2026-12-18):
    cash_receipt_limit: cash of this much or more from one person in a day is
    not allowed (s.269ST, ₹2,00,000 from 1 April 2017)."""

    EWAY_LIMIT, IRN_DAYS, IRN_CANCEL_HOURS = "eway_limit", "irn_days", "irn_cancel_hours"
    CASH_RECEIPT_LIMIT = "cash_receipt_limit"
    CODES = [
        (EWAY_LIMIT, "E-way bill needed above (₹)"),
        (IRN_DAYS, "Days to report an e-invoice"),
        (IRN_CANCEL_HOURS, "Hours to cancel an IRN"),
        (CASH_RECEIPT_LIMIT, "Cash from one person in a day refused from (₹)"),
    ]

    code = models.CharField(max_length=20, choices=CODES)
    valid_from = models.DateField()
    value = models.DecimalField(max_digits=18, decimal_places=2)

    class Meta:
        ordering = ["code", "-valid_from"]
        constraints = [
            models.UniqueConstraint(fields=["code", "valid_from"], name="gst_rule_once_a_date")
        ]

    def __str__(self) -> str:
        return f"{self.code} from {self.valid_from}"

    @classmethod
    def on(cls, code: str, day):
        """The value in force on the day, or None."""
        row = cls.objects.filter(code=code, valid_from__lte=day).order_by("-valid_from").first()
        return row.value if row else None


class Carrier(models.Model):
    """A courier, aggregator or transporter (Delhivery, Blue Dart, Shiprocket...).
    One central list for every tenant, read-only to them, like HSN codes; a
    tenant's own accounts with a carrier (B2C, B2B) live in its database
    (shipping.CourierAccount). Spec 06. The PIN serviceability rows of each
    courier point here too."""

    COURIER, AGGREGATOR, AIRLINE, TRANSPORTER = "courier", "aggregator", "airline", "transporter"
    KINDS = [
        (COURIER, "Courier"),
        (AGGREGATOR, "Aggregator (books with many couriers)"),
        (AIRLINE, "Airline or air cargo"),
        (TRANSPORTER, "Road transporter"),
    ]

    name = models.CharField(max_length=60)
    kind = models.CharField(max_length=12, choices=KINDS, default=COURIER)
    # A regular expression a tracking number must match, when the carrier's
    # format is known; blank accepts any letters, digits and hyphens.
    awb_pattern = models.CharField(max_length=120, blank=True)
    awb_hint = models.CharField(max_length=80, blank=True)  # e.g. "11 digits"
    # The carrier's public tracking page, with {awb} where the number goes.
    tracking_url = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True)
    # How MyERP talks to the carrier: not at all, tracking only, or booking too.
    # Each customer then supplies their own credentials, named in
    # `credential_fields` as a list of {key, label, secret}.
    NO_API, TRACKING, BOOKING = "none", "tracking", "booking"
    INTEGRATIONS = [
        (NO_API, "None"),
        (TRACKING, "Tracking only"),
        (BOOKING, "Booking and tracking"),
    ]
    integration = models.CharField(max_length=10, choices=INTEGRATIONS, default=NO_API)
    credential_fields = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="carrier_name_unique")]

    def __str__(self) -> str:
        return self.name


class CentralRequest(models.Model):
    """A customer's request to add an entry to a central list (an HSN or SAC code,
    a GST rate...), sent to the MyERP team from a "Request Addition" screen. The
    team adds the entry on the Central screen and marks the request Added."""

    HSN, GST_RATE = "hsn", "gst_rate"
    COUNTRY, PIN, PORT = "country", "pin", "port"
    KINDS = [
        (HSN, "HSN or SAC code"),
        (GST_RATE, "GST rate"),
        (COUNTRY, "Country"),
        (PIN, "PIN code"),
        (PORT, "Port"),
    ]
    OPEN, ADDED, DECLINED = "open", "added", "declined"
    STATUSES = [(OPEN, "Open"), (ADDED, "Added to the list"), (DECLINED, "Not needed")]

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="central_requests")
    kind = models.CharField(max_length=12, choices=KINDS)
    # The HSN code, GST rate, country name, PIN or port code asked for. A country's 2-letter
    # code is kept in `description`, as is a port's name; a PIN's city and GST state code in
    # `city` and `state_code`.
    entry = models.CharField(max_length=40)
    description = models.CharField(max_length=500, blank=True)
    note = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    state_code = models.CharField(max_length=2, blank=True)
    requested_by = models.CharField(max_length=254, blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default=OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # The requester has read the decision (the notice on their Home screen is dismissed).
    seen = models.BooleanField(default=False)

    class Meta:
        ordering = ["status", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                Lower("entry"),
                "kind",
                "tenant",
                condition=models.Q(status="open"),
                name="one_open_central_request_per_entry",
            )
        ]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} {self.entry}"


class CarrierRequest(models.Model):
    """A customer's transporter that is not in the central list of couriers.
    Saving such a transporter leaves a request here, with an optional note, so
    the MyERP team can add the courier to the central list (Central screen)."""

    OPEN, ADDED, DECLINED = "open", "added", "declined"
    STATUSES = [(OPEN, "Open"), (ADDED, "Added to the list"), (DECLINED, "Not needed")]

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="carrier_requests")
    name = models.CharField(max_length=200)
    gstin = models.CharField(max_length=15, blank=True)
    note = models.TextField(blank=True)
    requested_by = models.CharField(max_length=254, blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default=OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["status", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                "tenant",
                condition=models.Q(status="open"),
                name="one_open_carrier_request_per_name",
            )
        ]

    def __str__(self) -> str:
        return self.name


class TenantEvent(models.Model):
    """What the software owner did to a customer, shown as Activity on its
    Owner Console page: added, Migration Tools on or off, suspended (with the
    reason), reactivated. Never changed."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="events")
    at = models.DateTimeField(auto_now_add=True)
    by = models.CharField(max_length=254)  # the software owner's sign-in email
    action = models.CharField(max_length=60)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-at", "-id"]

    def __str__(self) -> str:
        return f"{self.tenant.slug}: {self.action}"


class TenantDocument(models.Model):
    """A KYC document of a customer (Sidharth, 2026-12-01): GST certificate, PAN
    card, incorporation certificate, signatory's ID, the signed MyERP agreement.
    Kept on MyERP's side in the platform database, seen only by the software
    owner on the Owner Console."""

    KINDS = [
        ("gst_certificate", "GST Registration Certificate"),
        ("pan_card", "PAN Card"),
        ("incorporation", "Certificate of Incorporation"),
        ("signatory_id", "Signatory's ID (Aadhaar / Passport)"),
        ("agreement", "Signed MyERP Agreement"),
        ("other", "Other"),
    ]
    MAX_SIZE = 10 * 1024 * 1024

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="documents")
    kind = models.CharField(max_length=20, choices=KINDS)
    filename = models.CharField(max_length=200)
    content_type = models.CharField(max_length=100, blank=True)
    size = models.PositiveIntegerField()
    data = models.BinaryField()
    added_by = models.CharField(max_length=254)
    added_at = models.DateTimeField(auto_now_add=True)
    checked_by = models.CharField(max_length=254, blank=True)
    checked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.tenant.slug}: {self.filename}"
