"""Masters > Quality Check Lists and Admin > Quality Settings: the screens'
API and the lists' import and export (see core/quality.py)."""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import Role
from audit import recorder
from core import duplicates, exchange
from core.api import VIEW, Signed, _check
from core.companies import visible_companies
from core.locks import refuse_key_changes
from core.models import QualityCheck, QualityCheckList
from core.quality import _owner, choice_list
from tenancy.context import tenant_atomic


class QualityCheckSerializer(serializers.ModelSerializer):
    class Meta:
        model = QualityCheck
        fields = [
            "name",
            "kind",
            "description",
            "min_value",
            "max_value",
            "unit",
            "choices",
            "each_package",
            "must_pass",
            "photo",
        ]


class QualityCheckListSerializer(serializers.ModelSerializer):
    checks = QualityCheckSerializer(many=True)
    checked_by_role = serializers.PrimaryKeyRelatedField(
        queryset=Role.objects.all(), allow_null=True, required=False
    )
    checked_by_role_name = serializers.CharField(
        source="checked_by_role.name", read_only=True, default=None
    )
    item_count = serializers.IntegerField(read_only=True, default=0)
    group_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = QualityCheckList
        fields = [
            "id",
            "name",
            "sample_rule",
            "sample_value",
            "checked_by_role",
            "checked_by_role_name",
            "notes",
            "is_active",
            "checks",
            "item_count",
            "group_count",
        ]


def _check_checks(checks: list[dict]) -> None:
    if not checks:
        raise ValidationError({"checks": ["Add at least one check."]})
    seen: set[str] = set()
    for n, c in enumerate(checks, start=1):
        name = duplicates.tidy(c.get("name") or "")
        c["name"] = name
        where = f"Check {n} ({name})" if name else f"Check {n}"
        if not name:
            raise ValidationError({"checks": [f"{where}: give the check a name."]})
        if name.lower() in seen:
            raise ValidationError({"checks": [f'Two checks are called "{name}".']})
        seen.add(name.lower())
        kind = c.get("kind") or QualityCheck.PASS_FAIL
        low, high = c.get("min_value"), c.get("max_value")
        if kind == QualityCheck.READING:
            if low is None and high is None:
                raise ValidationError(
                    {"checks": [f"{where}: a reading needs a Min, a Max or both."]}
                )
            if low is not None and high is not None and low > high:
                raise ValidationError({"checks": [f"{where}: Min is more than Max."]})
        else:
            c["min_value"] = c["max_value"] = None
            c["unit"] = ""
        if kind == QualityCheck.CHOICE:
            answers = choice_list(c.get("choices", ""))
            if len(answers) < 2:
                raise ValidationError(
                    {
                        "checks": [
                            f"{where}: give at least two answers, separated by commas "
                            "(the first one passes)."
                        ]
                    }
                )
            c["choices"] = ", ".join(answers)
        else:
            c["choices"] = ""
        if kind == QualityCheck.DOCUMENT:
            c["each_package"] = False


def save_check_list(check_list: QualityCheckList, data: dict) -> QualityCheckList:
    """Add or change a list, the screen's and the import's way. Owner only."""
    if not _owner(recorder.acting_user()):
        raise PermissionDenied("Only an Owner can add or change quality check lists.")
    checks = data.pop("checks", None)
    if "name" in data:
        data["name"] = duplicates.tidy(data["name"])
        duplicates.check_name(
            QualityCheckList.objects.all(),
            data["name"],
            exclude=check_list.pk,
            kind="quality_check_list",
            message='There is already a quality check list named "{name}".',
        )
    refuse_key_changes("quality_check_list", check_list, data)
    for field in ("name", "sample_rule", "sample_value", "checked_by_role", "notes", "is_active"):
        if field in data:
            setattr(check_list, field, data[field])
    rule, value = check_list.sample_rule, check_list.sample_value
    if rule == QualityCheckList.FIXED:
        if value is None or value < 1 or value != value.to_integral_value():
            raise ValidationError(
                {"sample_value": ["Give the number of packages to open, a whole number."]}
            )
    elif rule == QualityCheckList.PERCENT:
        if value is None or not (0 < value <= 100):
            raise ValidationError({"sample_value": ["Give the share to open, from 1 to 100%."]})
    else:
        check_list.sample_value = None
    role = data.get("checked_by_role")
    if role is not None and not role.is_active and role.pk != check_list.checked_by_role_id:
        raise ValidationError({"checked_by_role": [f"{role.name} is disabled."]})
    if checks is not None:
        _check_checks(checks)
    elif not check_list.pk:
        raise ValidationError({"checks": ["Add at least one check."]})
    try:
        check_list.full_clean(validate_constraints=False)
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict) from exc
    check_list.save()
    if checks is not None:
        check_list.checks.all().delete()
        for c in checks:
            QualityCheck.objects.create(check_list=check_list, **c)
        recorder.touch(check_list)
    return check_list


