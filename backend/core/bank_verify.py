"""'Verify Account' on a supplier's bank account (Sidharth, 2026-12-08, preview
mockups/supplier-bank/3): Sandbox sends ₹1 to the account and returns the
name the bank holds; that name overwrites the account holder name and locks
it. Paid per check, so it runs only when pressed. Counted with the other
Sandbox calls (Admin › GST Portal Access) as "Bank account check"."""

import re

from django.core import signing
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit import recorder
from core import gst_portal
from core.api import EDIT, Signed, _check, _company
from core.models import Ledger, PartyBankAccount
from core.parties import PartyBankAccountSerializer, names_match
from tenancy.context import require_tenant, tenant_atomic

# A check made before the account is saved (Sidharth, 2026-12-13: "it should
# appear once we enter the IFSC and account number") comes back with a signed
# token; the next save of the supplier takes the bank's name from it.
TOKEN_MAX_AGE = 24 * 3600


def _salt() -> str:
    return f"bank-verify:{require_tenant().slug}"


def sign_check(ifsc: str, number: str, name: str, user_id: int) -> str:
    return signing.dumps(
        {"ifsc": ifsc, "number": number.lower(), "name": name, "by": user_id,
         "at": timezone.now().isoformat()},
        salt=_salt(),
    )  # fmt: skip


def read_check(token: str, ifsc: str, number: str) -> dict | None:
    """The check a token holds, if it is genuine, recent and for this account."""
    try:
        found = signing.loads(token, salt=_salt(), max_age=TOKEN_MAX_AGE)
    except signing.BadSignature:
        return None
    if found.get("ifsc") != ifsc or found.get("number") != number.lower():
        return None
    return found


def _ask_bank(ifsc: str, number: str, company_id: int, party_name: str) -> str:
    """The name the bank holds for the account (Sandbox, paid per call)."""
    gst_portal.for_record(party_name)
    try:
        found = gst_portal.verify_bank_account(ifsc, number, company_id)
    except gst_portal.PortalError as exc:
        raise ValidationError({"detail": str(exc)}) from exc
    name = " ".join(str(found.get("name_at_bank") or "").split())
    if not found.get("account_exists") or not name:
        why = str(found.get("message") or "").strip()
        raise ValidationError(
            {"detail": "The bank could not confirm this account"
             + (f": {why}" if why else ".") + " Check the account number and IFSC."}
        )  # fmt: skip
    return name


class CheckBankAccountView(APIView):
    """POST companies/<pk>/bank-accounts/verify/ {ifsc, account_number, party_name}:
    "Verify Account" on a line not saved yet. Gives the bank's name and a token
    that the supplier's next save turns into a verified account."""

    permission_classes = [Signed]

    def post(self, request, pk: int):
        _check(request, EDIT)
        company = _company(request, pk)
        ifsc = str(request.data.get("ifsc") or "").strip().upper()
        number = re.sub(r"\s", "", str(request.data.get("account_number") or ""))
        party_name = str(request.data.get("party_name") or "").strip()
        if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", ifsc):
            raise ValidationError({"detail": "Enter an IFSC like HDFC0001234 first."})
        if not re.fullmatch(r"[A-Za-z0-9]{6,34}", number):
            raise ValidationError({"detail": "Enter the account number first."})
        name = _ask_bank(ifsc, number, company.pk, party_name)
        return Response(
            {
                "holder_name": name,
                "verified_at": timezone.now().isoformat(),
                "name_differs": bool(party_name) and not names_match(party_name, name),
                "verify_token": sign_check(ifsc, number, name, request.user.pk),
            }
        )


class VerifyBankAccountView(APIView):
    """POST companies/<pk>/bank-accounts/<account_id>/verify/"""

    permission_classes = [Signed]

    def post(self, request, pk: int, account_id: int):
        _check(request, EDIT)
        company = _company(request, pk)
        account = (
            PartyBankAccount.objects.select_related("party")
            .filter(pk=account_id, party__ledgers__company=company)
            .first()
        )
        if account is None:
            raise NotFound("No such bank account. Save the supplier first, then verify.")
        if account.verified_at:
            return Response(PartyBankAccountSerializer(account).data)
        name = _ask_bank(account.ifsc, account.account_number, company.pk, account.party.name)
        ledger = Ledger.objects.filter(party=account.party, company=company).first()
        with tenant_atomic():
            if ledger is not None:
                ledger.save()  # the change log takes the ledger as it was
            account.typed_name = account.holder_name
            account.holder_name = name
            account.verified_at = timezone.now()
            account.verified_by = request.user
            account.save(update_fields=["typed_name", "holder_name", "verified_at", "verified_by"])
            if ledger is not None:
                recorder.touch(ledger)  # "Bank details" changed, in the ledger's log
        return Response(PartyBankAccountSerializer(account).data)
