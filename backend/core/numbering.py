"""Running numbers for records such as customers and vendors (decision 0021)."""

import re

from rest_framework.exceptions import ValidationError

from core.models import (
    FiscalYear,
    Item,
    ItemGroup,
    NumberCounter,
    NumberFormat,
    NumberSeries,
    Party,
)

DEFAULTS = {
    "customer": "CUST-",
    "vendor": "VEND-",
    "item": "ITEM-",
    "service_item": "SER-",
    "bom": "BOM-",
    "fixed_asset": "FA-",
}


def format_number(series: NumberSeries, n: int) -> str:
    return f"{series.prefix}{n:0{series.width}d}"


def item_series(item) -> str:
    """Goods and services count apart: IT-… for goods, SER-… for services
    (Sidharth, 2026-12-29), as in ERPNext before."""
    return "service_item" if item.item_type == Item.SERVICE else "item"


def item_numbers(key: str):
    """The numbers a series of items moves on past. Goods look at every item
    code, as before. Services look only at codes in their own prefix: many
    services came from ERPNext with IT- codes, and those must not turn the
    service series into IT-."""
    if key != "service_item":
        return Item.objects.values_list("item_number", flat=True)
    prefix = series_for(key).prefix
    return Item.objects.filter(item_number__startswith=prefix).values_list("item_number", flat=True)


# A series made for the first time carries on after the numbers its records
# already hold (services came across from ERPNext as SER-0153 and so on).
SEEDS = {
    "service_item": lambda series: Item.objects.filter(
        item_number__startswith=series.prefix
    ).values_list("item_number", flat=True)
}


def series_for(key: str, lock: bool = True) -> NumberSeries:
    """The series row, made on first use. With `lock` (inside tenant_atomic)
    the row is locked so two saves cannot hand out the same number."""
    rows = NumberSeries.objects.select_for_update() if lock else NumberSeries.objects
    series = rows.filter(key=key).first()
    if series is None:
        series, made = NumberSeries.objects.get_or_create(
            key=key, defaults={"prefix": DEFAULTS.get(key, "")}
        )
        if made and key in SEEDS:
            _follow(series, SEEDS[key](series))
    return series


def next_number(key: str, taken=lambda number: False) -> str:
    """The next free number of this series. Call inside tenant_atomic: the
    row lock keeps two saves from getting the same one. `taken` skips numbers
    someone already typed in by hand."""
    series = series_for(key)
    while True:
        series.last += 1
        number = format_number(series, series.last)
        if not taken(number):
            break
    series.save(update_fields=["last"])
    return number


NUMBERED = re.compile(r"(.*?)(\d+)")


def follow_numbers(key: str, numbers) -> None:
    """Move a master series on past numbers that came in from a file (item
    codes kept from another system, say IT-012465), so the next number made
    here carries on after the highest. When no record holds a number of the
    series' own pattern any more, the series takes the pattern most of the
    records have. Call inside tenant_atomic."""
    _follow(series_for(key), numbers)


def _follow(series: NumberSeries, numbers) -> None:
    count: dict[tuple[str, int], int] = {}
    top: dict[tuple[str, int], int] = {}
    for number in numbers:
        m = NUMBERED.fullmatch(number or "")
        if not m or len(m[1]) > 10 or not 3 <= len(m[2]) <= 8:
            continue
        shape = (m[1], len(m[2]))
        count[shape] = count.get(shape, 0) + 1
        top[shape] = max(top.get(shape, 0), int(m[2]))
    own = (series.prefix, series.width)
    if own in count:
        if top[own] > series.last:
            series.last = top[own]
            series.save(update_fields=["last"])
        return
    if not count:
        return
    shape = max(count, key=lambda s: (count[s], top[s]))
    series.prefix, series.width = shape
    series.last = top[shape]
    series.save(update_fields=["prefix", "width", "last"])


# --- Document series: per company (and branch), restarting every fiscal year --

