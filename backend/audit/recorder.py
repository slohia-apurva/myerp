"""Writes the audit log.

Every save or delete of a tracked master (see TRACKED) becomes one
AuditEntry, through Django's model signals, so new code paths are covered
without remembering to call anything.

Within one web request, all saves of the same record are merged into one
entry, compared with the record as it was before the request. That keeps a
screen's single "Save" as a single entry even when the code saves the record
twice, or changes things kept beside it (a ledger's opening bills, a user's
roles), which `touch(record)` folds in.

Signals do not fire for `QuerySet.update()` or `bulk_create()`; code that
changes a tracked master must save each record instead.
"""

from __future__ import annotations

import datetime
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from django.db import models
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete, pre_save

# Field labels as the screens show them, where Django's default
# (the field name with spaces) would read oddly.
LABELS = {
    "terms_set": "Terms and conditions",
    "purchase_terms": "Purchase terms",
    "sales_terms": "Sales terms",
    "credentials_updated_at": "API credentials saved on",
    "abbr": "Short code",
    "gstin": "GSTIN",
    "pan": "PAN",
    "tan": "TAN",
    "cin": "CIN / LLPIN",
    "state_code": "State",
    "pincode": "PIN code",
    "city": "City",
    "fiscal_year_start_month": "Financial year starts in",
    "books_start": "Books beginning from",
    "multi_currency": "Foreign currencies",
    "is_active": "Active",
    "is_head_office": "Head office",
    "default_billing": "Default billing address",
    "default_ship_to": "Default ship to",
    "default_ship_from": "Default ship from",
    "no_stock": "No stock",
    "kind": "Type",
    "valid_until": "Renewal date",
    "parent": "Under",
    "group": "Under group",
    "schedule_iii": "Schedule III head",
    "affects_gross_profit": "Affects gross profit",
    "bank_branch": "Bank branch",
    "ifsc": "IFSC",
    "swift_code": "SWIFT code",
    "ad_code": "AD code",
    "correspondent_bank": "Correspondent bank",
    "correspondent_swift": "Correspondent bank SWIFT",
    "correspondent_account": "Account with correspondent bank",
    "claim_rodtep": "Claim RoDTEP on exports",
    "export_description": "Export description",
    "customs_agent": "Customs agent",
    "freight_forwarder": "Freight forwarder",
    "export_currency": "Export currency",
    "incoterm": "Terms of delivery (Incoterm)",
    "incoterm_place": "Incoterm place",
    "advance_percent": "Advance (%)",
    "export_payment": "Export payment terms",
    "export_payment_days": "Payment days",
    "port_of_discharge": "Port of discharge",
    "final_destination": "Final destination",
    "bl_consignee": "Consignee on bill of lading",
    "bl_originals": "Original bills of lading",
    "buyer_bank": "Buyer's bank",
    "buyer_bank_swift": "Buyer's bank SWIFT",
    "shipping_marks": "Shipping marks",
    "export_documents": "Documents the buyer needs",
    "opening_amount": "Opening balance (₹)",
    "opening_side": "Opening Dr/Cr",
    "bill_wise": "Bill by bill",
    "opening_fc_amount": "Opening balance (foreign currency)",
    "opening_rate": "Opening rate",
    "full_name": "Full name",
    "credit_limit": "Credit limit (₹)",
    "min_order_value": "Minimum order value (₹)",
    "invoice_discount_pct": "Invoice discount (%)",
    "short_name": "Short name",
    "description": "Description",
    "gst_code": "GST unit code",
    "item_number": "Item number",
    "hsn": "HSN",
    "delivery_hsn": "Delivery HSN",
    "mrp": "MRP",
    "usp": "USP",
    "best_before_value": "Best before",
    "best_before_unit": "Best before in",
    "batch_no": "Batch No",
    "lead_time_days": "Lead time (days)",
    "min_order_qty": "Minimum order qty",
    "preferred_supplier": "Preferred supplier",
    "customer": "Customer",
    "batch_tracked": "Batches tracked",
    "qc_required": "Quality check on receipt",
    "qc_check_list": "Quality check list",
    "qc_extra_checks": "Extra quality checks",
    "qc_extra_until": "Extra quality checks until",
    "receipt_check_list": "Receipt checks",
    "sample_rule": "Packages to open",
    "sample_value": "Packages to open (number or %)",
    "checked_by_role": "Checked by (role)",
    "default_request_type": "Main fulfilment",
    "item_type": "Type",
    "maintain_stock": "Maintain stock",
    "allow_purchase": "Allow purchase",
    "allow_sales": "Allow sales",
    "no_salesman_commission": "No commission to salesman",
    "no_purchaser_commission": "No commission to purchaser",
    "no_invoice_discount": "No invoice discount",
    "whole_numbers": "Whole numbers only",
    "carrier_id": "Courier in MyERP's list",
    "account_code": "Account or customer code",
    "awb": "Tracking number (AWB)",
    "booked_on": "Booked on",
    "ship_to_city": "Ship to city",
    "ship_to_pincode": "Ship to PIN code",
    "weight_kg": "Weight (kg)",
    "cod_amount": "Amount to collect (₹)",
    "expected_on": "Expected delivery",
    "cancel_reason": "Reason cancelled",
    "supplier_ref": "Supplier's quote ref",
    "order_date": "Order date",
    "expected_date": "Expected delivery",
    "branch": "Deliver to",
    "terms": "Terms for the supplier",
    "agent": "Buying agent",
    "purchaser": "Buying agent (purchaser)",
    "mail_agent_user": "Mail the purchaser",
    "bill_to": "Bill to",
    "reverse_charge": "Reverse charge",
    "reverse_charge_reason": "Reverse charge reason",
    "rcm_input_credit": "Reverse charge input credit",
    "gst_not_eligible": "Not eligible for GST input",
    "forward_charge": "Charges GST on own bill (forward charge)",
}

# Fields that are internal or change by themselves.
SKIP = {
    "id",
    "credentials",  # never logged: only the date they were saved shows
    "created_at",
    "phone_key",  # a contact's phone kept as digits to compare (core.contacts)
    "shortages",  # a sales order's planned shortages: shown on the order itself
    "base_currency",
    "code",
    "sequence",
    "is_standard",
    "password",
    "last_login",
    "date_joined",
    "google_sub",
    "print_image",  # an image: shows through the company's "Printed image" extra
    "print_image_type",
    "signature",  # an image: shows through the user's "Signature" extra
    "signature_type",
    "is_superuser",
    "party",  # a ledger's party shows through its party extras
    "salesman",  # likewise, by name
    # A shipment's tracking: its events are their own history.
    "status",
    "last_event_at",
    "last_place",
    "delivered_at",
    "received_by",
    "created_by",
    # A purchase order's totals follow from its items; its submit shows as the status.
    "interstate",
    "supplier_address",  # shown by its name, as an extra
    "import_details",  # shown in words, as an extra
    "taxable_total",
    "cgst_total",
    "sgst_total",
    "igst_total",
    "round_off",
    "submitted_at",
    "revised_at",  # a purchase order changed after Submit: the entry has who and when
    "revised_by",
    # A stock transfer's steps show as its status, with who did them in the log.
    "dispatched_at",
    "dispatched_by",
    "received_at",
    "mail_to",  # shown by name as "Mail to"
    "whatsapp_to",  # shown by name as "WhatsApp to"
    "import_reminded",  # an advance licence's reminders sent: the bell has them
    "export_reminded",
    "block_reminded",  # an EPCG licence's reminders sent
    "obligation_reminded",
}

