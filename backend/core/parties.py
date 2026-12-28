"""Customers and suppliers (decisions 0018, 0020).

A party is shared by every company in the group; each company that deals
with it has its own ledger under Sundry Debtors or Sundry Creditors
(Ledger.party), with its own balance, bills and credit limit.

The ledgers API reads and writes the party as `party` on the ledger, so one
Save on the ledger screen saves both, and the audit log shows the party's
changes in that ledger's entry. `party_id` links a new ledger to a party
another company already has; `also_in` adds the party's ledger to more
companies.
"""

import re
from datetime import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from audit import recorder
from core import duplicates, ifsc, quality
from core.locks import lock_status, refuse_key_changes
from core.models import (
    BILL_WISE_GROUP_CODES,
    CONTACT_KINDS,
    SWIFT_RE,
    CreditTerm,
    Currency,
    Item,
    Ledger,
    Party,
    PartyAddress,
    PartyBankAccount,
    PartyContact,
    PartyItemName,
    PartyProduct,
    PriceList,
    QualityCheckList,
    SalesPerson,
    TermsSet,
)
from core.numbering import next_number
from shipping.models import CourierAccount
from tenancy.models import PinCode, Port


def _upper(value: str) -> str:
    return value.strip().upper()


# An overseas customer's Export box (Sidharth, 2026-12-17, mockups/export-docs/1).
EXPORT_FIELDS = [
    "export_currency",
    "incoterm",
    "incoterm_place",
    "advance_percent",
    "export_payment",
    "export_payment_days",
    "port_of_discharge",
    "final_destination",
    "bl_consignee",
    "bl_originals",
    "buyer_bank",
    "buyer_bank_swift",
    "shipping_marks",
    "export_documents",
    "export_declarations",
]


def _check_export(party: Party, data: dict) -> None:
    """Tidies and checks the Export box: a port from the central list, a SWIFT code
    of the right shape, an advance of 100% at most, days only where they count."""
    errors = {}
    if "export_declarations" in data:
        from core.models import ExportDeclaration

        ids = list(dict.fromkeys(data["export_declarations"] or []))
        known = set(ExportDeclaration.objects.filter(pk__in=ids).values_list("pk", flat=True))
        if set(ids) - known:
            errors["export_declarations"] = ["Pick declarations from Export Declarations."]
        data["export_declarations"] = ids
    if "port_of_discharge" in data:
        code = (data["port_of_discharge"] or "").strip().upper()
        data["port_of_discharge"] = code
        if code and not Port.objects.filter(code=code, is_active=True).exists():
            errors["port_of_discharge"] = [
                f"{code} is not in the ports list. Pick one, or Request Addition."
            ]
    if "buyer_bank_swift" in data:
        swift = (data["buyer_bank_swift"] or "").strip().upper()
        data["buyer_bank_swift"] = swift
        if swift and not re.fullmatch(SWIFT_RE, swift):
            errors["buyer_bank_swift"] = ["A SWIFT code is 8 or 11 characters like DEUTDEHH."]
    if data.get("export_currency") is not None and data["export_currency"].code == "INR":
        errors["export_currency"] = ["An overseas customer is billed in a foreign currency."]
    advance = data.get("advance_percent")
    if advance is not None and advance > 100:
        errors["advance_percent"] = ["The advance is 100% at most."]
    payment = data.get("export_payment", party.export_payment)
    if payment == Party.ADVANCE:
        data["advance_percent"] = Decimal("100")
    if payment not in (Party.DA, Party.LC, Party.OPEN) and "export_payment" in data:
        data["export_payment_days"] = None
    if errors:
        raise ValidationError({"party": errors})


class PartyAddressSerializer(serializers.ModelSerializer):
    gstin = serializers.CharField(max_length=15, allow_blank=True, required=False)
    validate_gstin = staticmethod(_upper)

    class Meta:
        model = PartyAddress
        fields = [
            "label",
            "address",
            "pincode",
            "city",
            "state_code",
            "country",
            "gstin",
            "is_billing",
            "is_shipping",
            "is_notify",
        ]


class PartyContactSerializer(serializers.ModelSerializer):
    # Besides Main (is_primary): Accounting, Shipping, Purchase, Sales.
    kinds = serializers.ListField(
        child=serializers.ChoiceField(choices=CONTACT_KINDS), required=False
    )

    # The shared person (core.contacts): picked rows send its id; a row without
    # one is matched by phone or email, else a new contact is made.
    contact = serializers.IntegerField(source="contact_id", required=False, allow_null=True)
    # The other parties this person is contact for, named on the screen.
    shared_with = serializers.SerializerMethodField()

    def get_shared_with(self, row) -> list[str]:
        if row.contact_id is None:
            return []
        return sorted(
            link.party.name for link in row.contact.links.all() if link.party_id != row.party_id
        )

    class Meta:
        model = PartyContact
        fields = [
            "contact",
            "name",
            "designation",
            "phone",
            "email",
            "is_primary",
            "kinds",
            "shared_with",
        ]


class PartyBankAccountSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(read_only=True)
    # Bank and branch come from the IFSC on save (core.ifsc), never typed.
    bank_name = serializers.CharField(read_only=True)
    branch = serializers.CharField(read_only=True)
    # Set by "Verify Account" (core.bank_verify); a verified holder name is the bank's.
    verified_at = serializers.DateTimeField(read_only=True)
    typed_name = serializers.CharField(read_only=True)
    name_differs = serializers.SerializerMethodField()
    # From "Verify Account" on a line not saved yet (core.bank_verify).
    verify_token = serializers.CharField(write_only=True, required=False, allow_blank=True)

    def get_name_differs(self, row) -> bool:
        return bool(row.verified_at) and not names_match(row.party.name, row.holder_name)

    class Meta:
        model = PartyBankAccount
        fields = [
            "id",
            "holder_name",
            "account_number",
            "ifsc",
            "bank_name",
            "branch",
            "is_main",
            "verified_at",
            "typed_name",
            "name_differs",
            "verify_token",
        ]
        # Empty takes the supplier's name.
        extra_kwargs = {"holder_name": {"allow_blank": True, "required": False}}


class PartyProductSerializer(serializers.ModelSerializer):
    item = serializers.PrimaryKeyRelatedField(queryset=Item.objects.all())
    item_number = serializers.CharField(source="item.item_number", read_only=True)
    item_name = serializers.CharField(source="item.name", read_only=True)
    item_active = serializers.BooleanField(source="item.is_active", read_only=True)
    # What this party calls the item, kept on the item and shown here read only.
    their_name = serializers.SerializerMethodField()
    their_code = serializers.SerializerMethodField()

    def _theirs(self, row) -> PartyItemName | None:
        cache = self.context.setdefault("_party_item_names", {})
        if row.party_id not in cache:
            cache[row.party_id] = {
                n.item_id: n for n in PartyItemName.objects.filter(party_id=row.party_id)
            }
        return cache[row.party_id].get(row.item_id)

    def get_their_name(self, row) -> str:
        mine = self._theirs(row)
        return mine.name if mine else ""

    def get_their_code(self, row) -> str:
        mine = self._theirs(row)
        return mine.code if mine else ""

    class Meta:
        model = PartyProduct
        fields = ["item", "item_number", "item_name", "item_active", "their_name", "their_code"]


class PartySerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    # Kept on the company's ledger; LedgerSerializer adds it to the output.
    credit_limit = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=0, required=False, write_only=True
    )
    min_order_value = serializers.DecimalField(
        max_digits=18,
        decimal_places=2,
        min_value=0,
        required=False,
        allow_null=True,
        write_only=True,
    )
    invoice_discount_pct = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=0,
        max_value=100,
        required=False,
        allow_null=True,
        write_only=True,
    )
    companies = serializers.SerializerMethodField()
    gstin = serializers.CharField(max_length=15, allow_blank=True, required=False)
    pan = serializers.CharField(max_length=10, allow_blank=True, required=False)
    tan = serializers.CharField(max_length=10, allow_blank=True, required=False)
    validate_gstin = validate_pan = validate_tan = staticmethod(_upper)
    # Each company's own salesman (customers) or purchaser (suppliers), kept
    # on its ledger; LedgerSerializer adds both to the output.
    salesman = serializers.PrimaryKeyRelatedField(
        queryset=SalesPerson.objects.all(),
        allow_null=True,
        required=False,
        write_only=True,
    )
    # This company sends the supplier no automatic reminders (kept on its ledger).
    no_auto_reminders = serializers.BooleanField(required=False, write_only=True)
    # The company's usual transporter for a customer, kept on its ledger too.
    preferred_transporter = serializers.PrimaryKeyRelatedField(
        queryset=CourierAccount.objects.all(),
        allow_null=True,
        required=False,
        write_only=True,
    )
    credit_term = serializers.PrimaryKeyRelatedField(
        queryset=CreditTerm.objects.all(), allow_null=True, required=False
    )
    credit_term_name = serializers.CharField(source="credit_term.name", read_only=True)
    price_list = serializers.PrimaryKeyRelatedField(
        queryset=PriceList.objects.all(), allow_null=True, required=False
    )
    price_list_name = serializers.CharField(source="price_list.name", read_only=True)
    buying_price_list = serializers.PrimaryKeyRelatedField(
        queryset=PriceList.objects.all(), allow_null=True, required=False
    )
    buying_price_list_name = serializers.CharField(source="buying_price_list.name", read_only=True)
    purchase_terms = serializers.PrimaryKeyRelatedField(
        queryset=TermsSet.objects.all(), allow_null=True, required=False
    )
    purchase_terms_name = serializers.CharField(source="purchase_terms.name", read_only=True)
    sales_terms = serializers.PrimaryKeyRelatedField(
        queryset=TermsSet.objects.all(), allow_null=True, required=False
    )
    sales_terms_name = serializers.CharField(source="sales_terms.name", read_only=True)
    # Supplier > Quality (Sidharth, 2026-12-12): extra checks, Owner only (core/quality.py).
    qc_extra_checks = serializers.PrimaryKeyRelatedField(
        queryset=QualityCheckList.objects.all(), allow_null=True, required=False
    )
    qc_extra_checks_name = serializers.CharField(source="qc_extra_checks.name", read_only=True)
    # Export box (overseas customers): the currency by its code, as the exchange file writes it.
    export_currency = serializers.SlugRelatedField(
        slug_field="code", queryset=Currency.objects.all(), allow_null=True, required=False
    )
    export_documents = serializers.ListField(
        child=serializers.ChoiceField(choices=Party.EXPORT_DOCUMENTS), required=False
    )
    export_declarations = serializers.ListField(child=serializers.IntegerField(), required=False)
    # Given on Save when blank; may be typed over, but stay unique.
    customer_number = serializers.CharField(max_length=20, allow_blank=True, required=False)
    vendor_number = serializers.CharField(max_length=20, allow_blank=True, required=False)
    validate_customer_number = validate_vendor_number = staticmethod(_upper)
    addresses = PartyAddressSerializer(many=True, required=False)
    contacts = PartyContactSerializer(many=True, required=False)
    bank_accounts = PartyBankAccountSerializer(many=True, required=False)
    products = PartyProductSerializer(many=True, required=False)
    document_count = serializers.SerializerMethodField()
    lock = serializers.SerializerMethodField()

    def get_lock(self, party) -> dict | None:
        if self.context.get("list"):  # lists and exports: too many queries per party
            return None
        return lock_status("party", party)

    class Meta:
        model = Party
        fields = [
            "id",
            "name",
            "companies",
            "customer_number",
            "vendor_number",
            "gst_type",
            "gstin",
            "pan",
            "tan",
            "deductee_type",
            "transporter_declaration",
            "forward_charge",
            "customs_agent",
            "freight_forwarder",
            "state_code",
            "country",
            "tax_number",
            "credit_limit",
            "min_order_value",
            "invoice_discount_pct",
            "credit_term",
            "credit_term_name",
            "price_list",
            "price_list_name",
            "buying_price_list",
            "buying_price_list_name",
            "purchase_terms",
            "purchase_terms_name",
            "sales_terms",
            "sales_terms_name",
            "qc_extra_checks",
            "qc_extra_checks_name",
            "qc_extra_until",
            "salesman",
            "preferred_transporter",
            "no_auto_reminders",
            *EXPORT_FIELDS,
            "addresses",
            "contacts",
            "bank_accounts",
            "products",
            "document_count",
            "lock",
        ]

    def get_document_count(self, party) -> int:
        if not party.pk:
            return 0
        # Lists prefetch the documents (one query for all parties, not one each).
        if "documents" in getattr(party, "_prefetched_objects_cache", {}):
            return sum(1 for d in party.documents.all() if d.is_active)
        return party.documents.filter(is_active=True).count()

    def get_companies(self, party) -> list[dict]:
        """The companies that have a ledger for this party."""
        # Sorted here, not by the database, whose collation varies.
        rows = [
            {
                "id": ledger.company_id,
                "name": ledger.company.name,
                "ledger": ledger.id,
                "side": ledger.party_side,
            }
            for ledger in party.ledgers.all()
        ]
        return sorted(rows, key=lambda r: r["name"].casefold())


# Links that may be empty (None); other blank fields are saved as "".
NULLABLE = (
    "credit_term",
    "price_list",
    "buying_price_list",
    "purchase_terms",
    "sales_terms",
    "qc_extra_checks",
    "qc_extra_until",
    "export_currency",
    "advance_percent",
    "export_payment_days",
)

_NOT_PARTY_FIELDS = (
    "id",
    "name",
    "companies",
    "credit_limit",
    "min_order_value",
    "invoice_discount_pct",
    "salesman",
    "preferred_transporter",
    "no_auto_reminders",
    "credit_term_name",
    "price_list_name",
    "buying_price_list_name",
    "purchase_terms_name",
    "sales_terms_name",
    "qc_extra_checks_name",
    "addresses",
    "contacts",
    "bank_accounts",
    "products",
    "lock",
)
PARTY_FIELDS = [f for f in PartySerializer.Meta.fields if f not in _NOT_PARTY_FIELDS]


def is_party_ledger(ledger: Ledger) -> bool:
    return ledger.group.is_under(BILL_WISE_GROUP_CODES)


