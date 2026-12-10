"""Entry › Purchase › Advance Licences (Sidharth, 2026-12-07, previews
mockups/advance-licence/1-3).

An Advance Licence (the DGFT's Advance Authorisation) lets one company import
set quantities and CIF values free of customs duty (BCD, SWS and IGST) until
"Import Valid Till", against a promise to export set quantities and FOB values
by "Export Obligation Till" (usually 12 and 18 months from the licence date;
DGFT letters extend them, `AdvanceLicenceExtension`).

* Only an Owner adds or changes a licence; people who may see purchases see it.
* Each import line names the licence's S.No, its quantity and CIF value, and
  the items of ours it covers; each export line the same with the FOB value.
* What is used of each import line and the duty saved come from the bills of
  entry debited to it (`usage`); what is exported will come from export
  invoices when Sales has them (Sidharth, 2026-12-07: "keep it for later when
  we touch sales"), so for now nothing counts as exported.
* "Duty At Risk" is the duty saved times the share of the export obligation
  still not met: what customs would ask back, with interest, if the exports
  were never made. It is shown, never posted.
* The hourly scheduled run rings the bell for the Owners, and mails them, 90,
  30 and 7 days before "Import Valid Till" and "Export Obligation Till" of an
  open licence (`remind`).
"""

from __future__ import annotations

import datetime
import html as html_lib
import re
from decimal import Decimal

from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit import recorder
from buying.api import VIEW, _check, _company, _plain
from buying.models import (
    AdvanceLicence,
    AdvanceLicenceExport,
    AdvanceLicenceExtension,
    AdvanceLicenceImport,
)
from core import duplicates
from core.api import Signed
from core.companies import visible_companies
from core.models import Item, Unit
from tenancy.context import tenant_atomic

ZERO = Decimal("0")
OWNER_ONLY = "Only an Owner can add or change an advance licence."
REMIND_DAYS = (90, 30, 7)
NUMBER = re.compile(r"^\d{10}$")
PORT = re.compile(r"^[A-Z]{5}[A-Z0-9]$")
HSN = re.compile(r"^\d{4,8}$")


# Dates, use and figures ---------------------------------------------------------


def _last(lic: AdvanceLicence, what: str, issued: datetime.date) -> datetime.date:
    moved = [x.new_date for x in lic.extensions.all() if x.what == what]
    return moved[-1] if moved else issued


def import_valid_till(lic: AdvanceLicence) -> datetime.date:
    return _last(lic, AdvanceLicenceExtension.IMPORT, lic.import_till)


def export_valid_till(lic: AdvanceLicence) -> datetime.date:
    return _last(lic, AdvanceLicenceExtension.EXPORT, lic.export_till)


def _debits(licence_ids, exclude_entry: int | None = None):
    """The submitted bill of entry lines that took goods off these licences:
    home consumption and ex-bond (into-bond only notes the licence)."""
    from buying.models import BillOfEntry, BillOfEntryLine

    rows = BillOfEntryLine.objects.filter(
        licence_line__licence_id__in=licence_ids, entry__status=BillOfEntry.SUBMITTED
    ).exclude(entry__boe_type=BillOfEntry.INTO_BOND)
    if exclude_entry:
        rows = rows.exclude(entry_id=exclude_entry)
    return rows.select_related("entry", "licence_line", "item", "unit")


def debit(ln) -> dict:
    """What one bill of entry line takes off its licence line: the quantity in
    the licence's unit, the CIF value (the assessable value) in the licence
    currency and in rupees, and the duty it did not pay."""
    rate = ln.entry.customs_rate or Decimal("1")
    return {
        "qty": in_unit(ln.item_id, ln.qty, ln.unit_id, ln.licence_line.unit_id),
        "value_fc": (ln.assessable / rate).quantize(Decimal("0.01")),
        "value_inr": ln.assessable,
        "duty_saved": ln.bcd + ln.sws + ln.other_duty + ln.igst,
    }


def usage(lic: AdvanceLicence, exclude_entry: int | None = None) -> dict[int, dict]:
    """What the submitted bills of entry took of each import line, by line id:
    {"qty", "value_fc", "value_inr", "duty_saved"} (preview 9)."""
    out: dict[int, dict] = {}
    for ln in _debits([lic.pk], exclude_entry):
        row = out.setdefault(
            ln.licence_line_id,
            {"qty": ZERO, "value_fc": ZERO, "value_inr": ZERO, "duty_saved": ZERO},
        )
        for key, value in debit(ln).items():
            row[key] += value
    return out


def exported(lic: AdvanceLicence) -> dict[int, dict]:
    """What export invoices met of each export line, by line id: {"qty",
    "value_fc", "value_inr"}: submitted export invoices with their shipping bill,
    under the sales order lines' licence parts (selling/export_licences.py)."""
    from selling.export_licences import advance_exported

    return advance_exported(lic)


def in_unit(item_id: int, qty: Decimal, unit_id: int, to_unit_id: int) -> Decimal:
    """`qty` of an item in one of its units, in another of its units (the
    licence's), through the item's stock-unit factors."""
    if unit_id == to_unit_id:
        return qty
    from stock.transfers import _factor

    return qty * _factor(item_id, unit_id) / _factor(item_id, to_unit_id)


def _open_order_lines(exclude_order: int | None = None):
    from buying.models import PurchaseOrder, PurchaseOrderLine

    rows = PurchaseOrderLine.objects.filter(
        licence_line__isnull=False, closed_at__isnull=True
    ).exclude(order__status__in=(PurchaseOrder.DRAFT, PurchaseOrder.CANCELLED))
    if exclude_order:
        rows = rows.exclude(order_id=exclude_order)
    return rows.select_related("order", "licence_line")