Snapshot = dict[str, tuple[str, Any]]  # field -> (label, value as shown)


@dataclass(frozen=True)
class Tracked:
    """How one model is logged."""

    key: str  # record_type in AuditEntry, e.g. "ledger"
    label: str  # e.g. "Ledger"
    company: Callable[[models.Model], int | None]
    # Things kept beside the record that people edit on the same form,
    # e.g. a ledger's opening bills: field -> (label, function giving its value).
    extras: dict[str, tuple[str, Callable[[Any], Any]]] = field(default_factory=dict)
    formats: dict[str, Callable[[Any], Any]] = field(default_factory=dict)
    # Labels for this model's fields where the shared LABELS do not suit.
    labels: dict[str, str] = field(default_factory=dict)


TRACKED: dict[type[models.Model], Tracked] = {}


def _register() -> None:
    from accounts.models import Role, User
    from buying.models import (
        AdvanceLicence,
        BillOfEntry,
        DebitNote,
        EpcgLicence,
        GoodsReceipt,
        Payment,
        PurchaseInvoice,
        PurchaseOrder,
        PurchaseReturn,
        QualityInspection,
        ReminderSchedule,
        SupplierComplaint,
        TdsAdjustment,
        TdsCertificate,
        TdsPayment,
    )
    from core import india
    from core import modules as company_modules
    from core.models import (
        Batch,
        Branch,
        Brand,
        Certificate,
        Certification,
        Company,
        Contact,
        CreditTerm,
        ExportDeclaration,
        FiscalYear,
        Item,
        ItemGroup,
        Ledger,
        LedgerGroup,
        MailTemplate,
        NumberFormat,
        Origin,
        PartyContact,
        PriceList,
        QualityCheckList,
        SalesPerson,
        TermsSet,
        Unit,
        WarehouseLocation,
    )
    from core.parties import party_extras
    from fixed_assets.models import FixedAsset
    from insurance.models import InsurancePolicy
    from manufacturing.models import (
        Bom,
        ManufacturingOrder,
        MaterialIssue,
        MaterialReturn,
        ProductionEntry,
    )
    from posting.models import ContraEntry, JournalEntry
    from selling.models import (
        CollectionSchedule,
        CreditNote,
        DeliveryNote,
        DeliveryNoteBin,
        MaterialRequest,
        PickList,
        Receipt,
        SalesInvoice,
        SalesOrder,
    )
    from shipping.models import CourierAccount, Shipment
    from stock.models import (
        CustomerStock,
        CustomerStockBin,
        OpeningStock,
        OwnUse,
        OwnUseBin,
        StockAdjustment,
        StockAdjustmentBin,
        StockTransfer,
        StockTransferBin,
    )

    def state(code):
        return india.STATES.get(code, code) if code else None

    def carrier_name(pk):
        from tenancy.models import Carrier

        return Carrier.objects.filter(pk=pk).values_list("name", flat=True).first() or pk

    def attachment_labels():
        from core import attachments

        return attachments.LABELS

    module_labels = {code: label for code, label, *_ in company_modules.MODULES}

    def names(qs) -> str | None:
        return ", ".join(sorted(str(x) for x in qs)) or None

    def bills(ledger) -> str | None:
        rows = []
        for b in ledger.opening_bills.order_by("bill_date", "ref"):
            text = f"{b.ref} of {b.bill_date:%d-%m-%Y}"
            if b.due_date:
                text += f" due {b.due_date:%d-%m-%Y}"
            if b.fc_amount:
                text += f", {b.fc_amount} at {_number(b.rate)}"
            rows.append(f"{text}, {b.get_side_display()} {b.amount}")
        return "; ".join(rows) or None

    by_company = lambda r: r.company_id  # noqa: E731
    TRACKED.update(
        {
            Company: Tracked(
                "company",
                "Company",
                lambda r: r.pk,
                extras={
                    "print_image": (
                        "Printed image",
                        lambda c: (
                            f"Own image, {len(c.print_image) // 1024 + 1} KB"
                            if c.print_image
                            else "Standard"
                        ),
                    ),
                },
                formats={
                    "state_code": state,
                    "modules": lambda v: ", ".join(module_labels.get(c, c) for c in v) or None,
                    "fiscal_year_start_month": lambda m: datetime.date(2000, m, 1).strftime("%B"),
                    "attachments_required": lambda v: (
                        ", ".join(attachment_labels().get(c, c) for c in v) or None
                    ),
                },
            ),
            Branch: Tracked("branch", "Branch", by_company, formats={"state_code": state}),
            Certificate: Tracked("certificate", "Licence or certificate", by_company),
            TdsCertificate: Tracked("tds_certificate", "Lower TDS certificate", by_company),
            AdvanceLicence: Tracked(
                "advance_licence",
                "Advance licence",
                by_company,
                labels={
                    "number": "Licence number",
                    "import_till": "Import valid till (as issued)",
                    "export_till": "Export obligation till (as issued)",
                    "closing_applied_on": "Closing applied on",
                    "closed_on": "Closed on",
                    "norms": "SION No",
                    "norm_type": "Type of norm",
                    "amendment_no": "Amendment No",
                    "export_rate": "Export rate",
                    "import_rate": "Import rate",
                },
                extras={
                    "licence_status": ("Status", lambda a: a.get_status_display()),
                    "imports": (
                        "Imports allowed",
                        lambda a: "; ".join(
                            f"{x.serial} {x.description} {x.qty.normalize():f} "
                            f"{a.currency} {x.value_fc:,.2f}"
                            for x in a.imports.all()
                        ),
                    ),
                    "exports": (
                        "Export obligation",
                        lambda a: "; ".join(
                            f"{x.serial} {x.description} {x.qty.normalize():f} "
                            f"{a.currency} {x.value_fc:,.2f}"
                            for x in a.exports.all()
                        ),
                    ),
                    "licence_norms": (
                        "Norms",
                        lambda a: "; ".join(
                            f"S.No {x.serial} into export {x.export_serial}: "
                            f"{x.net_per_unit.normalize():f} + {(x.wastage_pct or 0):f}%"
                            for x in a.imports.all()
                            if x.export_serial and x.net_per_unit is not None
                        ),
                    ),
                    "extensions": (
                        "Extensions",
                        lambda a: "; ".join(
                            f"{x.get_what_display()} to {x.new_date:%d-%m-%Y}"
                            for x in a.extensions.all()
                        ),
                    ),
                },
            ),
            EpcgLicence: Tracked(
                "epcg_licence",
                "EPCG licence",
                by_company,
                labels={
                    "number": "Licence number",
                    "import_till": "Import valid till (as issued)",
                    "obligation_till": "Obligation ends (as issued)",
                    "obligation_years": "Obligation period (years)",
                    "block_years": "Block 1 (years)",
                    "annual_average": "Annual average",
                    "fob_inr": "FOB on licence",
                    "fob_fc": "FOB on licence (currency)",
                    "duty_saved_limit": "Duty saved on licence",
                    "install_at": "Install at",
                    "block_report_on": "Block 1 report on",
                    "closing_applied_on": "Closing applied on",
                    "closed_on": "Closed on",
                },
                extras={
                    "licence_status": ("Status", lambda a: a.get_status_display()),
                    "imports": (
                        "Capital goods",
                        lambda a: "; ".join(
                            f"{x.serial} {x.description} {x.qty.normalize():f}"
                            + (f" duty saved ₹{x.duty_saved_inr:,.2f}" if x.duty_saved_inr else "")
                            for x in a.imports.all()
                        ),
                    ),
                    "products": (
                        "Export products",
                        lambda a: "; ".join(
                            f"{x.serial} {x.description} ({x.hsn})" for x in a.products.all()
                        ),
                    ),
                    "extensions": (
                        "Extensions",
                        lambda a: "; ".join(
                            f"{x.get_what_display()} to {x.new_date:%d-%m-%Y}"
                            for x in a.extensions.all()
                        ),
                    ),
                },
            ),
            LedgerGroup: Tracked("ledger_group", "Ledger group", by_company),
            NumberFormat: Tracked(
                "number_format",
                "Document series",
                by_company,
                extras={
                    "counters": (
                        "Last numbers",
                        lambda f: "; ".join(
                            f"{c.year.name}: {c.last}"
                            for c in f.counters.select_related("year").order_by("year__start_date")
                            if c.last
                        )
                        or None,
                    )
                },
            ),
            WarehouseLocation: Tracked(
                "warehouse_location",
                "Rack, bin or area",
                lambda r: r.branch.company_id,
            ),
            FiscalYear: Tracked(
                "fiscal_year",
                "Fiscal year",
                by_company,
                extras={
                    "periods": (
                        "Locked months",
                        lambda y: ", ".join(
                            f"{p.start_date:%b %Y}" for p in y.periods.filter(is_locked=True)
                        )
                        or "None",
                    )
                },
            ),
            Ledger: Tracked(
                "ledger",
                "Ledger",
                by_company,
                extras={"opening_bills": ("Opening bills", bills), **party_extras()},
            ),
            CreditTerm: Tracked(
                "credit_term",
                "Credit terms",
                lambda r: None,
                extras={"parts": ("Parts", lambda t: "; ".join(map(str, t.parts.all())) or None)},
            ),
            QualityCheckList: Tracked(
                "quality_check_list",
                "Quality check list",
                lambda r: None,
                extras={
                    "checks": (
                        "Checks",
                        lambda q: "; ".join(c.name for c in q.checks.all()) or None,
                    )
                },
            ),
            PriceList: Tracked(
                "price_list",
                "Price list",
                lambda r: None,
                extras={"prices": ("Prices", lambda p: f"{p.lines.count()} lines")},
            ),
            TermsSet: Tracked(
                "terms",
                "Terms and conditions",
                lambda r: None,
                extras={
                    "default_for": (
                        "Default for",
                        lambda t: ", ".join(
                            c.name
                            for c in Company.objects.filter(
                                **{"purchase_terms" if t.kind == "purchase" else "sales_terms": t}
                            )
                        )
                        or None,
                    )
                },
            ),
            Bom: Tracked(
                "bom",
                "BOM",
                lambda r: None,
                labels={
                    "number": "BOM No",
                    "is_default": "Default",
                    "makes_qty": "Makes Qty",
                    "makes_unit": "Makes Unit",
                    "valid_from": "Valid From",
                    "kind": "Kind",
                },
                extras={
                    "materials": (
                        "Materials",
                        lambda b: "; ".join(
                            f"{ln.item} {_number(ln.qty)} {ln.unit.short_name}"
                            + (f" + {_number(ln.loss_pct)}% loss" if ln.loss_pct else "")
                            for ln in b.lines.all()
                        )
                        or None,
                    ),
                    "by_products": (
                        "By-products",
                        lambda b: "; ".join(
                            f"{x.item} {_number(x.qty)} {x.unit.short_name}"
                            for x in b.byproducts.all()
                        )
                        or None,
                    ),
                },
            ),
            Unit: Tracked("unit", "Unit", lambda r: None),
            ItemGroup: Tracked("item_group", "Item group", lambda r: None),
            Batch: Tracked("batch", "Batch", lambda r: None),
            Brand: Tracked("brand", "Brand", lambda r: None),
            Origin: Tracked("origin", "Origin", lambda r: None),
            Certification: Tracked("certification", "Certification", lambda r: None),
            ExportDeclaration: Tracked("export_declaration", "Export declaration", lambda r: None),
            MailTemplate: Tracked("mail_template", "Mail template", lambda r: None),
            ReminderSchedule: Tracked(
                "reminder_schedule",
                "Reminder schedule",
                lambda r: None,
                extras={
                    "steps": (
                        "Steps",
                        lambda r: "; ".join(
                            f"{st.days} days {'before' if st.before else 'after'}"
                            + (f" ({st.template.name})" if st.template_id else "")
                            for st in r.steps.all()
                        )
                        or None,
                    ),
                },
                labels={
                    "is_on": "Automatic Reminders On",
                    "send_hour": "Send At",
                    "skip_sundays": "Skip Sundays",
                    "copy_purchaser": "Copy the purchaser",
                    "copy_submitter": "Copy who submitted",
                    "repeat_days": "Then every (days)",
                    "repeat_max": "Up to (more reminders)",
                    "repeat_template": "Then template",
                    "last_run_on": "Last run",
                },
            ),
            CollectionSchedule: Tracked(
                "collection_schedule",
                "Collection schedule",
                lambda r: None,
                extras={
                    "steps": (
                        "Steps",
                        lambda r: "; ".join(
                            f"{st.days} days {'before' if st.before else 'after'} due"
                            + (f" ({st.template.name})" if st.template_id else "")
                            for st in r.steps.all()
                        )
                        or None,
                    ),
                },
                labels={
                    "is_on": "Automatic Collection Mails On",
                    "send_hour": "Send At",
                    "skip_sundays": "Skip Sundays",
                    "copy_salesman": "Copy the salesman",
                    "min_due": "Leave out due below",
                    "call_broken_promise": "Call when a promise is broken",
                    "call_after_final": "Call after the final reminder",
                    "call_after_final_days": "Days after the final reminder",
                    "call_over_limit": "Call when over the credit limit",
                    "call_slow_payer": "Call a slow payer",
                    "slow_payer_above": "Slow payer overdue above",
                    "call_mail_failed": "Call when a mail could not go",
                    "last_check_on": "Last promise check",
                    "suggest_hold": "Suggest Hold",
                    "hold_after_days": "Suggest Hold after (days past due)",
                    "morning_list": "Salesman's morning list",
                    "morning_hour": "Morning list at",
                    "last_morning_on": "Last morning list",
                    "repeat_days": "Then every (days)",
                    "repeat_max": "Up to (more mails)",
                    "repeat_template": "Then template",
                    "last_run_on": "Last run",
                },
            ),
            Contact: Tracked(
                "contact", "Contact", lambda r: None, labels={"other_phone": "Other phone"}
            ),
            SalesPerson: Tracked(
                "sales_person",
                "Person",
                lambda r: None,
                extras={"stores": ("Stores", lambda p: names(p.stores.all()))},
            ),
            Item: Tracked(
                "item",
                "Item",
                lambda r: None,
                extras={
                    "units": (
                        "Units",
                        lambda i: "; ".join(
                            f"{u.unit} (stock unit)"
                            if u.contains_unit_id is None
                            else f"{u.unit} = {_number(u.contains_qty)} {u.contains_unit}"
                            f" ({_number(u.factor)} {i.stock_unit})"
                            for u in i.units.all()
                        )
                        or None,
                    ),
                    "gst_rates": (
                        "GST rates",
                        lambda i: "; ".join(map(str, i.gst_rates.all())) or None,
                    ),
                    "plans": ("Stock planning", lambda i: _plans(i)),
                    "certifications": (
                        "Certifications",
                        lambda i: names(i.certifications.all()),
                    ),
                },
            ),
            User: Tracked(
                "user",
                "User",
                lambda r: None,
                extras={
                    "roles": ("Roles", lambda u: names(u.roles.all())),
                    "companies": ("Companies", lambda u: names(u.companies.all()) or "All"),
                    "signature": (
                        "Signature",
                        lambda u: (
                            f"Image, {len(u.signature) // 1024 + 1} KB" if u.signature else None
                        ),
                    ),
                },
            ),
            Role: Tracked("role", "Role", lambda r: None),
            CourierAccount: Tracked(
                "courier_account",
                "Transporter",
                by_company,
                formats={"carrier_id": carrier_name},
            ),
            FixedAsset: Tracked(
                "fixed_asset",
                "Fixed asset",
                by_company,
                labels={
                    "number": "Asset No",
                    "name": "Asset Name",
                    "group": "Asset Group",
                    "make_model": "Make · Model",
                    "serial_no": "Serial No",
                    "bought_on": "Bought On",
                    "opening_cost": "Opening Cost",
                    "put_to_use_on": "Put To Use On",
                },
            ),
            InsurancePolicy: Tracked(
                "insurance_policy",
                "Insurance policy",
                by_company,
                labels={
                    "number": "Policy number",
                    "kind": "Type of insurance",
                    "sum_insured": "Starting sum insured",
                    "transit_limit": "Limit per transit",
                    "insured_basis": "Insured value",
                    "alert_below": "Alert when balance falls below",
                    "when_out": "When cover runs out",
                    "declare_to": "Send declaration to",
                },
                extras={
                    "top_ups": (
                        "Top-ups",
                        lambda p: "; ".join(
                            f"{t.date:%d-%m-%Y} {t.endorsement_no or 'top-up'} ₹{t.amount:,.2f}"
                            for t in p.top_ups.all()
                        )
                        or None,
                    )
                },
            ),
            Shipment: Tracked(
                "shipment",
                "Shipment",
                by_company,
                extras={"customer": ("Customer", lambda s: s.party.name if s.party else None)},
                formats={"carrier_id": carrier_name},
            ),
            GoodsReceipt: Tracked(
                "goods_receipt",
                "Goods receipt",
                by_company,
                labels={
                    "branch": "Receiving warehouse",
                    "challan_no": "Supplier's challan / invoice no",
                    "challan_date": "Challan / invoice date",
                    "lr_no": "LR / docket no",
                    "eway_bill_no": "E-way bill no",
                    "qc_cartons": "Cartons (CFC) condition",
                    "qc_batch_print": "Batch code printed on packs",
                    "qc_by": "Quality checked by",
                },
                extras={
                    "receipt_status": ("Status", lambda r: r.get_status_display()),
                    "items": (
                        "Items",
                        lambda r: "; ".join(
                            f"{ln.item} {_number(ln.accepted_qty)} {ln.unit.short_name}"
                            for ln in r.lines.select_related("item", "unit")
                        )
                        or None,
                    ),
                },
            ),
            PurchaseReturn: Tracked(
                "purchase_return",
                "Purchase return",
                by_company,
                labels={
                    "lr_no": "LR / docket no",
                    "eway_bill_no": "E-way bill no",
                    "branch": "Branch",
                },
                extras={
                    "return_status": ("Status", lambda r: r.get_status_display()),
                    "items": (
                        "Items",
                        lambda r: "; ".join(
                            f"{ln.item} {_number(ln.qty)} {ln.unit.short_name}"
                            + (f" from bag {ln.package.number}" if ln.package_id else "")
                            for ln in r.lines.select_related("item", "unit", "package")
                        )
                        or None,
                    ),
                },
            ),
            DebitNote: Tracked(
                "debit_note",
                "Debit note",
                by_company,
                labels={
                    "supplier_note_no": "Supplier's credit note no",
                    "supplier_note_date": "Supplier's credit note date",
                    "branch": "Branch",
                },
                extras={
                    "note_status": ("Status", lambda n: n.get_status_display()),
                    "items": (
                        "Items",
                        lambda n: "; ".join(
                            f"{ln.item} {_number(ln.qty)} @ {_number(ln.rate)}"
                            for ln in n.lines.select_related("item")
                        )
                        or None,
                    ),
                },
            ),
            BillOfEntry: Tracked(
                "bill_of_entry",
                "Bill of entry",
                by_company,
                labels={
                    "boe_no": "Bill of entry no",
                    "boe_date": "Bill of entry date",
                    "port_code": "Port code",
                    "customs_rate": "Customs exchange rate",
                    "paid_by": "Duty paid by",
                    "cha": "CHA",
                    "challan_no": "Challan no",
                    "total": "Paid to customs",
                },
                extras={
                    "boe_status": ("Status", lambda e: e.get_status_display()),
                    "duties": (
                        "Duties",
                        lambda e: "; ".join(
                            f"{ln.item} BCD {_number(ln.bcd)} SWS {_number(ln.sws)} "
                            f"IGST {_number(ln.igst)}"
                            for ln in e.lines.select_related("item")
                        )
                        or None,
                    ),
                },
            ),
            QualityInspection: Tracked(
                "quality_inspection",
                "Quality inspection",
                by_company,
                labels={
                    "inspection_date": "Inspection date",
                    "released_anyway": "Released anyway",
                    "anyway_reason": "Reason for releasing anyway",
                },
                extras={
                    "qi_status": ("Status", lambda q: q.get_status_display()),
                    "qi_checks": (
                        "Checks",
                        lambda q: "; ".join(
                            f"{c.name}: "
                            + ("Pass" if c.passed else "Fail" if c.passed is False else "Not done")
                            for c in q.checks.all()
                        )
                        or None,
                    ),
                },
            ),
            SupplierComplaint: Tracked(
                "supplier_complaint",
                "Supplier complaint",
                by_company,
                labels={
                    "complaint_date": "Complaint date",
                    "complaint_type": "Complaint type",
                    "action_wanted": "Action wanted",
                    "reply_by": "Reply wanted by",
                    "value_affected": "Value affected",
                    "amount_recovered": "Amount recovered",
                    "debit_note": "Settled by debit note",
                    "purchase_return": "Settled by return",
                    "settled_note": "How it was settled",
                },
                extras={
                    "complaint_status": ("Status", lambda c: c.get_status_display()),
                    "complaint_lines": (
                        "Items",
                        lambda c: "; ".join(
                            f"{ln.item} {_number(ln.qty)}: {ln.problem}"
                            for ln in c.lines.select_related("item")
                        )
                        or None,
                    ),
                },
            ),
            Payment: Tracked(
                "payment",
                "Payment",
                by_company,
                labels={
                    "pay_date": "Date",
                    "paid_from": "Paid from",
                    "reference": "UTR / cheque no",
                    "bank_account": "Pay to account",
                    "total": "Amount paid",
                    "bank_file_at": "Sent to bank",
                    "bank_file_by": "Sent to bank by",
                },
                extras={
                    "payment_status": ("Status", lambda p: p.get_status_display()),
                    "bills": (
                        "Bills",
                        lambda p: "; ".join(
                            f"{ln.invoice.number if ln.invoice_id else ln.opening_bill.ref} "
                            f"{_number(ln.amount)}"
                            for ln in p.lines.select_related("invoice", "opening_bill")
                        )
                        or None,
                    ),
                },
            ),
            TdsAdjustment: Tracked(
                "tds_adjustment",
                "TDS adjustment",
                by_company,
                labels={"adj_date": "Date", "branch": "Branch", "total": "TDS adjusted"},
                extras={
                    "adjustment_status": ("Status", lambda a: a.get_status_display()),
                    "bills": (
                        "Bills",
                        lambda a: "; ".join(
                            f"{ln.invoice.number} {_number(ln.amount)}"
                            for ln in a.lines.select_related("invoice")
                        )
                        or None,
                    ),
                },
            ),
            JournalEntry: Tracked(
                "journal",
                "Journal entry",
                by_company,
                labels={
                    "entry_date": "Date",
                    "branch": "Branch",
                    "reference": "Ref no",
                    "total": "Total",
                },
                extras={
                    "journal_status": ("Status", lambda e: e.get_status_display()),
                    "lines": (
                        "Lines",
                        lambda e: "; ".join(
                            f"{ln.ledger.name} {'Dr' if ln.debit else 'Cr'} "
                            f"{_number(ln.debit or ln.credit)}"
                            for ln in e.lines.select_related("ledger")
                        )
                        or None,
                    ),
                },
            ),
            ContraEntry: Tracked(
                "contra",
                "Contra entry",
                by_company,
                labels={
                    "entry_date": "Date",
                    "branch": "Branch",
                    "from_ledger": "From",
                    "to_ledger": "To",
                    "reference": "Ref no",
                },
                extras={"contra_status": ("Status", lambda c: c.get_status_display())},
            ),
            TdsPayment: Tracked(
                "tds_payment",
                "TDS payment",
                by_company,
                labels={
                    "pay_date": "Date",
                    "paid_from": "Paid from",
                    "total": "Amount paid",
                    "interest": "Interest",
                },
                extras={
                    "tds_payment_status": ("Status", lambda p: p.get_status_display()),
                    "sections": (
                        "Sections and challans",
                        lambda p: "; ".join(
                            f"{ln.section} {_number(ln.amount)}"
                            + (f" BSR {ln.bsr_code} #{ln.challan_serial}" if ln.bsr_code else "")
                            for ln in p.lines.all()
                        )
                        or None,
                    ),
                },
            ),
            PurchaseInvoice: Tracked(
                "purchase_invoice",
                "Purchase invoice",
                by_company,
                labels={
                    "bill_no": "Supplier invoice no",
                    "bill_date": "Supplier invoice date",
                    "bill_total": "Supplier's bill total",
                },
                extras={
                    "invoice_status": ("Status", lambda i: i.get_status_display()),
                    "expense_against": ("Expense against", _expense_against),
                    "items": (
                        "Items",
                        lambda i: "; ".join(
                            f"{ln.item} {_number(ln.qty)} @ {_number(ln.rate)}"
                            for ln in i.lines.select_related("item")
                        )
                        or None,
                    ),
                },
            ),
            MaterialRequest: Tracked(
                "material_request",
                "Material request to customer",
                by_company,
                labels={"branch": "Deliver to", "needed_by": "Needed by"},
                extras={
                    "request_status": ("Status", lambda r: r.get_status_display()),
                    "request_lines": (
                        "Items",
                        lambda r: "; ".join(
                            f"{ln.item} {_number(ln.qty)}" for ln in r.lines.select_related("item")
                        )
                        or None,
                    ),
                },
            ),
            SalesOrder: Tracked(
                "sales_order",
                "Sales order",
                by_company,
                labels={"branch": "Despatch from", "area": "Despatch area"},
                extras={
                    "order_status": ("Status", lambda o: o.get_status_display()),
                    "bill_address_label": (
                        "Billing address",
                        lambda o: (o.bill_address or {}).get("label") or None,
                    ),
                    "ship_address_label": (
                        "Ship to",
                        lambda o: (o.ship_address or {}).get("label") or None,
                    ),
                    "charges": (
                        "Charges",
                        lambda o: "; ".join(
                            f"{c.item} {c.amount}"
                            + (f" + GST {_number(c.gst_rate)}%" if c.gst_rate else "")
                            for c in o.charges.select_related("item")
                        )
                        or None,
                    ),
                    "mail_contacts": (
                        "Mail to",
                        lambda o: ", ".join(
                            f"{c.name} <{c.email}>"
                            for c in PartyContact.objects.filter(pk__in=o.mail_to)
                        )
                        or None,
                    ),
                    "items": (
                        "Items",
                        lambda o: "; ".join(
                            f"{ln.item} {_number(ln.qty)} {ln.unit.short_name}"
                            f" at {_number(ln.rate)}"
                            for ln in o.lines.select_related("item", "unit")
                        )
                        or None,
                    ),
                },
            ),
            PickList: Tracked(
                "pick_list",
                "Pick list",
                by_company,
                extras={
                    "pick_status": ("Status", lambda p: p.get_status_display()),
                    "rows": (
                        "Picked from",
                        lambda p: "; ".join(
                            f"{r.item} {_number(r.qty)} from {r.location}"
                            + (f" batch {r.batch}" if r.batch_id else "")
                            for r in p.lines.select_related("item", "location", "batch")
                        )
                        or None,
                    ),
                },
            ),
            DeliveryNote: Tracked(
                "delivery_note",
                "Delivery note",
                by_company,
                labels={"branch": "Despatch from", "area": "Despatch area"},
                extras={
                    "note_status": ("Status", lambda n: n.get_status_display()),
                    "ship_address_label": (
                        "Ship to",
                        lambda n: (n.ship_address or {}).get("label") or None,
                    ),
                    "items": (
                        "Items",
                        lambda n: "; ".join(
                            f"{ln.item} {_number(ln.qty)} {ln.unit.short_name}"
                            for ln in n.lines.select_related("item", "unit")
                        )
                        or None,
                    ),
                    "bins": (
                        "Sent from",
                        lambda n: "; ".join(
                            f"{b.line.item} {_number(b.qty)} from {b.location}"
                            + (f" batch {b.batch}" if b.batch_id else "")
                            for b in DeliveryNoteBin.objects.filter(
                                line__note=n, qty__gt=0
                            ).select_related("line__item", "location", "batch")
                        )
                        or None,
                    ),
                },
            ),
            StockTransfer: Tracked(
                "stock_transfer",
                "Stock transfer",
                by_company,
                labels={
                    "from_branch": "From branch",
                    "to_branch": "To branch",
                    "eway_bill_no": "E-way bill no",
                },
                extras={
                    "transfer_status": ("Status", lambda t: t.get_status_display()),
                    "items": (
                        "Items",
                        lambda t: "; ".join(
                            f"{ln.item} {_number(ln.qty)} {ln.unit.short_name}"
                            for ln in t.lines.select_related("item", "unit")
                        )
                        or None,
                    ),
                    "bins": (
                        "Sent from",
                        lambda t: "; ".join(
                            f"{b.line.item} {_number(b.qty)} from {b.location}"
                            + (f" batch {b.batch}" if b.batch_id else "")
                            for b in StockTransferBin.objects.filter(
                                line__transfer=t
                            ).select_related("line__item", "location", "batch")
                        )
                        or None,
                    ),
                },
            ),
            CustomerStock: Tracked(
                "customer_stock",
                "Stock receipt or delivery",
                by_company,
                labels={
                    "branch": "Branch",
                    "stores_person": "Received or handed over by",
                    "challan_no": "Customer's challan no",
                    "challan_date": "Customer's challan date",
                    "eway_bill_no": "E-way bill no",
                },
                extras={
                    "entry_status": ("Status", lambda e: e.get_status_display()),
                    "items": (
                        "Items",
                        lambda e: "; ".join(
                            f"{ln.item} {_number(ln.qty)} {ln.unit.short_name}"
                            + (f" into {ln.location}" if ln.location_id else "")
                            + (f" batch {ln.batch_number}" if ln.batch_number else "")
                            + (f", {ln.bags} × {ln.get_package_type_display()}" if ln.bags else "")
                            for ln in e.lines.select_related("item", "unit", "location")
                        )
                        or None,
                    ),
                    "bins": (
                        "Bins",
                        lambda e: "; ".join(
                            f"{b.line.item} {_number(b.qty)} "
                            + ("into " if e.kind == "receipt" else "from ")
                            + str(b.location or "the area")
                            + (
                                f" batch {b.batch or b.batch_number}"
                                if b.batch_id or b.batch_number
                                else ""
                            )
                            + (
                                f", {b.packages} × {b.get_package_type_display()} of "
                                f"{_number(b.package_qty)}"
                                if b.packages
                                else ""
                            )
                            for b in CustomerStockBin.objects.filter(line__entry=e).select_related(
                                "line__item", "location", "batch"
                            )
                        )
                        or None,
                    ),
                },
            ),
            OwnUse: Tracked(
                "own_use",
                "Own use",
                by_company,
                labels={"branch": "Branch", "stores_person": "Issued by"},
                extras={
                    "entry_status": ("Status", lambda e: e.get_status_display()),
                    "items": (
                        "Items",
                        lambda e: "; ".join(
                            f"{ln.item} {_number(ln.qty)} {ln.unit.short_name}"
                            + (f" to {ln.expense_ledger}" if ln.expense_ledger_id else "")
                            for ln in e.lines.select_related("item", "unit", "expense_ledger")
                        )
                        or None,
                    ),
                    "bins": (
                        "Taken from",
                        lambda e: "; ".join(
                            f"{b.line.item} {_number(b.qty)} from {b.location}"
                            + (f" batch {b.batch}" if b.batch_id else "")
                            for b in OwnUseBin.objects.filter(line__entry=e).select_related(
                                "line__item", "location", "batch"
                            )
                        )
                        or None,
                    ),
                },
            ),
            OpeningStock: Tracked(
                "opening_stock",
                "Opening stock",
                by_company,
                labels={"branch": "Store"},
                extras={
                    "entry_status": ("Status", lambda e: e.get_status_display()),
                    "items": (
                        "Lines",
                        lambda e: "; ".join(
                            f"{ln.item} {_number(ln.qty)} at {ln.location}"
                            + (
                                f" batch {ln.batch or ln.batch_number}"
                                if ln.batch_id or ln.batch_number
                                else ""
                            )
                            + f" @ {_number(ln.rate)}"
                            for ln in e.lines.select_related("item", "location", "batch")
                        )
                        or None,
                    ),
                },
            ),
            StockAdjustment: Tracked(
                "stock_adjustment",
                "Stock adjustment",
                by_company,
                labels={"branch": "Store"},
                extras={
                    "entry_status": ("Status", lambda e: e.get_status_display()),
                    "items": (
                        "Lines",
                        lambda e: "; ".join(
                            f"{b.line.get_direction_display()} {b.line.item} {_number(b.qty)}"
                            f" at {b.location}"
                            + (
                                f" batch {b.batch or b.batch_number}"
                                if b.batch_id or b.batch_number
                                else ""
                            )
                            + (
                                f" ({b.packages} × {b.package_type} × {_number(b.package_qty)})"
                                if b.packages
                                else f" from {b.package}"
                                if b.package_id
                                else ""
                            )
                            + f" @ {_number(b.rate)}"
                            for b in StockAdjustmentBin.objects.filter(line__entry=e)
                            .select_related("line__item", "location", "batch", "package")
                            .order_by("line__position", "id")
                        )
                        or None,
                    ),
                },
            ),
            ManufacturingOrder: Tracked(
                "manufacturing_order",
                "Manufacturing order",
                by_company,
                labels={
                    "branch": "Branch",
                    "bom": "BOM version",
                    "mrp": "MRP",
                    "usp": "USP",
                    "batch_no": "Batch No",
                    "pkd_date": "Pkd Date",
                    "best_before_value": "Best Before",
                    "best_before_unit": "Best Before in",
                    "expiry_date": "Expiry Date",
                    "packing_notes": "Packing Notes",
                    "cleaning_checklist": "Pre-Production Cleaning",
                    "materials_from": "Materials From",
                    "goods_to": "Goods Go To",
                },
                extras={
                    "order_status": ("Status", lambda m: m.get_status_display()),
                    "materials": (
                        "Materials",
                        lambda m: "; ".join(
                            f"{ln.item} {_number(ln.required)} {ln.unit.short_name}"
                            + ("" if ln.from_bom else " (added)")
                            for ln in m.lines.select_related("item", "unit")
                        )
                        or None,
                    ),
                },
            ),
            MaterialIssue: Tracked(
                "material_issue",
                "Material issue",
                by_company,
                labels={"order": "Manufacturing order", "issued_to": "Issued to"},
                extras={
                    "entry_status": ("Status", lambda e: e.get_status_display()),
                    "rows": (
                        "Packages",
                        lambda e: "; ".join(
                            f"{r.package or 'Loose'} {r.item} {_number(r.qty)} from {r.location}"
                            + (f" batch {r.batch}" if r.batch_id else "")
                            + (" (extra)" if r.extra else "")
                            for r in e.rows.select_related("item", "location", "batch", "package")
                        )
                        or None,
                    ),
                },
            ),
            MaterialReturn: Tracked(
                "material_return",
                "Material return",
                by_company,
                labels={"order": "Manufacturing order", "returned_by": "Returned by"},
                extras={
                    "entry_status": ("Status", lambda e: e.get_status_display()),
                    "rows": (
                        "Packages",
                        lambda e: "; ".join(
                            f"{r.package or r.made_package or 'New package'} {r.item} "
                            f"{_number(r.qty)} into {r.location}"
                            + (f" batch {r.batch}" if r.batch_id else "")
                            for r in e.rows.select_related(
                                "item", "location", "batch", "package", "made_package"
                            )
                        )
                        or None,
                    ),
                },
            ),
            ProductionEntry: Tracked(
                "production_entry",
                "Production entry",
                by_company,
                labels={"order": "Manufacturing order", "made_by": "Made by"},
                extras={
                    "entry_status": ("Status", lambda e: e.get_status_display()),
                    "puts": (
                        "Goods",
                        lambda e: "; ".join(
                            f"{p.packages} x {p.package_qty} into {p.location}"
                            for p in e.puts.select_related("location")
                        )
                        or None,
                    ),
                },
            ),
            SalesInvoice: Tracked(
                "sales_invoice",
                "Sales invoice",
                by_company,
                labels={
                    "branch": "Despatch from",
                    "irn": "IRN",
                    "ack_date": "Ack date",
                    "eway_bill_no": "e-Way bill no",
                    "eway_bill_date": "e-Way bill date",
                    "eway_valid_until": "e-Way bill valid until",
                },
                formats={
                    "ack_date": _local_time,
                    "eway_bill_date": _local_time,
                    "eway_valid_until": _local_time,
                    "signed_qr": lambda v: "Given" if v else None,
                    "bill_address": lambda v: (v or {}).get("label") or None,
                    "ship_address": lambda v: (v or {}).get("label") or None,
                },
                extras={
                    "invoice_status": ("Status", lambda i: i.get_status_display()),
                    "notes_billed": (
                        "Delivery notes",
                        lambda i: ", ".join(
                            n.number for n in i.delivery_notes.order_by("note_date", "number")
                        )
                        or None,
                    ),
                    "items": (
                        "Items",
                        lambda i: "; ".join(
                            f"{ln.item} {_number(ln.qty)} {ln.unit.short_name}"
                            f" at {_number(ln.rate)}"
                            for ln in i.lines.select_related("item", "unit")
                        )
                        or None,
                    ),
                    "charge_rows": (
                        "Charges",
                        lambda i: "; ".join(
                            f"{c.item} {c.amount}" for c in i.charges.select_related("item")
                        )
                        or None,
                    ),
                },
            ),
            Receipt: Tracked(
                "receipt",
                "Receipt",
                by_company,
                labels={
                    "branch": "Branch",
                    "receipt_date": "Date",
                    "received_in": "Received in",
                    "reference": "UTR / cheque no",
                    "drawn_on": "Drawn on",
                    "tds_total": "TDS deducted",
                    "total": "Amount received",
                    "advance_used": "Advances used",
                    "exchange_rate": "Bank rate",
                    "fc_total": "Received in the currency",
                    "fc_on_account": "On account in the currency",
                    "fc_bank_charges": "Bank charges in the currency",
                    "bank_charges": "Bank charges",
                    "exchange_difference": "Exchange gain (-) or loss",
                    "purpose_code": "Purpose code",
                    "firc_no": "FIRC / e-BRC no",
                },
                extras={
                    "receipt_status": ("Status", lambda r: r.get_status_display()),
                    "bills": (
                        "Bills",
                        lambda r: "; ".join(
                            f"{ln.invoice.number if ln.invoice_id else ln.opening_bill.ref} "
                            f"{_number(ln.amount)}"
                            + (f" + TDS {ln.tds_section} {_number(ln.tds)}" if ln.tds else "")
                            for ln in r.lines.select_related("invoice", "opening_bill")
                        )
                        or None,
                    ),
                    "advances": (
                        "Advances used",
                        lambda r: "; ".join(
                            f"{u.advance.number} {_number(u.fc_amount or u.amount)}"
                            for u in r.advances_used.select_related("advance")
                        )
                        or None,
                    ),
                },
            ),
            CreditNote: Tracked(
                "credit_note",
                "Credit note",
                by_company,
                labels={
                    "branch": "Despatch from",
                    "irn": "IRN",
                    "ack_date": "Ack date",
                    "customer_ref": "Customer's ref",
                },
                formats={
                    "ack_date": _local_time,
                    "signed_qr": lambda v: "Given" if v else None,
                },
                extras={
                    "note_status": ("Status", lambda n: n.get_status_display()),
                    "items": (
                        "Items",
                        lambda n: "; ".join(
                            f"{ln.item} {_number(ln.qty)} {ln.unit.short_name}"
                            + (f" less {_number(ln.rate)}" if n.kind == "rate" else "")
                            + (f" into {ln.location}" if ln.location_id else "")
                            + "".join(
                                f", bag {b.package.number} {_number(b.qty)}"
                                for b in ln.bags.select_related("package")
                            )
                            for ln in n.lines.select_related("item", "unit", "location")
                            if ln.qty and ln.taxable
                        )
                        or None,
                    ),
                },
            ),
            PurchaseOrder: Tracked(
                "purchase_order",
                "Purchase order",
                by_company,
                extras={
                    # "status" itself is skipped (a shipment's comes from tracking).
                    "order_status": ("Status", lambda o: o.get_status_display()),
                    "import_terms": ("Import details", _import_words),
                    "charges": (
                        "Charges",
                        lambda o: "; ".join(
                            f"{c.item} {c.amount}"
                            + (f" + GST {_number(c.gst_rate)}%" if c.gst_rate else "")
                            + {
                                "no": " (not in stock cost)",
                                "qty": " (stock cost by quantity)",
                                "value": " (stock cost by value)",
                            }.get(c.add_to_stock, "")
                            for c in o.charges.select_related("item")
                        )
                        or None,
                    ),
                    "supplier_address_label": (
                        "Supplier address",
                        lambda o: (o.supplier_address or {}).get("label") or None,
                    ),
                    "mail_contacts": (
                        "Mail to",
                        lambda o: ", ".join(
                            f"{c.name} <{c.email}>"
                            for c in PartyContact.objects.filter(pk__in=o.mail_to)
                        )
                        or None,
                    ),
                    "whatsapp_contacts": (
                        "WhatsApp to",
                        lambda o: ", ".join(
                            f"{c.name} ({c.phone})"
                            for c in PartyContact.objects.filter(pk__in=o.whatsapp_to)
                        )
                        or None,
                    ),
                    "items": (
                        "Items",
                        lambda o: "; ".join(
                            f"{ln.item} {_number(ln.qty)} {ln.unit.short_name}"
                            f" at {_number(ln.rate)}"
                            + (f" less {_number(ln.discount_pct)}%" if ln.discount_pct else "")
                            for ln in o.lines.select_related("item", "unit")
                        )
                        or None,
                    ),
                },
            ),
        }
    )