def _errors(exc: DjangoValidationError, prefix: str = "party") -> ValidationError:
    detail = getattr(exc, "message_dict", None) or {"detail": exc.messages}
    return ValidationError({prefix: detail})


def save_party(
    ledger: Ledger,
    data: dict | None,
    party_id: int | None = None,
    also_in=None,
) -> None:
    """Save the party details given for a customer or supplier ledger.
    Runs inside the ledger's tenant_atomic, so raising undoes the whole
    save. Ledgers outside Sundry Debtors / Creditors keep no party.

    `party_id` links the ledger to a party another company already has.
    `also_in` is a queryset of companies to add the party's ledger to."""
    if not is_party_ledger(ledger):
        if data or party_id or also_in:
            raise ValidationError(
                {"party": ["Only ledgers under Sundry Debtors or Sundry Creditors are parties."]}
            )
        if ledger.party_id:
            ledger.party = None
            ledger.party_side = ""
            ledger.save(update_fields=["party", "party_side"])
        return
    side = side_of(ledger)
    data = dict(data or {})
    own = []  # what belongs to this company's ledger, not the shared party
    if "credit_limit" in data:
        ledger.credit_limit = data.pop("credit_limit") or 0
        own.append("credit_limit")
    if "min_order_value" in data:
        ledger.min_order_value = data.pop("min_order_value") or Decimal("0.00")
        own.append("min_order_value")
    if "invoice_discount_pct" in data:
        pct = data.pop("invoice_discount_pct") or Decimal("0.00")
        if pct and side != "customer":
            raise ValidationError(
                {"party": {"invoice_discount_pct": ["Only customers get an invoice discount."]}}
            )
        ledger.invoice_discount_pct = pct
        own.append("invoice_discount_pct")
    if "salesman" in data:
        from core.sales_people import check_pick

        person = data.pop("salesman")
        check_pick(ledger, side, person)
        ledger.salesman = person
        own.append("salesman")
    if "preferred_transporter" in data:
        transporter = data.pop("preferred_transporter")
        _check_preferred_transporter(ledger, side, transporter)
        ledger.preferred_transporter = transporter
        own.append("preferred_transporter")
    if "no_auto_reminders" in data:
        ledger.no_auto_reminders = bool(data.pop("no_auto_reminders"))
        own.append("no_auto_reminders")
    if own:
        ledger.save(update_fields=own)
    party = ledger.party
    if party is None and party_id:
        party = Party.objects.select_for_update().filter(pk=party_id).first()
        if party is None:
            raise ValidationError({"party_id": ["No such customer or supplier."]})
    if party is not None:
        # One customer ledger and one supplier ledger per party per company.
        twin = (
            party.ledgers.filter(company=ledger.company, party_side=side)
            .exclude(pk=ledger.pk)
            .first()
        )
        if twin is not None:
            duplicates.refuse(
                "party_id",
                f'This company already has the {side} ledger "{twin.name}" for that party.',
                twin,
                "ledger",
            )
    if party is None:
        clash = duplicates.same_name(Party.objects.all(), ledger.name)
        if clash is not None:
            _refuse_party(
                "name",
                f'There is already a customer or supplier named "{clash.name}". '
                'Pick it under "Existing customer or supplier" instead.',
                clash,
            )
        party = Party(name=ledger.name)
        if not data.get("gstin") and not data.get("state_code"):
            # A new local party until told otherwise.
            party.state_code = ledger.company.state_code
    elif party.name != ledger.name and not party.ledgers.exclude(pk=ledger.pk).exists():
        # Renaming the only ledger of a party renames the party.
        clash = duplicates.same_name(Party.objects.all(), ledger.name, exclude=party.pk)
        if clash is not None:
            _refuse_party(
                "name", f'There is already a customer or supplier named "{clash.name}".', clash
            )
        party.name = ledger.name
    addresses = data.pop("addresses", None)
    contacts = data.pop("contacts", None)
    bank_accounts = data.pop("bank_accounts", None)
    products = data.pop("products", None)
    for field, word in (("customer_number", "customer"), ("vendor_number", "vendor")):
        if not data.get(field):
            data.pop(field, None)  # blank keeps the number it has
        elif party.pk and getattr(party, field) and data[field] != getattr(party, field):
            # Once given, a number never changes (Sidharth 2026-12-23).
            raise ValidationError(
                {
                    "party": {
                        field: [f"The {word} number {getattr(party, field)} cannot be changed."]
                    }
                }
            )
    for field, kind, word in (
        ("price_list", PriceList.SELLING, "Selling"),
        ("buying_price_list", PriceList.BUYING, "Buying"),
    ):
        plist = data.get(field)
        if plist is not None and (
            plist.kind != kind
            or (not plist.is_active and plist.pk != getattr(party, field + "_id"))
        ):
            raise ValidationError({"party": {field: [f"Pick an active {word} price list."]}})
    for field, kind, word in (
        ("purchase_terms", TermsSet.PURCHASE, "Purchase"),
        ("sales_terms", TermsSet.SALES, "Sales"),
    ):
        terms = data.get(field)
        if terms is not None and (
            terms.kind != kind
            or (not terms.is_active and terms.pk != getattr(party, field + "_id"))
        ):
            raise ValidationError(
                {"party": {field: [f"Pick an active {word} set of terms and conditions."]}}
            )
    quality.refuse_unless_owner(
        party,
        data,
        {"qc_extra_checks": "Extra checks", "qc_extra_until": "Extra checks until"},
        prefix="party",
    )
    if "qc_extra_checks" in data:
        quality.check_pick(
            "qc_extra_checks", data["qc_extra_checks"], party.qc_extra_checks_id, prefix="party"
        )
    if party.pk:
        try:
            refuse_key_changes("party", party, data)
        except ValidationError as exc:
            raise ValidationError({"party": exc.detail}) from exc
    if (
        data.get("transporter_declaration")
        and len((data.get("pan", party.pan) or "").strip()) != 10
    ):
        raise ValidationError(
            {
                "party": {
                    "transporter_declaration": [
                        "The declaration counts only with a PAN: enter it first."
                    ]
                }
            }
        )
    _check_export(party, data)
    for field in PARTY_FIELDS:
        if field in data:
            value = data[field]
            if value is None and field not in NULLABLE:
                value = ""
            setattr(party, field, value)
    try:
        party.full_clean(validate_constraints=False)
    except DjangoValidationError as exc:
        raise _errors(exc) from exc
    if party.gstin:
        clash = Party.objects.filter(gstin=party.gstin).exclude(pk=party.pk).first()
        if clash is not None:
            _refuse_party(
                "gstin",
                f'This GSTIN is already on the customer or supplier "{clash.name}". '
                'Pick it under "Existing customer or supplier" instead (a firm that is '
                "both can have a customer ledger and a supplier ledger).",
                clash,
            )
    if party.tax_number:
        clash = (
            Party.objects.filter(country__iexact=party.country, tax_number=party.tax_number)
            .exclude(pk=party.pk)
            .first()
        )
        if clash is not None:
            _refuse_party(
                "tax_number",
                f'This tax number is already on the customer or supplier "{clash.name}". '
                'Pick it under "Existing customer or supplier" instead.',
                clash,
            )
    _number(ledger, party)
    party.save()
    if addresses is not None:
        _save_addresses(party, addresses)
    if contacts is not None:
        _save_contacts(party, contacts)
    if bank_accounts is not None:
        save_bank_accounts(party, bank_accounts)
    if products is not None:
        _save_products(party, products)
    if ledger.party_id != party.pk or ledger.party_side != side:
        ledger.party = party
        ledger.party_side = side
        ledger.save(update_fields=["party", "party_side"])
    if also_in is not None:
        _add_to_companies(ledger, party, also_in)
    recorder.touch(ledger)


