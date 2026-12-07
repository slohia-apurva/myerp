"""The supplier's reply link on a complaint (Sidharth, 2026-12-06, preview
mockups/supplier-complaints/2): every complaint mail carries a private link
made for that mailing. The supplier opens it without signing in, sees the
complaint, and replies: "We accept, will act", "We disagree" or "Need more
details", with a message and, if they like, one file (their credit note,
their lab report). The reply goes into the complaint's Follow-up box, the file
into its Attachments box, and a bell notice goes to whoever sent it, the
Purchase team and the Owner. The supplier can never change the complaint.

As with the order link (buying/supplier_link.py): a long random code, only its
SHA-256 stored, valid for 90 days. Once the complaint is resolved or closed the
page only shows it."""

from __future__ import annotations

import hashlib
import os
import secrets
from datetime import timedelta

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import AuditEntry
from buying.models import (
    SupplierComplaint,
    SupplierComplaintEvent,
    SupplierComplaintLink,
)
from core import attachments
from core.models import Attachment
from core.notifications import notify, people_with_roles
from tenancy.context import tenant_atomic

VALID_DAYS = 90
PAGE = "#/complaint-reply/"
C = SupplierComplaint
ANSWERS = dict(SupplierComplaintEvent.ANSWERS)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def make_link(c: SupplierComplaint, user, to: list[str], base_url: str) -> str:
    """A new link for this mailing; returns the address to put in the mail."""
    token = secrets.token_urlsafe(32)
    site = base_url.rstrip("/")
    SupplierComplaintLink.objects.create(
        complaint=c,
        token_hash=_hash(token),
        mailed_to=", ".join(to)[:500],
        site=site[:200],
        created_by=user,
        expires_at=timezone.now() + timedelta(days=VALID_DAYS),
    )
    return f"{site}/{PAGE}{token}"


def _dmy(d) -> str:
    return d.strftime("%d-%m-%Y") if d else ""


def _link(token: str, lock: bool = False) -> SupplierComplaintLink:
    rows = SupplierComplaintLink.objects.filter(token_hash=_hash(token or ""))
    if lock:
        rows = rows.select_for_update(of=("self",))
    link = rows.select_related("complaint__company").first()
    if link is None or "purchase" not in link.complaint.company.modules:
        raise NotFound("This link is not valid. Please ask the buyer for a new one.")
    return link


def _state(link: SupplierComplaintLink) -> str:
    """open: replies allowed; done: settled, page shows only; expired."""
    if link.expires_at <= timezone.now():
        return "expired"
    if link.complaint.status in (C.RESOLVED, C.CLOSED):
        return "done"
    return "open"


def _page(link: SupplierComplaintLink) -> dict:
    """What the supplier sees: the complaint as mailed, nothing internal."""
    c = link.complaint
    state = _state(link)
    out = {"state": state, "company_name": c.company.name, "number": c.number}
    if state == "expired":
        return out
    inv = c.invoice
    return out | {
        "supplier_name": c.supplier.name,
        "complaint_date": c.complaint_date,
        "complaint_type": c.complaint_type,
        "bill_no": inv.bill_no,
        "bill_date": inv.bill_date,
        "action_wanted": c.get_action_wanted_display(),
        "reply_by": c.reply_by,
        "description": c.description,
        "value_affected": str(c.value_affected),
        "status_label": "Settled" if state == "done" else "Open",
        "lines": [
            {
                "item_name": ln.item.name,
                "batch": ln.batch.number if ln.batch_id else "",
                "billed": f"{_plain(ln.invoice_line.qty)} {ln.unit.short_name}",
                "affected": f"{_plain(ln.qty)} {ln.unit.short_name}",
                "problem": ln.problem,
            }
            for ln in c.lines.select_related("item", "unit", "batch", "invoice_line")
        ],
        "answers": SupplierComplaintEvent.ANSWERS,
        "replies": [
            {
                "answer_label": e.get_answer_display() if e.answer else "",
                "who": e.who,
                "at": e.at,
                "text": e.text,
            }
            for e in c.events.filter(kind=SupplierComplaintEvent.REPLY)
        ],
    }