TYPE_LABELS: dict[str, str] = {}


def _number(value: Decimal | None) -> str | None:
    if value is None:
        return None
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _shown(f: models.Field, record: models.Model, formats) -> Any:
    """A field's value as people would read it."""
    if f.name in formats:
        value = f.value_from_object(record)
        return None if value in (None, "") else formats[f.name](value)
    if f.is_relation:
        related = getattr(record, f.name)
        return str(related) if related is not None else None
    value = f.value_from_object(record)
    if value is None or value == "":
        return None
    if f.choices:
        return getattr(record, f"get_{f.name}_display")()
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, Decimal):
        # Compare at the field's precision: 0 and 0.00 are the same amount.
        value = value.quantize(Decimal(1).scaleb(-f.decimal_places))
        return format(value, "f") if f.decimal_places == 2 else _number(value)
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, list):
        return ", ".join(map(str, value)) or None
    return value if isinstance(value, str | int | float) else str(value)


def _local_time(value) -> str:
    """A portal date and time as people read it: 20-11-2026 09:13 pm."""
    from django.utils import timezone

    return (
        timezone.localtime(value)
        .strftime("%d-%m-%Y %I:%M %p")
        .replace("AM", "am")
        .replace("PM", "pm")
    )


def _plans(item) -> str | None:
    """An item's Stock Planning lines, one per branch, as the activity shows them."""
    out = []
    for p in item.plans.select_related("branch", "transfer_from"):
        how = p.get_fulfilment_display()
        if p.transfer_from_id:
            how += f" from {p.transfer_from.name}"
        up = f", up to {_number(p.order_up_to)}" if p.order_up_to is not None else ""
        out.append(f"{p.branch.name}: {how}, safety {_number(p.safety_qty)}{up}")
    return "; ".join(out) or None