NUMBER_FIELDS = {"sundry_debtors": "customer", "sundry_creditors": "vendor"}


def side_of(ledger: Ledger) -> str:
    """ "customer" for a ledger under Sundry Debtors, "supplier" under Sundry
    Creditors."""
    group = ledger.group
    while group.code not in BILL_WISE_GROUP_CODES:
        group = group.parent
    return "customer" if group.code == "sundry_debtors" else "supplier"


def _refuse_party(field: str, message: str, party: Party) -> None:
    """Refuse, linking to the party's ledger (in the first company that has
    one) so the screen can open it."""
    detail: dict = {"name": [message]} if field == "name" else {"party": {field: [message]}}
    ledger = party.ledgers.select_related("company").order_by("company__name").first()
    if ledger is not None:
        detail["existing"] = duplicates.existing(ledger, "ledger", name=party.name)
    raise ValidationError(detail)


def _number(ledger: Ledger, party: Party) -> None:
    """Give the party a customer or vendor number if this ledger makes it
    one and it has none yet; check a number typed in by hand."""
    group = ledger.group
    while group.code not in NUMBER_FIELDS:
        group = group.parent
    for kind in ("customer", "vendor"):
        field = f"{kind}_number"
        value = getattr(party, field)
        taken = lambda n, f=field: Party.objects.filter(**{f: n}).exclude(pk=party.pk).exists()  # noqa: E731
        if value and taken(value):
            clash = Party.objects.filter(**{field: value}).exclude(pk=party.pk).first()
            _refuse_party(field, f'{value} is already the number of "{clash.name}".', clash)
        if not value and kind == NUMBER_FIELDS[group.code]:
            setattr(party, field, next_number(kind, taken))


