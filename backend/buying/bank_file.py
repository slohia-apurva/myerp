"""Bank upload file (Sidharth, 2026-12-10, preview
mockups/payment-voucher/4, approved): the submitted payments not yet paid by
the bank, as a CSV in the bank's own bulk-payment layout, to upload on the
bank's site. The layout is the 28 columns of the bank's sample sheet
("RTGS - NEFT", Conveyance LTD.xls), same order and headings, and the
columns filled the way the sample fills them.

Each payment keeps its own UTR, typed in once the bank has paid it ("Set
UTR"). Putting a payment in a file marks it "Sent to bank", so it is not sent
twice by mistake; "Show already sent" brings it back if the bank refused the
file.
"""

from __future__ import annotations

import csv
import datetime
import io
import re
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _company
from buying.models import Payment
from buying.payments import CREATE, VIEW, _check, _is_cash, cash_ledgers
from core.api import Signed
from core.models import Branch, Company
from tenancy.context import tenant_atomic

HEADINGS = [
    "Transaction Type",
    "Beneficiary Code",
    "Beneficiary Account Number",
    "Instrument Amount",
    "Beneficiary Name",
    "Drawee Location",
    "Print Location",
    "Bene Address 1",
    "Bene Address 2",
    "Bene Address 3",
    "Bene Address 4",
    "Bene Address 5",
    "Instruction Reference Number",
    "Customer Reference Number",
    "Payment details 1",
    "Payment details 2",
    "Payment details 3",
    "Payment details 4",
    "Payment details 5",
    "Payment details 6",
    "Payment details 7",
    "Cheque Number",
    "Chq / Trn Date",
    "MICR Number",
    "IFC Code",
    "Bene Bank Name",
    "Bene Bank Branch Name",
    "Beneficiary email id",
]
# Modes the bank pays from the file (UPI, cheque and cash are not on it).
BANK_MODES = ("neft", "rtgs", "imps")
RTGS_FROM = Decimal("200000")
# Our bank: a supplier banking with it is paid by transfer within the bank.
OWN_BANK = "HDFC"
TYPE_LABELS = {"N": "N", "R": "R", "I": "I (HDFC to HDFC)"}


def file_type(p: Payment) -> str:
    """N = NEFT (and IMPS), R = RTGS (₹2,00,000 or more), I = the supplier's
    account is in our own bank."""
    a = p.bank_account
    if a is not None and a.ifsc.upper().startswith(OWN_BANK):
        return "I"
    if p.mode == "rtgs" and p.total >= RTGS_FROM:
        return "R"
    return "N"


def _plain(text: str, keep: str = " .&-/") -> str:
    """What the bank's upload takes: letters, digits and a few marks, no commas."""
    text = "".join(c if c.isascii() and (c.isalnum() or c in keep) else " " for c in text)
    return re.sub(r"\s+", " ", text).strip()


def _code(p: Payment) -> str:
    """Our supplier code without the dash (VEND-00001 → VEND00001)."""
    raw = p.supplier.party.vendor_number if p.supplier.party_id else ""
    return re.sub(r"[^A-Za-z0-9]", "", raw or f"L{p.supplier_id}")


def company_email(company: Company) -> str:
    if company.email:
        return company.email
    office = Branch.objects.filter(company=company, is_head_office=True).first()
    return office.email if office else ""


def problem(p: Payment) -> str:
    a = p.bank_account
    if a is None:
        return "Pick the account first"
    if not a.account_number or not a.ifsc:
        return "Account number or IFSC missing"
    return ""


def row(p: Payment, day: datetime.date, email: str) -> list[str]:
    a = p.bank_account
    out = [""] * len(HEADINGS)
    out[0] = file_type(p)
    out[1] = _code(p)
    out[2] = a.account_number
    out[3] = f"{p.total:.2f}"
    out[4] = _plain(a.holder_name or p.supplier.name)
    # As in the bank's sample: both references are the account number.
    out[12] = a.account_number
    out[13] = a.account_number
    out[14] = re.sub(r"[^A-Za-z0-9]", "", p.number)
    out[22] = day.strftime("%d/%m/%Y")
    out[24] = a.ifsc.upper()
    out[27] = email
    return out


