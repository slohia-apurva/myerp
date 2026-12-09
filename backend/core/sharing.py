"""The "Share With" box (Sidharth, 2026-12-08, preview mockups/role-dashboards/2: "This
share option will be there in all screens").

An entry is shared with people; each of them gets a bell notice and counts the entry as
their own on their home page (selling/sales_dashboard.py, buying/purchase_dashboard.py).
Sharing only shows: it never lets anyone change what their role may not.

Entry types are the ones registered for attachments (core/attachments.py), whose `find`
also decides who may see the entry: anyone who may see it may share it or take a person
off. Adding and removing people is written to the entry's Activity.
"""

from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from audit.models import AuditEntry
from core import attachments
from core.api import Signed
from core.data_reset import register_entries
from core.models import RecordShare
from core.notifications import notify
from tenancy.context import tenant_atomic


def shared_ids(user, record_type: str) -> set[int]:
    """The entries of this type shared with the person."""
    return set(
        RecordShare.objects.filter(user=user, record_type=record_type).values_list(
            "record_id", flat=True
        )
    )


def people(company):
    """Active people who may work in the company (Owners always may)."""
    users = User.objects.filter(is_active=True).prefetch_related("companies", "roles")
    return [
        u
        for u in users
        if u.is_owner or not u.companies.exists() or u.companies.filter(pk=company.pk).exists()
    ]


def _label(record_type: str) -> str:
    return attachments.LABELS.get(record_type, "Entry")


def _link(record_type: str, record) -> str:
    from posting.reports import PAGES

    page = PAGES.get(record_type)
    return f"#/companies/{record.company_id}/{page}?view={record.pk}" if page else ""


def _out(s: RecordShare) -> dict:
    return {
        "id": s.pk,
        "user": s.user_id,
        "name": s.user.display_name,
        "shared_by_name": s.shared_by.display_name if s.shared_by_id else "",
        "shared_at": s.shared_at,
    }


def _log(request, record, record_type: str, text: str) -> None:
    user = request.user
    AuditEntry.objects.create(
        user=user,
        user_name=user.display_name[:150],
        company_id=record.company_id,
        record_type=record_type,
        record_id=record.pk,
        record_name=str(record)[:200],
        action=AuditEntry.UPDATE,
        changes=[{"field": "shared_with", "label": "Share With", "old": None, "new": text}],
    )


def _listing(record_type: str, record) -> dict:
    rows = RecordShare.objects.filter(record_type=record_type, record_id=record.pk)
    rows = rows.select_related("user", "shared_by")
    taken = {s.user_id for s in rows}
    return {
        "rows": [_out(s) for s in rows],
        "people": [
            {"id": u.pk, "name": u.display_name, "roles": ", ".join(r.name for r in u.roles.all())}
            for u in sorted(people(record.company), key=lambda u: u.display_name.lower())
            if u.pk not in taken
        ],
    }


class ShareListView(APIView):
    """GET ?type=sales_order&id=5: who the entry is shared with, and who else it can
    be shared with. POST {type, id, user}: share it with one more person."""

    permission_classes = [Signed]

    def get(self, request):
        record_type = request.query_params.get("type", "")
        found = attachments._find(request, record_type, request.query_params.get("id"))
        return Response(_listing(record_type, found.record))

    @tenant_atomic()
    def post(self, request):
        record_type = request.data.get("type", "")
        found = attachments._find(request, record_type, request.data.get("id"))
        record = found.record
        try:
            user_id = int(request.data.get("user"))
        except (TypeError, ValueError):
            raise ValidationError({"user": ["Pick a person from the list."]}) from None
        person = next((u for u in people(record.company) if u.pk == user_id), None)
        if person is None:
            raise ValidationError({"user": ["Pick a person from the list."]})
        if RecordShare.objects.filter(
            record_type=record_type, record_id=record.pk, user=person
        ).exists():
            raise ValidationError({"user": [f"Already shared with {person.display_name}."]})
        RecordShare.objects.create(
            company_id=record.company_id,
            record_type=record_type,
            record_id=record.pk,
            user=person,
            shared_by=request.user,
        )
        _log(request, record, record_type, f"Shared with {person.display_name}")
        if person.pk != request.user.pk:
            notify(
                [person],
                record.company,
                f"{request.user.display_name} shared {_label(record_type)} {record} with you",
                link=_link(record_type, record),
            )
        return Response(_listing(record_type, record), status=status.HTTP_201_CREATED)


class ShareDetailView(APIView):
    """DELETE: take one person off the entry's Share With."""

    permission_classes = [Signed]

    @tenant_atomic()
    def delete(self, request, pk: int):
        share = RecordShare.objects.select_related("user").filter(pk=pk).first()
        if share is None:
            raise ValidationError({"detail": "No such share."})
        found = attachments._find(request, share.record_type, share.record_id)
        _log(request, found.record, share.record_type, f"Removed {share.user.display_name}")
        share.delete()
        return Response(_listing(share.record_type, found.record))


def _company_shares(company):
    rows = RecordShare.objects.exclude(record_type__in=attachments.MASTER_TYPES)
    return rows.filter(company=company) if company else rows


# Shares belong to entries, so the Owner's "Reset data" clears them with the entries.
register_entries(
    "Shared entries",
    lambda c: _company_shares(c).count(),
    lambda c: _company_shares(c).delete(),
)