def _add_to_companies(ledger: Ledger, party: Party, companies) -> None:
    """Give the party a ledger, under the same standard group, in each of
    these companies that does not have one yet."""
    group = ledger.group
    while group.code not in BILL_WISE_GROUP_CODES:
        group = group.parent
    side = side_of(ledger)
    for company in companies.exclude(pk=ledger.company_id):
        if party.ledgers.filter(company=company, party_side=side).exists():
            continue
        target = company.ledger_groups.filter(code=group.code).first()
        if target is None:
            raise ValidationError({"also_in": [f"{company.name} has no {group.name} group."]})
        name = party.name
        clash = duplicates.same_name(company.ledgers.all(), name)
        if clash is not None and clash.party_id == party.pk:
            # Its ledger on the other side has the plain name.
            name = f"{party.name} ({side.capitalize()})"
            clash = duplicates.same_name(company.ledgers.all(), name)
        if clash is not None:
            message = f'{company.name} already has a ledger named "{clash.name}".'
            duplicates.refuse("also_in", message, clash, "ledger")
        other = Ledger(
            company=company,
            group=target,
            name=name,
            bill_wise=True,
            party=party,
            party_side=side,
        )
        try:
            other.full_clean(validate_constraints=False)
        except DjangoValidationError as exc:
            raise _errors(exc, "also_in") from exc
        other.save()


def _check_preferred_transporter(ledger: Ledger, side: str, transporter) -> None:
    """A customer's or supplier's usual transporter is one of this company's own,
    and still active unless the party already had it. A supplier with none sends
    the goods itself ("By Supplier" on a purchase order)."""
    if transporter is None:
        return
    error = None
    if side not in ("customer", "supplier"):
        error = "Only a customer or a supplier has a preferred transporter."
    elif transporter.company_id != ledger.company_id:
        error = "Pick a transporter of this company."
    elif not transporter.is_active and transporter.pk != ledger.preferred_transporter_id:
        error = f"{transporter.name} is disabled."
    if error:
        raise ValidationError({"party": {"preferred_transporter": [error]}})


def _take_place_from_pin(address: PartyAddress, i: int, unchanged: bool) -> None:
    if address.country.strip().lower() not in ("", "india"):
        return
    address.country = "India"
    pin = (
        PinCode.objects.select_related("state").filter(pin=address.pincode, is_active=True).first()
    )
    if pin is None:
        if unchanged:
            return
        raise ValidationError(
            {
                "party": {
                    "addresses": {
                        i: {"pincode": ["Pick the PIN code from the list, or Request Addition."]}
                    }
                }
            }
        )
    address.city = pin.city or address.city
    if pin.state:
        address.state_code = pin.state.code


def _save_addresses(party: Party, addresses: list[dict]) -> None:
    for flag, name in (
        ("is_billing", "billing"),
        ("is_shipping", "shipping"),
        ("is_notify", "notify"),
    ):
        if sum(1 for a in addresses if a.get(flag)) > 1:
            raise ValidationError(
                {"party": {"addresses": [f"Tick only one default {name} address."]}}
            )
    labels = [a["label"].strip().lower() for a in addresses]
    if len(set(labels)) != len(labels):
        raise ValidationError({"party": {"addresses": ["Give each address its own name."]}})
    # An Indian address takes its PIN from the central list, which gives its city and
    # state. An address saved before that rule, with the same name and PIN, is kept as it is.
    earlier = {(x.label.lower(), x.pincode) for x in party.addresses.all()}
    party.addresses.all().delete()
    for i, a in enumerate(addresses):
        address = PartyAddress(party=party, **{**a, "label": a["label"].strip()})
        if address.gstin and not party.gstin:
            raise ValidationError(
                {"party": {"addresses": ["Give the party's own GSTIN before a branch GSTIN."]}}
            )
        if address.gstin and address.gstin[2:12] != party.pan:
            raise ValidationError(
                {"party": {"addresses": [f"{address.label}: the GSTIN is under another PAN."]}}
            )
        if address.gstin and address.state_code and address.gstin[:2] != address.state_code:
            raise ValidationError(
                {"party": {"addresses": [f"{address.label}: the GSTIN is of another state."]}}
            )
        if address.gstin and not address.state_code:
            address.state_code = address.gstin[:2]
        _take_place_from_pin(address, i, (address.label.lower(), address.pincode) in earlier)
        if address.gstin and address.gstin[:2] != address.state_code:
            raise ValidationError(
                {"party": {"addresses": [f"{address.label}: the GSTIN is of another state."]}}
            )
        try:
            address.full_clean(exclude=["party"])
        except DjangoValidationError as exc:
            raise ValidationError({"party": {"addresses": {i: exc.message_dict}}}) from exc
        address.save()


