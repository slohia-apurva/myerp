"""GST reverse charge on purchase bills (Sidharth, 2026-12-01, previews
mockups/reverse-charge/1-2).

Under reverse charge the supplier's bill carries no GST: we pay it to the
government ourselves (in cash, with GSTR-3B table 3.1(d)) and, where the law
allows, take the same amount back as input credit. It applies to services, so
only bills without goods receipt (buying/direct_bills.py) carry it.

Whether a bill is reverse charge follows its supplier and items:

* a service bought from an overseas supplier (import of service, IGST);
* an item set to "Yes, always" (legal fees, sponsorship, director's fees);
* an item set to "Yes, unless the supplier charges GST on his bill" (goods
  transport), unless the supplier has "Charges GST On His Own Bill" ticked;
* an item set to "Yes, when the supplier is not a company" (security services,
  renting of motor vehicles), when the supplier is not a company.

A person may switch the bill against this, giving a reason. Expense ledgers
typed straight on a bill follow the bill.

Submit posts (direct_bills.plan): Dr each line's ledger, Dr Input GST (or, when
the input credit cannot be claimed, the GST onto each line's ledger), Cr the
supplier for the bill without GST, Cr Output CGST / SGST / IGST (Reverse Charge).
"""

from __future__ import annotations

from core.models import Item, Party


def is_company(party: Party | None) -> bool:
    from buying.tds import deductee_type

    return party is not None and deductee_type(party) == Party.COMPANY


def line_applies(item: Item | None, party: Party | None) -> tuple[bool, str]:
    """Whether a bill line of `item` from `party` is under reverse charge, and why."""
    if party is not None and party.gst_type == Party.OVERSEAS:
        if item is None or item.item_type == Item.SERVICE:
            return True, "Service bought from abroad (import of service)."
        return False, ""
    if item is None:
        return False, ""
    rule = item.reverse_charge
    if rule == Item.RCM_ALWAYS:
        return True, f"{item.name}: reverse charge always."
    if rule == Item.RCM_UNLESS_FORWARD:
        if party is not None and party.forward_charge:
            return False, f"{item.name}: the supplier charges GST on his own bill."
        return True, f"{item.name}: the supplier does not charge GST himself."
    if rule == Item.RCM_NON_COMPANY:
        if is_company(party):
            return False, f"{item.name}: the supplier is a company."
        return True, f"{item.name}: the supplier is not a company."
    return False, ""


def suggested(items: list[Item | None], party: Party | None) -> tuple[bool, str]:
    """Whether a bill of these lines from `party` should be reverse charge, and
    why. Ledger lines (None) count only for an overseas supplier."""
    why_not = ""
    for item in items:
        yes, why = line_applies(item, party)
        if yes:
            return True, why
        why_not = why_not or why
    return False, why_not


def input_credit(items: list[Item | None]) -> bool:
    """Whether the input credit can be claimed: not when any item says it cannot."""
    return all(i is None or i.rcm_input_credit for i in items)
