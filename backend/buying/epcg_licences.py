"""Masters › ImExp › EPCG Licences (Sidharth, 2026-12-07/08, previews
mockups/epcg-licence/1-4, preview 4 approved 2026-12-08).

An EPCG licence (the DGFT's Export Promotion Capital Goods authorisation) lets
one company bring in the machines on it free of customs duty (BCD, SWS and
IGST), until "Import Valid Till" (24 months), against an export obligation:
6 times the duty saved, within 6 years from the licence date, half of it in
years 1-4 ("Block 1") and half in years 5-6 ("Block 2"), over and above the
licence's "Annual Average" of exports, which must be kept each year first.

* Only an Owner adds or changes a licence; people who may see purchases see it.
* The capital goods on it are typed with their S.No, quantity and the duty
  saved the licence allows; the export products with their S.No and HSN. Our
  items count for a product when their HSN is the same, all 8 digits
  (Sidharth, 2026-12-08: "full matching").
* The obligation follows the duty actually saved on the bills of entry (and
  Indian purchase bills) under the licence; until there is one it follows the
  licence's own figure (preview 5, approved 2026-12-08). A fixed asset line of
  a bill of entry picks "EPCG Licence · S.No": no duty is paid, the BCD, SWS
  and IGST worked out are the duty saved, the obligation 6 times it. A fixed
  asset line of an Indian purchase bill picks it too, with the notional duty
  saved typed from the invalidation letter: its obligation is 75% of the
  usual (FTP 5.07), 6 × 75% × the duty saved. GST is charged on it as usual.
  Only submitted entries count; cancelling one puts it back (`usage`).
* Each machine's installation certificate is due 6 months from its bill of
  entry (or bill) date unless extended; the Owners type it on the licence
  page, and the bell rings 30 and 7 days before it is due while it is blank.
* Exports come from our own export sales invoices (Sidharth, 2026-12-07); until
  Sales has them nothing counts (`exported`).
* "Duty At Risk" is the duty saved times the share of the obligation not yet
  met: what customs would ask back, with interest. Shown, never posted.
* The hourly run rings the bell for the Owners, and mails them, 180, 90 and 30
  days before "Import Valid Till", the end of Block 1 and the end of the
  obligation of an open licence (`remind`).
"""

from __future__ import annotations

import datetime
import html as html_lib
import re
from decimal import Decimal

from django.db.models import Count, Prefetch
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit import recorder
from buying.api import VIEW, _check, _company, _plain
from buying.models import (
    BillOfEntry,
    BillOfEntryLine,
    EpcgInstallation,
    EpcgLicence,
    EpcgLicenceExtension,
    EpcgLicenceImport,
    EpcgLicenceProduct,
    PurchaseInvoice,
    PurchaseInvoiceExpenseLine,
)
from core import duplicates
from core.api import Signed
from core.companies import visible_companies
from core.models import Item, Unit
from tenancy.context import tenant_atomic

ZERO = Decimal("0")
TIMES = Decimal("6")  # the obligation: 6 times the duty saved
INDIAN_SHARE = Decimal("0.75")  # an Indian machine's obligation is 75% of it (FTP 5.07)
INSTALL_MONTHS = 6  # the installation certificate is due 6 months from the import
INSTALL_REMIND_DAYS = (30, 7)
BLOCK_SHARE = Decimal("0.5")  # Block 1 takes half of it
OWNER_ONLY = "Only an Owner can add or change an EPCG licence."
REMIND_DAYS = (180, 90, 30)
NUMBER = re.compile(r"^\d{10}$")
PORT = re.compile(r"^[A-Z]{5}[A-Z0-9]$")
HSN = re.compile(r"^\d{4,8}$")
PRODUCT_HSN = re.compile(r"^\d{8}$")


# Dates ---------------------------------------------------------------------------


def years_on(day: datetime.date, years: int) -> datetime.date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, month=3, day=1)