def _save_contacts(party: Party, contacts: list[dict]) -> None:
    from core.contacts import save_party_contacts

    rows = [{**c, "contact": c.pop("contact_id", c.get("contact"))} for c in contacts]
    save_party_contacts(party, rows)


# Words that say what kind of firm it is, not which one.
_FIRM_WORDS = {
    "m", "s", "ms", "messrs", "pvt", "private", "ltd", "limited", "llp", "co", "company",
    "and", "the", "of", "india", "inc", "corp", "corporation", "enterprise", "enterprises",
}  # fmt: skip


def names_match(party_name: str, bank_name: str) -> bool:
    """Whether the bank's name for an account is plausibly the party: the words
    that name the firm (not "Pvt", "Ltd"...) mostly appear in the bank's name,
    which banks often cut short ("SHREE PACKAGING IND")."""
    import re

    def words(text: str) -> list[str]:
        return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _FIRM_WORDS]

    ours, theirs = words(party_name), words(bank_name)
    if not ours or not theirs:
        return False
    hits = sum(1 for w in ours if any(t.startswith(w[:3]) and w.startswith(t[:3]) for t in theirs))
    return hits >= max(1, (len(ours) + 1) // 2)


def save_bank_accounts(party: Party, accounts: list[dict]) -> None:
    """Replace the party's bank accounts. Bank and branch are taken from the
    IFSC (an account kept with the same IFSC keeps what it had, so a save does
    not ask the IFSC list again). With accounts and none ticked Main, the
    first is Main."""
    if sum(1 for a in accounts if a.get("is_main")) > 1:
        raise ValidationError({"party": {"bank_accounts": ["Tick only one main bank account."]}})
    kept = {(a.ifsc, a.account_number.lower()): a for a in party.bank_accounts.all()}
    rows: list[PartyBankAccount] = []
    seen: set[str] = set()
    for i, a in enumerate(accounts):
        row = PartyBankAccount(
            party=party,
            holder_name=a.get("holder_name") or party.name,
            account_number=a.get("account_number") or "",
            ifsc=a.get("ifsc") or "",
            is_main=bool(a.get("is_main")),
        )
        try:
            row.full_clean(exclude=["party"], validate_constraints=False)
        except DjangoValidationError as exc:
            raise ValidationError({"party": {"bank_accounts": {i: exc.message_dict}}}) from exc
        if row.account_number.lower() in seen:
            raise ValidationError(
                {"party": {"bank_accounts": [f"Account {row.account_number} is listed twice."]}}
            )
        seen.add(row.account_number.lower())
        old = kept.get((row.ifsc, row.account_number.lower()))
        if old is not None and old.verified_at:
            # Verified: the bank's name stays, locked, until the number or IFSC changes.
            row.holder_name, row.typed_name = old.holder_name, old.typed_name
            row.verified_at, row.verified_by_id = old.verified_at, old.verified_by_id
        elif a.get("verify_token"):
            from core.bank_verify import read_check

            check = read_check(a["verify_token"], row.ifsc, row.account_number)
            if check is not None:
                row.typed_name, row.holder_name = row.holder_name, check["name"]
                row.verified_at = datetime.fromisoformat(check["at"])
                row.verified_by_id = check["by"]
        if old is not None and old.bank_name:
            row.bank_name, row.branch = old.bank_name, old.branch
        else:
            try:
                found = ifsc.details_or_refuse(row.ifsc)
            except ValidationError as exc:
                raise ValidationError({"party": {"bank_accounts": {i: exc.detail}}}) from exc
            row.bank_name, row.branch = found["bank"], found["branch"]
        rows.append(row)
    if rows and not any(r.is_main for r in rows):
        rows[0].is_main = True
    party.bank_accounts.all().delete()
    PartyBankAccount.objects.bulk_create(rows)


def _save_products(party: Party, products: list[dict]) -> None:
    items = [p["item"] for p in products]
    if len({i.pk for i in items}) != len(items):
        raise ValidationError({"party": {"products": ["Each item can be listed only once."]}})
    kept = {p.item_id for p in party.products.all()}
    for item in items:
        if item.pk not in kept and not item.is_active:
            raise ValidationError(
                {"party": {"products": [f"{item.name} is disabled and cannot be added."]}}
            )
    party.products.all().delete()
    PartyProduct.objects.bulk_create([PartyProduct(party=party, item=i) for i in items])


PICK_LIMIT = 50


def picked_ledgers(rows, params):
    """For a type-to-search customer or supplier picker on an entry form. With
    ?search=1 only the first 50 party ledgers (by name) whose name, customer or
    vendor number or GSTIN holds every word typed in q, plus the ledgers named in
    ids (those the entry already has), so a form never loads thousands of parties
    (Sidharth 2026-11-25). With no q at all, only the ids. Without search=1, every
    row as before."""
    from django.db.models import Q

    if params.get("search") != "1":
        return rows
    ids = {int(x) for x in params.get("ids", "").split(",") if x.strip().isdigit()}
    if "q" not in params:
        return rows.filter(pk__in=ids)
    found = rows
    for word in params.get("q", "").split():
        found = found.filter(
            Q(name__icontains=word)
            | Q(party__customer_number__icontains=word)
            | Q(party__vendor_number__icontains=word)
            | Q(party__gstin__icontains=word)
        )
    first = found.order_by("name", "pk").values_list("pk", flat=True)[:PICK_LIMIT]
    return rows.filter(pk__in=set(first) | ids)


def items_for_party(party: Party | None, side: str):
    """The items that may be sold to a customer (side "customer") or bought
    from a supplier ("supplier"): active items that allow sales or purchase;
    when the party lists products, only those plus items ticked "Offer to
    all". Every quotation, order and bill screen picks items through this."""
    items = Item.objects.filter(is_active=True)
    items = (
        items.filter(allow_sales=True) if side == "customer" else items.filter(allow_purchase=True)
    )
    if party is None or not party.products.exists():
        return items
    from django.db.models import Q

    return items.filter(Q(offer_to_all=True) | Q(party_products__party=party)).distinct()


def party_extras() -> dict:
    """What the audit log shows of a ledger's party details, folded into
    the ledger's own entries (see audit.recorder.TRACKED)."""
    from core import india

    def read(getter):
        def value(ledger):
            from audit.recorder import once

            party = once(
                ("party", ledger.party_id),
                lambda: Party.objects.filter(pk=ledger.party_id).first(),
            )
            return getter(party) if party is not None else None

        return value

    def address_text(party):
        rows = []
        for a in party.addresses.all():
            flags = [
                n
                for n, on in (
                    ("billing", a.is_billing),
                    ("shipping", a.is_shipping),
                    ("notify", a.is_notify),
                )
                if on
            ]
            place = india.STATES.get(a.state_code, a.country) if a.state_code else a.country
            where = ", ".join(x for x in (a.city, f"{a.pincode} {place}".strip()) if x)
            text = f"{a.label}: {' '.join(a.address.split())}, {where}".strip()
            if a.gstin:
                text += f", GSTIN {a.gstin}"
            if flags:
                text += f" (default {' and '.join(flags)})"
            rows.append(text)
        return "; ".join(rows) or None

    def contact_text(party):
        rows = []
        for c in party.contacts.all():
            text = ", ".join(v for v in (c.name, c.designation, c.phone, c.email) if v)
            labels = dict(CONTACT_KINDS)
            types = (["main"] if c.is_primary else []) + [labels[k].lower() for k in c.kinds]
            rows.append(text + (f" ({', '.join(types)})" if types else ""))
        return "; ".join(rows) or None

    def bank_text(party):
        rows = [
            f"{b.holder_name}, {b.bank_name}, {b.account_number}, {b.ifsc}"
            + (" (main)" if b.is_main else "")
            for b in party.bank_accounts.all()
        ]
        return "; ".join(rows) or None

    def product_text(party):
        names = [
            f"{p.item.item_number} {p.item.name}" for p in party.products.select_related("item")
        ]
        return "; ".join(names) or None

    def blank(value):
        return value if value not in ("", None) else None

    return {
        # On the ledger itself, so it is this company's own.
        "party_salesman": (
            "Salesman or purchaser",
            lambda ledger: ledger.salesman.name if ledger.salesman_id else None,
        ),
        "party_no_auto_reminders": (
            "No automatic reminders",
            lambda ledger: "Yes" if ledger.no_auto_reminders else None,
        ),
        "party_preferred_transporter": (
            "Preferred transporter",
            lambda ledger: (
                ledger.preferred_transporter.name if ledger.preferred_transporter_id else None
            ),
        ),
        "party_customer_number": ("Customer number", read(lambda p: blank(p.customer_number))),
        "party_vendor_number": ("Vendor number", read(lambda p: blank(p.vendor_number))),
        "party_gst_type": ("GST type", read(lambda p: p.get_gst_type_display())),
        "party_gstin": ("GSTIN", read(lambda p: blank(p.gstin))),
        "party_pan": ("PAN", read(lambda p: blank(p.pan))),
        "party_state": (
            "State",
            read(lambda p: india.STATES.get(p.state_code) if p.state_code else None),
        ),
        "party_country": ("Country", read(lambda p: p.country)),
        "party_tax_number": ("Tax number", read(lambda p: blank(p.tax_number))),
        "party_credit_term": (
            "Credit terms",
            read(lambda p: p.credit_term.name if p.credit_term_id else None),
        ),
        "party_addresses": ("Addresses", read(address_text)),
        "party_contacts": ("Contacts", read(contact_text)),
        "party_bank_accounts": ("Bank details", read(bank_text)),
        "party_products": ("Products", read(product_text)),
    }
