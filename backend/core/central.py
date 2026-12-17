"""The Owner Console's endpoints: the tables MyERP keeps once for every customer
in the platform database (HSN codes, PIN codes, GST rates and units, TDS
sections, couriers), the customers' requests to add to them, and the list of
customers (tenants). For the software owner only: the people whose sign-in
emails are in MYERP_PLATFORM_ADMINS, signed in at the Owner Console
(tenancy/owner.py), never as a user inside a customer. A customer's Owner is
not one. These paths work with no customer selected (MYERP_TENANT_EXEMPT_PATHS)."""

import os
import re

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from accounts.models import Role, User
from core import central_requests, duplicates, india, paging, usage
from tenancy import hsn_import, pin_import
from tenancy.context import use_tenant
from tenancy.models import (
    Carrier,
    CarrierRequest,
    CentralRequest,
    Country,
    GstRate,
    GstUnit,
    HsnCode,
    PinCode,
    Port,
    TdsSection,
    Tenant,
    TenantDocument,
    TenantEvent,
)
from tenancy.owner import OwnerView, SoftwareOwner
from tenancy.provisioning import create_tenant, drop_tenant_database

# key, label, what it is for, model, screen to open (a hash route) or "".
CENTRAL_TABLES = [
    ("hsn", "HSN codes", "HSN and SAC codes searched on the item form.", HsnCode, "#/hsn"),
    ("countries", "Countries", "The countries a party can be in.", Country, "#/countries"),
    (
        "pins",
        "PIN codes",
        "PIN codes with their city and state, picked on an Indian address.",
        PinCode,
        "#/pin-codes",
    ),
    (
        "ports",
        "Ports",
        "Sea ports, airports and container depots export documents name.",
        Port,
        "#/ports",
    ),
    (
        "gst_rates",
        "GST rates",
        "The GST rates an item's rate history picks from.",
        GstRate,
        "",
    ),
    (
        "gst_units",
        "GST units",
        "The GST unit codes (UQC) every unit of measure links to.",
        GstUnit,
        "",
    ),
    (
        "tds_sections",
        "TDS sections",
        "TDS sections with their dated rates and limits, used on purchase bills.",
        TdsSection,
        "",
    ),
    (
        "carriers",
        "Couriers",
        "Couriers, aggregators and transporters every customer can pick when adding a transporter.",
        Carrier,
        "",
    ),
    (
        "tenants",
        "Customers (tenants)",
        "Each group of companies, with its own database.",
        Tenant,
        "",
    ),
]


def is_platform_admin(user) -> bool:
    return isinstance(user, SoftwareOwner)


class CentralView(OwnerView):
    def get(self, request):
        _platform_admin(request)
        return Response(
            {
                "tables": [
                    {
                        "key": k,
                        "label": label,
                        "about": about,
                        "count": model.objects.count(),
                        "open": link,
                    }
                    for k, label, about, model, link in CENTRAL_TABLES
                ],
                "tenants": TenantSerializer(Tenant.objects.all(), many=True).data,
                # For the Add Customer form.
                "states": [{"code": c, "name": n} for c, n in india.STATE_CHOICES],
                "constitutions": [{"code": c, "name": n} for c, n in Tenant.CONSTITUTIONS],
            }
        )


def _platform_admin(request) -> None:
    if not is_platform_admin(request.user):
        raise PermissionDenied("Only MyERP platform admins can open this.")


class CarrierAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = Carrier
        fields = [
            "id",
            "name",
            "kind",
            "awb_pattern",
            "awb_hint",
            "tracking_url",
            "integration",
            "credential_fields",
            "is_active",
        ]

    def validate_credential_fields(self, value):
        """A list of {label, secret}; each label gets a stable key that stays
        the same when the label is reworded (the key is sent back in `key`)."""
        if not isinstance(value, list):
            raise serializers.ValidationError("Give a list of credentials.")
        out, keys, labels = [], set(), set()
        for row in value:
            label = duplicates.tidy(str((row or {}).get("label", "")))
            if not label:
                raise serializers.ValidationError("Every credential needs a label.")
            if label.lower() in labels:
                raise serializers.ValidationError(f'"{label}" is listed twice.')
            labels.add(label.lower())
            key = re.sub(r"[^a-z0-9]+", "_", str(row.get("key") or label).lower()).strip("_")
            if not key or key in keys:
                raise serializers.ValidationError(f'"{label}" needs a different label.')
            keys.add(key)
            out.append({"key": key, "label": label, "secret": bool(row.get("secret"))})
        return out

    def validate(self, attrs):
        integration = attrs.get("integration", getattr(self.instance, "integration", "none"))
        fields = attrs.get(
            "credential_fields", getattr(self.instance, "credential_fields", []) or []
        )
        if integration == Carrier.NO_API and fields:
            raise serializers.ValidationError(
                {"credential_fields": ["Set the integration first: this courier has none."]}
            )
        return attrs

    def validate_name(self, value):
        return duplicates.tidy(value)

    def validate_awb_pattern(self, value):
        try:
            re.compile(value)
        except re.error as exc:
            raise serializers.ValidationError(f"This is not a valid pattern: {exc}") from exc
        return value

    def validate_tracking_url(self, value):
        if value and (not value.startswith("https://") or "{awb}" not in value):
            raise serializers.ValidationError(
                "Give the courier's tracking page starting with https:// and with {awb} "
                "where the tracking number goes."
            )
        return value


def _refuse_same_name(name: str, exclude=None) -> None:
    clash = Carrier.objects.filter(name__iexact=name).exclude(pk=exclude).first()
    if clash:
        raise ValidationError({"name": [f'There is already a courier named "{clash.name}".']})


class CarrierAdminListView(OwnerView):
    """The central list of couriers, aggregators and transporters. Every
    customer picks from it; only platform admins add to it, because each one
    is a carrier MyERP can look up (tracking page, AWB check, PIN coverage and,
    later, its API). Never deleted, only disabled."""

    def get(self, request):
        _platform_admin(request)
        return Response(CarrierAdminSerializer(Carrier.objects.all(), many=True).data)

    def post(self, request):
        _platform_admin(request)
        serializer = CarrierAdminSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _refuse_same_name(serializer.validated_data["name"])
        with transaction.atomic():
            carrier = serializer.save()
        return Response(CarrierAdminSerializer(carrier).data, status=status.HTTP_201_CREATED)


