"""Quality checks at receiving, part 1 (Sidharth, 2026-12-12, approved previews
mockups/quality-receiving/1-3): the Quality Check Lists master and where a list
applies.

Only the item's settings decide whether goods are checked; nobody chooses on the
entry. An item ticked "Quality check on receipt" is checked with its own list, or
else its item group's (a sub-group without one uses the group above it). A
supplier may add "Extra Checks" for everything checked that it sends, until a
date. The company's "Receipt Checks" (Admin > Quality Settings) are answered on
every goods receipt. Lists, and these settings on items, item groups and
suppliers, are changed by an Owner only.
"""

import datetime
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from audit import recorder
from core.models import Item, Party, QualityCheckList

OWNER_ONLY = "Only an Owner can change quality check settings ({what})."


def _owner(user) -> bool:
    return bool(user is not None and getattr(user, "is_owner", False))


def refuse_unless_owner(record, data: dict, fields: dict[str, str], prefix: str = "") -> None:
    """Quality settings are critical (Sidharth, 2026-12-01: critical options are
    Owner only): refuse a change of any of `fields` (field -> label) by anyone
    else. A value given but not changed passes, so imports of whole files do."""
    if _owner(recorder.acting_user()):
        return
    for field, label in fields.items():
        if field not in data:
            continue
        new = data[field]
        old = getattr(record, field, None) if record is not None and record.pk else None
        if field.endswith(("check_list", "checks")):
            old = getattr(record, f"{field}_id", None) if record is not None else None
            new = getattr(new, "pk", new)
        if field == "qc_required":
            old, new = bool(old), bool(new)
        if old != new:
            error = OWNER_ONLY.format(what=label)
            raise ValidationError({prefix: {field: [error]}} if prefix else {field: [error]})


def check_list_for(item: Item) -> QualityCheckList | None:
    """The list a checked item is inspected with: its own, else its item group's,
    else the nearest group above with one. None for an unchecked item."""
    if not item.qc_required:
        return None
    if item.qc_check_list_id:
        return item.qc_check_list
    group = item.item_group
    seen = set()
    while group is not None and group.pk not in seen:
        if group.qc_check_list_id:
            return group.qc_check_list
        seen.add(group.pk)
        group = group.parent
    return None


def extra_checks_for(party: Party | None, day: datetime.date) -> QualityCheckList | None:
    """A supplier's extra checks on `day` (None after its "Until" date)."""
    if party is None or not party.qc_extra_checks_id:
        return None
    if party.qc_extra_until is not None and day > party.qc_extra_until:
        return None
    return party.qc_extra_checks


def packages_to_open(check_list: QualityCheckList, received: int) -> int:
    """How many of `received` packages the list says to open (at least one)."""
    if received <= 0:
        return 0
    rule, value = check_list.sample_rule, check_list.sample_value or Decimal(0)
    if rule == QualityCheckList.ALL:
        n = received
    elif rule == QualityCheckList.FIXED:
        n = int(value)
    elif rule == QualityCheckList.PERCENT:
        n = int((Decimal(received) * value / 100).to_integral_value(rounding="ROUND_CEILING"))
    else:
        n = int(Decimal(received).sqrt().to_integral_value(rounding="ROUND_CEILING")) + 1
    return max(1, min(received, n))


def choice_list(text: str) -> list[str]:
    return [c.strip() for c in (text or "").split(",") if c.strip()]


def check_pick(field: str, value, current_id, prefix: str = "") -> None:
    """A list picked on an item, item group or supplier must be active (or the
    one it already has)."""
    if value is None or not isinstance(value, QualityCheckList):
        return
    if not value.is_active and value.pk != current_id:
        error = f"{value.name} is disabled."
        raise ValidationError({prefix: {field: [error]}} if prefix else {field: [error]})
