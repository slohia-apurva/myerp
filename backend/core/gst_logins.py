"""Admin › GST Portal Access (Sidharth, 2026-12-01): each GSTIN's API login
for the e-invoice and e-way bill portals (core.GstPortalLogin), used by
core/gst_portal.py. Owner only. A company's GSTINs are its own and its
branches'. Passwords are locked (core/secrets.py) and never sent back; a blank
password on save keeps the saved one. "Test Connection" signs in afresh.
"""

import datetime
import os

from django.db.models import Count, Q
from django.db.models.functions import TruncMonth
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import gst_portal, secrets
from core.api import Signed
from core.api import _company as visible
from core.models import Company, GstApiCall, GstPortalLogin
from tenancy.context import tenant_atomic


def _owner_company(request, pk: int, lock: bool = False) -> Company:
    if not request.user.is_owner:
        raise PermissionDenied("Only the Owner may change the GST portal logins.")
    return visible(request, pk, lock=lock)


def gstins_of(company: Company) -> list[tuple[str, str]]:
    """(GSTIN, where) for the company and its active branches, each once."""
    seen: dict[str, str] = {}
    if company.gstin:
        seen[company.gstin] = company.name
    for b in company.branches.filter(is_active=True).exclude(gstin="").order_by("name"):
        seen.setdefault(b.gstin, b.name)
    return list(seen.items())


def _row(gstin: str, where: str, login: GstPortalLogin | None) -> dict:
    return {
        "gstin": gstin,
        "where": where,
        "username": login.username if login else "",
        "has_password": bool(login and login.password),
        "eway_username": login.eway_username if login else "",
        "has_eway_password": bool(login and login.eway_password),
        "updated_by_name": login.updated_by.display_name if login and login.updated_by_id else "",
        "updated_at": login.updated_at if login else None,
        "last_test_ok_at": login.last_test_ok_at if login else None,
        "last_error": login.last_error if login else "",
    }


def usage(company: Company) -> list[dict]:
    """Calls to the GSP by month (newest first, last 12) and kind: the company's
    own, and the GSP sign-ins, which belong to no company."""
    since = (timezone.localdate().replace(day=1) - datetime.timedelta(days=335)).replace(day=1)
    rows = (
        GstApiCall.objects.filter(Q(company=company) | Q(company__isnull=True), at__date__gte=since)
        .annotate(month=TruncMonth("at"))
        .values("month", "kind")
        .annotate(calls=Count("id"), failed=Count("id", filter=Q(ok=False)))
        .order_by("-month", "kind")
    )
    labels = dict(GstApiCall.KINDS)
    months: dict[str, dict] = {}
    for r in rows:
        key = r["month"].strftime("%Y-%m")
        m = months.setdefault(
            key, {"month": key, "label": r["month"].strftime("%b %Y"), "total": 0, "kinds": []}
        )
        m["total"] += r["calls"]
        m["kinds"].append(
            {
                "kind": r["kind"],
                "label": labels.get(r["kind"], r["kind"]),
                "calls": r["calls"],
                "failed": r["failed"],
            }
        )
    return list(months.values())


def _listing(company: Company) -> dict:
    logins = {g.gstin: g for g in GstPortalLogin.objects.filter(company=company)}
    return {
        "rows": [_row(g, where, logins.get(g)) for g, where in gstins_of(company)],
        "connected": bool(os.environ.get("SANDBOX_API_KEY")),
        "usage": usage(company),
    }


class LoginSerializer(serializers.Serializer):
    gstin = serializers.CharField(max_length=15)
    username = serializers.CharField(max_length=60)
    # Blank keeps the saved password.
    password = serializers.CharField(
        max_length=200, allow_blank=True, required=False, trim_whitespace=False
    )
    eway_username = serializers.CharField(max_length=60, allow_blank=True, required=False)
    eway_password = serializers.CharField(
        max_length=200, allow_blank=True, required=False, trim_whitespace=False
    )


class GstLoginsView(APIView):
    """GET the company's GSTINs with their logins (no passwords); PUT saves one."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        return Response(_listing(_owner_company(request, pk)))

    @tenant_atomic()
    def put(self, request, pk: int):
        company = _owner_company(request, pk, lock=True)
        s = LoginSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data
        gstin = data["gstin"].strip().upper()
        if gstin not in dict(gstins_of(company)):
            raise ValidationError({"gstin": [f"{gstin} is not a GSTIN of {company.name}."]})
        login = GstPortalLogin.objects.filter(gstin=gstin).first() or GstPortalLogin(
            company=company, gstin=gstin
        )
        if login.company_id != company.id:
            raise ValidationError({"gstin": ["This GSTIN's login is kept under another company."]})
        try:
            for field in ("password", "eway_password"):
                given = data.get(field, "")
                if given:
                    setattr(login, field, secrets.lock(given))
        except secrets.SecretsNotSetUp as exc:
            raise ValidationError({"password": [str(exc)]}) from exc
        if not login.password:
            raise ValidationError({"password": ["Give the API user's password."]})
        eway_user = data.get("eway_username", "").strip()
        if eway_user and not login.eway_password:
            raise ValidationError({"eway_password": ["Give the e-way bill API user's password."]})
        login.username = data["username"].strip()
        login.eway_username = eway_user
        if not eway_user:
            login.eway_password = ""
        login.updated_by = request.user
        login.last_test_ok_at = None
        login.last_error = ""
        login.save()
        return Response(_listing(company))


class GstLoginTestView(APIView):
    """POST {gstin}: signs in to the portal afresh with the saved login."""

    permission_classes = [Signed]

    def post(self, request, pk: int):
        company = _owner_company(request, pk)
        gstin = str(request.data.get("gstin", "")).strip().upper()
        login = GstPortalLogin.objects.filter(company=company, gstin=gstin).first()
        if login is None:
            raise ValidationError({"detail": "Save the login first."})
        try:
            gst_portal.check_login(login)
        except gst_portal.PortalError as exc:
            login.last_error = str(exc)[:300]
            login.last_test_ok_at = None
            login.save(update_fields=["last_error", "last_test_ok_at"])
            raise ValidationError({"detail": str(exc)}) from exc
        login.last_test_ok_at = timezone.now()
        login.last_error = ""
        login.save(update_fields=["last_error", "last_test_ok_at"])
        return Response(_listing(company))