class CarrierAdminDetailView(OwnerView):
    def patch(self, request, pk: int):
        _platform_admin(request)
        carrier = Carrier.objects.filter(pk=pk).first()
        if carrier is None:
            raise NotFound("No such courier.")
        serializer = CarrierAdminSerializer(carrier, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        if "name" in serializer.validated_data:
            _refuse_same_name(serializer.validated_data["name"], exclude=carrier.pk)
        with transaction.atomic():
            serializer.save()
        return Response(CarrierAdminSerializer(carrier).data)


class GstRateAdminSerializer(serializers.ModelSerializer):
    label = serializers.CharField(read_only=True)
    rate = serializers.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        model = GstRate
        fields = ["id", "rate", "label", "is_active"]

    def validate_rate(self, value):
        if not 0 <= value <= 100:
            raise serializers.ValidationError("A GST rate is between 0 and 100.")
        return value


def _refuse_same_rate(rate, exclude=None) -> None:
    clash = GstRate.objects.filter(rate=rate).exclude(pk=exclude).first()
    if clash:
        raise ValidationError({"rate": [f"{clash.label} is already in the list."]})


class GstRateAdminListView(OwnerView):
    """The central list of GST rates. Every customer picks from it; only
    platform admins add to it. Never deleted, only disabled."""

    def get(self, request):
        _platform_admin(request)
        return Response(GstRateAdminSerializer(GstRate.objects.all(), many=True).data)

    def post(self, request):
        _platform_admin(request)
        serializer = GstRateAdminSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _refuse_same_rate(serializer.validated_data["rate"])
        with transaction.atomic():
            row = serializer.save()
        return Response(GstRateAdminSerializer(row).data, status=status.HTTP_201_CREATED)


class GstRateAdminDetailView(OwnerView):
    """Only the Active tick changes: a rate's number is its identity."""

    def patch(self, request, pk: int):
        _platform_admin(request)
        row = GstRate.objects.filter(pk=pk).first()
        if row is None:
            raise NotFound("No such GST rate.")
        if "is_active" in request.data:
            row.is_active = bool(request.data["is_active"])
            row.save(update_fields=["is_active"])
        return Response(GstRateAdminSerializer(row).data)


class GstUnitAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = GstUnit
        fields = ["id", "code", "name", "is_active"]

    def validate_code(self, value):
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", value):
            raise serializers.ValidationError("A GST unit code is three letters, e.g. KGS.")
        return value

    def validate_name(self, value):
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError("Give the code's official name.")
        return value


class GstUnitAdminListView(OwnerView):
    """The central list of GST unit codes (Sidharth, 2026-11-23). Every
    customer's units pick their code from it; only platform admins add to it.
    Never deleted, only disabled."""

    def get(self, request):
        _platform_admin(request)
        return Response(GstUnitAdminSerializer(GstUnit.objects.all(), many=True).data)

    def post(self, request):
        _platform_admin(request)
        serializer = GstUnitAdminSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        code = serializer.validated_data["code"]
        if GstUnit.objects.filter(code=code).exists():
            raise ValidationError({"code": [f"{code} is already in the list."]})
        with transaction.atomic():
            row = serializer.save()
        return Response(GstUnitAdminSerializer(row).data, status=status.HTTP_201_CREATED)


class GstUnitAdminDetailView(OwnerView):
    """The name and the Active tick change; the code is the unit's identity."""

    def patch(self, request, pk: int):
        _platform_admin(request)
        row = GstUnit.objects.filter(pk=pk).first()
        if row is None:
            raise NotFound("No such GST unit.")
        data = {k: v for k, v in request.data.items() if k in ("name", "is_active")}
        serializer = GstUnitAdminSerializer(row, data=data, partial=True)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            serializer.save()
        return Response(GstUnitAdminSerializer(row).data)


class TdsSectionAdminSerializer(serializers.ModelSerializer):
    class Meta:
        model = TdsSection
        fields = [
            "id",
            "code",
            "name",
            "new_code",
            "payment_code",
            "payment_code_individual",
            "valid_from",
            "rate_other",
            "rate_individual",
            "rate_no_pan",
            "bill_limit",
            "year_limit",
            "above_limit_only",
            "for_goods",
            "late_interest",
            "is_active",
        ]
        validators = []  # the clash is refused in validate(), in words

    def validate_code(self, value):
        value = value.strip().upper().replace(" ", "")
        if not re.fullmatch(r"[0-9A-Z()]{2,12}", value):
            raise serializers.ValidationError(
                "Give the section as in the Act, e.g. 194C or 194J(b)."
            )
        # The letters in brackets are small, as in the Act: 194J(b), 194J(ba).
        return re.sub(r"\(([A-Z]+)\)", lambda m: f"({m.group(1).lower()})", value)

    def validate(self, data):
        for field in ("rate_other", "rate_individual", "rate_no_pan", "late_interest"):
            if field in data and not 0 <= data[field] <= 100:
                raise serializers.ValidationError({field: ["A rate is between 0 and 100."]})
        code = data.get("code", getattr(self.instance, "code", ""))
        day = data.get("valid_from", getattr(self.instance, "valid_from", None))
        clash = TdsSection.objects.filter(code=code, valid_from=day)
        if self.instance is not None:
            clash = clash.exclude(pk=self.instance.pk)
        if clash.exists():
            raise serializers.ValidationError(
                {"valid_from": [f"{code} already has a row from {day:%d-%m-%Y}."]}
            )
        return data


class TdsSectionAdminListView(OwnerView):
    """The central dated list of TDS sections. A change in the law is a new row
    from its date; rows are never deleted, only disabled."""

    def get(self, request):
        _platform_admin(request)
        return Response(TdsSectionAdminSerializer(TdsSection.objects.all(), many=True).data)

    def post(self, request):
        _platform_admin(request)
        serializer = TdsSectionAdminSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            row = serializer.save()
        return Response(TdsSectionAdminSerializer(row).data, status=status.HTTP_201_CREATED)


class TdsSectionAdminDetailView(OwnerView):
    def patch(self, request, pk: int):
        _platform_admin(request)
        row = TdsSection.objects.filter(pk=pk).first()
        if row is None:
            raise NotFound("No such TDS section.")
        serializer = TdsSectionAdminSerializer(row, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            serializer.save()
        return Response(TdsSectionAdminSerializer(row).data)


class CentralRequestAdminSerializer(serializers.ModelSerializer):
    customer = serializers.CharField(source="tenant.name", read_only=True)
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)

    class Meta:
        model = CentralRequest
        fields = [
            "id",
            "customer",
            "kind",
            "kind_label",
            "entry",
            "description",
            "note",
            "city",
            "state_code",
            "requested_by",
            "status",
            "created_at",
        ]
        read_only_fields = [f for f in fields if f != "status"]


class CentralRequestAdminListView(OwnerView):
    """Requests customers sent from a "Request Addition" screen."""

    def get(self, request):
        _platform_admin(request)
        rows = CentralRequest.objects.select_related("tenant")
        return Response(CentralRequestAdminSerializer(rows, many=True).data)


class CentralRequestAdminDetailView(OwnerView):
    """Only the status changes: Added once the entry is in the list, or Not needed."""

    def patch(self, request, pk: int):
        _platform_admin(request)
        row = CentralRequest.objects.select_related("tenant").filter(pk=pk).first()
        if row is None:
            raise NotFound("No such request.")
        serializer = CentralRequestAdminSerializer(row, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        new = serializer.validated_data.get("status", row.status)
        if new == CentralRequest.OPEN and (
            CentralRequest.objects.filter(
                tenant=row.tenant,
                kind=row.kind,
                status=CentralRequest.OPEN,
                entry__iexact=row.entry,
            )
            .exclude(pk=row.pk)
            .exists()
        ):
            raise ValidationError({"status": ["There is already an open request for this entry."]})
        with transaction.atomic():
            if new == CentralRequest.ADDED:
                central_requests.add_to_list(row)
            if new != row.status:
                serializer.save(seen=False)
        return Response(CentralRequestAdminSerializer(row).data)


class CarrierRequestSerializer(serializers.ModelSerializer):
    customer = serializers.CharField(source="tenant.name", read_only=True)

    class Meta:
        model = CarrierRequest
        fields = [
            "id",
            "customer",
            "name",
            "gstin",
            "note",
            "requested_by",
            "status",
            "created_at",
        ]
        read_only_fields = [f for f in fields if f != "status"]


class CarrierRequestListView(OwnerView):
    """Transporters that customers saved without a courier from the list, for
    the MyERP team to add to the central list (or set aside)."""

    def get(self, request):
        _platform_admin(request)
        rows = CarrierRequest.objects.select_related("tenant")
        return Response(CarrierRequestSerializer(rows, many=True).data)


class CarrierRequestDetailView(OwnerView):
    def patch(self, request, pk: int):
        _platform_admin(request)
        row = CarrierRequest.objects.select_related("tenant").filter(pk=pk).first()
        if row is None:
            raise NotFound("No such request.")
        serializer = CarrierRequestSerializer(row, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        new = serializer.validated_data.get("status", row.status)
        if new == CarrierRequest.OPEN and (
            CarrierRequest.objects.filter(
                tenant=row.tenant, status=CarrierRequest.OPEN, name__iexact=row.name
            )
            .exclude(pk=row.pk)
            .exists()
        ):
            raise ValidationError({"status": ["There is already an open request for this name."]})
        with transaction.atomic():
            serializer.save()
        return Response(CarrierRequestSerializer(row).data)


MAX_UPLOAD = 15 * 1024 * 1024


def _uploaded_text(request) -> str:
    upload = request.FILES.get("file")
    if upload is None:
        raise ValidationError({"file": ["Choose a file first."]})
    if upload.size > MAX_UPLOAD:
        raise ValidationError({"file": ["The file is too big (most is 15 MB)."]})
    try:
        return upload.read().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError({"file": ["Save the file as CSV (UTF-8) and try again."]}) from exc


def _rejected_sheet(headers: list[str], rows: list[list], name: str) -> HttpResponse:
    """The left-out rows as an Excel file, each with the reason, to correct and load again."""
    import io

    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "Left out"
    sheet.append(headers)
    for row in rows:
        sheet.append([str(c) for c in row])  # text, so codes keep their leading zeros
    out = io.BytesIO()
    book.save(out)
    response = HttpResponse(
        out.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response


class HsnImportView(OwnerView):
    """Load the central HSN / SAC list from a CSV or tab-separated file."""

    parser_classes = [MultiPartParser]

    def post(self, request):
        _platform_admin(request)
        upload = request.FILES.get("file")
        if upload is not None and upload.name.lower().endswith((".xlsx", ".xlsm")):
            if upload.size > MAX_UPLOAD:
                raise ValidationError({"file": ["The file is too big (most is 15 MB)."]})
            try:
                rows = hsn_import.parse_excel(upload.read())
            except Exception as exc:
                raise ValidationError({"file": ["That Excel file could not be read."]}) from exc
        else:
            text = _uploaded_text(request)
            rows = hsn_import.parse(text) if text.strip() else []
        if not rows:
            raise ValidationError({"file": ["No HSN rows found in the file."]})
        download = str(request.data.get("download", "0")) == "1"
        commit = str(request.data.get("commit", "1")) == "1" and not download
        try:
            with transaction.atomic():
                done = hsn_import.load(rows)
                if not commit:
                    transaction.set_rollback(True)  # only checking: show the result, save nothing
        except ValueError as exc:
            raise ValidationError({"file": [str(exc)]}) from exc
        rejected = done.pop("rejected")
        if download:
            return _rejected_sheet(
                ["HSN code", "Description", "Why it was left out"], rejected, "hsn-left-out.xlsx"
            )
        return Response({**done, "saved": commit})


class PinImportView(OwnerView):
    """Load PIN codes and one courier's coverage from its serviceability CSV."""

    parser_classes = [MultiPartParser]

    def post(self, request):
        _platform_admin(request)
        carrier = Carrier.objects.filter(pk=request.data.get("carrier") or 0).first()
        if carrier is None:
            raise ValidationError({"carrier": ["Pick the courier the file is from."]})
        rows = pin_import.parse(_uploaded_text(request))
        if not rows:
            raise ValidationError({"file": ["No PIN rows found in the file."]})
        download = str(request.data.get("download", "0")) == "1"
        commit = str(request.data.get("commit", "1")) == "1" and not download
        try:
            with transaction.atomic():
                done = pin_import.load(rows, carrier.name)
                if not commit:
                    transaction.set_rollback(True)  # only checking: show the result, save nothing
        except ValueError as exc:
            raise ValidationError({"file": [str(exc)]}) from exc
        rejected = done.pop("rejected")
        if download:
            return _rejected_sheet(
                ["Pin", "Facility City", "Facility State", "Why it was left out"],
                [[r["pin"], r["city"], r["state"], r["reason"]] for r in rejected],
                "pins-left-out.xlsx",
            )
        return Response({**done, "saved": commit, "courier": carrier.name})


class TenantSerializer(serializers.ModelSerializer):
    """A customer as the Owner Console shows and adds it (Sidharth, 2026-12-01:
    company details, contact, start date)."""

    status = serializers.CharField(source="get_status_display", read_only=True)
    created = serializers.SerializerMethodField()
    state_name = serializers.SerializerMethodField()

    class Meta:
        model = Tenant
        fields = [
            "slug",
            "name",
            "status",
            "created",
            "start_date",
            "migration_tools",
            "contact_name",
            "contact_email",
            "contact_mobile",
            "legal_name",
            "constitution",
            "gstin",
            "pan",
            "cin",
            "billing_email",
            "address",
            "pincode",
            "city",
            "state_code",
            "state_name",
        ]
        read_only_fields = ["status", "created", "state_name"]
        extra_kwargs = {
            f: {"required": True, "allow_blank": False}
            for f in [
                "contact_name",
                "contact_email",
                "contact_mobile",
                "legal_name",
                "constitution",
                "pan",
                "address",
                "pincode",
            ]
        } | {
            "start_date": {"required": True, "allow_null": False},
            # Checked by TenantCreateView itself, with its own words.
            "slug": {"read_only": True},
            "name": {"read_only": True},
            "migration_tools": {"read_only": True},
        }

    def get_created(self, tenant) -> str:
        return tenant.created_at.date().isoformat()

    def get_state_name(self, tenant) -> str:
        return india.STATES.get(tenant.state_code, "")

    def validate(self, attrs):
        tidy = {k: " ".join(str(v).split()) for k, v in attrs.items() if isinstance(v, str)}
        attrs.update(tidy)
        for key in ("gstin", "pan", "cin"):
            attrs[key] = attrs.get(key, "").upper()
        for key in ("contact_email", "billing_email"):
            attrs[key] = attrs.get(key, "").lower()
        errors = {}

        def check(field, test):
            try:
                test(attrs[field])
            except DjangoValidationError as exc:
                errors[field] = exc.messages

        check("contact_mobile", india.validate_phone)
        check("pan", india.validate_pan)
        if attrs.get("gstin"):
            check("gstin", india.validate_gstin)
            both_valid = "gstin" not in errors and "pan" not in errors
            if both_valid and attrs["gstin"][2:12] != attrs["pan"]:
                errors["pan"] = ["The PAN does not match the GSTIN (its 3rd to 12th characters)."]
        if attrs.get("cin"):
            kind = attrs.get("constitution")
            if kind == "llp":
                check("cin", india.validate_llpin)
            elif kind in ("private_limited", "public_limited", "opc"):
                check("cin", india.validate_cin)
            else:
                errors["cin"] = ["Only companies and LLPs have a CIN or LLPIN."]
        pin = attrs.get("pincode", "")
        if not re.fullmatch(r"[1-9][0-9]{5}", pin):
            errors["pincode"] = ["Give the 6-digit PIN code."]
        else:
            listed = PinCode.objects.select_related("state").filter(pin=pin).first()
            if listed and listed.city:
                attrs["city"] = listed.city
            if listed and listed.state:
                attrs["state_code"] = listed.state.code
        if attrs.get("gstin") and "gstin" not in errors:
            attrs["state_code"] = attrs["gstin"][:2]
        if not attrs.get("state_code"):
            errors["state_code"] = ["Pick the state."]
        elif attrs["state_code"] not in india.STATES:
            errors["state_code"] = ["Pick a state from the list."]
        if not attrs.get("city"):
            errors["city"] = ["Give the city."]
        if errors:
            raise ValidationError(errors)
        return attrs


class OwnerGstinLookupView(OwnerView):
    """GET central/gstin-lookup/?gstin=... : fills Add Customer from the GSTIN."""

    def get(self, request):
        _platform_admin(request)
        from core.gstin_lookup import look_up

        return Response(look_up(request.query_params.get("gstin", "").strip().upper()))


class TenantCreateView(OwnerView):
    """Create a customer: its record with company details, contact and start
    date, its own database, and its first Owner (the customer's super user).
    The software owner is never added as a user."""

    def post(self, request):
        _platform_admin(request)
        data = TenantSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        details = dict(data.validated_data)
        slug = str(request.data.get("slug", "")).strip().lower()
        name = " ".join(str(request.data.get("name", "")).split())
        email = str(request.data.get("owner_email", "")).strip().lower()
        owner_name = " ".join(str(request.data.get("owner_name", "")).split())
        if not name:
            raise ValidationError({"name": ["Give the customer's name."]})
        if not slug:
            raise ValidationError({"slug": ["Give the short name used in the web address."]})
        if not owner_name:
            raise ValidationError({"owner_name": ["Give the Owner's name."]})
        if "@" not in email:
            raise ValidationError({"owner_email": ["Give the Owner's sign-in email address."]})
        if Tenant.objects.filter(slug=slug).exists():
            raise ValidationError(
                {"slug": ["That short name is already used by another customer."]}
            )
        migration_tools = request.data.get("migration_tools", True)
        try:
            tenant = create_tenant(slug=slug, name=name)
        except DjangoValidationError as exc:
            raise ValidationError({"slug": exc.messages}) from exc
        try:
            for key, value in details.items():
                setattr(tenant, key, value)
            tenant.migration_tools = migration_tools is not False
            tenant.save()
            with use_tenant(tenant):
                user = User.objects.create_user(email=email, full_name=owner_name)
                user.roles.add(Role.objects.get(code="owner"))
            _event(request, tenant, "Customer added", f"Owner {email}")
        except Exception:
            drop_tenant_database(tenant)
            tenant.delete()
            raise
        return Response(
            {**TenantSerializer(tenant).data, "owner": email},
            status=status.HTTP_201_CREATED,
        )


def _event(request, tenant, action: str, note: str = "") -> None:
    TenantEvent.objects.create(tenant=tenant, by=request.user.email, action=action, note=note[:300])


class TenantDetailView(OwnerView):
    """GET a customer's page: its details, usage, companies, users, GST calls
    and Activity. PATCH its switches: {"migration_tools": true/false}, or
    {"status": "suspended" | "active", "reason": "..."} (a reason is needed to
    suspend). Suspended, nobody at the customer can sign in; the data stays."""

    def get(self, request, slug: str):
        _platform_admin(request)
        tenant = Tenant.objects.filter(slug=slug).first()
        if tenant is None:
            raise NotFound("No such customer.")
        return Response(
            {
                **TenantSerializer(tenant).data,
                "usage": usage.summary(tenant),
                **usage.detail(tenant),
                "documents": [_document(d) for d in tenant.documents.defer("data")],
                "document_kinds": [{"code": c, "name": n} for c, n in TenantDocument.KINDS],
                "events": [
                    {"at": e.at.isoformat(), "by": e.by, "action": e.action, "note": e.note}
                    for e in tenant.events.all()[:50]
                ],
            }
        )

    def patch(self, request, slug: str):
        _platform_admin(request)
        tenant = Tenant.objects.filter(slug=slug).first()
        if tenant is None:
            raise NotFound("No such customer.")
        if "migration_tools" in request.data:
            value = request.data["migration_tools"]
            if not isinstance(value, bool):
                raise ValidationError({"migration_tools": ["Say true or false."]})
            if value != tenant.migration_tools:
                tenant.migration_tools = value
                tenant.save(update_fields=["migration_tools"])
                _event(request, tenant, f"Migration Tools turned {'on' if value else 'off'}")
        if "status" in request.data:
            value = request.data["status"]
            reason = " ".join(str(request.data.get("reason", "")).split())
            if value not in (Tenant.Status.ACTIVE, Tenant.Status.SUSPENDED):
                raise ValidationError({"status": ["Say active or suspended."]})
            if value == Tenant.Status.SUSPENDED and not reason:
                raise ValidationError({"reason": ["Give the reason for suspending."]})
            if value != tenant.status:
                tenant.status = value
                tenant.save(update_fields=["status"])
                _event(
                    request,
                    tenant,
                    "Suspended" if value == Tenant.Status.SUSPENDED else "Reactivated",
                    reason,
                )
        return Response(
            {
                "slug": tenant.slug,
                "migration_tools": tenant.migration_tools,
                "status": tenant.get_status_display(),
            }
        )


class CustomerListView(OwnerView):
    """GET central/customers/: one page of 25 customers with their usage, and the
    totals over every customer. Column searches: name, slug, contact. Suspended
    customers only with ?inactive=1, and then last."""

    def get(self, request):
        _platform_admin(request)
        rows = Tenant.objects.all()
        params = request.query_params
        rows = paging.search(
            rows,
            params,
            {
                "name": ["name", "legal_name"],
                "slug": ["slug"],
                "contact": ["contact_name", "contact_email", "contact_mobile"],
            },
        )
        everyone = list(Tenant.objects.all())
        figures = {t.pk: usage.summary(t) for t in everyone}
        shown = [t for t in rows.order_by("name", "pk")]
        if params.get("inactive") != "1":
            shown = [t for t in shown if t.status == Tenant.Status.ACTIVE]
        shown.sort(key=lambda t: t.status != Tenant.Status.ACTIVE)
        count = len(shown)
        pages = max(1, -(-count // paging.PAGE_SIZE))
        try:
            page = min(max(1, int(params.get("page", 1))), pages)
        except ValueError:
            page = 1
        part = shown[(page - 1) * paging.PAGE_SIZE : page * paging.PAGE_SIZE]

        def total(key):
            return sum(f[key] for f in figures.values())

        return Response(
            {
                "count": count,
                "page": page,
                "pages": pages,
                "page_size": paging.PAGE_SIZE,
                "results": [{**TenantSerializer(t).data, "usage": figures[t.pk]} for t in part],
                "totals": {
                    "customers": len(everyone),
                    "active": sum(t.status == Tenant.Status.ACTIVE for t in everyone),
                    "users": total("active_users"),
                    "signed_in_this_month": total("signed_in_this_month"),
                    "entries_this_month": total("entries_this_month"),
                    "entries_last_month": total("entries_last_month"),
                    "database_bytes": total("database_bytes"),
                    "attachment_bytes": total("attachment_bytes"),
                    "gst_calls_this_month": total("gst_calls_this_month"),
                    "gst_calls_last_month": total("gst_calls_last_month"),
                },
            }
        )


def _document(d: TenantDocument) -> dict:
    return {
        "id": d.id,
        "kind": d.kind,
        "kind_name": d.get_kind_display(),
        "filename": d.filename,
        "size": d.size,
        "added_by": d.added_by,
        "added_at": d.added_at.isoformat(),
        "checked_by": d.checked_by,
        "checked_at": d.checked_at.isoformat() if d.checked_at else None,
    }


def _tenant(slug: str) -> Tenant:
    tenant = Tenant.objects.filter(slug=slug).first()
    if tenant is None:
        raise NotFound("No such customer.")
    return tenant


class TenantDocumentListView(OwnerView):
    """POST a customer's KYC document: multipart {kind, file}. PDF, images or
    Word, up to 10 MB, kept in the platform database (Sidharth, 2026-12-01)."""

    parser_classes = [MultiPartParser]

    def post(self, request, slug: str):
        _platform_admin(request)
        from core.attachments import ALLOWED

        tenant = _tenant(slug)
        kind = request.data.get("kind", "")
        if kind not in dict(TenantDocument.KINDS):
            raise ValidationError({"kind": ["Pick the document from the list."]})
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": ["Choose a file."]})
        name = os.path.basename(upload.name)[:200]
        if os.path.splitext(name)[1].lower() not in ALLOWED:
            raise ValidationError({"file": [f"{name}: add a PDF, image, Word or Excel file."]})
        if upload.size > TenantDocument.MAX_SIZE:
            raise ValidationError({"file": [f"{name} is over 10 MB."]})
        made = TenantDocument.objects.create(
            tenant=tenant,
            kind=kind,
            filename=name,
            content_type=upload.content_type or "",
            size=upload.size,
            data=upload.read(),
            added_by=request.user.email,
        )
        _event(request, tenant, "KYC document added", f"{made.get_kind_display()}: {name}")
        return Response(_document(made), status=status.HTTP_201_CREATED)


class TenantDocumentDetailView(OwnerView):
    """GET the file (PDFs and pictures open in the browser); PATCH {"checked":
    true/false}; DELETE takes a wrong file off. Each change goes in Activity."""

    def _doc(self, slug: str, pk: int) -> TenantDocument:
        doc = TenantDocument.objects.filter(tenant__slug=slug, pk=pk).first()
        if doc is None:
            raise NotFound("No such document.")
        return doc

    def get(self, request, slug: str, pk: int):
        _platform_admin(request)
        from core.attachments import INLINE

        doc = self._doc(slug, pk)
        ext = os.path.splitext(doc.filename)[1].lower()
        response = HttpResponse(
            bytes(doc.data), content_type=INLINE.get(ext, "application/octet-stream")
        )
        safe = doc.filename.replace('"', "").replace("\r", "").replace("\n", "")
        how = "inline" if ext in INLINE else "attachment"
        response["Content-Disposition"] = f'{how}; filename="{safe}"'
        response["X-Content-Type-Options"] = "nosniff"
        return response

    def patch(self, request, slug: str, pk: int):
        _platform_admin(request)
        doc = self._doc(slug, pk)
        value = request.data.get("checked")
        if not isinstance(value, bool):
            raise ValidationError({"checked": ["Say true or false."]})
        if value != bool(doc.checked_at):
            doc.checked_by = request.user.email if value else ""
            doc.checked_at = timezone.now() if value else None
            doc.save(update_fields=["checked_by", "checked_at"])
            what = "checked" if value else "marked to check again"
            _event(
                request,
                doc.tenant,
                f"KYC document {what}",
                f"{doc.get_kind_display()}: {doc.filename}",
            )
        return Response(_document(doc))

    def delete(self, request, slug: str, pk: int):
        _platform_admin(request)
        doc = self._doc(slug, pk)
        _event(
            request, doc.tenant, "KYC document removed", f"{doc.get_kind_display()}: {doc.filename}"
        )
        doc.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