def pending(ln) -> tuple[Decimal, Decimal]:
    """What an order line tagged to a licence item still brings, in the
    licence's unit and the order's currency: (qty, value)."""
    left = max(ln.qty - ln.received_qty, ZERO) if ln.closed_at is None else ZERO
    if not left or not ln.qty:
        return ZERO, ZERO
    value = ln.taxable * left / ln.qty
    return in_unit(ln.item_id, left, ln.unit_id, ln.licence_line.unit_id), value


def on_order(licence_ids, exclude_order: int | None = None) -> dict[int, dict]:
    """What open orders still bring under each licence import line, by line
    id: {"qty", "value_fc", "orders": [order ids]}."""
    out: dict[int, dict] = {}
    for ln in _open_order_lines(exclude_order).filter(licence_line__licence_id__in=licence_ids):
        q, v = pending(ln)
        if not q and not v:
            continue
        row = out.setdefault(ln.licence_line_id, {"qty": ZERO, "value_fc": ZERO, "orders": set()})
        row["qty"] += q
        row["value_fc"] += v
        row["orders"].add(ln.order_id)
    return out


def _share(done: Decimal, of: Decimal) -> Decimal:
    if of <= 0:
        return ZERO
    return min(done / of, Decimal("1"))


def figures(lic: AdvanceLicence, today: datetime.date | None = None) -> dict:
    """The licence with what is used, left and at risk, line by line."""
    today = today or timezone.localdate()
    used, done = usage(lic), exported(lic)
    ordered = on_order([lic.pk])
    none = {"qty": ZERO, "value_fc": ZERO, "value_inr": ZERO, "duty_saved": ZERO}
    nothing = {"qty": ZERO, "value_fc": ZERO}
    imports, exports = [], []
    for ln in lic.imports.all():
        u = used.get(ln.pk, none)
        imports.append(
            {
                "id": ln.pk,
                "used_qty": u["qty"],
                "used_fc": u["value_fc"],
                "used_inr": u["value_inr"],
                "duty_saved": u["duty_saved"],
                "left_qty": max(ln.qty - u["qty"], ZERO),
                "left_fc": max(ln.value_fc - u["value_fc"], ZERO),
                "on_order_qty": ordered.get(ln.pk, nothing)["qty"],
                "on_order_fc": ordered.get(ln.pk, nothing)["value_fc"],
                "used_share": max(_share(u["qty"], ln.qty), _share(u["value_fc"], ln.value_fc)),
            }
        )
    for ln in lic.exports.all():
        d = done.get(ln.pk, none)
        exports.append(
            {
                "id": ln.pk,
                "done_qty": d["qty"],
                "done_fc": d["value_fc"],
                "done_inr": d["value_inr"],
                "left_qty": max(ln.qty - d["qty"], ZERO),
                "left_fc": max(ln.value_fc - d["value_fc"], ZERO),
                "done_share": min(_share(d["qty"], ln.qty), _share(d["value_fc"], ln.value_fc)),
            }
        )
    allowed_fc = sum((ln.value_fc for ln in lic.imports.all()), ZERO)
    used_fc = sum((r["used_fc"] for r in imports), ZERO)
    due_fc = sum((ln.value_fc for ln in lic.exports.all()), ZERO)
    done_fc = sum((r["done_fc"] for r in exports), ZERO)
    saved = sum((r["duty_saved"] for r in imports), ZERO)
    export_share = _share(done_fc, due_fc)
    export_met = bool(exports) and all(r["left_qty"] <= 0 and r["left_fc"] <= 0 for r in exports)
    import_till, export_till = import_valid_till(lic), export_valid_till(lic)
    imports_over = today > import_till or (
        bool(imports) and all(r["left_qty"] <= 0 or r["left_fc"] <= 0 for r in imports)
    )
    stage = lic.status
    if stage == AdvanceLicence.OPEN:
        stage = "export_done" if export_met else "imports_done" if imports_over else "open"
    labels = {
        **dict(AdvanceLicence.STATUSES),
        "export_done": "Export Done",
        "imports_done": "Imports Done",
    }
    settled = lic.status in (AdvanceLicence.CLOSING_APPLIED, AdvanceLicence.CLOSED)
    at_risk = ZERO if settled or export_met else saved * (1 - export_share)
    return {
        "imports": imports,
        "exports": exports,
        "allowed_fc": allowed_fc,
        "used_fc": used_fc,
        "left_fc": max(allowed_fc - used_fc, ZERO),
        "used_share": _share(used_fc, allowed_fc),
        "due_fc": due_fc,
        "done_fc": done_fc,
        "still_due_fc": max(due_fc - done_fc, ZERO),
        "done_share": export_share,
        "duty_saved": saved,
        "at_risk": at_risk.quantize(Decimal("0.01")),
        "import_valid_till": import_till,
        "export_valid_till": export_till,
        "import_days_left": (import_till - today).days,
        "export_days_left": (export_till - today).days,
        "stage": stage,
        "stage_label": labels[stage],
    }


# Saving ---------------------------------------------------------------------------


class LineSerializer(serializers.Serializer):
    serial = serializers.IntegerField(min_value=1, max_value=999)
    description = serializers.CharField(max_length=200)
    hsn = serializers.CharField(max_length=8, required=False, allow_blank=True, default="")
    qty = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0.000001"))
    unit = serializers.PrimaryKeyRelatedField(queryset=Unit.objects.all())
    value_fc = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0.01"))
    value_inr = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=Decimal("0.01"))
    items = serializers.PrimaryKeyRelatedField(
        queryset=Item.objects.all(), many=True, required=False, default=list
    )


