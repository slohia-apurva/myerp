"""TDS sections as tenants see them: a central dated list kept by MyERP in the
platform database (like GST rates), read-only here. Suppliers, items, ledgers
and bill lines keep only a section's code; buying/tds.py works TDS out."""

import datetime
import re

from rest_framework.exceptions import ValidationError

from tenancy.models import TdsSection


def section_on(code: str, day: datetime.date) -> TdsSection | None:
    """The row of a section in force on a day."""
    if not code:
        return None
    return (
        TdsSection.objects.filter(code=code, valid_from__lte=day, is_active=True)
        .order_by("-valid_from")
        .first()
    )


def current_sections(day: datetime.date | None = None) -> list[TdsSection]:
    """Each section once, as in force on the day (today)."""
    day = day or datetime.date.today()
    seen, out = set(), []
    rows = TdsSection.objects.filter(valid_from__lte=day, is_active=True)
    for row in rows.order_by("code", "-valid_from"):
        if row.code not in seen:
            seen.add(row.code)
            out.append(row)
    # In code order whatever the database's collation (it may skip brackets).
    return sorted(out, key=lambda row: row.code)


def check_section(code: str, field: str = "tds_section") -> str:
    """A section picked on a supplier, item, ledger or bill must be in the list.
    Typed into an import file it may be the old number ("194Q"), the new one
    ("393(1) Sl. 8(ii)") when only one old section has it, or a picker's text;
    it is kept as the old number, as the form keeps it. A payment code alone
    ("1009") works too where only one section has it."""
    text = " ".join((code or "").split())
    if not text:
        return ""
    active = TdsSection.objects.filter(is_active=True)
    codes = {c.lower(): c for c in active.values_list("code", flat=True)}
    if text.lower() in codes:
        return codes[text.lower()]
    # A picker's or a bill's text: "... (old 194C)", "... (194C)", "194C Contractors".
    inside = re.search(r"\((?:old\s+)?([^()]*(?:\([^()]*\))?)\)\s*$", text, re.IGNORECASE)
    for guess in ([inside.group(1)] if inside else []) + [text.split(" ")[0]]:
        if guess.strip().lower() in codes:
            return codes[guess.strip().lower()]
    # A payment code alone ("1009") names its section where only one has it.
    text = re.sub(r"^[\d/]+ · ", "", text) if not text.isdigit() else text
    if text.lower() in codes:
        return codes[text.lower()]
    paid = {
        c
        for c, pay, pay_ind in active.values_list("code", "payment_code", "payment_code_individual")
        if text in (pay, pay_ind)
    }
    if len(paid) == 1:
        return paid.pop()
    olds = sorted(
        {c for c, new in active.values_list("code", "new_code") if new.lower() == text.lower()}
    )
    if len(olds) == 1:
        return olds[0]
    if olds:
        raise ValidationError(
            {
                field: [
                    f"{text} is the new number of {', '.join(olds)}: give the old number "
                    "to say which one."
                ]
            }
        )
    raise ValidationError({field: [f"{text} is not in the TDS sections list."]})


def codes(sec: TdsSection) -> str:
    """The section's payment code(s) as a number to show (Sidharth, 2027-01-02:
    "1009 for rent"): '1009', or '1024/1023' where individuals have their own;
    blank when there is none or it is not a number (194IA is paid by Form 141)."""
    out = [c for c in (sec.payment_code, sec.payment_code_individual) if c.isdigit()]
    return "/".join(dict.fromkeys(out))


def label(sec: TdsSection, with_code: bool = True) -> str:
    """A picker's text, with every number so any finds it: '1024/1023 · 393(1)
    Sl. 6(i) Contractors (old 194C)' from the Income-tax Act 2025, else '194C
    Contractors'."""
    if sec.new_code:
        text = f"{sec.new_code} {sec.name} (old {sec.code})"
        pay = codes(sec) if with_code else ""
        return f"{pay} · {text}" if pay else text
    return f"{sec.code} {sec.name}"


def shown(code: str, day: datetime.date) -> str:
    """A section as a bill of that date shows it: '1024/1023 · 393(1) Sl. 6(i)
    (194C)' from 1 April 2026, '194C' before (the row in force then has no new
    number)."""
    sec = section_on(code, day)
    if sec is not None and sec.new_code:
        pay = codes(sec)
        return f"{pay + ' · ' if pay else ''}{sec.new_code} ({code})"
    return code


def payment_code(sec: TdsSection, individual: bool) -> str:
    """The challan's payment code, by the deductee type where the Act gives two."""
    if individual and sec.payment_code_individual:
        return sec.payment_code_individual
    return sec.payment_code
