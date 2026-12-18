"""Export Declarations printed from an export invoice (Sidharth, 2026-12-17,
previews mockups/export-docs/8-9): "Print ▾ › Declarations" prints every active
declaration that applies, one per page on our letterhead (copies as set), with
its blanks filled from the invoice and, where asked, the items table.

A declaration applies when the customer's Export box ticks it, or by its own
"Print With": every export invoice, when the goods were factory stuffed, when a
line is under an advance licence or EPCG, or for the countries named. The
wording is the user's own (core/export_declarations.py)."""

from __future__ import annotations

import re

from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from core import print_sizes as S
from core.api import Signed
from core.export_declarations import _BLANK
from core.models import ExportDeclaration
from selling.export_packing import _document, _grid_style
from selling.invoice_pallets import _pdf


def _lines_under_licence(inv) -> bool:
    for sl in inv.lines.select_related("note_line__order_line"):
        ol = sl.note_line.order_line
        if ol.epcg_licence_id or ol.licence_parts.exists():
            return True
    return False


def applying(inv) -> list[ExportDeclaration]:
    """The active declarations this invoice prints, by name."""
    from selling.export_invoice import shipment_out

    party = inv.customer.party
    if party is None:
        return []
    asked = set(party.export_declarations or [])
    ship = shipment_out(inv)
    country = (party.country or "").strip().lower()
    licence = None
    out = []
    for d in ExportDeclaration.objects.filter(is_active=True).order_by("name"):
        rule = d.print_with
        if d.pk in asked or rule == ExportDeclaration.ALWAYS:
            out.append(d)
        elif rule == ExportDeclaration.FACTORY and ship.get("stuffing") == "factory":
            out.append(d)
        elif rule == ExportDeclaration.COUNTRIES and country in {
            x.strip().lower() for x in d.countries.split("\n") if x.strip()
        }:
            out.append(d)
        elif rule == ExportDeclaration.LICENCE:
            if licence is None:
                licence = _lines_under_licence(inv)
            if licence:
                out.append(d)
    return out


def values(inv) -> dict:
    """What each blank prints for this invoice."""
    from selling.export_invoice import export_data, shipment_out
    from selling.export_licences import invoice_rows

    data = export_data(inv)
    b = data["boxes"]
    lh = data["letterhead"]
    ship = shipment_out(inv)
    br = inv.branch
    factory = ", ".join(
        x
        for x in [
            ", ".join(y.strip() for y in (br.address or "").split("\n") if y.strip()),
            " ".join(x for x in [br.city, br.pincode] if x),
        ]
        if x
    )
    office = ", ".join(
        x
        for x in [
            ", ".join(y.strip() for y in (lh.get("address") or "").split("\n") if y.strip()),
            " ".join(x for x in [lh.get("city"), lh.get("pincode")] if x),
        ]
        if x
    )
    licences = ", ".join(
        dict.fromkeys(
            ("EPCG " if r["kind"] == "epcg" else "Advance Authorisation ") + r["number"]
            for r in invoice_rows(inv)
        )
    )
    packing = data["packing"].split(" · ")
    net = next((p[4:] for p in packing if p.startswith("Net ")), "")
    gross = next((p[6:] for p in packing if p.startswith("Gross ")), "")
    rows = []
    for ln in data["lines"]:
        batches = ""
        for kind, text in ln["notes"]:
            if kind == "muted" and "Batch " in text:
                batches = text.split("Batch ", 1)[1].split(" · ")[0]
        rows.append((ln["n"], ln["name"], ln["hsn"], ln["qty"], batches))
    return {
        "exporter": lh["name"],
        "exporter_address": office,
        "iec": lh.get("iec") or "",
        "gstin": lh.get("gstin") or "",
        "factory_address": factory or office,
        "invoice_no": data["number"],
        "invoice_date": data["date"],
        "date": data["date"],
        "consignee": b["consignee"][0],
        "buyer": b["buyer"][0],
        "buyer_order": b["buyer_order"],
        "country_of_destination": b["destination_country"],
        "port_of_loading": b["port_of_loading"],
        "port_of_discharge": b["port_of_discharge"],
        "vessel": b["vessel"],
        "container": " · ".join(x for x in data["container"][1:3] if x),
        "seal": ship.get("seal_no", ""),
        "shipping_bill": " dt ".join(
            x
            for x in [
                inv.shipping_bill_no,
                inv.shipping_bill_date and f"{inv.shipping_bill_date:%d-%m-%Y}",
            ]
            if x
        ),
        "packages": f"{data['total_pkgs']} {data['pkg_unit']}".strip(),
        "net_weight": net,
        "gross_weight": gross,
        "licences": licences,
        "_rows": rows,
        "_letterhead": lh,
        "_number": data["number"],
        "_status": data["status"],
    }