def months_on(day: datetime.date, months: int) -> datetime.date:
    """The day `months` on, the day before it (20-09-2026 gives 19-03-2027)."""
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    last = (datetime.date(year + month // 12, month % 12 + 1, 1) - datetime.timedelta(days=1)).day
    return datetime.date(year, month, min(day.day, last)) - datetime.timedelta(days=1)


def _last(lic: EpcgLicence, what: str, issued: datetime.date) -> datetime.date:
    moved = [x.new_date for x in lic.extensions.all() if x.what == what]
    return moved[-1] if moved else issued


def import_valid_till(lic: EpcgLicence) -> datetime.date:
    return _last(lic, EpcgLicenceExtension.IMPORT, lic.import_till)


def block_ends(lic: EpcgLicence) -> datetime.date:
    """The last day of Block 1: years 1-4 (05-03-2026 gives 04-03-2030)."""
    issued = years_on(lic.licence_date, lic.block_years) - datetime.timedelta(days=1)
    return _last(lic, EpcgLicenceExtension.BLOCK, issued)


def obligation_ends(lic: EpcgLicence) -> datetime.date:
    return _last(lic, EpcgLicenceExtension.OBLIGATION, lic.obligation_till)


def _fy(day: datetime.date) -> int:
    """The financial year a day falls in, by its first year (2026-27 is 2026)."""
    return day.year if day.month >= 4 else day.year - 1


# Use and figures -------------------------------------------------------------------


def _boe_lines(lic: EpcgLicence | None = None):
    """Submitted bill of entry lines under EPCG (all licences, or one)."""
    rows = BillOfEntryLine.objects.filter(
        epcg_line__isnull=False, entry__status=BillOfEntry.SUBMITTED
    )
    if lic is not None:
        rows = rows.filter(epcg_line__licence=lic)
    return rows.select_related(
        "entry", "epcg_line__licence", "bill_line__asset", "bill_line__unit", "epcg_installation"
    )


def _bill_lines(lic: EpcgLicence | None = None):
    """Submitted Indian purchase bill lines bought under EPCG."""
    rows = PurchaseInvoiceExpenseLine.objects.filter(
        epcg_line__isnull=False, invoice__status=PurchaseInvoice.SUBMITTED
    )
    if lic is not None:
        rows = rows.filter(epcg_line__licence=lic)
    return rows.select_related(
        "invoice", "epcg_line__licence", "asset", "unit", "epcg_installation"
    )


def boe_saved(ln: BillOfEntryLine) -> Decimal:
    """The duty an imported machine's line saved: BCD, SWS, other duty and IGST."""
    return ln.duty + ln.igst


def machines(lic: EpcgLicence) -> list[dict]:
    """ "Machines Bought Under This Licence" (preview 5): each submitted bill of
    entry line (imported) and Indian bill line under the licence, with its duty
    saved, the obligation it makes and its installation certificate."""
    out = []
    for ln in _boe_lines(lic):
        e, saved = ln.entry, boe_saved(ln)
        out.append(
            _machine(
                ln.epcg_line, "boe_line", ln.pk, "imported", "Imported", TIMES, saved,
                e.boe_date, e.number, f"BE {e.boe_no}", f"bills-of-entry?view={e.pk}",
                ln.bill_line.asset, ln.qty, ln.bill_line.unit,
                getattr(ln, "epcg_installation", None),
            )
        )  # fmt: skip
    for ln in _bill_lines(lic):
        inv, saved = ln.invoice, ln.epcg_duty_saved or ZERO
        out.append(
            _machine(
                ln.epcg_line, "bill_line", ln.pk, "indian", "Indian", TIMES * INDIAN_SHARE, saved,
                inv.bill_date or inv.posting_date, inv.number, f"bill {inv.bill_no}",
                f"purchase-invoices?view={inv.pk}", ln.asset, ln.qty, ln.unit,
                getattr(ln, "epcg_installation", None),
            )
        )  # fmt: skip
    out.sort(key=lambda m: (m["date"] or datetime.date.min, m["number"]))
    return out


def on_order(lic: EpcgLicence) -> list[dict]:
    """Machines ordered under the licence and not yet billed (2026-12-24,
    preview mockups/fixed-assets/3): a note only, the obligation still follows
    the actual duty saved."""
    from buying.models import PurchaseOrder, PurchaseOrderAssetLine
    from buying.order_assets import to_bill

    rows = (
        PurchaseOrderAssetLine.objects.filter(
            epcg_line__licence=lic,
            closed_at__isnull=True,
            order__status__in=[PurchaseOrder.ORDERED, PurchaseOrder.PART_RECEIVED],
        )
        .select_related("order", "asset", "unit", "epcg_line")
        .order_by("order__order_date", "order_id", "position")
    )
    return [
        {
            "order": al.order_id,
            "number": al.order.number,
            "date": al.order.order_date,
            "serial": al.epcg_line.serial,
            "qty": to_bill(al),
            "unit_name": al.unit.short_name or al.unit.name,
            "asset": al.asset_id,
            "asset_label": f"{al.asset.number} {al.asset.name}",
        }
        for al in rows
        if to_bill(al) > 0
    ]


def _machine(imp, key, pk, kind, kind_label, times, saved, day, number, ref, link, asset, qty,
             unit, inst) -> dict:  # fmt: skip
    due = months_on(day, INSTALL_MONTHS) if day else None
    till = inst.extended_till if inst and inst.extended_till else due
    return {
        "key": key,
        "line": pk,
        "import_line": imp.pk,
        "serial": imp.serial,
        "kind": kind,
        "kind_label": kind_label,
        "times": "6 ×" if kind == "imported" else "6 × 75%",
        "date": day,
        "number": number,
        "ref": ref,
        "link": link,
        "asset": asset.pk if asset else None,
        "asset_label": f"{asset.number} {asset.name}" if asset else "",
        "qty": qty,
        "unit_name": (unit.short_name or unit.name) if unit else "",
        "duty_saved": saved,
        "obligation": money(saved * times),
        "install_due": due,
        "install_till": till,
        "extended_till": inst.extended_till if inst else None,
        "certificate_from": inst.certificate_from if inst else "",
        "certificate_date": inst.certificate_date if inst else None,
        "sent_on": inst.sent_on if inst else None,
    }


def usage(lic: EpcgLicence, rows: list[dict] | None = None) -> dict[int, dict]:
    """By import line: what came in under the licence (submitted bills of
    entry and Indian bills), the duty saved and the obligation it makes."""
    out: dict[int, dict] = {}
    for m in machines(lic) if rows is None else rows:
        u = out.setdefault(
            m["import_line"], {"qty": ZERO, "duty_saved": ZERO, "obligation": ZERO, "entries": 0}
        )
        u["qty"] += m["qty"]
        u["duty_saved"] += m["duty_saved"]
        u["obligation"] += m["obligation"]
        u["entries"] += 1
    return out


def money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


def _taken(imp: EpcgLicenceImport, but_boe: int | None = None, but_bill: int | None = None):
    """What of an import line submitted entries took, but the given entry's."""
    boe = BillOfEntryLine.objects.filter(epcg_line=imp, entry__status=BillOfEntry.SUBMITTED)
    bill = PurchaseInvoiceExpenseLine.objects.filter(
        epcg_line=imp, invoice__status=PurchaseInvoice.SUBMITTED
    )
    if but_boe:
        boe = boe.exclude(entry_id=but_boe)
    if but_bill:
        bill = bill.exclude(invoice_id=but_bill)
    return sum((r.qty for r in boe.only("qty")), ZERO) + sum(
        (r.qty for r in bill.only("qty")), ZERO
    )


def check_line(company, imp: EpcgLicenceImport, day, qty: Decimal, port: str | None = None,
               but_boe: int | None = None, but_bill: int | None = None) -> str:  # fmt: skip
    """Why a machine cannot be imported or bought under this licence S.No, or "":
    another company's licence, not open, after "Import Valid Till", another
    port (imported), or more than is left."""
    lic = imp.licence
    where = f"EPCG licence {lic.number} S.No {imp.serial}"
    if lic.company_id != company.pk:
        return "Pick an EPCG licence of this company: only its own imports count."
    if lic.status != EpcgLicence.OPEN:
        return f"{where}: the licence is {lic.get_status_display().lower()}."
    till = import_valid_till(lic)
    if day and day > till:
        return f"{where}: the licence allows imports only till {till:%d-%m-%Y}."
    if port and port.upper() != lic.port_code.upper():
        return f"{where}: the licence is registered at port {lic.port_code}, not {port.upper()}."
    left = imp.qty - _taken(imp, but_boe, but_bill)
    if qty > left:
        unit = imp.unit.short_name or imp.unit.name
        return f"{where}: only {_plain(max(left, ZERO))} {unit} is left."
    return ""


def lock(ids) -> None:
    """One entry at a time takes from a licence line."""
    list(EpcgLicenceImport.objects.select_for_update().filter(pk__in=ids).values_list("pk"))


def label(imp: EpcgLicenceImport | None) -> str:
    if imp is None:
        return ""
    return f"{imp.licence.number} · S.No {imp.serial} {imp.description}"


def picker_lines(company) -> list[dict]:
    """The open licences' import lines for "EPCG Licence · S.No" pickers."""
    out = []
    for lic in _licences().filter(company=company, status=EpcgLicence.OPEN):
        till = import_valid_till(lic)
        for imp in lic.imports.all():
            left = imp.qty - _taken(imp)
            unit = imp.unit.short_name or imp.unit.name
            out.append(
                {
                    "id": imp.pk,
                    "licence": lic.pk,
                    "number": lic.number,
                    "serial": imp.serial,
                    "description": imp.description,
                    "label": label(imp),
                    "port_code": lic.port_code,
                    "import_valid_till": till,
                    "left": _plain(max(left, ZERO)),
                    "unit_name": unit,
                    "hint": f"{_plain(max(left, ZERO))} of {_plain(imp.qty)} {unit} left · "
                    f"till {till:%d-%m-%Y}",
                }
            )
    return out


def exported(lic: EpcgLicence) -> dict[int, Decimal]:
    """By financial year: FOB in rupees of our own exports of the listed
    products: submitted export invoices with their shipping bill whose sales
    order lines picked this licence (Sidharth, 2026-12-09)."""
    from selling.export_licences import epcg_exported

    return epcg_exported(lic)


def _share(done: Decimal, of: Decimal) -> Decimal:
    if of <= 0:
        return ZERO
    return min(done / of, Decimal("1"))


def figures(lic: EpcgLicence, today: datetime.date | None = None) -> dict:
    """The licence with what came in, the obligation, and what is counted."""
    today = today or timezone.localdate()
    bought = machines(lic)
    used = usage(lic, bought)
    none = {"qty": ZERO, "duty_saved": ZERO, "obligation": ZERO, "entries": 0}
    imports = []
    for ln in lic.imports.all():
        u = used.get(ln.pk, none)
        imports.append(
            {
                "id": ln.pk,
                "used_qty": u["qty"],
                "duty_saved": u["duty_saved"],
                "obligation": u["obligation"],
                "entries": u["entries"],
                "left_qty": max(ln.qty - u["qty"], ZERO),
            }
        )
    saved = sum((r["duty_saved"] for r in imports), ZERO)
    licence_duty = lic.duty_saved_limit or ZERO
    if saved:
        obligation = sum((r["obligation"] for r in imports), ZERO)
        basis = "actual"
    else:
        obligation = lic.fob_inr or licence_duty * TIMES
        basis = "licence"
    block1 = (obligation * BLOCK_SHARE).quantize(Decimal("0.01"))
    block2 = obligation - block1

    # Year by year: the average is kept first; only exports above it count.
    by_year = exported(lic)
    start, end = _fy(lic.licence_date), _fy(min(today, obligation_ends(lic)))
    years, counted = [], ZERO
    average = lic.annual_average or ZERO
    for fy in range(start, end + 1):
        part = fy == start and lic.licence_date != datetime.date(fy, 4, 1)
        done = by_year.get(fy, ZERO)
        keep = ZERO if part else average
        counts = max(done - keep, ZERO)
        counted += counts
        years.append(
            {
                "year": f"{fy}-{str(fy + 1)[2:]}",
                "from": max(lic.licence_date, datetime.date(fy, 4, 1)),
                "part": part,
                "so_far": fy == _fy(today),
                "exported": done,
                "average": None if part else average,
                "counts": counts,
                "kept": None if part or fy == _fy(today) and done < keep else done >= keep,
            }
        )
    counted = min(counted, obligation)
    block1_done = min(counted, block1)
    block2_done = counted - block1_done
    share = _share(counted, obligation)
    import_till, block_till, eo_till = import_valid_till(lic), block_ends(lic), obligation_ends(lic)
    met = obligation > 0 and counted >= obligation
    imports_over = today > import_till or (
        bool(imports) and all(r["left_qty"] <= 0 for r in imports)
    )
    stage = lic.status
    if stage == EpcgLicence.OPEN:
        stage = "export_done" if met else "imports_done" if imports_over else "open"
    labels = {
        **dict(EpcgLicence.STATUSES),
        "export_done": "Export Done",
        "imports_done": "Imports Done",
    }
    settled = lic.status in (EpcgLicence.CLOSING_APPLIED, EpcgLicence.CLOSED)
    at_risk = ZERO if settled or met else saved * (1 - share)
    return {
        "imports": imports,
        "duty_saved": saved,
        "licence_duty": licence_duty,
        "obligation": obligation,
        "obligation_basis": basis,
        "block1": block1,
        "block2": block2,
        "block1_done": block1_done,
        "block2_done": block2_done,
        "counted": counted,
        "still_due": max(obligation - counted, ZERO),
        "done_share": share,
        "years": years,
        "at_risk": at_risk.quantize(Decimal("0.01")),
        "import_valid_till": import_till,
        "block_ends": block_till,
        "obligation_ends": eo_till,
        "import_days_left": (import_till - today).days,
        "block_days_left": (block_till - today).days,
        "obligation_days_left": (eo_till - today).days,
        "stage": stage,
        "stage_label": labels[stage],
        "machines": bought,
        "on_order": on_order(lic),
    }


# Saving ---------------------------------------------------------------------------


class ImportSerializer(serializers.Serializer):
    serial = serializers.IntegerField(min_value=1, max_value=999)
    description = serializers.CharField(max_length=300)
    hsn = serializers.CharField(max_length=8, required=False, allow_blank=True, default="")
    qty = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=Decimal("0.000001"))
    unit = serializers.PrimaryKeyRelatedField(queryset=Unit.objects.all())
    duty_saved_inr = serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=ZERO, required=False, allow_null=True,
        default=None,
    )  # fmt: skip


