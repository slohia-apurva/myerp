"""'Verify Account' on a supplier's bank account (Sidharth, 2026-12-08, preview
mockups/supplier-bank/3): Sandbox sends ₹1 to the account and returns the
name the bank holds; that name overwrites the account holder name and locks
it. Paid per check, so it runs only when pressed. Counted with the other
Sandbox calls (Admin › GST Portal Access) as "Bank account check"."""

from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit import recorder
from core import gst_portal
from core.api import EDIT, Signed, _check, _company
from core.models import Ledger, PartyBankAccount
from core.parties import PartyBankAccountSerializer
from tenancy.context import tenant_atomic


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
        gst_portal.for_record(account.party.name)
        try:
            found = gst_portal.verify_bank_account(account.ifsc, account.account_number, company.pk)
        except gst_portal.PortalError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        name = " ".join(str(found.get("name_at_bank") or "").split())
        if not found.get("account_exists") or not name:
            why = str(found.get("message") or "").strip()
            raise ValidationError(
                {"detail": "The bank could not confirm this account"
                 + (f": {why}" if why else ".") + " Check the account number and IFSC."}
            )  # fmt: skip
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