class ImportLineSerializer(LineSerializer):
    duty_saved_inr = serializers.DecimalField(
        max_digits=18,
        decimal_places=2,
        min_value=ZERO,
        required=False,
        allow_null=True,
        default=None,
    )
    duty_saved_pct = serializers.DecimalField(
        max_digits=6,
        decimal_places=2,
        min_value=ZERO,
        max_value=Decimal("1000"),
        required=False,
        allow_null=True,
        default=None,
    )
    export_serial = serializers.IntegerField(
        min_value=1, max_value=999, required=False, allow_null=True, default=None
    )
    net_per_unit = serializers.DecimalField(
        max_digits=18,
        decimal_places=6,
        min_value=Decimal("0.000001"),
        required=False,
        allow_null=True,
        default=None,
    )
    wastage_pct = serializers.DecimalField(
        max_digits=7,
        decimal_places=3,
        min_value=ZERO,
        max_value=Decimal("1000"),
        required=False,
        allow_null=True,
        default=None,
    )


class ExtensionSerializer(serializers.Serializer):
    date = serializers.DateField()
    what = serializers.ChoiceField(choices=AdvanceLicenceExtension.WHAT)
    letter_no = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    new_date = serializers.DateField()
    notes = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class LicenceSerializer(serializers.Serializer):
    number = serializers.CharField(max_length=20)
    licence_date = serializers.DateField()
    issued_by = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    file_no = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    port_code = serializers.CharField(max_length=10)
    norms = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    norm_type = serializers.ChoiceField(
        choices=AdvanceLicence.NORM_TYPES, required=False, default="self"
    )
    amendment_no = serializers.CharField(
        max_length=10, required=False, allow_blank=True, default=""
    )
    export_rate = serializers.DecimalField(
        max_digits=18,
        decimal_places=6,
        min_value=Decimal("0.000001"),
        required=False,
        allow_null=True,
        default=None,
    )
    import_rate = serializers.DecimalField(
        max_digits=18,
        decimal_places=6,
        min_value=Decimal("0.000001"),
        required=False,
        allow_null=True,
        default=None,
    )
    actual_user = serializers.BooleanField(required=False, default=True)
    currency = serializers.CharField(max_length=3, required=False, default="USD")
    import_till = serializers.DateField()
    export_till = serializers.DateField()
    bond = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    duty_saved_limit = serializers.DecimalField(
        max_digits=18, decimal_places=2, required=False, allow_null=True, default=None
    )
    status = serializers.ChoiceField(
        choices=AdvanceLicence.STATUSES, required=False, default=AdvanceLicence.OPEN
    )
    closing_applied_on = serializers.DateField(required=False, allow_null=True, default=None)
    closing_file_no = serializers.CharField(
        max_length=60, required=False, allow_blank=True, default=""
    )
    closed_on = serializers.DateField(required=False, allow_null=True, default=None)
    closing_letter_no = serializers.CharField(
        max_length=60, required=False, allow_blank=True, default=""
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    imports = ImportLineSerializer(many=True, required=False, default=list)
    exports = LineSerializer(many=True, required=False, default=list)
    extensions = ExtensionSerializer(many=True, required=False, default=list)


def _lines(rows: list[dict], field: str, noun: str) -> None:
    seen: dict[int, int] = {}
    items: dict[int, int] = {}
    for n, r in enumerate(rows, start=1):
        if r["serial"] in seen:
            raise ValidationError(
                {field: [f"Line {n}: S.No {r['serial']} is already on line {seen[r['serial']]}."]}
            )
        seen[r["serial"]] = n
        r["description"] = duplicates.tidy(r["description"])
        r["hsn"] = r["hsn"].strip()
        if r["hsn"] and not HSN.match(r["hsn"]):
            raise ValidationError({field: [f"Line {n}: the HSN code is 4 to 8 digits."]})
        for item in r["items"]:
            if item.pk in items:
                raise ValidationError(
                    {
                        field: [
                            f"Line {n}: {item.name} is already on line {items[item.pk]}. "
                            f"Each of our items goes under one {noun} S.No."
                        ]
                    }
                )
            items[item.pk] = n


def _norms(imports: list[dict], exports: dict[int, dict]) -> None:
    """Each import line's norm: the export S.No it goes into, the net quantity
    one unit of that export takes and the wastage % on top. Either of the two
    may be typed; the other is worked out from the licence quantities."""
    for n, r in enumerate(imports, start=1):
        x = exports.get(r["export_serial"]) if r["export_serial"] else None
        if r["export_serial"] and x is None:
            raise ValidationError(
                {
                    "imports": [
                        f"Line {n}: there is no Export S.No {r['export_serial']} on the licence."
                    ]
                }
            )
        if x is None:
            if r["net_per_unit"] is not None or r["wastage_pct"] is not None:
                raise ValidationError(
                    {"imports": [f"Line {n}: pick the Export S.No this input goes into first."]}
                )
            continue
        gross = r["qty"] / x["qty"]  # what one export unit may take, wastage included
        if r["net_per_unit"] is not None and r["wastage_pct"] is None:
            r["wastage_pct"] = ((gross / r["net_per_unit"] - 1) * 100).quantize(Decimal("0.001"))
        elif r["wastage_pct"] is not None and r["net_per_unit"] is None:
            r["net_per_unit"] = (gross / (1 + r["wastage_pct"] / 100)).quantize(Decimal("0.000001"))


def norm(ln, exports: dict[int, AdvanceLicenceExport]) -> dict | None:
    """The norm check shown on the licence: net per unit with wastage, times
    the export quantity, against the licence quantity."""
    x = exports.get(ln.export_serial) if ln.export_serial else None
    if x is None or ln.net_per_unit is None:
        return None
    each = ln.net_per_unit * (1 + (ln.wastage_pct or ZERO) / 100)
    needed = each * x.qty
    return {
        "with_wastage": str(each.quantize(Decimal("0.000001"))),
        "for_export": str(needed.quantize(Decimal("0.001"))),
        "difference": str((ln.qty - needed).quantize(Decimal("0.001"))),
        # Rounding on the licence (a carton more, a gram less) still matches.
        "matches": abs(ln.qty - needed) <= max(ln.qty * Decimal("0.0005"), Decimal("0.001")),
    }


def _save(lic: AdvanceLicence, data: dict) -> AdvanceLicence:
    imports, exports = data.pop("imports"), data.pop("exports")
    extensions = data.pop("extensions")
    data["number"] = re.sub(r"\s+", "", data["number"])
    if not NUMBER.match(data["number"]):
        raise ValidationError({"number": ["The licence number is the 10 digits on the licence."]})
    duplicates.check_name(
        AdvanceLicence.objects.filter(company=lic.company),
        data["number"],
        field="number",
        exclude=lic.pk,
        kind="advance_licence",
        message='This company already has advance licence "{name}".',
    )
    data["port_code"] = data["port_code"].strip().upper()
    if not PORT.match(data["port_code"]):
        raise ValidationError(
            {"port_code": ["Type the 6-character port code on the licence, as INCCU1."]}
        )
    data["currency"] = data["currency"].strip().upper()
    if not re.match(r"^[A-Z]{3}$", data["currency"]):
        raise ValidationError({"currency": ["Type the 3-letter currency code, as USD."]})
    if data["norm_type"] != "sion":
        data["norms"] = ""  # the SION No is only for a SION licence
    for key in (
        "issued_by",
        "file_no",
        "norms",
        "amendment_no",
        "bond",
        "closing_file_no",
        "closing_letter_no",
    ):
        data[key] = duplicates.tidy(data[key])
    day = data["licence_date"]
    if data["import_till"] < day:
        raise ValidationError({"import_till": ["Import Valid Till is before the licence date."]})
    if data["export_till"] < data["import_till"]:
        raise ValidationError(
            {"export_till": ["Export Obligation Till is before Import Valid Till."]}
        )
    if data["status"] == AdvanceLicence.CLOSING_APPLIED and not data["closing_applied_on"]:
        raise ValidationError(
            {"closing_applied_on": ["Type the date the closing (EODC) was applied for."]}
        )
    if data["status"] == AdvanceLicence.CLOSED and not data["closed_on"]:
        raise ValidationError({"closed_on": ["Type the date of the closing letter (EODC)."]})
    if not imports:
        raise ValidationError({"imports": ["Add the import items on the licence."]})
    if not exports:
        raise ValidationError({"exports": ["Add the export items on the licence."]})
    _lines(imports, "imports", "import")
    _lines(exports, "exports", "export")
    _norms(imports, {r["serial"]: r for r in exports})
    if any(r["duty_saved_inr"] is not None for r in imports):
        # The licence prints the duty saved line by line; the limit is their total.
        data["duty_saved_limit"] = sum((r["duty_saved_inr"] or ZERO for r in imports), ZERO)
    for n, x in enumerate(extensions, start=1):
        if x["date"] < day:
            raise ValidationError({"extensions": [f"Extension {n}: dated before the licence."]})
        issued = data["import_till"] if x["what"] == "import" else data["export_till"]
        if x["new_date"] <= issued:
            raise ValidationError(
                {"extensions": [f"Extension {n}: the new date is not after the date it extends."]}
            )
    before = (import_valid_till(lic), export_valid_till(lic)) if lic.pk else None
    for key, value in data.items():
        setattr(lic, key, value)
    lic.save()
    lic.extensions.all().delete()
    AdvanceLicenceExtension.objects.bulk_create(
        [
            AdvanceLicenceExtension(
                licence=lic,
                date=x["date"],
                what=x["what"],
                letter_no=duplicates.tidy(x["letter_no"]),
                new_date=x["new_date"],
                notes=x["notes"].strip(),
            )
            for x in sorted(extensions, key=lambda x: (x["date"], x["new_date"]))
        ]
    )
    _put_lines(lic, AdvanceLicenceImport, lic.imports, imports)
    _put_lines(lic, AdvanceLicenceExport, lic.exports, exports)
    lic = _licences().get(pk=lic.pk)
    if before is not None:
        # A date moved: its reminders start again.
        moved = []
        if import_valid_till(lic) != before[0]:
            lic.import_reminded = None
            moved.append("import_reminded")
        if export_valid_till(lic) != before[1]:
            lic.export_reminded = None
            moved.append("export_reminded")
        if moved:
            lic.save(update_fields=moved)
    recorder.touch(lic)
    return lic


def _put_lines(lic, model, related, rows: list[dict]) -> None:
    """Lines are kept by S.No, so a line keeps its id (and what bills of entry
    debited to it) while it is changed."""
    old = {ln.serial: ln for ln in related.all()}
    keep = set()
    for r in rows:
        ln = old.get(r["serial"]) or model(licence=lic, serial=r["serial"])
        for key in ("description", "hsn", "qty", "unit", "value_fc", "value_inr"):
            setattr(ln, key, r[key])
        if model is AdvanceLicenceImport:
            for key in (
                "duty_saved_inr",
                "duty_saved_pct",
                "export_serial",
                "net_per_unit",
                "wastage_pct",
            ):
                setattr(ln, key, r[key])
        ln.save()
        ln.items.set(r["items"])
        keep.add(ln.pk)
    gone = related.exclude(pk__in=keep)
    if model is AdvanceLicenceImport:
        used = [ln.serial for ln in gone if ln.order_lines.exists() or ln.boe_lines.exists()]
        if used:
            raise ValidationError(
                {
                    "imports": [
                        f"S.No {', '.join(map(str, used))} is on purchase orders or bills of "
                        "entry; it cannot be taken off the licence."
                    ]
                }
            )
    if model is AdvanceLicenceExport:
        used = [ln.serial for ln in gone if ln.order_parts.exists()]
        if used:
            raise ValidationError(
                {
                    "exports": [
                        f"Export S.No {', '.join(map(str, used))} is on sales orders; it "
                        "cannot be taken off the licence."
                    ]
                }
            )
    gone.delete()


# Reading ----------------------------------------------------------------------------


def _licences():
    line_items = Prefetch("items", queryset=Item.objects.only("id", "name", "item_number"))
    return AdvanceLicence.objects.select_related("company").prefetch_related(
        Prefetch(
            "imports",
            queryset=AdvanceLicenceImport.objects.select_related("unit").prefetch_related(
                line_items
            ),
        ),
        Prefetch(
            "exports",
            queryset=AdvanceLicenceExport.objects.select_related("unit").prefetch_related(
                line_items
            ),
        ),
        "extensions",
    )


def _s(value) -> str | None:
    return None if value is None else str(value)


def _line_out(ln, extra: dict) -> dict:
    return {
        "id": ln.pk,
        "serial": ln.serial,
        "description": ln.description,
        "hsn": ln.hsn,
        "qty": str(ln.qty),
        "unit": ln.unit_id,
        "unit_name": ln.unit.short_name or ln.unit.name,
        "value_fc": str(ln.value_fc),
        "value_inr": str(ln.value_inr),
        "items": [
            {"id": i.pk, "name": i.name, "item_number": i.item_number}
            for i in sorted(ln.items.all(), key=lambda i: i.item_number)
        ],
        **{k: str(v) for k, v in extra.items() if k != "id"},
    }


def _value_addition(f: dict) -> str | None:
    """(FOB - CIF) / CIF, from the licence totals, in %."""
    cif, fob = f["allowed_fc"], f["due_fc"]
    if cif <= 0 or fob <= 0:
        return None
    return str(((fob - cif) / cif * 100).quantize(Decimal("0.01")))


def licence_out(lic: AdvanceLicence, today: datetime.date | None = None) -> dict:
    f = figures(lic, today)
    imp = {r["id"]: r for r in f["imports"]}
    exp = {r["id"]: r for r in f["exports"]}
    by_serial = {x.serial: x for x in lic.exports.all()}
    from selling import export_licences

    sold = {
        k: v.quantize(Decimal("0.001"))
        for k, v in export_licences.on_order([x.pk for x in lic.exports.all()]).items()
    }
    return {
        "id": lic.pk,
        "company": lic.company_id,
        "number": lic.number,
        "licence_date": lic.licence_date,
        "issued_by": lic.issued_by,
        "file_no": lic.file_no,
        "port_code": lic.port_code,
        "norms": lic.norms,
        "norm_type": lic.norm_type,
        "norm_type_label": lic.get_norm_type_display(),
        "amendment_no": lic.amendment_no,
        "export_rate": _s(lic.export_rate),
        "import_rate": _s(lic.import_rate),
        "value_addition": _value_addition(f),
        "actual_user": lic.actual_user,
        "currency": lic.currency,
        "import_till": lic.import_till,
        "export_till": lic.export_till,
        "bond": lic.bond,
        "duty_saved_limit": _s(lic.duty_saved_limit),
        "status": lic.status,
        "closing_applied_on": lic.closing_applied_on,
        "closing_file_no": lic.closing_file_no,
        "closed_on": lic.closed_on,
        "closing_letter_no": lic.closing_letter_no,
        "notes": lic.notes,
        "imports": [
            {
                **_line_out(ln, imp[ln.pk]),
                "duty_saved_inr": _s(ln.duty_saved_inr),
                "duty_saved_pct": _s(ln.duty_saved_pct),
                "export_serial": ln.export_serial,
                "net_per_unit": _s(ln.net_per_unit),
                "wastage_pct": _s(ln.wastage_pct),
                "norm": norm(ln, by_serial),
            }
            for ln in lic.imports.all()
        ],
        "exports": [
            {**_line_out(ln, exp[ln.pk]), "on_order_qty": str(sold.get(ln.pk, ZERO))}
            for ln in lic.exports.all()
        ],
        "orders": _orders_under(lic),
        # Submitted export sales orders with lines under this licence (2026-12-09).
        "export_orders": export_licences.orders_under_advance(lic),
        # Export invoices with their shipping bill, under this licence (2026-12-09).
        "export_invoices": export_licences.exports_under_advance(lic),
        "bills": _bills_under(lic),
        "extensions": [
            {
                "date": x.date,
                "what": x.what,
                "what_label": x.get_what_display(),
                "letter_no": x.letter_no,
                "new_date": x.new_date,
                "notes": x.notes,
            }
            for x in lic.extensions.all()
        ],
        **{
            k: (str(v) if isinstance(v, Decimal) else v)
            for k, v in f.items()
            if k not in ("imports", "exports")
        },
    }


def _bills_under(lic: AdvanceLicence) -> list[dict]:
    """The submitted bills of entry that took goods off the licence, line by line."""
    rows = []
    for ln in _debits([lic.pk]).order_by("entry__boe_date", "entry_id", "position"):
        d = debit(ln)
        e = ln.entry
        rows.append(
            {
                "entry": e.pk,
                "number": e.number,
                "boe_no": e.boe_no,
                "boe_date": e.boe_date,
                "port_code": e.port_code,
                "boe_type_label": e.get_boe_type_display(),
                "serial": ln.licence_line.serial,
                "item_name": ln.item.name,
                "qty": str(d["qty"]),
                "unit_name": ln.licence_line.unit.short_name or ln.licence_line.unit.name,
                "value_fc": str(d["value_fc"]),
                "value_inr": str(d["value_inr"]),
                "duty_saved": str(d["duty_saved"]),
            }
        )
    return rows


def _orders_under(lic: AdvanceLicence) -> list[dict]:
    """The submitted orders with lines under this licence, with what each line
    still brings."""
    from buying.models import PurchaseOrder, PurchaseOrderLine

    rows = (
        PurchaseOrderLine.objects.filter(licence_line__licence=lic)
        .exclude(order__status__in=(PurchaseOrder.DRAFT, PurchaseOrder.CANCELLED))
        .select_related("order__supplier", "item", "unit", "licence_line__unit")
        .order_by("-order__order_date", "order_id", "position")
    )
    out = []
    for ln in rows:
        q, v = pending(ln)
        out.append(
            {
                "order": ln.order_id,
                "number": ln.order.number,
                "order_date": ln.order.order_date,
                "supplier_name": ln.order.supplier.name,
                "currency": ln.order.currency,
                "serial": ln.licence_line.serial,
                "item_name": ln.item.name,
                "qty": str(ln.qty),
                "unit_name": ln.unit.short_name or ln.unit.name,
                "pending_qty": str(q),
                "pending_unit": ln.licence_line.unit.short_name or ln.licence_line.unit.name,
                "pending_fc": str(v.quantize(Decimal("0.01"))),
            }
        )
    return out


def picker_lines(company, exclude_order: int | None = None) -> list[dict]:
    """The import lines of the company's open licences, for the "Advance Licence
    · S.No" picker on an order line, with what is left after bills of entry and
    other open orders."""
    licences = list(_licences().filter(company=company, status=AdvanceLicence.OPEN))
    ordered = on_order([lic.pk for lic in licences], exclude_order)
    out = []
    for lic in licences:
        f = figures(lic)
        left = {r["id"]: r for r in f["imports"]}
        for ln in lic.imports.all():
            o = ordered.get(ln.pk, {"qty": ZERO, "value_fc": ZERO})
            out.append(
                {
                    "id": ln.pk,
                    "licence": lic.pk,
                    "number": lic.number,
                    "serial": ln.serial,
                    "description": ln.description,
                    "label": f"{lic.number} · {ln.serial} {ln.description}",
                    "items": [i.pk for i in ln.items.all()],
                    "currency": lic.currency,
                    "import_valid_till": f["import_valid_till"],
                    "unit": ln.unit_id,
                    "unit_name": ln.unit.short_name or ln.unit.name,
                    "left_qty": str(left[ln.pk]["left_qty"]),
                    "left_fc": str(left[ln.pk]["left_fc"]),
                    "on_order_qty": str(o["qty"]),
                    "on_order_fc": str(o["value_fc"].quantize(Decimal("0.01"))),
                }
            )
    return out


def check_line(company, order_date, currency: str, item, licence_line, old_id=None) -> str:
    """Why an order line cannot go under this licence item, or ""."""
    lic = licence_line.licence
    if lic.company_id != company.pk:
        return "Pick an advance licence of this company."
    if currency == "INR":
        return "Only an import order (in a foreign currency) goes under an advance licence."
    if licence_line.pk == old_id:
        return ""
    if lic.status != AdvanceLicence.OPEN:
        return f"Advance licence {lic.number} is {lic.get_status_display().lower()}."
    till = import_valid_till(lic)
    if order_date > till:
        return f"Advance licence {lic.number} allows imports only till {till:%d-%m-%Y}."
    if not any(i.pk == item.pk for i in licence_line.items.all()):
        return (
            f"{item.name} is not linked to S.No {licence_line.serial} of advance licence "
            f'{lic.number}; add it under "Our Items" on the licence first.'
        )
    return ""


def check_boe_line(company, currency: str, item, licence_line) -> str:
    """Why a bill of entry line cannot go under this licence item (when saved), or ""."""
    lic = licence_line.licence
    if lic.company_id != company.pk:
        return "Pick an advance licence of this company."
    if currency and currency != lic.currency:
        return f"Advance licence {lic.number} is in {lic.currency}; this bill is in {currency}."
    if not any(i.pk == item.pk for i in licence_line.items.all()):
        return (
            f"{item.name} is not linked to S.No {licence_line.serial} of advance licence "
            f'{lic.number}; add it under "Our Items" on the licence first.'
        )
    return ""


def check_boe(e, lines) -> list[str]:
    """Why the bill of entry's licence lines cannot be submitted (preview 9):
    the licence closed, the bill after "Import Valid Till", another port, or
    more quantity or CIF value than the licence line has left."""
    from buying.models import BillOfEntry

    if e.boe_type == BillOfEntry.INTO_BOND:
        return []  # into bond the licence is only noted; each ex-bond bill takes its part
    mine = [ln for ln in lines if ln.licence_line_id]
    if not mine:
        return []
    ids = {ln.licence_line.licence_id for ln in mine}
    # One bill at a time takes from a licence.
    list(AdvanceLicence.objects.select_for_update().filter(pk__in=ids).values_list("pk"))
    licences = {lic.pk: lic for lic in _licences().filter(pk__in=ids)}
    errors = []
    taking: dict[int, dict] = {}
    for ln in mine:
        lic = licences[ln.licence_line.licence_id]
        ln.licence_line.licence = lic
        ln.entry = e
        where = f"{ln.item.name} (advance licence {lic.number} S.No {ln.licence_line.serial})"
        if lic.status != AdvanceLicence.OPEN:
            errors.append(f"{where}: the licence is {lic.get_status_display().lower()}.")
            continue
        till = import_valid_till(lic)
        if e.boe_date and e.boe_date > till:
            errors.append(f"{where}: the licence allows imports only till {till:%d-%m-%Y}.")
            continue
        if e.port_code and e.port_code.upper() != lic.port_code.upper():
            errors.append(
                f"{where}: the licence is registered at {lic.port_code}, not {e.port_code}."
            )
            continue
        d = debit(ln)
        row = taking.setdefault(ln.licence_line_id, {"qty": ZERO, "value_fc": ZERO, "ln": ln})
        row["qty"] += d["qty"]
        row["value_fc"] += d["value_fc"]
    for lic in licences.values():
        used = usage(lic, exclude_entry=e.pk)
        for imp in lic.imports.all():
            row = taking.get(imp.pk)
            if row is None:
                continue
            u = used.get(imp.pk, {"qty": ZERO, "value_fc": ZERO})
            left_qty, left_fc = imp.qty - u["qty"], imp.value_fc - u["value_fc"]
            unit = imp.unit.short_name or imp.unit.name
            where = f"Advance licence {lic.number} S.No {imp.serial} {imp.description}"
            if row["qty"] > left_qty:
                errors.append(
                    f"{where}: this bill takes {_q(row['qty'])} {unit}; "
                    f"only {_q(max(left_qty, ZERO))} {unit} is left."
                )
            elif row["value_fc"] > left_fc:
                errors.append(
                    f"{where}: this bill takes {lic.currency} {row['value_fc']:,.2f} of CIF value; "
                    f"only {lic.currency} {max(left_fc, ZERO):,.2f} is left."
                )
    return errors


def _q(v: Decimal) -> str:
    return f"{v.normalize():f}"


def boe_summary(e) -> list[dict]:
    """What a bill of entry takes from each licence item it uses (preview 9):
    before this bill, this bill, after, and the duty saved."""
    from buying.models import BillOfEntry

    lines = [ln for ln in e.lines.all() if ln.licence_line_id]
    if not lines or e.boe_type == BillOfEntry.INTO_BOND:
        return []
    ids = {ln.licence_line.licence_id for ln in lines}
    licences = {lic.pk: lic for lic in _licences().filter(pk__in=ids)}
    used = {pk: usage(lic, exclude_entry=e.pk) for pk, lic in licences.items()}
    this: dict[int, dict] = {}
    for ln in lines:
        ln.entry = e
        d = debit(ln)
        row = this.setdefault(
            ln.licence_line_id, {"qty": ZERO, "value_fc": ZERO, "duty_saved": ZERO}
        )
        for key in row:
            row[key] += d[key]
    out = []
    for lic in licences.values():
        for imp in lic.imports.all():
            if imp.pk not in this:
                continue
            u = used[lic.pk].get(imp.pk, {"qty": ZERO, "value_fc": ZERO})
            t = this[imp.pk]
            before_qty, before_fc = imp.qty - u["qty"], imp.value_fc - u["value_fc"]
            out.append(
                {
                    "licence": lic.pk,
                    "number": lic.number,
                    "import_valid_till": import_valid_till(lic),
                    "serial": imp.serial,
                    "description": imp.description,
                    "currency": lic.currency,
                    "unit_name": imp.unit.short_name or imp.unit.name,
                    "before_qty": str(before_qty),
                    "before_fc": str(before_fc),
                    "this_qty": str(t["qty"]),
                    "this_fc": str(t["value_fc"]),
                    "after_qty": str(before_qty - t["qty"]),
                    "after_fc": str(before_fc - t["value_fc"]),
                    "duty_saved": str(t["duty_saved"]),
                }
            )
    return sorted(out, key=lambda r: (r["number"], r["serial"]))


def summary(o) -> list[dict]:
    """What an order takes from each licence item it uses (preview 6): left
    after bills of entry, on other open orders, this order, and after."""
    lines = [ln for ln in o.lines.all() if ln.licence_line_id]
    if not lines:
        return []
    ids = {ln.licence_line.licence_id for ln in lines}
    others = on_order(ids, exclude_order=o.pk)
    out: dict[int, dict] = {}
    for ln in lines:
        imp = ln.licence_line
        row = out.get(imp.pk)
        if row is None:
            lic = imp.licence
            left = {r["id"]: r for r in figures(lic)["imports"]}[imp.pk]
            other = others.get(imp.pk, {"qty": ZERO, "value_fc": ZERO})
            row = out[imp.pk] = {
                "licence": lic.pk,
                "number": lic.number,
                "serial": imp.serial,
                "description": imp.description,
                "currency": lic.currency,
                "import_valid_till": import_valid_till(lic),
                "unit_name": imp.unit.short_name or imp.unit.name,
                "left_qty": left["left_qty"],
                "left_fc": left["left_fc"],
                "other_qty": other["qty"],
                "other_fc": other["value_fc"],
                "this_qty": ZERO,
                "this_fc": ZERO,
            }
        row["this_qty"] += in_unit(ln.item_id, ln.qty, ln.unit_id, imp.unit_id)
        row["this_fc"] += ln.taxable
    rows = []
    for r in out.values():
        r["after_qty"] = r["left_qty"] - r["other_qty"] - r["this_qty"]
        r["after_fc"] = r["left_fc"] - r["other_fc"] - r["this_fc"]
        r["over"] = r["after_qty"] < 0 or r["after_fc"] < 0
        rows.append(
            {
                k: (str(v.quantize(Decimal("0.01"))) if k.endswith("_fc") else str(v))
                if isinstance(v, Decimal)
                else v
                for k, v in r.items()
            }
        )
    return sorted(rows, key=lambda r: (r["number"], r["serial"]))


def _owner(request) -> None:
    if not request.user.is_owner:
        raise PermissionDenied(OWNER_ONLY)


def _one(request, pk: int, lock: bool = False) -> AdvanceLicence:
    rows = AdvanceLicence.objects.select_for_update() if lock else _licences()
    lic = rows.filter(pk=pk, company__in=visible_companies(request.user)).first()
    if lic is None or "purchase" not in lic.company.modules:
        raise NotFound("No such advance licence.")
    return lic


class ListView(APIView):
    """GET ?view=open (the default: open, imports done or export done),
    imports_done, export_done, closing_applied, closed, lapsed or all: the
    company's licences, with the tiles' totals over every open licence. POST
    (Owners): a new licence."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        every = [licence_out(lic) for lic in _licences().filter(company=company)]
        view = request.query_params.get("view", "open")
        if view in ("imports_done", "export_done"):
            out = [r for r in every if r["stage"] == view]
        elif view in dict(AdvanceLicence.STATUSES):
            out = [r for r in every if r["status"] == view]
        else:
            out = every
        live = [r for r in every if r["status"] == AdvanceLicence.OPEN]
        add = lambda key, of: str(sum((Decimal(r[key]) for r in of), ZERO))  # noqa: E731
        return Response(
            {
                "rows": out,
                "totals": {
                    "open": len(live),
                    "closing": sum(
                        1 for r in every if r["status"] == AdvanceLicence.CLOSING_APPLIED
                    ),
                    "left_fc": add("left_fc", live),
                    "still_due_fc": add("still_due_fc", live),
                    "at_risk": add("at_risk", every),
                    "currencies": sorted({r["currency"] for r in live}),
                },
            }
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, VIEW)
        _owner(request)
        company = _company(request, pk)
        serializer = LicenceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        lic = _save(AdvanceLicence(company=company), dict(serializer.validated_data))
        return Response(licence_out(lic), status=status.HTTP_201_CREATED)


class LinesView(APIView):
    """GET ?order=<id>: the open licences' import lines for an order line's
    "Advance Licence · S.No" picker (that order's own lines left out of "on
    other orders")."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        order = request.query_params.get("order", "")
        return Response(picker_lines(company, int(order) if order.isdigit() else None))


class DetailView(APIView):
    """GET one licence; PATCH it (Owners). Never deleted: a licence ends as
    Closed or Lapsed."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(licence_out(_one(request, pk)))

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, VIEW)
        _owner(request)
        _one(request, pk, lock=True)
        lic = _licences().get(pk=pk)
        serializer = LicenceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        lic = _save(lic, dict(serializer.validated_data))
        return Response(licence_out(lic))


# Reminders -----------------------------------------------------------------------------


def _stage(days: int) -> int | None:
    """The reminder due with `days` left: 90, 30 or 7, or None."""
    if days < 0:
        return None
    due = [d for d in REMIND_DAYS if days <= d]
    return min(due) if due else None


def remind(now) -> int:
    """Ring the bell for the company's Owners, and mail them, 90, 30 and 7 days
    before each end date of an open licence, each once. Run every hour
    (run_scheduled)."""
    from core import mail
    from core.notifications import notify, people_with_roles

    today = timezone.localdate(now)
    sent = 0
    for lic in _licences().filter(status=AdvanceLicence.OPEN):
        f = figures(lic, today)
        due = []
        if f["stage"] == "open" and (s := _stage(f["import_days_left"])) is not None:
            if lic.import_reminded is None or s < lic.import_reminded:
                due.append(("import_reminded", s, "Import Valid Till", f["import_valid_till"]))
        if f["stage"] != "export_done" and (s := _stage(f["export_days_left"])) is not None:
            if lic.export_reminded is None or s < lic.export_reminded:
                due.append(("export_reminded", s, "Export Obligation Till", f["export_valid_till"]))
        for field, stage, label, day in due:
            days = (day - today).days
            if field == "import_reminded":
                title = f"Advance licence {lic.number}: imports end on {day:%d-%m-%Y}"
                body = (
                    f'{days} day(s) left to import under it ("{label}"). Still allowed: '
                    f"{lic.currency} {_plain(f['left_fc'])} of CIF value. Ask DGFT for an "
                    "extension if more is coming."
                )
            else:
                title = f"Advance licence {lic.number}: exports due by {day:%d-%m-%Y}"
                body = (
                    f'{days} day(s) left to meet the export obligation ("{label}"). Still to '
                    f"export: {lic.currency} {_plain(f['still_due_fc'])} of FOB value. Duty at "
                    f"risk: ₹{_plain(f['at_risk'])} plus interest. Ask DGFT for an extension "
                    "if the exports will be late."
                )
            owners = people_with_roles(lic.company, "owner")
            link = f"#/companies/{lic.company_id}/advance-licences?form={lic.pk}"
            to = sorted({u.email for u in owners if u.email})
            said = ""
            if to:
                try:
                    mail.send(
                        lic.company,
                        to=to,
                        subject=title,
                        text=body,
                        html='<div style="font-family:Arial,Helvetica,sans-serif;'
                        f'font-size:14px"><p>{html_lib.escape(body)}</p></div>',
                    )
                except mail.NotSetUp as exc:
                    said = f"\n\nNot mailed: {exc}"
                except ValidationError as exc:
                    detail = exc.detail
                    if isinstance(detail, dict):
                        detail = detail.get("detail")
                    said = f"\n\nNot mailed: {detail[0] if isinstance(detail, list) else detail}"
            notify(owners, lic.company, title, body + said, link)
            setattr(lic, field, stage)
            lic.save(update_fields=[field])
            sent += 1
    return sent


# The licence's own files: the licence copy, the bond, DGFT letters.


def _licence_files(request, pk: int):
    from core import attachments

    if not request.user.can(VIEW):
        raise attachments.NotFound("No such advance licence.")
    lic = AdvanceLicence.objects.filter(pk=pk, company__in=visible_companies(request.user)).first()
    if lic is None:
        raise attachments.NotFound("No such advance licence.")
    return attachments.Found(lic, request.user.is_owner)


def _register_files() -> None:
    from core import attachments

    attachments.register("advance_licence", _licence_files, "Advance Licence", entry=False)


_register_files()
