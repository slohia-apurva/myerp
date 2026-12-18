"""Masters > ImExp > Export Declarations (Sidharth, 2026-12-17, previews
mockups/export-docs/8-9): the screen's API and the list's import and export.
The declarations print from an export invoice (selling/declarations.py)."""

import re

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import duplicates, exchange
from core.api import EDIT, VIEW, Signed, _check
from core.locks import refuse_key_changes
from core.models import ExportDeclaration
from tenancy.context import tenant_atomic

# The blanks a declaration may use, filled from the invoice when it prints.
BLANKS = {
    "exporter": "Our company's name",
    "exporter_address": "Our registered address",
    "iec": "Our IEC",
    "gstin": "Our GSTIN",
    "factory_address": "The address the goods left from",
    "invoice_no": "The invoice number",
    "invoice_date": "The invoice date",
    "consignee": "The consignee's name",
    "buyer": "The buyer's name",
    "buyer_order": "The buyer's order number and date",
    "country_of_destination": "Country of final destination",
    "port_of_loading": "Port of loading",
    "port_of_discharge": "Port of discharge",
    "vessel": "Vessel and voyage",
    "container": "Container number and size",
    "seal": "Seal number",
    "shipping_bill": "Shipping bill number and date",
    "packages": "Number and kind of packages",
    "net_weight": "Net weight",
    "gross_weight": "Gross weight",
    "licences": "Advance authorisations and EPCG licences on the invoice",
    "date": "The date it prints (the invoice date)",
    "items_table": "The items table, where it should stand",
}
_BLANK = re.compile(r"\{([a-z_]+)\}")


class ExportDeclarationSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExportDeclaration
        fields = [
            "id",
            "name",
            "addressed_to",
            "print_with",
            "countries",
            "text",
            "items_table",
            "signed_by",
            "copies",
            "is_active",
        ]


def save_declaration(d: ExportDeclaration, data: dict) -> ExportDeclaration:
    """Add or change one, the screen's and the import's way."""
    if "name" in data:
        data["name"] = duplicates.tidy(data["name"])
        duplicates.check_name(
            ExportDeclaration.objects.all(),
            data["name"],
            exclude=d.pk,
            kind="export_declaration",
            message='There is already an export declaration named "{name}".',
        )
    refuse_key_changes("export_declaration", d, data)
    for field in ExportDeclarationSerializer.Meta.fields[1:]:
        if field in data:
            setattr(d, field, data[field])
    d.text = (d.text or "").strip()
    unknown = sorted({b for b in _BLANK.findall(d.text) if b not in BLANKS})
    if unknown:
        raise ValidationError(
            {
                "text": [
                    "Unknown "
                    + ("blanks: " if len(unknown) > 1 else "blank: ")
                    + ", ".join(f"{{{b}}}" for b in unknown)
                    + ". Use one of the blanks listed under the text."
                ]
            }
        )
    d.countries = "\n".join(x.strip() for x in re.split(r"[\n,]", d.countries or "") if x.strip())
    if d.print_with == ExportDeclaration.COUNTRIES and not d.countries:
        raise ValidationError({"countries": ["Name the countries it prints for."]})
    if d.print_with != ExportDeclaration.COUNTRIES:
        d.countries = ""
    if not 1 <= (d.copies or 0) <= 10:
        raise ValidationError({"copies": ["Give 1 to 10 copies."]})
    try:
        d.full_clean(validate_constraints=False)
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict) from exc
    d.save()
    return d


exchange.register(
    exchange.Master(
        key="export-declarations",
        label="Export declarations",
        noun="export declaration",
        serializer=ExportDeclarationSerializer,
        queryset=lambda ctx: ExportDeclaration.objects.order_by("name"),
        save=lambda ctx, d, data: save_declaration(d or ExportDeclaration(), data),
        hints={
            "countries": 'Only for "For chosen countries": country names, one per line',
            "text": "Blanks such as {invoice_no} fill in from the invoice",
        },
    )
)


class DeclarationListView(APIView):
    """GET every declaration and the blanks; POST adds one."""

    permission_classes = [Signed]

    def get(self, request):
        _check(request, VIEW)
        rows = ExportDeclaration.objects.order_by("name")
        return Response(
            {
                "declarations": ExportDeclarationSerializer(rows, many=True).data,
                "blanks": [{"name": k, "means": v} for k, v in BLANKS.items()],
            }
        )

    @tenant_atomic()
    def post(self, request):
        _check(request, EDIT)
        serializer = ExportDeclarationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = save_declaration(ExportDeclaration(), dict(serializer.validated_data))
        return Response(ExportDeclarationSerializer(d).data, status=status.HTTP_201_CREATED)


class DeclarationDetailView(APIView):
    """Edit only: declarations are never deleted, only disabled."""

    permission_classes = [Signed]

    @tenant_atomic()
    def patch(self, request, pk: int):
        _check(request, EDIT)
        d = ExportDeclaration.objects.select_for_update().filter(pk=pk).first()
        if d is None:
            raise NotFound("No such export declaration.")
        serializer = ExportDeclarationSerializer(d, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        save_declaration(d, dict(serializer.validated_data))
        return Response(ExportDeclarationSerializer(d).data)
