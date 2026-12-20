"""A party On Hold till its details are verified (Sidharth, 2026-12-03, card in
the thread "Verify party data by emailed Excel"): new purchase orders, sales
orders, goods receipts, delivery notes and invoices for it may be saved as
drafts but not submitted. Payments, receipts, returns and notes go on as
before. An Owner lifts the hold in Party Verification (core/party_verification.py).

The check runs with the "file needed" check of core/attachments.py, so every
way to Submit these entries (Save And Submit, Submit on a draft, an entry
submitted by another, as Bill and Hold's delivery note) meets it, and a Save
And Submit keeps its draft."""

from __future__ import annotations

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import Signed, _company
from core.models import Ledger, PartyVerification

PV = PartyVerification

# The entries a hold stops, and the field naming their party's ledger.
HELD = {
    "purchase_order": ("supplier", "purchase order"),
    "goods_receipt": ("supplier", "goods receipt"),
    "purchase_invoice": ("supplier", "purchase invoice"),
    "sales_order": ("customer", "sales order"),
    "delivery_note": ("customer", "delivery note"),
    "sales_invoice": ("customer", "sales invoice"),
}


def _date(at) -> str:
    return timezone.localtime(at).strftime("%d-%m-%Y") if at else ""


def hold_of(ledger: Ledger | None) -> dict | None:
    """What the entry screens show when the ledger's party is On Hold; None if not."""
    if ledger is None or not ledger.party_id:
        return None
    v = PV.objects.filter(party_id=ledger.party_id, status=PV.ON_HOLD).first()
    if v is None:
        return None
    if v.held_for == "payment" and ledger.party_side != "customer":
        return None  # held for overdue bills: buying from it goes on
    if v.held_for == "payment":
        why = (
            f"for overdue payments since {_date(v.held_at)}"
            if v.held_at
            else "for overdue payments"
        )
    elif v.sent_at and not v.replied_at:
        why = f"no reply since {_date(v.sent_at)}"
    else:
        why = f"since {_date(v.held_at)}" if v.held_at else ""
    return {
        "party": ledger.party_id,
        "name": ledger.party.name,
        "why": why,
        "note": v.last_note,
        "for_payment": v.held_for == "payment",
        "ledger": ledger.pk,
    }


def held_parties(party_ids) -> set[int]:
    """Of these parties, the ones On Hold (for the marks in pickers)."""
    return set(
        PV.objects.filter(party_id__in=party_ids, status=PV.ON_HOLD).values_list(
            "party_id", flat=True
        )
    )


def refusal(record, record_type: str) -> dict | None:
    """The refusal on Submit when the entry's party is On Hold, else None."""
    if record_type not in HELD:
        return None
    field, label = HELD[record_type]
    hold = hold_of(getattr(record, field, None))
    if hold is None:
        return None
    why = f" ({hold['why']})" if hold["why"] else ""
    if hold["for_payment"]:
        words = (
            f"{hold['name']} is On Hold{why}. This {label} can be saved as a draft but not "
            "submitted; the Owner lifts the hold in Entry › Accounts › Collections."
        )
    else:
        words = (
            f"{hold['name']} is On Hold until its details are verified{why}. This {label} "
            "can be saved as a draft but not submitted; an Admin lifts the hold in "
            "Masters › Accounts › Party Verification."
        )
    return {
        "on_hold": [words],
        "id": record.pk,
    }


class LedgerHoldView(APIView):
    """GET: whether this customer's or supplier's party is On Hold, for the red
    banner on entry forms. {"hold": null} when it is not."""

    permission_classes = [Signed]

    def get(self, request, pk: int, ledger_id: int):
        company = _company(request, pk)
        ledger = (
            Ledger.objects.filter(company=company, pk=ledger_id).select_related("party").first()
        )
        return Response({"hold": hold_of(ledger), "is_owner": request.user.is_owner})