def snapshot(record: models.Model) -> Snapshot:
    spec = TRACKED[type(record)]
    out: Snapshot = {}
    for f in record._meta.concrete_fields:
        if f.name in SKIP or (f.is_relation and f.name == "company"):
            continue
        plain = str(f.verbose_name)[:1].upper() + str(f.verbose_name)[1:]
        label = spec.labels.get(f.name) or LABELS.get(f.name) or plain
        out[f.name] = (label, _shown(f, record, spec.formats))
    if record.pk is not None:
        # One look-up cache per snapshot: many extras read the same related
        # record (every party detail of a ledger reads its party), so it is
        # fetched once, not once per extra (2026-12-28, parties import).
        token = _snapshot_cache.set({})
        try:
            for name, (label, read) in spec.extras.items():
                out[name] = (label, read(record))
        finally:
            _snapshot_cache.reset(token)
    return out


_snapshot_cache: ContextVar[dict | None] = ContextVar("audit_snapshot_cache", default=None)


def once(key, load: Callable[[], Any]) -> Any:
    """``load()`` once per snapshot for this key (just ``load()`` outside one)."""
    cache = _snapshot_cache.get()
    if cache is None:
        return load()
    if key not in cache:
        cache[key] = load()
    return cache[key]


def _empty(value) -> bool:
    return value in (None, "", "No", "0.00", "0")


