"""Party Verification (Sidharth, 2026-12-03, preview mockups/party-verification).

Every customer and supplier is mailed its own details in an Excel file (one
party per file), confirms or corrects them and mails the file back; a party
that does not reply is reminded, then called, then put On Hold until it is
verified. This file holds the list screen, the file, the mails and the hourly
run; reading returned files is a later step.

The file has one sheet "Your Details" (Detail / What We Have / Correct Value,
the first two columns locked), "Other Addresses" and "Other Contacts" (one per
row, blank rows to add), and a hidden sheet carrying the party's code so a
returned file finds its party even when renamed. Credit terms, price lists and
balances are our own and are never sent.

The hourly run (tenancy run_scheduled) sends queued mails, at most `per_hour`
mails a run, reminds on day `remind_first` and `remind_second` after sending,
moves a party to "No Reply, To Call" on day `to_call_days` and, when
`auto_hold` is on, puts it On Hold on day `hold_days`. A verified party is
asked again after `reverify_months`.
"""

from __future__ import annotations

import io
import json
import secrets as pysecrets
from datetime import timedelta

from django.db.models import Count, Exists, OuterRef, Q, Value
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import mail, paging
from core.api import EDIT, VIEW, Signed, _check, _company
from core.mail_templates import VERIFY, fill, templates_for
from core.models import (
    Company,
    Ledger,
    Party,
    PartyVerification,
    PartyVerificationNote,
    VerificationSettings,
)
from tenancy.context import tenant_atomic

PV = PartyVerification
LABELS = dict(PV.STATUSES)
SEND_NOW = 25  # mails sent while the person waits; the rest go with the hourly run
SHEET_DETAILS, SHEET_ADDRESSES, SHEET_CONTACTS, SHEET_CODE = (
    "Your Details",
    "Other Addresses",
    "Other Contacts",
    "MyERP",
)
YES = "Yes, checked"
SENT_AS = "Sent As"
ADDRESS_COLUMNS = ["label", "address", "city", "pincode", "state", "gstin"]
CONTACT_COLUMNS = ["name", "designation", "phone", "email"]


def dmy(when) -> str:
    return timezone.localtime(when).strftime("%d-%m-%Y") if when else ""


def row_for(party: Party, *, lock: bool = False) -> PV:
    """The party's verification row, made (Not Sent) when it has none."""
    rows = PV.objects.select_for_update() if lock else PV.objects
    v = rows.filter(party=party).first()
    if v is None:
        v = PV.objects.create(party=party, token=pysecrets.token_hex(16))
    return v


def note(party: Party, by, text: str, kind: str = PartyVerificationNote.STATUS, **extra):
    PartyVerificationNote.objects.create(party=party, by=by, kind=kind, text=text, **extra)
    PV.objects.filter(party=party).update(last_note=text[:300])


# Who the mail goes to ------------------------------------------------------------


def recipients(party: Party) -> list[dict]:
    """The party's contacts ticked "Accounting" that have an email, else its
    primary contact, else the first contact with an email."""
    with_mail = [c for c in party.contacts.all() if c.email]
    chosen = [c for c in with_mail if "accounts" in (c.kinds or [])]
    if not chosen:
        chosen = [c for c in with_mail if c.is_primary][:1] or with_mail[:1]
    return [{"name": c.name, "email": c.email} for c in chosen]


# The Excel file ----------------------------------------------------------------


def _state_name(code: str) -> str:
    from tenancy.models import State

    if not code:
        return ""
    s = State.objects.filter(code=code).first()
    return s.name if s else code


def main_bank_account(party: Party):
    """The party's Main bank account, else its first (None when it has none)."""
    accounts = list(party.bank_accounts.all())
    return next((a for a in accounts if a.is_main), accounts[0] if accounts else None)