def _lists():
    return (
        QualityCheckList.objects.select_related("checked_by_role")
        .prefetch_related("checks")
        .annotate(
            item_count=Count("items", distinct=True), group_count=Count("groups", distinct=True)
        )
        .order_by("name")
    )


exchange.register(
    exchange.Master(
        key="quality-check-lists",
        label="Quality check lists",
        noun="quality check list",
        serializer=QualityCheckListSerializer,
        queryset=lambda ctx: _lists(),
        save=lambda ctx, cl, data: save_check_list(cl or QualityCheckList(), data),
        exclude=("item_count", "group_count"),
        labels={
            "sample_rule": "Packages to open",
            "sample_value": "Number or % to open",
            "checked_by_role": "Checked by (role)",
            "checks": "Checks",
            "checks.name": "Check",
            "checks.kind": "How checked",
            "checks.min_value": "Min",
            "checks.max_value": "Max",
            "checks.choices": "Answers",
            "checks.each_package": "Each package",
            "checks.must_pass": "Must pass",
        },
        hints={
            "sample_value": "Only for a fixed number or a share (%)",
            "checks.choices": "For a Choice: answers separated by commas; the first one passes",
            "checks.min_value": "For a Reading: the lowest that passes",
            "checks.max_value": "For a Reading: the highest that passes",
        },
    )
)


class CheckListListView(APIView):
    """GET every list (pickers and the masters screen); POST adds one (Owner)."""

    permission_classes = [Signed]

    def get(self, request):
        _check(request, VIEW)
        return Response(QualityCheckListSerializer(_lists(), many=True).data)

    @tenant_atomic()
    def post(self, request):
        _check(request, VIEW)
        serializer = QualityCheckListSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        check_list = QualityCheckList()
        save_check_list(check_list, dict(serializer.validated_data))
        return Response(
            QualityCheckListSerializer(_lists().get(pk=check_list.pk)).data,
            status=status.HTTP_201_CREATED,
        )


class CheckListDetailView(APIView):
    """Edit only (Owner): lists are never deleted, only disabled."""

    permission_classes = [Signed]

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, VIEW)
        check_list = QualityCheckList.objects.select_for_update().filter(pk=pk).first()
        if check_list is None:
            raise NotFound("No such quality check list.")
        serializer = QualityCheckListSerializer(check_list, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        save_check_list(check_list, dict(serializer.validated_data))
        return Response(QualityCheckListSerializer(_lists().get(pk=check_list.pk)).data)


class QualitySettingsView(APIView):
    """Admin > Quality Settings: each company's "Receipt Checks" list.
    GET {companies: [{id, name, receipt_check_list, receipt_check_list_name}]};
    PUT {company, receipt_check_list} (Owner only)."""

    permission_classes = [Signed]

    def _out(self, request) -> dict:
        rows = visible_companies(request.user).select_related("receipt_check_list").order_by("name")
        return {
            "companies": [
                {
                    "id": c.pk,
                    "name": c.name,
                    "receipt_check_list": c.receipt_check_list_id,
                    "receipt_check_list_name": (
                        c.receipt_check_list.name if c.receipt_check_list_id else ""
                    ),
                }
                for c in rows
            ]
        }

    def get(self, request):
        _check(request, VIEW)
        return Response(self._out(request))

    @tenant_atomic()
    def put(self, request):
        if not request.user.is_owner:
            raise PermissionDenied("Only an Owner can change Quality Settings.")
        company = visible_companies(request.user).filter(pk=request.data.get("company")).first()
        if company is None:
            raise ValidationError({"company": ["No such company."]})
        pk = request.data.get("receipt_check_list")
        check_list = None
        if pk:
            check_list = QualityCheckList.objects.filter(pk=pk).first()
            if check_list is None:
                raise ValidationError({"receipt_check_list": ["No such quality check list."]})
            if not check_list.is_active and check_list.pk != company.receipt_check_list_id:
                raise ValidationError({"receipt_check_list": [f"{check_list.name} is disabled."]})
        company.receipt_check_list = check_list
        company.save(update_fields=["receipt_check_list"])
        return Response(self._out(request))