def _changes(before: Snapshot | None, after: Snapshot) -> list[dict]:
    if before is None:  # a new record: everything that was filled in
        return [
            {"field": k, "label": label, "old": None, "new": v}
            for k, (label, v) in after.items()
            if not _empty(v)
        ]
    return [
        {"field": k, "label": label, "old": before.get(k, (label, None))[1], "new": v}
        for k, (label, v) in after.items()
        if before.get(k, (label, None))[1] != v
    ]


# --- Who is making the change, and merging saves within one request ------


@dataclass
class _Pending:
    before: Snapshot | None  # None: the record was added in this scope
    entry: Any = None  # the AuditEntry written so far, if any


@dataclass
class _Scope:
    user: Any = None
    pending: dict[tuple[str, int], _Pending] = field(default_factory=dict)
    paused: bool = False


_scope: ContextVar[_Scope | None] = ContextVar("myerp_audit_scope", default=None)


@contextmanager
def scope(user=None) -> Iterator[None]:
    """Group the changes made in this block, made by `user`.
    The audit middleware opens one per request."""
    token = _scope.set(_Scope(user=user))
    try:
        yield
    finally:
        _scope.reset(token)


def acting_user():
    """Who is making the changes now (the signed-in person of this request), or
    None outside a request."""
    s = _scope.get()
    return s.user if s is not None else None