def details(party: Party, company: Company | None) -> list[tuple[str, str, str, str]]:
    """The lines of "Your Details": (section, key, label, what we have). A
    section line has an empty key."""
    addresses = list(party.addresses.all())
    billing = next((a for a in addresses if a.is_billing), addresses[0] if addresses else None)
    contacts = list(party.contacts.all())
    accounts = next(
        (c for c in contacts if "accounts" in (c.kinds or [])),
        next((c for c in contacts if c.is_primary), contacts[0] if contacts else None),
    )
    udyam = party.documents.filter(kind="udyam", is_active=True).exclude(number="").first()
    bank = main_bank_account(party)
    out = [
        ("Business", "", "", ""),
        ("", "name", "Name", party.name),
        ("", "gst_type", "GST Type", party.get_gst_type_display()),
        ("", "gstin", "GSTIN", party.gstin),
        ("", "pan", "PAN", party.pan),
        ("", "udyam", "MSME / Udyam No", udyam.number if udyam else ""),
        ("Billing Address", "", "", ""),
        ("", "address", "Address", billing.address if billing else ""),
        ("", "city", "City", billing.city if billing else ""),
        ("", "pincode", "PIN Code", billing.pincode if billing else ""),
        ("", "state", "State", _state_name(billing.state_code) if billing else ""),
        ("Accounts Contact", "", "", ""),
        ("", "contact_name", "Name", accounts.name if accounts else ""),
        ("", "contact_phone", "Phone", accounts.phone if accounts else ""),
        ("", "contact_email", "Email", accounts.email if accounts else ""),
        ("Bank Account (for payments to you)", "", "", ""),
        ("", "bank_name", "Bank Name", bank.bank_name if bank else ""),
        ("", "account_number", "Account Number", bank.account_number if bank else ""),
        ("", "ifsc", "IFSC", bank.ifsc if bank else ""),
        ("Confirmation", "", "", ""),
        ("", "checked_by", "Checked By (name)", ""),
        ("", "all_checked", "All Details Checked", ""),
    ]
    return out


