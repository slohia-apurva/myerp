"""Import, export and print for Ledgers (core/exchange.py). A company's
ledgers, with the customer or supplier details of party ledgers and the
opening bills, on the Ledgers screen of the company being worked in."""

from django.db.models import Q

from core import exchange
from core.api import LedgerSerializer, add_ledger, change_ledger, ledger_name_search
from core.sales_people import PERSON

STATE = exchange.STATE


def _ledgers(ctx):
    return (
        ctx.company.ledgers.select_related("group", "party", "salesman", "preferred_transporter")
        .prefetch_related(
            "opening_bills",
            "party__addresses",
            "party__contacts__contact__links__party",
            "party__bank_accounts",
            "party__products__item",
            "party__ledgers__company",
        )
        .order_by("group__name", "name")
    )


def _search(ctx, ledgers, params):
    """The Ledgers screen's search and its group (with the groups under it), for
    "Export Filtered to Excel"."""
    ledgers = ledger_name_search(ledgers, params.get("name", ""))
    group_id = params.get("group", "")
    if group_id.isdigit():
        group = ctx.company.ledger_groups.filter(pk=int(group_id)).first()
        ids = {group.pk, *group.descendant_ids()} if group else set()
        ledgers = ledgers.filter(group_id__in=ids)
    return ledgers


def _save(ctx, ledger, data):
    if ledger is None:
        return add_ledger(ctx.request, ctx.company, data)
    return change_ledger(ctx.request, ledger, data)


exchange.register(
    exchange.Master(
        key="ledgers",
        label="Ledgers",
        noun="ledger",
        serializer=LedgerSerializer,
        queryset=_ledgers,
        save=_save,
        search=_search,
        per_company=True,
        codes={
            "party.customer_number": exchange.Code(
                find=lambda text: Q(party__customer_number__iexact=text, party_side="customer"),
                of=lambda ledger: ledger.party.customer_number if ledger.party else "",
            ),
            "party.vendor_number": exchange.Code(
                find=lambda text: Q(party__vendor_number__iexact=text, party_side="supplier"),
                of=lambda ledger: ledger.party.vendor_number if ledger.party else "",
            ),
        },
        report=(
            "name",
            "group",
            "opening_amount",
            "opening_side",
            "currency",
            "party.customer_number",
            "party.vendor_number",
            "party.gst_type",
            "party.gstin",
            "party.state_code",
            "party.credit_term",
            "is_active",
        ),
        exclude=("party_id", "also_in", "party.contacts.contact"),
        show=("party.bank_accounts.bank_name", "party.bank_accounts.branch"),
        codecs={
            "party.state_code": STATE,
            "party.addresses.state_code": STATE,
            "party.salesman": PERSON,
        },
        labels={
            "party.customer_number": "Customer number",
            "party.vendor_number": "Vendor number",
            "party.gst_type": "GST type",
            "party.state_code": "State",
            "party.country": "Country",
            "party.credit_term": "Credit terms",
            "party.salesman": "Salesman or purchaser",
            "party.preferred_transporter": "Preferred transporter",
            "opening_bills": "Opening bills",
            "opening_bills.ref": "Bill reference",
            "opening_bills.bill_date": "Bill date",
            "opening_bills.due_date": "Due date",
            "opening_bills.amount": "Amount (₹)",
            "opening_bills.side": "Dr/Cr",
            "opening_bills.fc_amount": "Amount (foreign currency)",
            "opening_bills.rate": "Rate",
            "party.addresses": "Addresses",
            "party.addresses.label": "Name",
            "party.addresses.state_code": "State",
            "party.addresses.gstin": "GSTIN at this address",
            "party.addresses.is_billing": "Default billing address",
            "party.addresses.is_shipping": "Default shipping address",
            "party.contacts": "Contacts",
            "party.contacts.is_primary": "Main",
            "party.contacts.kinds": "Types",
            "party.products": "Products",
            "party.bank_accounts": "Bank accounts",
            "party.bank_accounts.holder_name": "Account holder name",
            "party.bank_accounts.ifsc": "IFSC",
            "party.bank_accounts.bank_name": "Bank (from IFSC)",
            "party.bank_accounts.branch": "Branch (from IFSC)",
            "party.bank_accounts.is_main": "Main",
        },
        hints={
            "group": "The group's name in this company",
            "party.gst_type": "Customers and suppliers only; leave the customer columns "
            "empty for other ledgers",
            "party.customer_number": "Leave empty and MyERP gives the next number",
            "party.vendor_number": "Leave empty and MyERP gives the next number",
            "opening_bills.amount": "In foreign currency ledgers, give the foreign amount "
            "and rate instead",
            "party.bank_accounts.ifsc": "Bank and branch are filled from the IFSC",
            "party.bank_accounts.holder_name": "Empty takes the supplier's name",
        },
    )
)
