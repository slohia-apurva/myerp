"""The Numbering tab of a company: the group's master numbers (customer,
vendor, item) and the company's document series, one counter per fiscal year.

Master numbers are shared by every company. A document series has a prefix
(with `{YY}` for the short fiscal year, 2627, or `{FY}` for 2026-27) and a
width. Each kind of document has a Default series and may have more, each
with a rule (a branch, export, one customer or supplier, an item group); the
first rule that fits an entry at Submit gives its number. Once a series
has handed out a number its prefix and width are fixed; the last number can
only go up (to carry on from numbers used before MyERP).
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import models
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit import recorder
from core import data_reset, duplicates, exchange, numbering
from core.api import EDIT, VIEW, Signed, _check, _company
from core.companies import visible_companies
from core.locks import refuse_key_changes
from core.locks import register as register_in_use
from core.models import Branch, ItemGroup, NumberCounter, NumberFormat, NumberSeries, Party
from tenancy.context import tenant_atomic

MASTER_LABELS = {
    "customer": "Customer numbers",
    "vendor": "Supplier numbers",
    "item": "Item numbers",
    "bom": "BOM numbers",
}
EXAMPLE_YEAR = "2026-27"

register_in_use(
    "number_format",
    lambda fmt: "numbers already issued" if fmt.counters.filter(last__gt=0).exists() else "",
)


def _say(exc: ValueError, field: str = "prefix"):
    return ValidationError({field: [str(exc)]})


# --- Master numbers -------------------------------------------------------------


def _masters() -> list[dict]:
    out = []
    for key, label in MASTER_LABELS.items():
        series, _ = NumberSeries.objects.get_or_create(
            key=key, defaults={"prefix": numbering.DEFAULTS.get(key, "")}
        )
        out.append(
            {
                "key": key,
                "label": label,
                "prefix": series.prefix,
                "width": series.width,
                "last": series.last,
                "next": numbering.format_number(series, series.last + 1),
            }
        )
    return out


class MasterSeriesSerializer(serializers.Serializer):
    prefix = serializers.CharField(max_length=10, allow_blank=True, required=False)
    width = serializers.IntegerField(min_value=3, max_value=8, required=False)
    last = serializers.IntegerField(min_value=0, required=False)


class MasterSeriesView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def patch(self, request, key: str):
        _check(request, EDIT)
        if key not in MASTER_LABELS:
            raise NotFound("No such number series.")
        series = NumberSeries.objects.select_for_update().filter(key=key).first()
        if series is None:
            series = NumberSeries.objects.create(key=key, prefix=numbering.DEFAULTS.get(key, ""))
        serializer = MasterSeriesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if "last" in data and data["last"] < series.last:
            raise ValidationError(
                {"last": [f"Numbers up to {series.last} are already used; it can only go up."]}
            )
        for field in ("prefix", "width", "last"):
            if field in data:
                setattr(series, field, data[field])
        series.save()
        return Response(_masters())


# --- Document series ---------------------------------------------------------------


class FormatSerializer(serializers.ModelSerializer):
    doc_type = serializers.ChoiceField(choices=numbering.DOC_CHOICES)
    rule = serializers.ChoiceField(choices=NumberFormat.RULES, required=False, allow_blank=True)
    name = serializers.CharField(max_length=60, required=False, allow_blank=True)
    branch = serializers.PrimaryKeyRelatedField(
        queryset=Branch.objects.all(), allow_null=True, required=False
    )
    party = serializers.PrimaryKeyRelatedField(
        queryset=Party.objects.all(), allow_null=True, required=False
    )
    item_group = serializers.PrimaryKeyRelatedField(
        queryset=ItemGroup.objects.all(), allow_null=True, required=False
    )
    prefix = serializers.CharField(max_length=20)
    example = serializers.SerializerMethodField()

    class Meta:
        model = NumberFormat
        fields = [
            "id",
            "doc_type",
            "name",
            "rule",
            "branch",
            "party",
            "item_group",
            "position",
            "is_active",
            "prefix",
            "width",
            "example",
        ]
        read_only_fields = ["position"]

    def get_example(self, fmt) -> str:
        return numbering.render(fmt.prefix, EXAMPLE_YEAR, fmt.width, 1)


def _rule_parts(company, rule: str, data: dict, fmt: NumberFormat) -> dict:
    """The branch, party or item group a rule needs, and only that one."""
    parts = {"branch": None, "party": None, "item_group": None}
    need = {
        NumberFormat.BRANCH: ("branch", "Pick the branch this series is for."),
        NumberFormat.PARTY: ("party", "Pick the customer or supplier this series is for."),
        NumberFormat.ITEM_GROUP: ("item_group", "Pick the item group this series is for."),
    }.get(rule)
    if need:
        field, say = need
        value = data[field] if field in data else getattr(fmt, field)
        if value is None:
            raise ValidationError({field: [say]})
        if field == "branch" and value.company_id != company.pk:
            raise ValidationError({"branch": ["Pick a branch of this company."]})
        parts[field] = value
    return parts


def save_format(company, fmt: NumberFormat | None, data: dict, match: bool = True) -> NumberFormat:
    """Add a series with a rule, or change a series (the screen and imports
    both save here). The Default series of each kind of document is made by
    numbering.ensure_formats and keeps its rule; it cannot be disabled."""
    numbering.ensure_formats(company)
    new = fmt is None or fmt.pk is None
    fmt = fmt or NumberFormat(company=company)
    doc_type = data.get("doc_type", fmt.doc_type)
    # Files made before rules came in name a branch and no rule.
    rule = data.get("rule")
    if rule is None:
        rule = NumberFormat.BRANCH if new and data.get("branch") else fmt.rule
    name = duplicates.tidy(data.get("name", fmt.name) or "")
    if new and match:
        same = NumberFormat.objects.filter(company=company, doc_type=doc_type)
        existing = (
            same.filter(rule=NumberFormat.DEFAULT).first()
            if rule == NumberFormat.DEFAULT
            else (
                same.filter(rule=rule, branch=data.get("branch")).first()
                if rule == NumberFormat.BRANCH
                else None
            )
            or (same.filter(name__iexact=name).first() if name else None)
        )
        if existing:
            # A file may list a series that is here already: change that one.
            fmt, new = existing, False
    if not new and doc_type != fmt.doc_type:
        raise ValidationError({"doc_type": ["The kind of document of a series cannot change."]})
    if not new and (fmt.rule == NumberFormat.DEFAULT) != (rule == NumberFormat.DEFAULT):
        raise ValidationError(
            {"rule": ["The Default series stays the Default; add another series for a rule."]}
        )
    parts = _rule_parts(company, rule, data, fmt)
    if rule == NumberFormat.DEFAULT:
        name = "Default"
    elif not name and parts["branch"] is not None:
        name = parts["branch"].name[:60]
    if not name:
        raise ValidationError({"name": ["Give the series a name, such as Export."]})
    named = (
        NumberFormat.objects.filter(company=company, doc_type=doc_type, name__iexact=name)
        .exclude(pk=fmt.pk)
        .first()
    )
    if named:
        raise ValidationError(
            {
                "name": [
                    f"{numbering.DOC_TYPES[doc_type][0]} already has a series named {named.name}."
                ]
            }
        )
    if rule == NumberFormat.BRANCH:
        twin = (
            NumberFormat.objects.filter(
                company=company, doc_type=doc_type, rule=rule, branch=parts["branch"]
            )
            .exclude(pk=fmt.pk)
            .first()
        )
        if twin:
            raise ValidationError(
                {"branch": [f"{parts['branch'].name} already has its series {twin.name}."]}
            )
    prefix = duplicates.tidy(data.get("prefix", fmt.prefix)).replace(" ", "")
    width = data.get("width", fmt.width)
    try:
        numbering.check_format(doc_type, prefix, width)
    except ValueError as exc:
        raise _say(exc) from exc
    clash = (
        NumberFormat.objects.filter(company=company, prefix__iexact=prefix)
        .exclude(pk=fmt.pk)
        .first()
    )
    if clash:
        raise ValidationError(
            {"prefix": [f"{clash.prefix} is already the series of {_name(clash)}; use another."]}
        )
    is_active = data.get("is_active", fmt.is_active if not new else True)
    if rule == NumberFormat.DEFAULT and not is_active:
        raise ValidationError({"is_active": ["The Default series cannot be disabled."]})
    if not new:
        refuse_key_changes(
            "number_format", fmt, {"prefix": prefix, "width": width, "rule": rule, **parts}
        )
    if new:
        top = (
            NumberFormat.objects.filter(company=company, doc_type=doc_type)
            .order_by("-position")
            .values_list("position", flat=True)
            .first()
        )
        fmt.position = (top or 0) + 1
    fmt.doc_type, fmt.rule, fmt.name = doc_type, rule, name
    fmt.branch, fmt.party, fmt.item_group = parts["branch"], parts["party"], parts["item_group"]
    fmt.prefix, fmt.width, fmt.is_active = prefix, width, is_active
    try:
        fmt.full_clean(validate_constraints=False)
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict) from exc
    fmt.save()
    return fmt


def _name(fmt: NumberFormat) -> str:
    label = numbering.DOC_TYPES[fmt.doc_type][0]
    return label if fmt.rule == NumberFormat.DEFAULT else f"{label} ({fmt.name})"


def _formats(company):
    numbering.ensure_formats(company)
    return (
        NumberFormat.objects.filter(company=company)
        .select_related("branch", "party", "item_group")
        .prefetch_related("counters")
        .order_by(
            "doc_type", models.Case(models.When(rule="", then=1), default=0), "position", "id"
        )
    )


def _years(company):
    return list(company.fiscal_years.order_by("-start_date"))


def rule_text(fmt: NumberFormat) -> str:
    """What the screen shows under "Applies When"."""
    if fmt.rule == NumberFormat.BRANCH:
        return f"Branch is {fmt.branch.name}"
    if fmt.rule == NumberFormat.EXPORT:
        return "Export sale or purchase (party outside India)"
    if fmt.rule == NumberFormat.PARTY:
        return f"Customer or supplier is {fmt.party.name}"
    if fmt.rule == NumberFormat.ITEM_GROUP:
        return f'Every line\'s item is in item group "{fmt.item_group.name}"'
    return "Everything else"


def format_row(fmt: NumberFormat, years) -> dict:
    last = {c.year_id: c.last for c in fmt.counters.all()}
    label = numbering.DOC_TYPES[fmt.doc_type][0]
    return {
        **FormatSerializer(fmt).data,
        "doc_label": label,
        "applies_when": rule_text(fmt),
        "branch_name": fmt.branch.name if fmt.branch_id else "",
        "party_name": fmt.party.name if fmt.party_id else "",
        "item_group_name": fmt.item_group.name if fmt.item_group_id else "",
        "next": numbering.render(fmt.prefix, years[0].name, fmt.width, last.get(years[0].pk, 0) + 1)
        if years
        else "",
        "in_use": any(v for v in last.values()),
        "years": [{"year": y.pk, "name": y.name, "last": last.get(y.pk, 0)} for y in years],
    }


def overview(company) -> dict:
    years = _years(company)
    return {
        "masters": _masters(),
        "formats": [format_row(f, years) for f in _formats(company)],
        "doc_types": [{"value": c, "label": label} for c, label in numbering.DOC_CHOICES],
        "rules": [{"value": v, "label": label} for v, label in NumberFormat.RULES if v],
    }


exchange.register(
    exchange.Master(
        key="number-formats",
        label="Document series",
        noun="document series",
        serializer=FormatSerializer,
        queryset=lambda ctx: _formats(ctx.company),
        save=lambda ctx, fmt, data: save_format(ctx.company, fmt, data),
        per_company=True,
        exclude=("example", "position"),
        labels={
            "doc_type": "Document",
            "name": "Series Name",
            "rule": "Applies When",
            "branch": "Branch",
            "party": "Customer or Supplier",
            "item_group": "Item Group",
            "width": "Digits",
        },
        hints={
            "prefix": "Letters, digits, / . _ - and {YY} for the fiscal year (2627) or {FY} "
            "(2026-27), for example AO/SI/{YY}/",
            "rule": "Empty for the Default series; else branch, export, party or item_group",
            "branch": "Only for the rule branch",
        },
    )
)


class NumberingView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(overview(_company(request, pk)))


class FormatListView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, EDIT)
        company = _company(request, pk)
        serializer = FormatSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        if not data.get("rule") and data.get("branch") is None:
            raise ValidationError({"rule": ["Pick when this series applies."]})
        fmt = save_format(company, None, data, match=False)
        recorder.touch(fmt)
        return Response(format_row(fmt, _years(company)), status=status.HTTP_201_CREATED)


def _own(request, pk: int) -> NumberFormat:
    fmt = (
        NumberFormat.objects.select_for_update(of=("self",))
        .select_related("company", "branch")
        .filter(pk=pk)
        .first()
    )
    if fmt is None or not visible_companies(request.user).filter(pk=fmt.company_id):
        raise NotFound("No such document series.")
    return fmt


class FormatDetailView(APIView):
    permission_classes = [Signed]

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, EDIT)
        fmt = _own(request, pk)
        serializer = FormatSerializer(fmt, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        save_format(fmt.company, fmt, dict(serializer.validated_data))
        return Response(format_row(fmt, _years(fmt.company)))


class MoveView(APIView):
    """POST {direction: up|down}: try this series' rule before or after its
    neighbour's. The Default always comes last."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, EDIT)
        fmt = _own(request, pk)
        if fmt.rule == NumberFormat.DEFAULT:
            raise ValidationError({"detail": "The Default series always comes last."})
        up = request.data.get("direction") == "up"
        ruled = list(
            NumberFormat.objects.select_for_update()
            .filter(company=fmt.company, doc_type=fmt.doc_type)
            .exclude(rule=NumberFormat.DEFAULT)
            .order_by("position", "id")
        )
        at = next(k for k, f in enumerate(ruled) if f.pk == fmt.pk)
        to = at - 1 if up else at + 1
        if 0 <= to < len(ruled):
            ruled[at], ruled[to] = ruled[to], ruled[at]
            for k, f in enumerate(ruled, start=1):
                if f.position != k:
                    f.position = k
                    f.save(update_fields=["position"])
        return Response(overview(fmt.company))


