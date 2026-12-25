"""Origins and Certifications (Sidharth, 2026-12-24): two plain name lists,
shared by every company in the group, that sort items for reports. An item
picks one origin on its General section and ticks any of the certifications
in its "Certifications" section. Both work like Brands: names unique without
capitals or extra spaces, never deleted, only made inactive."""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import duplicates, exchange
from core.api import EDIT, VIEW, Signed, _check
from core.locks import refuse_key_changes
from core.models import Certification, CertificationBody, Origin
from tenancy.context import tenant_atomic


class _NameList:
    """The serializer, save function, Excel registration and two API views of one list."""

    def __init__(
        self,
        model,
        kind: str,
        key: str,
        label: str,
        noun: str,
        *,
        count: str = "items",
        extra: tuple[str, ...] = (),
    ):
        # `count`: the records using one, shown as item_count (items, or the
        # certificates of a certification body); `extra`: more fields to edit.
        self.model, self.kind, self.noun = model, kind, noun
        self.count, self.extra = count, extra

        class Serializer(serializers.ModelSerializer):
            item_count = serializers.IntegerField(read_only=True, default=0)

            class Meta:
                fields = ["id", "name", "notes", *extra, "is_active", "item_count"]

        Serializer.Meta.model = model
        Serializer.__name__ = f"{model.__name__}Serializer"
        self.serializer = Serializer

        exchange.register(
            exchange.Master(
                key=key,
                label=label,
                noun=noun,
                serializer=Serializer,
                queryset=lambda ctx: model.objects.order_by("name"),
                save=lambda ctx, record, data: self.save(record or model(), data),
                exclude=("item_count",),
            )
        )
        names = self

        class ListView(APIView):
            permission_classes = [Signed]

            def get(self, request):
                _check(request, VIEW)
                return Response(Serializer(names.rows(), many=True).data)

            @tenant_atomic()
            def post(self, request):
                _check(request, EDIT)
                serializer = Serializer(data=request.data)
                serializer.is_valid(raise_exception=True)
                record = names.save(model(), dict(serializer.validated_data))
                return Response(
                    Serializer(names.rows().get(pk=record.pk)).data,
                    status=status.HTTP_201_CREATED,
                )

        class DetailView(APIView):
            """Edit only: never deleted, only made inactive."""

            permission_classes = [Signed]

            @tenant_atomic()
            def patch(self, request, pk: int):
                _check(request, EDIT)
                record = model.objects.select_for_update().filter(pk=pk).first()
                if record is None:
                    raise NotFound(f"No such {noun}.")
                serializer = Serializer(record, data=request.data, partial=True)
                serializer.is_valid(raise_exception=True)
                names.save(record, dict(serializer.validated_data))
                return Response(Serializer(names.rows().get(pk=record.pk)).data)

        self.list_view, self.detail_view = ListView, DetailView

    def rows(self):
        return self.model.objects.annotate(item_count=Count(self.count)).order_by("name")

    def save(self, record, data: dict):
        if "name" in data:
            data["name"] = duplicates.tidy(data["name"])
            duplicates.check_name(
                self.model.objects.all(),
                data["name"],
                exclude=record.pk,
                kind=self.kind,
                message=f'There is already {_a(self.noun)} named "{{name}}".',
            )
        refuse_key_changes(self.kind, record, data)
        for field in ("name", "notes", *self.extra, "is_active"):
            if field in data:
                setattr(record, field, data[field])
        try:
            record.full_clean(validate_constraints=False)
        except DjangoValidationError as exc:
            raise ValidationError(exc.message_dict) from exc
        record.save()
        return record


# Teas have an origin; every other item reads "Not Applicable" (Sidharth, 2026-12-24).
NOT_APPLICABLE = "Not Applicable"


def not_applicable() -> Origin:
    """The "Not Applicable" origin, given to an item saved without one."""
    found = Origin.objects.filter(name__iexact=NOT_APPLICABLE).first()
    return found or Origin.objects.create(name=NOT_APPLICABLE)


def _a(noun: str) -> str:
    return f"an {noun}" if noun[:1] in "aeiou" else f"a {noun}"


origins = _NameList(Origin, "origin", "origins", "Origins", "origin")
certifications = _NameList(
    Certification,
    "certification",
    "certifications",
    "Certifications",
    "certification",
    extra=("needs_tc",),
)
# Who issues Transaction Certificates (buying/certificates.py); one supplier may use several.
certification_bodies = _NameList(
    CertificationBody,
    "certification_body",
    "certification-bodies",
    "Certification Bodies",
    "certification body",
    count="transaction_certificates",
)