@contextmanager
def paused() -> Iterator[None]:
    """Changes in this block are not logged: MyERP's own setup, such as the
    standard ledger groups every new company starts with."""
    current = _scope.get()
    token = _scope.set(_Scope(user=current.user if current else None, paused=True))
    try:
        yield
    finally:
        _scope.reset(token)


def _current_user(s: _Scope):
    user = s.user
    if user is not None and not getattr(user, "is_authenticated", False):
        return None
    return user


def _write(record, key, pending: _Pending, action: str, changes: list[dict], s: _Scope):
    from audit.models import AuditEntry

    db = record._state.db
    entry = pending.entry
    if entry is not None:
        entry._recorder_amend = True
        if not changes and action != AuditEntry.DELETE:
            entry.delete(using=db)
            pending.entry = None
            return
        entry.action = action if entry.action != AuditEntry.CREATE else entry.action
        entry.changes, entry.record_name = changes, str(record)[:200]
        entry.save(using=db)
        return
    if not changes and action == AuditEntry.UPDATE:
        return
    user = _current_user(s)
    spec = TRACKED[type(record)]
    pending.entry = AuditEntry.objects.using(db).create(
        user=user,
        user_name=(user.display_name if user else "MyERP")[:150],
        company_id=spec.company(record),
        record_type=key[0],
        record_id=key[1],
        record_name=str(record)[:200],
        action=action,
        changes=changes,
    )


