"""The "Share With" box (Sidharth, 2026-12-08, preview mockups/role-dashboards/2: "This
share option will be there in all screens").

An entry is shared with people; each of them gets a bell notice and counts the entry as
their own on their home page (selling/sales_dashboard.py, buying/purchase_dashboard.py).
Sharing only shows: it never lets anyone change what their role may not.

Entry types are the ones registered for attachments (core/attachments.py), whose `find`
also decides who may see the entry: anyone who may see it may share it or take a person
off. Masters (Sidharth: "This share option will be there in all screens") are the ones in
MASTERS, found through the change log's own list (audit/recorder.py TRACKED), and need
"masters.view". A master shared by every company (an item, a unit) is shared within the
company the person is working in. Adding and removing people is written to the record's
Activity. A customer or supplier shared brings its orders onto the person's home page.
"""

from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from audit.models import AuditEntry
from core import attachments
from core.api import Signed
from core.companies import visible_companies
from core.data_reset import register_entries
from core.models import Company, RecordShare
from core.notifications import notify
from tenancy.context import tenant_atomic

# Masters with the "Share With" box: record type -> where its screen opens a record.
MASTERS = {
    "item": "#/items?open={id}",
    "item_group": "#/item-groups?open={id}",
    "brand": "#/brands?open={id}",
    "origin": "#/origins?open={id}",
    "certification": "#/certifications?open={id}",
    "quality_check_list": "#/quality-check-lists?open={id}",
    "export_declaration": "#/export-declarations?open={id}",
    "unit": "#/units?open={id}",
    "batch": "#/batches?open={id}",
    "bom": "#/boms?view={id}",
    "credit_term": "#/credit-terms?open={id}",
    "price_list": "#/price-lists?open={id}",
    "terms": "#/terms?open={id}",
    "mail_template": "#/mail-templates?open={id}",
    "sales_person": "#/sales-people?open={id}",
    "contact": "#/contacts?open={id}",
    "ledger": "#/companies/{company}/ledgers?open={id}",
    "courier_account": "#/companies/{company}/couriers?open={id}",
    "warehouse_location": "#/companies/{company}/warehouses?open={id}",
}


class _Target:
    """The record shared, the company the share belongs to, and the company its
    Activity is kept under (None for a master shared by every company)."""

    def __init__(self, record, company: Company, log_company: int | None):
        self.record, self.company, self.log_company = record, company, log_company


def _tracked(record_type: str):
    from audit.recorder import TRACKED

    for model, t in TRACKED.items():
        if t.key == record_type:
            return model, t
    raise attachments.NotFound("No such record.")


def _target(request, record_type: str, record_id, company_id=None) -> _Target:
    if record_type not in MASTERS:
        record = attachments._find(request, record_type, record_id).record
        return _Target(record, record.company, record.company_id)
    if not request.user.can("masters.view"):
        raise attachments.NotFound("No such record.")
    model, tracked = _tracked(record_type)
    try:
        record = model.objects.filter(pk=int(record_id)).first()
    except (TypeError, ValueError):
        record = None
    if record is None:
        raise attachments.NotFound("No such record.")
    own = tracked.company(record)
    companies = visible_companies(request.user).order_by("pk")
    try:
        wanted = int(own or company_id or 0)
    except (TypeError, ValueError):
        wanted = 0
    # A master shared by every company: the company being worked in, else the first.
    company = companies.filter(pk=wanted).first() if wanted else companies.first()
    if company is None:
        raise attachments.NotFound("No such record.")
    return _Target(record, company, own)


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
    if record_type in MASTERS:
        return _tracked(record_type)[1].label
    return attachments.LABELS.get(record_type, "Entry")


def _link(record_type: str, t: _Target) -> str:
    from posting.reports import PAGES

    if record_type in MASTERS:
        return MASTERS[record_type].format(company=t.company.pk, id=t.record.pk)
    page = PAGES.get(record_type)
    return f"#/companies/{t.company.pk}/{page}?view={t.record.pk}" if page else ""


