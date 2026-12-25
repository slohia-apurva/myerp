"""Masters in use: once a record has entries against it, its key fields stop
changing (Sidharth, 2026-11-11). Names, notes, contacts and Disable stay open.

Each master lists its key fields in KEY_FIELDS and says what counts as "in
use" by registering functions. Vouchers, stock movements and the like add themselves by
registering a function: `register("item", lambda item: "stock entries" if ... )`.
The save code of every master calls `refuse_key_changes` before it applies a
change.
"""

from collections.abc import Callable

from rest_framework.exceptions import ValidationError

# What each master will not let go once it is in use: field -> label.
KEY_FIELDS: dict[str, dict[str, str]] = {
    "unit": {"gst_code": "GST unit code", "whole_numbers": "whole numbers only"},
    "item": {
        "item_type": "type",
        "maintain_stock": "maintain stock",
        "stock_unit": "stock unit",
        "hsn": "HSN",
        "delivery_hsn": "delivery HSN",
        "batch_tracked": "batch tracking",
        "units": "units of measure",
        "customer": "customer (whose goods it is)",
        # item_group is not here: once in use it may move, but only within its top-level group.
    },
    "price_list": {"kind": "type", "currency": "currency"},
    "terms": {"kind": "type"},
    "credit_term": {},  # the parts stay editable (Sidharth, 2026-11-13)
    "item_group": {},  # the parent may move, but only within the same top-level group
    "fiscal_year": {"start_date": "start date", "end_date": "end date"},
    "warehouse_location": {"kind": "kind", "parent": "the rack it stands on"},
    "number_format": {
        "prefix": "prefix",
        "width": "number of digits",
        "rule": "rule",
        "branch": "branch",
        "party": "customer or supplier",
        "item_group": "item group",
    },
    "batch": {"item": "item"},
    "quality_check_list": {},  # inspections keep their own copy of the checks
    "export_declaration": {},  # printed only; the wording may change any time
    "brand": {},  # the name stays open; nothing else on a brand is a key
    "origin": {},  # as a brand
    "certification": {},  # as a brand
    "certification_body": {},  # as a brand
    "mail_template": {},  # nothing refers to a template; every field stays open
    "sales_person": {},  # name, ticks and contact stay open
    "ledger_group": {"parent": "the group it sits under"},
    # group is not here: a ledger in use may move, but only within its standard group.
    "ledger": {"currency": "currency", "bill_wise": "bill-wise"},
    "party": {
        "gst_type": "GST type",
        "gstin": "GSTIN",
        "pan": "PAN",
        "state_code": "state",
    },
    "company": {
        "fiscal_year_start_month": "financial year start",
        "books_start": "books beginning date",
    },
    "branch": {"gstin": "GSTIN", "state_code": "state"},
    "courier_account": {"carrier_id": "courier", "service": "service"},
    "insurance_policy": {"insurer": "insurer", "kind": "type of insurance"},
    "fixed_asset": {"group": "asset group", "gst_not_eligible": "Not Eligible for GST Input"},
    # A BOM in use (by a Manufacturing Order) also keeps its materials (manufacturing.boms).
    "bom": {"makes_qty": "quantity it makes", "makes_unit": "unit it makes"},
}

# A function per master that returns why the record is in use, or "".
_USES: dict[str, list[Callable]] = {kind: [] for kind in KEY_FIELDS}


def register(kind: str, fn: Callable) -> None:
    """Add a way a master can be in use (a voucher type, say). `fn(record)`
    returns a short reason like "3 purchase invoices", or "" when unused."""
    _USES[kind].append(fn)


def uses(kind: str, record) -> list[str]:
    """Why this record is in use; an empty list means it is free to change."""
    if record is None or not record.pk:
        return []
    return [reason for fn in _USES[kind] if (reason := fn(record))]


# What makes one company's accounts on a main item group stop changing: functions
# `fn(group, company)` that return a reason like "36 stock entries", or "". The first
# stock entry or purchase posting registers its own (Sidharth, 2026-11-14).
_ACCOUNT_USES: list[Callable] = []


def register_account_use(fn: Callable) -> None:
    _ACCOUNT_USES.append(fn)


def account_uses(group, company) -> list[str]:
    """Why this company's accounts on the item group are locked ([] when free)."""
    if group is None or not group.pk:
        return []
    return [reason for fn in _ACCOUNT_USES if (reason := fn(group, company))]


def _count(qs, noun: str) -> str:
    n = qs.count()
    return f"{n} {noun}{'' if n == 1 else 's'}" if n else ""


def refuse_key_changes(kind: str, record, changes: dict) -> None:
    """Raise if `changes` (field -> new value) alter a key field of a record
    that is in use. Unchanged values pass, so a form that sends every field
    back is fine."""
    if record is None or not record.pk:
        return
    keys = KEY_FIELDS[kind]
    changed = [f for f, new in changes.items() if f in keys and _differs(record, f, new)]
    if not changed:
        return
    why = uses(kind, record)
    if not why:
        return
    reason = ", ".join(why)
    raise ValidationError(
        {
            f: [
                f"Cannot change the {keys[f]}: this is in use ({reason}). You can still disable it."
            ]
            for f in changed
        }
    )