class ProductSerializer(serializers.Serializer):
    serial = serializers.IntegerField(min_value=1, max_value=999)
    description = serializers.CharField(max_length=300)
    hsn = serializers.CharField(max_length=8)


class ExtensionSerializer(serializers.Serializer):
    date = serializers.DateField()
    what = serializers.ChoiceField(choices=EpcgLicenceExtension.WHAT)
    letter_no = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    new_date = serializers.DateField()
    notes = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


def _money(**more):
    return serializers.DecimalField(
        max_digits=18, decimal_places=2, min_value=ZERO, required=False, allow_null=True,
        default=None, **more,
    )  # fmt: skip


def _text(n: int):
    return serializers.CharField(max_length=n, required=False, allow_blank=True, default="")


class LicenceSerializer(serializers.Serializer):
    number = serializers.CharField(max_length=20)
    licence_date = serializers.DateField()
    issued_by = _text(80)
    file_no = _text(60)
    port_code = serializers.CharField(max_length=10)
    customs_registration = _text(120)
    notification = _text(80)
    import_till = serializers.DateField(required=False, allow_null=True, default=None)
    obligation_years = serializers.IntegerField(min_value=1, max_value=20, default=6)
    obligation_till = serializers.DateField(required=False, allow_null=True, default=None)
    block_years = serializers.IntegerField(min_value=1, max_value=20, default=4)
    annual_average = _money()
    currency = serializers.CharField(max_length=3, required=False, default="USD")
    fob_inr = _money()
    fob_fc = _money()
    bond = _text(120)
    install_at = _text(300)
    status = serializers.ChoiceField(
        choices=EpcgLicence.STATUSES, required=False, default=EpcgLicence.OPEN
    )
    block_report_on = serializers.DateField(required=False, allow_null=True, default=None)
    closing_applied_on = serializers.DateField(required=False, allow_null=True, default=None)
    closing_file_no = _text(60)
    closed_on = serializers.DateField(required=False, allow_null=True, default=None)
    closing_letter_no = _text(60)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    imports = ImportSerializer(many=True, required=False, default=list)
    products = ProductSerializer(many=True, required=False, default=list)
    extensions = ExtensionSerializer(many=True, required=False, default=list)