# (key, label, short code in the number, GST invoice?) A GST invoice number is at most
# 16 characters of letters, digits, "/" and "-" (CGST Rule 46).
DOCUMENT_TYPES = [
    ("sales_invoice", "Sales invoice", "SI", True),
    ("credit_note", "Credit note", "CN", True),
    ("debit_note", "Debit note", "DN", True),
    ("sales_order", "Sales order", "SO", False),
    ("pick_list", "Pick list", "PL", False),
    ("delivery_challan", "Delivery challan", "DC", False),
    ("purchase_order", "Purchase order", "PO", False),
    ("goods_receipt", "Goods receipt (GRN)", "GRN", False),
    ("purchase_invoice", "Purchase invoice", "PI", False),
    # Made by us for a reverse charge bill of an unregistered or overseas supplier.
    ("self_invoice", "Self invoice (reverse charge)", "RCM", True),
    ("purchase_return", "Purchase return", "PR", False),
    ("bill_of_entry", "Bill of entry (customs)", "BOE", False),
    ("supplier_complaint", "Supplier complaint", "SC", False),
    ("quality_inspection", "Quality inspection", "QI", False),
    ("tds_adjustment", "TDS adjustment", "TDSA", False),
    ("payment", "Payment", "PAY", False),
    ("tds_payment", "TDS payment", "TDSP", False),
    ("receipt", "Receipt", "RCT", False),
    ("journal", "Journal voucher", "JV", False),
    ("contra", "Contra voucher", "CV", False),
    ("stock_transfer", "Stock transfer", "ST", False),
    ("stock_receipt", "Stock receipt (customer's goods)", "SR", False),
    ("stock_delivery", "Stock delivery (customer's goods)", "SD", False),
    ("material_request", "Material request to customer", "MRC", False),
    ("own_use", "Own use", "OU", False),
    ("opening_stock", "Opening stock", "OS", False),
    ("stock_adjustment", "Stock adjustment", "SA", False),
    ("stock_recost", "Stock re-cost", "RC", False),
    ("manufacturing_order", "Manufacturing order", "MO", False),
    ("material_issue", "Material issue (to production)", "MI", False),
    ("material_return", "Material return (from production)", "MR", False),
    ("production_entry", "Production entry", "PE", False),
    ("production_plan", "Production plan", "PP", False),
]
DOC_TYPES = {code: (label, short, gst) for code, label, short, gst in DOCUMENT_TYPES}
DOC_CHOICES = [(code, label) for code, label, *_ in DOCUMENT_TYPES]
MAX_GST_NUMBER = 16
PREFIX_CHARS = re.compile(r"[A-Za-z0-9/._-]*")


def short_year(year_name: str) -> str:
    """2026-27 -> 2627, 2026 -> 26: the year as it goes into a document number."""
    two = re.fullmatch(r"(\d{4})-(\d{2})", year_name)
    if two:
        return two.group(1)[2:] + two.group(2)
    one = re.fullmatch(r"\d{4}", year_name)
    return year_name[2:] if one else re.sub(r"[^A-Za-z0-9]", "", year_name)


def render(prefix: str, year_name: str, width: int, n: int) -> str:
    """{FY} in a prefix is the year's name (2026-27), {YY} its short form (2627)."""
    prefix = prefix.replace("{FY}", year_name).replace("{YY}", short_year(year_name))
    return f"{prefix}{n:0{width}d}"


def check_format(doc_type: str, prefix: str, width: int, year_name: str = "2026-27") -> None:
    """Raise ValueError (a sentence people can act on) if the numbers this
    format makes would be unusable."""
    if doc_type not in DOC_TYPES:
        raise ValueError("Pick a kind of document.")
    if not prefix or not PREFIX_CHARS.fullmatch(prefix.replace("{FY}", "").replace("{YY}", "")):
        raise ValueError(
            "The prefix holds letters, digits, / . _ - and {YY} (2627) or {FY} (2026-27)."
        )
    if not 3 <= width <= 8:
        raise ValueError("The number part is 3 to 8 digits long.")
    if DOC_TYPES[doc_type][2]:
        sample = render(prefix, year_name, width, 1)
        if len(sample) > MAX_GST_NUMBER or not re.fullmatch(r"[A-Za-z0-9/-]+", sample):
            raise ValueError(
                f"A GST invoice number is at most {MAX_GST_NUMBER} characters of letters, "
                f"digits, / and -. This makes {sample} ({len(sample)} characters)."
            )


def ensure_formats(company) -> None:
    """Give a company the standard Default series of every kind of document."""
    have = set(
        NumberFormat.objects.filter(company=company, rule=NumberFormat.DEFAULT).values_list(
            "doc_type", flat=True
        )
    )
    for code, *_ in DOCUMENT_TYPES:
        if code not in have:
            NumberFormat.objects.create(
                company=company, doc_type=code, name="Default", **_default(company, code)
            )