def lock_status(kind: str, record) -> dict:
    """What the screens need to grey fields out: why the record is in use
    (`in_use`, a list of short reasons) and which key fields are then locked
    (`locked`, field names). Both are empty for a free record."""
    why = uses(kind, record)
    return {"in_use": why, "locked": list(KEY_FIELDS[kind]) if why else []}


def root_group(group):
    """The top-level group of an item group or ledger group (itself if it has no parent)."""
    while group.parent_id is not None:
        group = group.parent
    return group


def refuse_move_outside_top(kind: str, record, field: str, old_group, new_group, label: str):
    """A record in use may move to another group only under the same top-level
    group (Sidharth, 2026-11-13). `old_group` and `new_group` are the groups
    before and after (None for none)."""
    # The cheap tests first: working out whether a record is in use takes a
    # dozen queries (an import of thousands of items, 2026-11-26).
    if record is None or not record.pk:
        return
    if old_group is None or (new_group is not None and old_group.pk == new_group.pk):
        return
    if not uses(kind, record):
        return
    top = root_group(old_group)
    if new_group is None or root_group(new_group).pk != top.pk:
        raise ValidationError(
            {
                field: [
                    f"Cannot move the {label} out of {top.name}: this is in use "
                    f"({', '.join(uses(kind, record))}). Pick a group under {top.name}."
                ]
            }
        )


def standard_group(group):
    """The standard group (one with a code: Sundry Creditors, Bank Accounts, ...) a
    ledger group is, or sits under. People's own groups are never standard."""
    while not group.code and group.parent_id is not None:
        group = group.parent
    return group


def refuse_ledger_move(ledger, new_group) -> None:
    """A ledger in use may move to another group only within its standard group:
    Sundry Creditors to "Sundry Creditors - Tea" under it, say, but not to Duties &
    Taxes (Sidharth, 2026-11-30). Posting rules, the customer or supplier side and
    the balance sheet line all follow the standard group, so they stay as they are."""
    if ledger is None or not ledger.pk or new_group is None:
        return
    if new_group.pk == ledger.group_id:
        return
    main = standard_group(ledger.group)
    if standard_group(new_group).pk == main.pk:
        return
    why = uses("ledger", ledger)
    if why:
        raise ValidationError(
            {
                "group": [
                    f"Cannot move this ledger out of {main.name}: it is in use "
                    f"({', '.join(why)}), and entries already posted are reported under "
                    f"{main.name}. Pick {main.name} or a group under it."
                ]
            }
        )


def _differs(record, field: str, new) -> bool:
    old = getattr(record, field)
    if hasattr(old, "pk"):  # a related record, compare by id
        old = old.pk
    if hasattr(new, "pk"):
        new = new.pk
    if old is None and new in ("", None):
        return False
    return old != new


def _unit_uses(unit) -> str:
    from core.models import Item, ItemUnit

    items = Item.objects.filter(stock_unit=unit).values_list("pk", flat=True)
    in_chains = ItemUnit.objects.filter(unit=unit).values_list("item_id", flat=True)
    chained = ItemUnit.objects.filter(contains_unit=unit).values_list("item_id", flat=True)
    n = len({*items, *in_chains, *chained})
    return f"{n} item{'' if n == 1 else 's'}" if n else ""


def _term_uses(term) -> str:
    return _count(term.parties.all(), "customer or supplier")


def _item_group_uses(group) -> str:
    from core.item_groups import descendant_ids
    from core.models import Item

    n = Item.objects.filter(item_group_id__in={group.pk, *descendant_ids(group)}).count()
    return f"{n} item{'' if n == 1 else 's'}" if n else ""


register("unit", _unit_uses)
register("item_group", _item_group_uses)


def _price_list_uses(plist) -> str:
    n = plist.parties.count() + plist.suppliers.count()
    return f"{n} customer or supplier{'' if n == 1 else 's'}" if n else ""


register("credit_term", _term_uses)
register("price_list", _price_list_uses)


def _terms_uses(terms) -> str:
    from django.db.models import Q

    from core.models import Company

    n = terms.suppliers.count() + terms.customers.count()
    parties = f"{n} customer or supplier{'' if n == 1 else 's'}" if n else ""
    m = Company.objects.filter(Q(purchase_terms=terms) | Q(sales_terms=terms)).count()
    companies = f"the default of {m} compan{'y' if m == 1 else 'ies'}" if m else ""
    return ", ".join(x for x in (parties, companies) if x)


register("terms", _terms_uses)

# Ledgers, groups, parties, companies, branches and items take no `register`
# here yet: opening balances are set-up data that stay editable, and nothing
# else posts against them. The first voucher or stock entry registers its own
# test for each (see the module note), and the lock starts working for it.