def _active_scope() -> tuple[_Scope, bool]:
    """The open scope, or a one-off one for saves outside a request."""
    s = _scope.get()
    return (s, False) if s is not None else (_Scope(), True)


def _on_pre_save(sender, instance, raw=False, **kwargs):
    if raw or sender not in TRACKED:
        return
    s, _ = _active_scope()
    if s.paused:
        return
    if instance.pk is None or instance._state.adding:
        before = None
    else:
        old = sender._default_manager.using(instance._state.db).filter(pk=instance.pk).first()
        before = snapshot(old) if old is not None else None
    instance._audit_before = before


def _on_post_save(sender, instance, created, raw=False, **kwargs):
    from audit.models import AuditEntry

    if raw or sender not in TRACKED:
        return
    s, one_off = _active_scope()
    if s.paused:
        return
    key = (TRACKED[sender].key, instance.pk)
    pending = s.pending.get(key)
    if pending is None:
        pending = _Pending(before=None if created else getattr(instance, "_audit_before", None))
        if not one_off:
            s.pending[key] = pending
    action = AuditEntry.CREATE if pending.before is None else AuditEntry.UPDATE
    _write(instance, key, pending, action, _changes(pending.before, snapshot(instance)), s)


def _import_words(o) -> str | None:
    from buying.imports import labelled

    d = labelled(o.import_details or {})
    parts = [
        " ".join(x for x in (d.get("incoterm"), d.get("named_place")) if x),
        d.get("mode_label", ""),
        " to ".join(x for x in (d.get("port_loading"), d.get("port_discharge")) if x),
        d.get("payment_label", ""),
        ", ".join(d.get("documents_labels") or []),
    ]
    return "; ".join(p for p in parts if p) or None