def csv_text(payments: list[Payment], day: datetime.date, email: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(HEADINGS)
    for p in payments:
        w.writerow(row(p, day, email))
    return buf.getvalue()


def _bank(company: Company, raw) -> object:
    ledger = (
        cash_ledgers(company)
        .select_related("group")
        .filter(pk=int(raw) if str(raw or "").isdigit() else 0)
        .first()
    )
    if ledger is None or _is_cash(ledger):
        raise ValidationError({"paid_from": ["Pick the bank the payments are made from."]})
    return ledger


def waiting(company: Company, bank, sent: bool):
    """Submitted bank payments from this bank with no UTR yet; with `sent`
    also those already put in a file."""
    rows = Payment.objects.filter(
        company=company,
        paid_from=bank,
        status=Payment.SUBMITTED,
        reference="",
        mode__in=BANK_MODES,
        total__gt=0,  # an advance set-off moves no money
    )
    if not sent:
        rows = rows.filter(bank_file_at__isnull=True)
    return rows.select_related("supplier__party", "bank_account", "bank_file_by").order_by(
        "pay_date", "number"
    )


def _row_out(p: Payment) -> dict:
    a = p.bank_account
    kind = file_type(p)
    return {
        "id": p.pk,
        "number": p.number,
        "pay_date": p.pay_date,
        "supplier_name": p.supplier.name,
        "account": f"{a.bank_name or a.ifsc} …{a.account_number[-4:]}" if a else "",
        "ifsc": a.ifsc if a else "",
        "mode_label": p.get_mode_display(),
        "type": kind,
        "type_label": TYPE_LABELS[kind],
        "amount": f"{p.total:.2f}",
        "sent_at": timezone.localtime(p.bank_file_at) if p.bank_file_at else None,
        "sent_by_name": p.bank_file_by.display_name if p.bank_file_by else "",
        "problem": problem(p),
    }


class BankFileSerializer(serializers.Serializer):
    paid_from = serializers.IntegerField()
    date = serializers.DateField()
    payments = serializers.ListField(child=serializers.IntegerField(), allow_empty=False)


class BankFileView(APIView):
    """GET ?paid_from=ID&sent=1: the banks and the payments waiting to go to
    the bank. POST {paid_from, date, payments}: the CSV, and the payments are
    marked "Sent to bank"."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        banks = [
            {"id": x.pk, "name": x.name}
            for x in cash_ledgers(company)
            .filter(is_active=True)
            .select_related("group")
            .order_by("name")
            if not _is_cash(x)
        ]
        out = {"banks": banks, "payments": []}
        raw = request.query_params.get("paid_from")
        if raw:
            bank = _bank(company, raw)
            sent = request.query_params.get("sent") == "1"
            out["payments"] = [_row_out(p) for p in waiting(company, bank, sent)]
        return Response(out)

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, CREATE)
        company = _company(request, pk)
        s = BankFileSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data
        bank = _bank(company, data["paid_from"])
        wanted = set(data["payments"])
        found = {
            p.pk: p
            for p in waiting(company, bank, sent=True)
            .filter(pk__in=wanted)
            .select_for_update(of=("self",))
        }
        if missing := wanted - set(found):
            raise ValidationError(
                {
                    "detail": f"{len(missing)} of the ticked payments can no longer go to "
                    "the bank (cancelled, UTR set, or another bank). Reload and tick again."
                }
            )
        chosen = sorted(found.values(), key=lambda p: (p.pay_date, p.number))
        if bad := [f"{p.number}: {problem(p)}" for p in chosen if problem(p)]:
            raise ValidationError({"detail": "Not on the file yet. " + "; ".join(bad)})
        text = csv_text(chosen, data["date"], company_email(company))
        now = timezone.now()
        for p in chosen:
            p.bank_file_at = now
            p.bank_file_by = request.user
            p.save(update_fields=["bank_file_at", "bank_file_by"])
        stamp = timezone.localtime(now).strftime("%Y%m%d-%H%M")
        response = HttpResponse(text.encode("ascii", "replace"), content_type="text/csv")
        response["Content-Disposition"] = (
            f'attachment; filename="{company.abbr}-bank-upload-{stamp}.csv"'
        )
        return response