def _out(s: RecordShare) -> dict:
    return {
        "id": s.pk,
        "user": s.user_id,
        "name": s.user.display_name,
        "shared_by_name": s.shared_by.display_name if s.shared_by_id else "",
        "shared_at": s.shared_at,
    }


def _log(request, t: _Target, record_type: str, text: str) -> None:
    user = request.user
    record = t.record
    AuditEntry.objects.create(
        user=user,
        user_name=user.display_name[:150],
        company_id=t.log_company,
        record_type=record_type,
        record_id=record.pk,
        record_name=str(record)[:200],
        action=AuditEntry.UPDATE,
        changes=[{"field": "shared_with", "label": "Share With", "old": None, "new": text}],
    )


def _listing(record_type: str, t: _Target) -> dict:
    record = t.record
    rows = RecordShare.objects.filter(record_type=record_type, record_id=record.pk)
    rows = rows.select_related("user", "shared_by")
    taken = {s.user_id for s in rows}
    return {
        "rows": [_out(s) for s in rows],
        "people": [
            {"id": u.pk, "name": u.display_name, "roles": ", ".join(r.name for r in u.roles.all())}
            for u in sorted(people(t.company), key=lambda u: u.display_name.lower())
            if u.pk not in taken
        ],
    }


class ShareListView(APIView):
    """GET ?type=sales_order&id=5: who the entry is shared with, and who else it can
    be shared with. POST {type, id, user}: share it with one more person. A master
    shared by every company also gives &company= (the company being worked in)."""

    permission_classes = [Signed]

    def get(self, request):
        q = request.query_params
        record_type = q.get("type", "")
        return Response(
            _listing(record_type, _target(request, record_type, q.get("id"), q.get("company")))
        )

    @tenant_atomic()
    def post(self, request):
        d = request.data
        record_type = d.get("type", "")
        t = _target(request, record_type, d.get("id"), d.get("company"))
        record = t.record
        try:
            user_id = int(request.data.get("user"))
        except (TypeError, ValueError):
            raise ValidationError({"user": ["Pick a person from the list."]}) from None
        person = next((u for u in people(t.company) if u.pk == user_id), None)
        if person is None:
            raise ValidationError({"user": ["Pick a person from the list."]})
        if RecordShare.objects.filter(
            record_type=record_type, record_id=record.pk, user=person
        ).exists():
            raise ValidationError({"user": [f"Already shared with {person.display_name}."]})
        RecordShare.objects.create(
            company=t.company,
            record_type=record_type,
            record_id=record.pk,
            user=person,
            shared_by=request.user,
        )
        _log(request, t, record_type, f"Shared with {person.display_name}")
        if person.pk != request.user.pk:
            notify(
                [person],
                t.company,
                f"{request.user.display_name} shared {_label(record_type)} {record} with you",
                link=_link(record_type, t),
            )
        return Response(_listing(record_type, t), status=status.HTTP_201_CREATED)


class ShareDetailView(APIView):
    """DELETE: take one person off the entry's Share With."""

    permission_classes = [Signed]

    @tenant_atomic()
    def delete(self, request, pk: int):
        share = RecordShare.objects.select_related("user").filter(pk=pk).first()
        if share is None:
            raise ValidationError({"detail": "No such share."})
        t = _target(request, share.record_type, share.record_id, share.company_id)
        _log(request, t, share.record_type, f"Removed {share.user.display_name}")
        share.delete()
        return Response(_listing(share.record_type, t))


def _company_shares(company):
    rows = RecordShare.objects.exclude(record_type__in=attachments.MASTER_TYPES | set(MASTERS))
    return rows.filter(company=company) if company else rows


# Shares belong to entries, so the Owner's "Reset data" clears them with the entries.
register_entries(
    "Shared entries",
    lambda c: _company_shares(c).count(),
    lambda c: _company_shares(c).delete(),
)