def _expense_against(inv) -> str | None:
    from buying.expense_against import words

    return words(inv)


def touch(record: models.Model) -> None:
    """Fold changes made beside a record (its extras) into its entry."""
    from audit.models import AuditEntry

    sender = type(record)
    s = _scope.get()
    if sender not in TRACKED or s is None or s.paused:
        return
    key = (TRACKED[sender].key, record.pk)
    pending = s.pending.get(key)
    if pending is None:
        return  # the record itself was not saved in this request
    action = AuditEntry.CREATE if pending.before is None else AuditEntry.UPDATE
    _write(record, key, pending, action, _changes(pending.before, snapshot(record)), s)


def _on_pre_delete(sender, instance, **kwargs):
    if sender in TRACKED:
        instance._audit_last = snapshot(instance)


def _on_post_delete(sender, instance, **kwargs):
    from audit.models import AuditEntry

    if sender not in TRACKED:
        return
    s, _ = _active_scope()
    if s.paused:
        return
    last = getattr(instance, "_audit_last", None) or {}
    changes = [
        {"field": k, "label": label, "old": v, "new": None}
        for k, (label, v) in last.items()
        if not _empty(v)
    ]
    key = (TRACKED[sender].key, instance.pk)
    pending = s.pending.pop(key, None) or _Pending(before=last)
    _write(instance, key, pending, AuditEntry.DELETE, changes, s)


def _on_m2m(sender, instance, action, **kwargs):
    if action.startswith("post_") and type(instance) in TRACKED:
        touch(instance)


def connect() -> None:
    _register()
    TYPE_LABELS.update({t.key: t.label for t in TRACKED.values()})
    for model in TRACKED:
        pre_save.connect(_on_pre_save, sender=model, dispatch_uid=f"audit-pre-{model.__name__}")
        post_save.connect(_on_post_save, sender=model, dispatch_uid=f"audit-{model.__name__}")
        pre_delete.connect(_on_pre_delete, sender=model, dispatch_uid=f"audit-pd-{model.__name__}")
        post_delete.connect(
            _on_post_delete, sender=model, dispatch_uid=f"audit-del-{model.__name__}"
        )
        for m2m in model._meta.many_to_many:
            m2m_changed.connect(
                _on_m2m, sender=m2m.remote_field.through, dispatch_uid=f"audit-m2m-{m2m}"
            )