def _plain(value) -> str:
    from buying.api import _plain as plain

    return plain(value)


class PublicComplaintView(APIView):
    """The supplier's page (no sign-in). GET the complaint; POST (multipart or
    JSON) {answer, name, text, file?} records their reply."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    @tenant_atomic()
    def get(self, request, token: str):
        link = _link(token, lock=True)
        if link.opened_at is None and _state(link) != "expired":
            link.opened_at = timezone.now()
            link.save(update_fields=["opened_at"])
        return Response(_page(link))

    @tenant_atomic()
    def post(self, request, token: str):
        link = _link(token, lock=True)
        c = C.objects.select_for_update().get(pk=link.complaint_id)
        link.complaint = c
        state = _state(link)
        if state == "expired":
            raise ValidationError(
                {"detail": "This link has expired. Please ask the buyer for a new one."}
            )
        if state == "done":
            raise ValidationError({"detail": "This complaint is already settled."})
        data = request.data
        answer = str(data.get("answer") or "")
        if answer not in ANSWERS:
            raise ValidationError({"answer": ["Choose your reply."]})
        name = " ".join(str(data.get("name") or "").split())[:100]
        if not name:
            raise ValidationError({"name": ["Give your name."]})
        text = str(data.get("text") or "").strip()[:2000]
        if not text:
            raise ValidationError({"text": ["Write your message."]})
        upload = request.FILES.get("file")
        filename = ""
        if upload is not None:
            filename = os.path.basename(upload.name)[:200]
            ext = os.path.splitext(filename)[1].lower()
            if ext not in attachments.ALLOWED:
                raise ValidationError(
                    {"file": [f"{filename}: attach a PDF, image, Word or Excel file."]}
                )
            if upload.size > Attachment.MAX_SIZE:
                raise ValidationError({"file": [f"{filename} is over 10 MB."]})
            Attachment.objects.create(
                company_id=c.company_id,
                record_type="supplier_complaint",
                record_id=c.pk,
                kind="photo" if ext in attachments.IMAGES else "other",
                filename=filename,
                content_type=upload.content_type or "",
                size=upload.size,
                data=upload.read(),
                source="Supplier",
            )
        SupplierComplaintEvent.objects.create(
            complaint=c,
            kind=SupplierComplaintEvent.REPLY,
            answer=answer,
            day=timezone.localdate(),
            text=text + (f"\n(with their file {filename})" if filename else ""),
            who=name,
        )
        if c.status == C.SENT:
            c.status = C.REPLIED
            c.save(update_fields=["status"])
        _tell(link, c, name, answer, text)
        return Response(_page(link))


def _tell(link, c: SupplierComplaint, name: str, answer: str, text: str) -> None:
    title = f"Supplier replied to complaint {c.number}"
    body = f'{name} ({c.supplier.name}): {ANSWERS[answer]}\n\n"{text}"'
    people = people_with_roles(c.company, "purchase", "owner")
    for u in (link.created_by, c.sent_by):
        if u is not None and u.is_active and u not in people:
            people.append(u)
    notify(
        people,
        c.company,
        title,
        body,
        f"#/companies/{c.company_id}/supplier-complaints?view={c.pk}",
    )
    AuditEntry.objects.create(
        user=None,
        user_name=f"{name} (supplier)"[:150],
        company=c.company,
        record_type="supplier_complaint",
        record_id=c.pk,
        record_name=str(c)[:200],
        action=AuditEntry.UPDATE,
        changes=[{"field": "supplier_reply", "label": title, "old": None, "new": body}],
    )


class PublicComplaintPdfView(APIView):
    """GET: the complaint as a PDF, for the supplier's "Download PDF"."""

    authentication_classes: list = []
    permission_classes = [AllowAny]

    def get(self, request, token: str):
        from buying.complaints import _pdf_file

        link = _link(token)
        if _state(link) == "expired":
            raise NotFound("This complaint is no longer available.")
        name, data, kind = _pdf_file(link.complaint)
        response = HttpResponse(data, content_type=kind)
        response["Content-Disposition"] = f'inline; filename="{name}"'
        return response