def _fill(k, text: str, v: dict) -> str:
    """The declaration's text with its blanks in bold, as reportlab markup."""
    safe = k.t(text)

    def put(m):
        key = m.group(1)
        if key == "items_table":
            return m.group(0)
        got = v.get(key)
        return f"<b>{k.t(got)}</b>" if got else "______"

    return _BLANK.sub(put, safe)


def declarations_pdf(decls: list[ExportDeclaration], v: dict, signer: str) -> bytes:
    lh = v["_letterhead"]
    h = {"letterhead": lh, "number": v["_number"], "date": v["date"], "status": v["_status"]}

    def story(k, width):
        from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Spacer, Table

        out = []
        body = k.style("b", S.BODY + 2.5)
        body.leading = S.lead(S.BODY + 2.5) + 3
        hd = k.style("h", S.HEAD + 0.5, True, "#FFFFFF")
        hr = k.style("hr", S.HEAD + 0.5, True, "#FFFFFF", "right")
        cell = k.style("c", S.BODY + 1)
        cell_r = k.style("cr", S.BODY + 1, align="right")
        first = True
        for d in decls:
            for _copy in range(d.copies):
                if not first:
                    out.append(PageBreak())
                    out.append(_band({**h}, d.name.upper())(k, width))
                first = False
                out.append(Spacer(1, S.GAP * 2))
                table = None
                if d.items_table != ExportDeclaration.NONE:
                    batch = d.items_table == ExportDeclaration.BATCHES
                    rows = [
                        [
                            Paragraph("#", hd),
                            Paragraph("Description", hd),
                            Paragraph("HS Code", hd),
                            Paragraph("Qty", hr),
                            *([Paragraph("Batch", hd)] if batch else []),
                        ]
                    ]
                    for n, name, hsn, qty, batches in v["_rows"]:
                        rows.append(
                            [
                                Paragraph(str(n), cell),
                                Paragraph(k.t(name), cell),
                                Paragraph(k.t(hsn), cell),
                                Paragraph(k.t(qty), cell_r),
                                *([Paragraph(k.t(batches), cell)] if batch else []),
                            ]
                        )
                    w = [20, None, 60, 70, *([70] if batch else [])]
                    w[1] = width - sum(x for x in w if x)
                    table = Table(rows, colWidths=w, repeatRows=1)
                    table.setStyle(_grid_style(k))
                text = d.text
                placed = "{items_table}" in text
                parts = re.split(r"\{items_table\}", text)
                for i, part in enumerate(parts):
                    for para in re.split(r"\n\s*\n", part.strip("\n")):
                        if para.strip():
                            out.append(Paragraph(_fill(k, para, v).replace("\n", "<br/>"), body))
                            out.append(Spacer(1, 6))
                    if i < len(parts) - 1 and table is not None:
                        out += [table, Spacer(1, 8)]
                if table is not None and not placed:
                    out += [table, Spacer(1, 8)]
                name = signer if d.signed_by == ExportDeclaration.SIGNER and signer else ""
                out.append(
                    KeepTogether(
                        [
                            Spacer(1, S.GAP),
                            Paragraph(
                                k.t(f"For {lh['name']}"), k.style("s", S.SIGN + 1, align="right")
                            ),
                            Spacer(1, 30),
                            Paragraph(
                                k.t(" · ".join(x for x in [name, "Authorised Signatory"] if x)),
                                k.style("s2", S.SIGN + 1, align="right"),
                            ),
                        ]
                    )
                )
        return out

    from selling.export_letters import _band

    title = decls[0].name.upper()
    return _document(h, title, "", story, "Declarations", band_fn=_band(h, title))


class DeclarationsView(APIView):
    """GET (&download=1, &only=ID): the declarations that apply to this export
    invoice, one per page."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from selling.invoices import _check, _invoice

        _check(request, "view")
        inv = _invoice(request, pk)
        decls = applying(inv)
        only = request.query_params.get("only")
        if only:
            decls = [d for d in ExportDeclaration.objects.filter(pk=only, is_active=True)]
        if not decls:
            raise ValidationError(
                {
                    "detail": "No export declaration applies to this invoice: tick them in "
                    'the customer\'s Export box, or set their "Print With" in Masters › '
                    "ImExp › Export Declarations."
                }
            )
        body = declarations_pdf(decls, values(inv), request.user.display_name)
        name = f"Declarations-{(inv.number or 'draft').replace('/', '-')}.pdf"
        return _pdf(request, body, name)