def build_sheet(party: Party, company: Company | None, v: PV) -> tuple[str, bytes]:
    """The party's Excel file: (file name, bytes)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Protection, Side
    from openpyxl.worksheet.datavalidation import DataValidation

    green = "1E7A4C"
    head = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor=green)
    strip = PatternFill("solid", fgColor="D6EBDD")
    grey = PatternFill("solid", fgColor="F2F2F2")
    yellow = PatternFill("solid", fgColor="FFF9DB")
    thin = Side(style="thin", color="D4D4D4")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")
    open_cell = Protection(locked=False)
    company_name = company.name if company else "Us"
    numbers = " · ".join(
        x
        for x in (
            f"Customer No {party.customer_number}" if party.customer_number else "",
            f"Vendor No {party.vendor_number}" if party.vendor_number else "",
        )
        if x
    )

    wb = Workbook()
    ws = wb.active
    ws.title = SHEET_DETAILS
    ws["A1"] = f"{company_name}: your details as we hold them"
    ws["A1"].font = Font(bold=True, size=14, color="155C39")
    ws["A2"] = " · ".join(x for x in (party.name, numbers, f"Sent {dmy(timezone.now())}") if x)
    ws["A2"].font = Font(color="5F6B78")
    for col, (title, width) in enumerate(
        (("Detail", 26), ("What We Have", 44), ("Correct Value (only if wrong)", 44)), 1
    ):
        c = ws.cell(row=4, column=col, value=title)
        c.font, c.fill, c.border = head, head_fill, box
        ws.column_dimensions["ABC"[col - 1]].width = width
    ws.column_dimensions["D"].hidden = True  # each line's key, read back from a returned file
    r = 5
    checked_row = None
    for section, key, label, have in details(party, company):
        if not key:
            ws.cell(row=r, column=1, value=section)
            for col in (1, 2, 3):
                c = ws.cell(row=r, column=col)
                c.fill, c.font, c.border = strip, Font(bold=True, color="155C39"), box
        else:
            a = ws.cell(row=r, column=1, value=label)
            b = ws.cell(row=r, column=2, value=have)
            fix = ws.cell(row=r, column=3)
            for c in (a, b):
                c.fill, c.border, c.alignment = grey, box, wrap
            b.number_format = "@"  # numbers such as PIN codes and account numbers stay text
            fix.fill, fix.border, fix.alignment, fix.protection = yellow, box, wrap, open_cell
            fix.number_format = "@"
            ws.cell(row=r, column=4, value=key)
            if key == "all_checked":
                checked_row = r
        r += 1
    if checked_row:
        dv = DataValidation(type="list", formula1=f'"{YES}"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"C{checked_row}")
    ws.cell(
        row=r + 1,
        column=1,
        value="Grey cells cannot be changed. Type corrections in the yellow column only. "
        f'The sheets "{SHEET_ADDRESSES}" and "{SHEET_CONTACTS}" list the others, one per row: '
        'change a row, add one in the blank rows, or type "Yes" under "Remove?".',
    ).alignment = Alignment(wrap_text=True)
    ws.merge_cells(start_row=r + 1, start_column=1, end_row=r + 1, end_column=3)
    ws.row_dimensions[r + 1].height = 45
    ws.freeze_panes = "A5"
    ws.protection.sheet = True

    def listing(title, columns, rows, blank=5):
        sh = wb.create_sheet(title)
        for col, (name, width) in enumerate(columns, 1):
            c = sh.cell(row=1, column=col, value=name)
            c.font, c.fill, c.border = head, head_fill, box
            sh.column_dimensions[c.column_letter].width = width
        # Each row as it was sent (hidden), so a returned row is matched to the
        # address or contact it was, even when it was changed in between.
        id_col = len(columns) + 1
        sh.cell(row=1, column=id_col, value=SENT_AS)
        sh.column_dimensions[sh.cell(row=1, column=id_col).column_letter].hidden = True
        for i, (sent, values) in enumerate([*rows, *[(None, [])] * blank], 2):
            for col in range(1, len(columns) + 1):
                value = values[col - 1] if values else None
                c = sh.cell(row=i, column=col, value=value)
                c.border, c.alignment, c.protection, c.number_format = box, wrap, open_cell, "@"
                if values:
                    c.fill = yellow
            sh.cell(row=i, column=id_col, value=json.dumps(sent) if sent else None)
        sh.freeze_panes = "A2"
        sh.protection.sheet = True
        return sh

    addresses = list(party.addresses.all())
    billing = next((a for a in addresses if a.is_billing), addresses[0] if addresses else None)
    listing(
        SHEET_ADDRESSES,
        [
            ("Label", 20),
            ("Address", 40),
            ("City", 18),
            ("PIN Code", 11),
            ("State", 18),
            ("GSTIN", 18),
            ("Remove?", 10),
        ],  # fmt: skip
        [
            (
                {"label": a.label},
                [a.label, a.address, a.city, a.pincode, _state_name(a.state_code), a.gstin, ""],
            )
            for a in addresses
            if a is not billing
        ],
    )
    contacts = list(party.contacts.all())
    first = details(party, company)
    shown_contact = next((h for _, k, _, h in first if k == "contact_email"), "")
    shown_name = next((h for _, k, _, h in first if k == "contact_name"), "")
    listing(
        SHEET_CONTACTS,
        [("Name", 24), ("Designation", 20), ("Phone", 16), ("Email", 30), ("Remove?", 10)],
        [
            ({"name": c.name, "email": c.email}, [c.name, c.designation, c.phone, c.email, ""])
            for c in contacts
            if not (c.name == shown_name and c.email == shown_contact)
        ],
    )
    code = wb.create_sheet(SHEET_CODE)
    code["A1"], code["B1"] = "token", v.token
    code["A2"], code["B2"] = "party", party.pk
    code["A3"], code["B3"] = "sent", timezone.now().isoformat()
    code.sheet_state = "veryHidden"
    out = io.BytesIO()
    wb.save(out)
    safe = "".join(ch if ch.isalnum() else "-" for ch in party.name).strip("-")
    safe = "-".join(x for x in safe.split("-") if x)[:60] or "party"
    code_no = party.customer_number or party.vendor_number
    name = f"{safe}-{code_no}-details.xlsx" if code_no else f"{safe}-details.xlsx"
    return name, out.getvalue()


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# The mail ----------------------------------------------------------------------


def _template():
    found = templates_for(VERIFY)
    return found[0] if found else None


def _html(text: str) -> str:
    from django.utils.html import escape

    paras = [p for p in text.split("\n\n") if p.strip()]
    return "".join(f"<p>{escape(p).replace(chr(10), '<br>')}</p>" for p in paras)


def send_one(v: PV, company: Company, by=None, now=None) -> str:
    """Mail the party its file (a reminder when it was sent before). Returns
    why it did not go, or "" when it went."""
    now = now or timezone.now()
    party = v.party
    reminder = v.status == PV.SENT and v.sent_at is not None
    to = recipients(party)
    t = _template()
    settings = VerificationSettings.current()
    failed = ""
    if not to:
        failed = "no contact with an email address"
    elif t is None:
        failed = "there is no active Party Verification mail template"
    else:
        start = v.sent_at if reminder else now
        reply_by = timezone.localtime(start) + timedelta(days=settings.remind_first)
        values = {
            "Party": party.name,
            "Customer No": party.customer_number,
            "Vendor No": party.vendor_number,
            "Contact Name": to[0]["name"],
            "Reply By": reply_by.strftime("%d-%m-%Y"),
            "Our Company": company.name,
        }
        subject = fill(t.subject, values)
        if reminder:
            subject = f"Reminder: {subject}"
        greeting = f"Dear {to[0]['name'] or party.name},"
        parts = [greeting, fill(t.opening, values), fill(t.closing, values)]
        parts.append(f"Regards,\n{company.name}")
        text = "\n\n".join(p for p in parts if p.strip())
        files = [(*build_sheet(party, company, v), XLSX)] if t.attach else []
        try:
            mail.send(
                company, to=[x["email"] for x in to], subject=subject, text=text,
                html=_html(text), files=files,
            )  # fmt: skip
        except mail.NotSetUp:
            failed = "the company's mail account is not set up"
        except ValidationError as exc:
            detail = exc.detail.get("detail") if isinstance(exc.detail, dict) else exc.detail
            failed = str(detail[0] if isinstance(detail, list) else detail)
    v.company = company
    v.failed = failed[:200]
    v.sent_to = [x["email"] for x in to]
    if failed:
        if not to and not reminder:
            # Nobody to mail: straight to the call list.
            v.status = PV.TO_CALL
            v.sent_at = v.sent_at or now
            v.save()
            note(party, by, "No email address: to call.")
        else:
            v.save()
        return failed
    if reminder:
        v.reminders += 1
        v.last_mail_at = now
        v.save()
        note(party, by, f"Reminder {v.reminders} sent to {', '.join(v.sent_to)}.")
    else:
        v.status = PV.SENT
        v.sent_at = v.last_mail_at = now
        v.sent_by = by
        v.reminders = 0
        v.queued_at = None
        v.replied_at = None
        v.held_at = None
        v.save()
        note(party, by, f"Sent to {', '.join(v.sent_to)}.")
    return ""


# The hourly run ------------------------------------------------------------------


def run(now=None) -> dict:
    """One run of the hourly scheduler for the current tenant."""
    now = now or timezone.now()
    s = VerificationSettings.current()
    budget = s.per_hour
    done = {"sent": 0, "reminded": 0, "to_call": 0, "held": 0, "again": 0, "failed": 0}
    days = lambda n: now - timedelta(days=n)  # noqa: E731

    # Back to "Not Sent" when it is time to verify again.
    if s.reverify_months:
        old = PV.objects.filter(
            status=PV.VERIFIED, verified_at__lt=now - timedelta(days=30 * s.reverify_months)
        )
        for v in old:
            v.status = PV.NOT_SENT
            v.save(update_fields=["status"])
            note(v.party, None, f"Verified over {s.reverify_months} months ago: to verify again.")
            done["again"] += 1
    # Statuses move by days since the first mail.
    if s.auto_hold:
        for v in PV.objects.filter(
            status__in=[PV.SENT, PV.TO_CALL], sent_at__lt=days(s.hold_days)
        ).select_related("party"):
            v.status, v.held_at = PV.ON_HOLD, now
            v.save(update_fields=["status", "held_at"])
            note(v.party, None, f"Put on hold: no reply in {s.hold_days} days.")
            done["held"] += 1
    for v in PV.objects.filter(status=PV.SENT, sent_at__lt=days(s.to_call_days)).select_related(
        "party"
    ):
        v.status = PV.TO_CALL
        v.save(update_fields=["status"])
        note(v.party, None, f"No reply in {s.to_call_days} days: to call.")
        done["to_call"] += 1
    # Reminders, then the queue, within the hour's mails.
    local = timezone.localtime(now)
    if 9 <= local.hour < 19:
        due = PV.objects.filter(status=PV.SENT, company__isnull=False).filter(
            Q(reminders=0, sent_at__lt=days(s.remind_first))
            | Q(reminders=1, sent_at__lt=days(s.remind_second))
        )
        # Once a day at most, whatever happened at the last try.
        due = due.exclude(last_mail_at__gt=days(1)).select_related("party", "company")
        for v in due.order_by("sent_at")[:budget]:
            budget -= 1
            if send_one(v, v.company, now=now):
                v.last_mail_at = now
                v.save(update_fields=["last_mail_at"])
                done["failed"] += 1
            else:
                done["reminded"] += 1
    queue = PV.objects.filter(status=PV.QUEUED, company__isnull=False).select_related(
        "party", "company", "sent_by"
    )
    for v in queue.order_by("queued_at", "pk")[: max(budget, 0)]:
        failed = send_one(v, v.company, by=v.sent_by, now=now)
        if failed and v.status == PV.QUEUED:
            v.status = PV.NOT_SENT  # back on the list, with the reason shown
            v.save(update_fields=["status"])
            done["failed"] += 1
        elif not failed:
            done["sent"] += 1
    return done


# Screens -----------------------------------------------------------------------


def _parties(company: Company):
    ids = Ledger.objects.filter(company=company, is_active=True, party__isnull=False).values(
        "party_id"
    )
    from core.models import PartyBankAccount, PartyContact

    supplier = Ledger.objects.filter(
        company=company, is_active=True, party=OuterRef("pk"), party_side="supplier"
    )
    return Party.objects.filter(pk__in=ids).annotate(
        st=Coalesce("verification__status", Value(PV.NOT_SENT)),
        # Every supplier has an email and a bank account (Sidharth, 2026-12-08):
        # it may be saved without them, and this list shows what is missing.
        has_email=Exists(PartyContact.objects.filter(party=OuterRef("pk")).exclude(email="")),
        has_bank=Exists(PartyBankAccount.objects.filter(party=OuterRef("pk"))),
        is_supplier=Exists(supplier),
    )


def _status_search(word: str) -> Q:
    codes = [code for code, label in PV.STATUSES if word.lower() in label.lower()]
    return Q(st__in=codes) if codes else paging.NOTHING


SEARCH = {
    "party": ["name", "customer_number", "vendor_number", "gstin"],
    "send_to": ["contacts__email"],
    "status": [_status_search],
    "note": ["verification__last_note"],
}
SORTS = {
    "party": "name",
    "status": "st",
    "sent_at": "verification__sent_at",
    "replied_at": "verification__replied_at",
}


def _row(p: Party, company: Company) -> dict:
    v = getattr(p, "verification", None)
    sides = {lg.party_side for lg in p.ledgers.all() if lg.company_id == company.id}
    kind = "Both" if len(sides) > 1 else ("Supplier" if "supplier" in sides else "Customer")
    own = sorted(lg.pk for lg in p.ledgers.all() if lg.company_id == company.id)
    ledger = own[0] if own else None
    sent_to = (v.sent_to if v and v.sent_to else None) or [x["email"] for x in recipients(p)]
    return {
        "id": p.pk,
        "name": p.name,
        "ledger": ledger,
        "customer_number": p.customer_number,
        "vendor_number": p.vendor_number,
        "gstin": p.gstin,
        "gst_type": p.get_gst_type_display(),
        "type": kind,
        "send_to": sent_to,
        "status": p.st,
        "status_label": LABELS[p.st],
        "sent_at": v.sent_at if v else None,
        "reminders": v.reminders if v else 0,
        "replied_at": v.replied_at if v else None,
        "failed": v.failed if v else "",
        "last_note": v.last_note if v else "",
        "has_email": p.has_email,
        # Only suppliers need a bank account: None for a customer.
        "has_bank": p.has_bank if p.is_supplier else None,
    }


def _rows(rows, company):
    rows = rows.select_related("verification").prefetch_related("ledgers", "contacts")
    return [_row(p, company) for p in rows]


class VerificationListView(APIView):
    """GET companies/<id>/party-verification/: the counts for the tiles and one
    page of the company's customers and suppliers (column searches, ?show=<status>)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        base = _parties(company)
        counts = {code: 0 for code, _ in PV.STATUSES}
        for row in base.values("st").annotate(n=Count("pk")):
            counts[row["st"]] += row["n"]
        rows = paging.search(base, request.query_params, SEARCH)
        if request.query_params.get("show") in LABELS:
            rows = rows.filter(st=request.query_params["show"])
        if request.query_params.get("missing") == "1":
            rows = rows.filter(Q(has_email=False) | Q(is_supplier=True, has_bank=False))
        key = request.query_params.get("sort", "")
        field = SORTS.get(key.removeprefix("-"))
        rows = rows.distinct()
        order = []
        if field:
            from django.db.models import F

            expr = F(field)
            order = [
                expr.desc(nulls_last=True) if key.startswith("-") else expr.asc(nulls_last=True)
            ]
        rows = rows.order_by(*order, "name", "pk")
        count = rows.count()
        if request.query_params.get("page") == "all":
            results, page, last = _rows(rows[: paging.ALL_LIMIT], company), 1, 1
        else:
            last = max(1, -(-count // paging.PAGE_SIZE))
            try:
                page = min(max(1, int(request.query_params.get("page", 1))), last)
            except ValueError:
                page = 1
            size = paging.PAGE_SIZE
            results = _rows(rows[(page - 1) * size : page * size], company)
        s = VerificationSettings.current()
        return Response(
            {
                "company_name": company.name,
                "mail_ready": bool(mail.account_of(company) and mail.account_of(company).password),
                "counts": {**counts, "all": sum(counts.values())},
                "count": count,
                "page": page,
                "pages": last,
                "page_size": paging.PAGE_SIZE,
                "results": results,
                "settings": SettingsSerializer(s).data,
                "can_edit": request.user.can(EDIT),
                "is_owner": request.user.is_owner,
            }
        )


class SendSerializer(serializers.Serializer):
    parties = serializers.ListField(child=serializers.IntegerField(), required=False)
    all_not_sent = serializers.BooleanField(required=False, default=False)


class VerificationSendView(APIView):
    """POST companies/<id>/party-verification/send/: mail the ticked parties
    (or every party not sent yet). The first 25 go now; the rest are queued for
    the hourly run. A party already verified, replied or on hold is sent again
    only when ticked."""

    permission_classes = [Signed]

    def post(self, request, pk: int):
        _check(request, EDIT)
        company = _company(request, pk)
        data = SendSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        base = _parties(company)
        if data.validated_data["all_not_sent"]:
            chosen = base.filter(st=PV.NOT_SENT)
        else:
            ids = data.validated_data.get("parties") or []
            if not ids:
                raise ValidationError({"detail": "Tick the parties to send to."})
            chosen = base.filter(pk__in=ids)
        if not (mail.account_of(company) and mail.account_of(company).password):
            raise ValidationError(
                {
                    "detail": "The company's mail account is not set up. An Owner sets it on "
                    'the company screen, under "Mail Account".'
                }
            )
        sent, failed, queued = 0, [], 0
        now = timezone.now()
        for n, party in enumerate(chosen.order_by("name", "pk")):
            with tenant_atomic():
                v = row_for(party, lock=True)
                if v.status == PV.ON_HOLD and v.held_for == "payment":
                    # Held by the Owner for overdue bills (Collections): a fresh
                    # verification mail would lift that hold.
                    failed.append(
                        {"party": party.name, "why": "On Hold for overdue payments (Collections)"}
                    )
                    continue
                if n >= SEND_NOW:
                    v.status, v.company, v.queued_at = PV.QUEUED, company, now
                    v.sent_by, v.failed = request.user, ""
                    v.save()
                    queued += 1
                    continue
                if v.status != PV.SENT:
                    v.status = PV.NOT_SENT  # a fresh first mail, not a reminder
                    v.sent_at = None
                why = send_one(v, company, by=request.user, now=now)
            if why:
                failed.append({"party": party.name, "why": why})
            else:
                sent += 1
        return Response({"sent": sent, "queued": queued, "failed": failed})


class SettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = VerificationSettings
        fields = [
            "remind_first", "remind_second", "to_call_days", "auto_hold", "hold_days",
            "reverify_months", "per_hour",
        ]  # fmt: skip

    def validate(self, attrs):
        first = attrs.get("remind_first", getattr(self.instance, "remind_first", 7))
        second = attrs.get("remind_second", getattr(self.instance, "remind_second", 14))
        call = attrs.get("to_call_days", getattr(self.instance, "to_call_days", 15))
        hold = attrs.get("hold_days", getattr(self.instance, "hold_days", 21))
        if second <= first:
            raise ValidationError({"remind_second": "The second reminder comes after the first."})
        if call <= second:
            raise ValidationError({"to_call_days": "Move to the call list after the reminders."})
        if hold <= call:
            raise ValidationError({"hold_days": "Put on hold after moving to the call list."})
        return attrs


class VerificationSettingsView(APIView):
    """PUT party-verification-settings/: Owners only."""

    permission_classes = [Signed]

    @tenant_atomic()
    def put(self, request):
        if not request.user.is_owner:
            raise PermissionDenied("Only an Owner can change the verification settings.")
        s = VerificationSettings.current()
        data = SettingsSerializer(s, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        data.save()
        return Response(data.data)


def _party(company: Company, party_id: int) -> Party:
    party = _parties(company).filter(pk=party_id).first()
    if party is None:
        raise NotFound("No such customer or supplier in this company.")
    return party


class NoteSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=[PartyVerificationNote.CALL, PartyVerificationNote.NOTE])
    spoke_to = serializers.CharField(max_length=100, allow_blank=True, required=False, default="")
    phone = serializers.CharField(max_length=20, allow_blank=True, required=False, default="")
    text = serializers.CharField(allow_blank=True, required=False, default="")
    # Also change the status: "verified", "on_hold", or "to_call" (lifts a hold).
    mark = serializers.ChoiceField(
        choices=["", PV.VERIFIED, PV.ON_HOLD, PV.TO_CALL], required=False, default=""
    )


def _history(party: Party) -> list[dict]:
    return [
        {
            "at": n.at,
            "by": n.by.display_name if n.by_id else "MyERP",
            "kind": n.kind,
            "kind_label": n.get_kind_display(),
            "spoke_to": n.spoke_to,
            "phone": n.phone,
            "text": n.text,
        }
        for n in party.verification_notes.select_related("by")[:100]
    ]


class VerificationPartyView(APIView):
    """GET companies/<id>/party-verification/<party>/: the party's row and its
    notes. POST: add a call or a note, and maybe change the status."""

    permission_classes = [Signed]

    def get(self, request, pk: int, party_id: int):
        _check(request, VIEW)
        company = _company(request, pk)
        party = _party(company, party_id)
        return Response({**_rows(_parties(company).filter(pk=party.pk), company)[0],
                         "notes": _history(party)})  # fmt: skip

    @tenant_atomic()
    def post(self, request, pk: int, party_id: int):
        _check(request, EDIT)
        company = _company(request, pk)
        party = _party(company, party_id)
        data = NoteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        d = data.validated_data
        v = row_for(party, lock=True)
        mark = d["mark"]
        if (mark == PV.ON_HOLD or v.status == PV.ON_HOLD) and not request.user.is_owner:
            raise PermissionDenied("Only an Owner can put a party on hold or take it off hold.")
        if not (d["text"].strip() or mark):
            raise ValidationError({"text": "Write what was said, or pick a new status."})
        if d["kind"] == PartyVerificationNote.CALL and not d["spoke_to"].strip():
            raise ValidationError({"spoke_to": "Say who you spoke to."})
        words = d["text"].strip()
        if mark:
            label = LABELS[mark]
            words = f"{label}. {words}" if words else f"{label}."
            now = timezone.now()
            v.status = mark
            if mark != PV.ON_HOLD:
                v.held_for = v.status_before_hold = ""  # a hold for payment ends too
            if mark == PV.VERIFIED:
                v.verified_at, v.verified_by = now, request.user
            if mark == PV.ON_HOLD:
                v.held_at = now
            v.save()
        if d["kind"] == PartyVerificationNote.CALL:
            who = ", ".join(x for x in (d["spoke_to"].strip(), d["phone"].strip()) if x)
            words = f"Call with {who}: {words}"
        note(
            party, request.user, words, kind=d["kind"],
            spoke_to=d["spoke_to"].strip(), phone=d["phone"].strip(),
        )  # fmt: skip
        return self.get(request, pk, party_id)


class VerificationSheetView(APIView):
    """GET companies/<id>/party-verification/<party>/sheet/: the party's Excel
    file, as it would be mailed (to send another way, or to print)."""

    permission_classes = [Signed]

    def get(self, request, pk: int, party_id: int):
        _check(request, VIEW)
        company = _company(request, pk)
        party = _party(company, party_id)
        with tenant_atomic():
            v = row_for(party)
        name, body = build_sheet(party, company, v)
        response = HttpResponse(body, content_type=XLSX)
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response