def _default(company, doc_type: str) -> dict:
    """AO/SI/2627/00001: company code, document, year and five digits. A GST
    invoice number holds 16 characters at most, so a longer company code gets
    fewer digits (or none of its code) to fit."""
    short = DOC_TYPES[doc_type][1]
    for prefix in (f"{company.abbr}/{short}/{{YY}}/", f"{short}/{{YY}}/"):
        for width in (5, 4, 3):
            try:
                check_format(doc_type, prefix, width)
            except ValueError:
                continue
            return {"prefix": prefix, "width": width}
    return {"prefix": f"{short}/{{YY}}/", "width": 3}


def facts(doc) -> dict:
    """What the series rules look at in an entry: its party (the customer or
    supplier, through its ledger, or the order it was made from) and the items
    of its lines."""
    party = None
    for source in (doc, getattr(doc, "order", None)):
        if source is None:
            continue
        for attr in ("party", "customer", "supplier"):
            value = getattr(source, attr, None)
            if value is not None:
                party = value if isinstance(value, Party) else getattr(value, "party", None)
                break
        if party is not None:
            break
    groups = []
    lines = getattr(doc, "lines", None) if getattr(doc, "pk", None) else None
    if lines is not None and hasattr(lines, "all"):
        ids = {ln.item_id for ln in lines.all() if getattr(ln, "item_id", None)}
        groups = list(Item.objects.filter(pk__in=ids).values_list("item_group_id", flat=True))
    return {"party": party, "item_groups": groups}


def _under(group_id: int | None, top_id: int, parents: dict) -> bool:
    seen = set()
    while group_id is not None and group_id not in seen:
        if group_id == top_id:
            return True
        seen.add(group_id)
        group_id = parents.get(group_id)
    return False


def fits(fmt: NumberFormat, branch, found: dict) -> bool:
    """Whether a series' rule fits an entry of this branch with these facts."""
    party, groups = found.get("party"), found.get("item_groups") or []
    if fmt.rule == NumberFormat.BRANCH:
        return branch is not None and fmt.branch_id == branch.pk
    if fmt.rule == NumberFormat.EXPORT:
        return party is not None and party.gst_type == Party.OVERSEAS
    if fmt.rule == NumberFormat.PARTY:
        return party is not None and fmt.party_id == party.pk
    if fmt.rule == NumberFormat.ITEM_GROUP:
        if not groups:
            return False
        parents = dict(ItemGroup.objects.values_list("id", "parent_id"))
        return all(_under(g, fmt.item_group_id, parents) for g in groups)
    return False


def format_for(company, doc_type: str, branch=None, doc=None) -> NumberFormat:
    """The first active series whose rule fits the entry, else the Default."""
    if doc_type not in DOC_TYPES:
        raise ValueError(f"Unknown kind of document {doc_type!r}.")
    ensure_formats(company)
    ruled = list(
        NumberFormat.objects.filter(company=company, doc_type=doc_type, is_active=True)
        .exclude(rule=NumberFormat.DEFAULT)
        .order_by("position", "id")
    )
    if ruled:
        found = facts(doc) if doc is not None else {}
        for fmt in ruled:
            if fits(fmt, branch, found):
                return fmt
    return NumberFormat.objects.get(company=company, doc_type=doc_type, rule=NumberFormat.DEFAULT)


def next_document_number(company, doc_type: str, day, branch=None, doc=None) -> str:
    """The next number of this kind of document for an entry dated `day`;
    each fiscal year counts from 0001. `doc` is the entry itself, so that a
    series with a rule (export, customer, item group) can be picked. Call
    inside tenant_atomic: the row lock keeps two saves from getting the same
    number. (Check the date with fiscal.assert_open first.)"""
    year = FiscalYear.objects.filter(
        company=company, is_active=True, start_date__lte=day, end_date__gte=day
    ).first()
    if year is None:
        raise ValidationError({"date": [f"No fiscal year is set up for {day:%d-%m-%Y}."]})
    fmt = format_for(company, doc_type, branch, doc)
    NumberCounter.objects.get_or_create(format=fmt, year=year)
    counter = NumberCounter.objects.select_for_update().get(format=fmt, year=year)
    counter.last += 1
    counter.save(update_fields=["last"])
    return render(fmt.prefix, year.name, fmt.width, counter.last)