class CounterView(APIView):
    """PATCH {last}: set the last number used in one fiscal year, to carry on
    from numbers used before MyERP. It can only go up."""

    permission_classes = [Signed]

    @tenant_atomic()
    def patch(self, request, pk: int, year: int):
        _check(request, EDIT)
        fmt = _own(request, pk)
        fiscal_year = fmt.company.fiscal_years.filter(pk=year).first()
        if fiscal_year is None:
            raise NotFound("No such fiscal year.")
        last = request.data.get("last")
        if not isinstance(last, int) or isinstance(last, bool) or last < 0:
            raise ValidationError({"last": ["Give the last number used, as a whole number."]})
        NumberCounter.objects.get_or_create(format=fmt, year=fiscal_year)
        counter = NumberCounter.objects.select_for_update().get(format=fmt, year=fiscal_year)
        if last < counter.last:
            raise ValidationError(
                {"last": [f"Numbers up to {counter.last} are already used; it can only go up."]}
            )
        fmt.save()  # opens the series' Activity entry before the change
        counter.last = last
        counter.save()
        recorder.touch(fmt)
        return Response(format_row(fmt, _years(fmt.company)))


def _counters(scope):
    qs = NumberCounter.objects.filter(last__gt=0)
    return qs.filter(format__company=scope) if scope else qs


# "Entries only" in the data reset starts every series again from 0001.
data_reset.register_entries(
    "Document numbers used",
    lambda scope: _counters(scope).count(),
    lambda scope: _counters(scope).update(last=0),
)