def _serials(rows: list[dict], field: str, product: bool) -> None:
    seen: dict[int, int] = {}
    for n, r in enumerate(rows, start=1):
        if r["serial"] in seen:
            raise ValidationError(
                {field: [f"Line {n}: S.No {r['serial']} is already on line {seen[r['serial']]}."]}
            )
        seen[r["serial"]] = n
        r["description"] = duplicates.tidy(r["description"])
        r["hsn"] = r["hsn"].strip()
        if product and not PRODUCT_HSN.match(r["hsn"]):
            raise ValidationError(
                {field: [f"Line {n}: type the 8-digit HSN code as on the licence."]}
            )
        if not product and r["hsn"] and not HSN.match(r["hsn"]):
            raise ValidationError({field: [f"Line {n}: the HSN code is 4 to 8 digits."]})


def _save(lic: EpcgLicence, data: dict) -> EpcgLicence:
    imports, products = data.pop("imports"), data.pop("products")
    extensions = data.pop("extensions")
    data["number"] = re.sub(r"\s+", "", data["number"])
    if not NUMBER.match(data["number"]):
        raise ValidationError({"number": ["The licence number is the 10 digits on the licence."]})
    duplicates.check_name(
        EpcgLicence.objects.filter(company=lic.company),
        data["number"],
        field="number",
        exclude=lic.pk,
        kind="epcg_licence",
        message='This company already has EPCG licence "{name}".',
    )
    data["port_code"] = data["port_code"].strip().upper()
    if not PORT.match(data["port_code"]):
        raise ValidationError(
            {"port_code": ["Type the 6-character port code on the licence, as INCCU1."]}
        )
    data["currency"] = data["currency"].strip().upper()
    if not re.match(r"^[A-Z]{3}$", data["currency"]):
        raise ValidationError({"currency": ["Type the 3-letter currency code, as USD."]})
    for key in (
        "issued_by",
        "file_no",
        "customs_registration",
        "notification",
        "bond",
        "install_at",
        "closing_file_no",
        "closing_letter_no",
    ):
        data[key] = duplicates.tidy(data[key])
    day = data["licence_date"]
    # 24 months to import, and the obligation period from the licence date,
    # unless the licence says otherwise.
    data["import_till"] = data["import_till"] or years_on(day, 2)
    data["obligation_till"] = data["obligation_till"] or years_on(day, data["obligation_years"])
    if data["import_till"] < day:
        raise ValidationError({"import_till": ["Import Valid Till is before the licence date."]})
    if data["obligation_till"] < data["import_till"]:
        raise ValidationError(
            {"obligation_till": ["The obligation ends before Import Valid Till."]}
        )
    if data["block_years"] >= data["obligation_years"]:
        raise ValidationError(
            {"block_years": ["Block 1 is shorter than the whole obligation period."]}
        )
    if data["status"] == EpcgLicence.CLOSING_APPLIED and not data["closing_applied_on"]:
        raise ValidationError(
            {"closing_applied_on": ["Type the date the closing (EODC) was applied for."]}
        )
    if data["status"] == EpcgLicence.CLOSED and not data["closed_on"]:
        raise ValidationError({"closed_on": ["Type the date of the closing letter (EODC)."]})
    if not imports:
        raise ValidationError({"imports": ["Add the capital goods on the licence."]})
    if not products:
        raise ValidationError({"products": ["Add the export products on the licence."]})
    _serials(imports, "imports", product=False)
    _serials(products, "products", product=True)
    if any(r["duty_saved_inr"] is not None for r in imports):
        # The licence prints the duty saved line by line; the limit is their total.
        data["duty_saved_limit"] = sum((r["duty_saved_inr"] or ZERO for r in imports), ZERO)
    else:
        data["duty_saved_limit"] = None
    issued = {
        "import": data["import_till"],
        "block": years_on(day, data["block_years"]) - datetime.timedelta(days=1),
        "obligation": data["obligation_till"],
    }
    for n, x in enumerate(extensions, start=1):
        if x["date"] < day:
            raise ValidationError({"extensions": [f"Extension {n}: dated before the licence."]})
        if x["new_date"] <= issued[x["what"]]:
            raise ValidationError(
                {"extensions": [f"Extension {n}: the new date is not after the date it extends."]}
            )
    before = (import_valid_till(lic), block_ends(lic), obligation_ends(lic)) if lic.pk else None
    for key, value in data.items():
        setattr(lic, key, value)
    lic.save()
    lic.extensions.all().delete()
    EpcgLicenceExtension.objects.bulk_create(
        [
            EpcgLicenceExtension(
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
    _put_lines(lic, EpcgLicenceImport, lic.imports, imports, ("description", "hsn", "qty",
               "unit", "duty_saved_inr"))  # fmt: skip
    _put_lines(lic, EpcgLicenceProduct, lic.products, products, ("description", "hsn"))
    lic = _licences().get(pk=lic.pk)
    if before is not None:
        # A date moved: its reminders start again.
        now = (import_valid_till(lic), block_ends(lic), obligation_ends(lic))
        fields = ("import_reminded", "block_reminded", "obligation_reminded")
        moved = [f for f, a, b in zip(fields, before, now, strict=True) if a != b]
        for f in moved:
            setattr(lic, f, None)
        if moved:
            lic.save(update_fields=moved)
    recorder.touch(lic)
    return lic


def _put_lines(lic, model, related, rows: list[dict], keys) -> None:
    """Lines are kept by S.No, so a line keeps its id (and what is tagged to
    it) while it is changed."""
    old = {ln.serial: ln for ln in related.all()}
    keep = set()
    for r in rows:
        ln = old.get(r["serial"]) or model(licence=lic, serial=r["serial"])
        for key in keys:
            setattr(ln, key, r[key])
        ln.save()
        keep.add(ln.pk)
    gone = related.exclude(pk__in=keep)
    if model is EpcgLicenceImport:
        for ln in gone:
            if ln.boe_lines.exists() or ln.bill_lines.exists():
                raise ValidationError(
                    {
                        "imports": [
                            f"S.No {ln.serial} is on a bill of entry or purchase bill; "
                            "it cannot be taken off the licence."
                        ]
                    }
                )
    gone.delete()


# Reading ----------------------------------------------------------------------------


def _licences():
    return EpcgLicence.objects.select_related("company").prefetch_related(
        Prefetch("imports", queryset=EpcgLicenceImport.objects.select_related("unit")),
        "products",
        "extensions",
    )


def _s(value) -> str | None:
    return None if value is None else str(value)


def _our_items(company, products) -> dict[str, int]:
    """How many of our active items have each product's HSN."""
    hsns = {p.hsn for p in products}
    rows = (
        Item.objects.filter(hsn__in=hsns, is_active=True)
        .values("hsn")
        .annotate(n=Count("id"))
        .values_list("hsn", "n")
    )
    return dict(rows)


def licence_out(lic: EpcgLicence, today: datetime.date | None = None, full: bool = True) -> dict:
    f = figures(lic, today)
    imp = {r["id"]: r for r in f["imports"]}
    data = {
        "id": lic.pk,
        "company": lic.company_id,
        "number": lic.number,
        "licence_date": lic.licence_date,
        "issued_by": lic.issued_by,
        "file_no": lic.file_no,
        "port_code": lic.port_code,
        "customs_registration": lic.customs_registration,
        "notification": lic.notification,
        "import_till": lic.import_till,
        "obligation_years": lic.obligation_years,
        "obligation_till": lic.obligation_till,
        "block_years": lic.block_years,
        "annual_average": _s(lic.annual_average),
        "currency": lic.currency,
        "fob_inr": _s(lic.fob_inr),
        "fob_fc": _s(lic.fob_fc),
        "duty_saved_limit": _s(lic.duty_saved_limit),
        "bond": lic.bond,
        "install_at": lic.install_at,
        "status": lic.status,
        "block_report_on": lic.block_report_on,
        "closing_applied_on": lic.closing_applied_on,
        "closing_file_no": lic.closing_file_no,
        "closed_on": lic.closed_on,
        "closing_letter_no": lic.closing_letter_no,
        "notes": lic.notes,
        **{
            k: (str(v) if isinstance(v, Decimal) else v)
            for k, v in f.items()
            if k not in ("imports", "years", "machines")
        },
    }
    if not full:
        return data
    counts = _our_items(lic.company, lic.products.all())
    from selling import export_licences

    return data | {
        # Submitted export sales orders whose lines picked this licence (2026-12-09).
        "export_orders": export_licences.orders_under_epcg(lic),
        "export_invoices": export_licences.exports_under_epcg(lic),
        "export_on_order": str(export_licences.epcg_on_order(lic)),
        "imports": [
            {
                "id": ln.pk,
                "serial": ln.serial,
                "description": ln.description,
                "hsn": ln.hsn,
                "qty": str(ln.qty),
                "unit": ln.unit_id,
                "unit_name": ln.unit.short_name or ln.unit.name,
                "duty_saved_inr": _s(ln.duty_saved_inr),
                **{k: str(v) for k, v in imp[ln.pk].items() if k != "id"},
            }
            for ln in lic.imports.all()
        ],
        "products": [
            {
                "id": p.pk,
                "serial": p.serial,
                "description": p.description,
                "hsn": p.hsn,
                "our_items": counts.get(p.hsn, 0),
            }
            for p in lic.products.all()
        ],
        "years": [
            {
                **y,
                **{
                    k: (str(y[k]) if y[k] is not None else None)
                    for k in ("exported", "average", "counts")
                },
            }
            for y in f["years"]
        ],
        "machines": [
            {k: (str(v) if isinstance(v, Decimal) else v) for k, v in m.items()}
            for m in f["machines"]
        ],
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
    }


def _owner(request) -> None:
    if not request.user.is_owner:
        raise PermissionDenied(OWNER_ONLY)


def _one(request, pk: int, lock: bool = False) -> EpcgLicence:
    rows = EpcgLicence.objects.select_for_update() if lock else _licences()
    lic = rows.filter(pk=pk, company__in=visible_companies(request.user)).first()
    if lic is None or "purchase" not in lic.company.modules:
        raise NotFound("No such EPCG licence.")
    return lic


# Views ------------------------------------------------------------------------------


class ListView(APIView):
    """GET ?view=open (the default: open, imports done or export done),
    imports_done, export_done, closing_applied, closed, lapsed or all: the
    company's licences, with the tiles' totals over every open licence. POST
    (Owners): a new licence."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        every = [licence_out(lic, full=False) for lic in _licences().filter(company=company)]
        view = request.query_params.get("view", "open")
        if view in ("imports_done", "export_done"):
            out = [r for r in every if r["stage"] == view]
        elif view in dict(EpcgLicence.STATUSES):
            out = [r for r in every if r["status"] == view]
        else:
            out = every
        live = [r for r in every if r["status"] == EpcgLicence.OPEN]
        add = lambda key, of: str(sum((Decimal(r[key]) for r in of), ZERO))  # noqa: E731
        soonest = min((r["block_ends"] for r in live if r["block_days_left"] >= 0), default=None)
        return Response(
            {
                "rows": out,
                "totals": {
                    "open": len(live),
                    "obligation": add("obligation", live),
                    "still_due": add("still_due", live),
                    "at_risk": add("at_risk", every),
                    "next_block_end": soonest,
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
        lic = _save(EpcgLicence(company=company), dict(serializer.validated_data))
        return Response(licence_out(lic), status=status.HTTP_201_CREATED)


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


class LinesView(APIView):
    """GET: the open licences' import lines, for the "EPCG Licence · S.No"
    picker on a bill of entry's or an Indian bill's fixed asset line."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(picker_lines(_company(request, pk)))


class InstallationSerializer(serializers.Serializer):
    key = serializers.ChoiceField(choices=["boe_line", "bill_line"])
    line = serializers.IntegerField()
    extended_till = serializers.DateField(required=False, allow_null=True, default=None)
    certificate_from = _text(120)
    certificate_date = serializers.DateField(required=False, allow_null=True, default=None)
    sent_on = serializers.DateField(required=False, allow_null=True, default=None)


class InstallationsView(APIView):
    """PATCH (Owners) [{key, line, extended_till, certificate_from,
    certificate_date, sent_on}]: the machines' installation certificates."""

    permission_classes = [Signed]

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, VIEW)
        _owner(request)
        lic = _one(request, pk, lock=True)
        serializer = InstallationSerializer(data=request.data, many=True)
        serializer.is_valid(raise_exception=True)
        mine = {(m["key"], m["line"]): m for m in machines(lic)}
        for n, row in enumerate(serializer.validated_data, start=1):
            m = mine.get((row["key"], row["line"]))
            if m is None:
                raise ValidationError(
                    {"installations": [f"Row {n}: not a machine of this licence."]}
                )
            for day in ("extended_till", "certificate_date", "sent_on"):
                if row[day] and m["date"] and row[day] < m["date"]:
                    raise ValidationError(
                        {"installations": [f"{m['number']}: a date is before the machine came."]}
                    )
            inst, _ = EpcgInstallation.objects.get_or_create(**{f"{row['key']}_id": row["line"]})
            if inst.extended_till != row["extended_till"]:
                inst.reminded = None  # a new due date: its reminders start again
            inst.extended_till = row["extended_till"]
            inst.certificate_from = duplicates.tidy(row["certificate_from"])
            inst.certificate_date = row["certificate_date"]
            inst.sent_on = row["sent_on"]
            inst.save()
        lic = _licences().get(pk=lic.pk)
        recorder.touch(lic)
        return Response(licence_out(lic))


# Reminders -----------------------------------------------------------------------------


def _stage(days: int) -> int | None:
    """The reminder due with `days` left: 180, 90 or 30, or None."""
    if days < 0:
        return None
    due = [d for d in REMIND_DAYS if days <= d]
    return min(due) if due else None


def _message(lic: EpcgLicence, f: dict, field: str, day: datetime.date, days: int):
    if field == "import_reminded":
        return (
            f"EPCG licence {lic.number}: imports end on {day:%d-%m-%Y}",
            f'{days} day(s) left to bring in the machines under it ("Import Valid Till"). '
            "Ask DGFT for an extension if more is coming.",
        )
    if field == "block_reminded":
        return (
            f"EPCG licence {lic.number}: Block 1 ends on {day:%d-%m-%Y}",
            f"{days} day(s) left to export half the obligation: ₹{_plain(f['block1'])}, of "
            f"which ₹{_plain(f['block1_done'])} is counted so far. Ask DGFT for an extension "
            "(with the composition fee) if it will be short.",
        )
    return (
        f"EPCG licence {lic.number}: the export obligation ends on {day:%d-%m-%Y}",
        f"{days} day(s) left. Still to export: ₹{_plain(f['still_due'])}. Duty at risk: "
        f"₹{_plain(f['at_risk'])} plus interest. The closing papers (EODC) go to DGFT within "
        "3 months of the end.",
    )


def remind(now) -> int:
    """Ring the bell for the company's Owners, and mail them, 180, 90 and 30
    days before each end date of an open licence, each once. Run every hour
    (run_scheduled)."""
    from core import mail
    from core.notifications import notify, people_with_roles

    today = timezone.localdate(now)
    sent = 0
    for lic in _licences().filter(status=EpcgLicence.OPEN):
        f = figures(lic, today)
        due = []
        if f["stage"] == "open" and (s := _stage(f["import_days_left"])) is not None:
            if lic.import_reminded is None or s < lic.import_reminded:
                due.append(("import_reminded", s, f["import_valid_till"]))
        block_open = f["block1_done"] < f["block1"]
        if block_open and (s := _stage(f["block_days_left"])) is not None:
            if lic.block_reminded is None or s < lic.block_reminded:
                due.append(("block_reminded", s, f["block_ends"]))
        if f["stage"] != "export_done" and (s := _stage(f["obligation_days_left"])) is not None:
            if lic.obligation_reminded is None or s < lic.obligation_reminded:
                due.append(("obligation_reminded", s, f["obligation_ends"]))
        for field, stage, day in due:
            title, body = _message(lic, f, field, day, (day - today).days)
            owners = people_with_roles(lic.company, "owner")
            link = f"#/companies/{lic.company_id}/epcg-licences?form={lic.pk}"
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
        sent += _remind_installations(lic, f["machines"], today)
    return sent


def _remind_installations(lic: EpcgLicence, bought: list[dict], today: datetime.date) -> int:
    """The bell for the Owners 30 and 7 days before a machine's installation
    certificate is due while its date is blank, each once."""
    from core.notifications import notify, people_with_roles

    sent = 0
    for m in bought:
        if m["certificate_date"] or m["install_till"] is None:
            continue
        days = (m["install_till"] - today).days
        due = [d for d in INSTALL_REMIND_DAYS if 0 <= days <= d]
        if not due:
            continue
        stage = min(due)
        inst, _ = EpcgInstallation.objects.get_or_create(**{f"{m['key']}_id": m["line"]})
        if inst.reminded is not None and inst.reminded <= stage:
            continue
        notify(
            people_with_roles(lic.company, "owner"),
            lic.company,
            f"EPCG licence {lic.number}: installation certificate due {m['install_till']:%d-%m-%Y}",
            f"{m['asset_label']} ({m['number']}): {days} day(s) left to get the installation "
            "certificate and send it to DGFT, or ask for an extension.",
            f"#/companies/{lic.company_id}/epcg-licences?form={lic.pk}",
        )
        inst.reminded = stage
        inst.save(update_fields=["reminded"])
        sent += 1
    return sent


# The licence's own files: the licence copy, the bond, DGFT letters.


def _licence_files(request, pk: int):
    from core import attachments

    if not request.user.can(VIEW):
        raise attachments.NotFound("No such EPCG licence.")
    lic = EpcgLicence.objects.filter(pk=pk, company__in=visible_companies(request.user)).first()
    if lic is None:
        raise attachments.NotFound("No such EPCG licence.")
    return attachments.Found(lic, request.user.is_owner)


def _register_files() -> None:
    from core import attachments

    attachments.register("epcg_licence", _licence_files, "EPCG Licence", entry=False)


_register_files()
