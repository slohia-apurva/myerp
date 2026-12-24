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

import datetime

from core.models import Item, Party

# A self invoice is due within 30 days of receiving the service (rule 47A);
# the bell reminds after this many days of a draft.
REMIND_AFTER_DAYS = 20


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


def needs_self_invoice(party: Party | None) -> bool:
    """A reverse charge bill of a supplier without GST registration (or from
    abroad) needs our own Self Invoice (CGST s.31(3)(f))."""
    return party is None or party.gst_type not in Party.NEEDS_GSTIN


def remind_late_self_invoices(now) -> int:
    """Bell notices, once per bill, for draft reverse charge bills of suppliers
    needing a Self Invoice whose bill date is 20 or more days back. Run hourly
    (run_scheduled), inside a tenant. Returns how many were sent."""
    from buying.models import PurchaseInvoice
    from core.notifications import notify, people_with_roles

    last_day = now.date() - datetime.timedelta(days=REMIND_AFTER_DAYS)
    late = (
        PurchaseInvoice.objects.filter(
            status=PurchaseInvoice.DRAFT,
            reverse_charge=True,
            self_invoice_reminded_at__isnull=True,
            bill_date__lte=last_day,
        )
        .exclude(supplier__party__gst_type__in=Party.NEEDS_GSTIN)
        .select_related("company", "supplier", "created_by")
    )
    sent = 0
    for inv in late:
        days = (now.date() - inv.bill_date).days
        people = people_with_roles(inv.company, "purchase", "owner")
        if inv.created_by and inv.created_by.is_active:
            people.append(inv.created_by)
        notify(
            people,
            inv.company,
            f"Self Invoice due: bill {inv.bill_no or 'without number'} of {inv.supplier.name}",
            f"This reverse charge bill of {inv.bill_date:%d-%m-%Y} is still a draft after "
            f"{days} days. Its Self Invoice must be made within 30 days of the service: "
            "submit the bill to number and print it.",
            f"#/companies/{inv.company_id}/purchase-invoices?form={inv.pk}",
        )
        inv.self_invoice_reminded_at = now
        inv.save(update_fields=["self_invoice_reminded_at"])
        sent += 1
    return sent


def input_credit(items: list[Item | None]) -> bool:
    """Whether the input credit can be claimed: not when the bill's items are all
    not eligible for GST input (each such line adds its GST to its cost anyway)."""
    known = [i for i in items if i is not None]
    return not known or not all(i.gst_not_eligible for i in known)
