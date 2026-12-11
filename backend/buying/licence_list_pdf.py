"""The "Licence Item List" of an import purchase order (Sidharth, 2026-12-07,
preview mockups/advance-licence/7, landscape): for the customs agent, which
item on the supplier's invoice goes under which advance licence and S.No, with
the licence balance before and after this shipment. The agent, the supplier's
invoice and the bill of lading are typed when printing; they are not kept."""

from __future__ import annotations

import io
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.views import APIView

from buying.api import VIEW, _check, _letterhead, _order, _orders, _plain
from core import print_sizes as S
from core import printout
from core.api import Signed

ZERO = Decimal("0")


def _dmy(day) -> str:
    return day.strftime("%d-%m-%Y") if day else ""


def _money(v: Decimal) -> str:
    return printout.indian(f"{v.quantize(Decimal('0.01'))}")


def rows_for(o) -> list[dict]:
    """Each line of the order with its licence item and the licence balance
    before (after bills of entry and other open orders) and after it."""
    from buying.advance_licences import figures, in_unit, on_order

    lines = list(o.lines.all())
    ids = {ln.licence_line.licence_id for ln in lines if ln.licence_line_id}
    others = on_order(ids, exclude_order=o.pk)
    left: dict[int, list[Decimal]] = {}
    for ln in lines:
        imp = ln.licence_line
        if imp is not None and imp.pk not in left:
            f = {r["id"]: r for r in figures(imp.licence)["imports"]}[imp.pk]
            other = others.get(imp.pk, {"qty": ZERO, "value_fc": ZERO})
            left[imp.pk] = [f["left_qty"] - other["qty"], f["left_fc"] - other["value_fc"]]
    out = []
    for ln in lines:
        imp = ln.licence_line
        row = {
            "position": ln.position,
            "item": ln.item.name,
            "code": ln.item.item_number,
            "hsn": ln.item.hsn,
            "qty": f"{printout.indian(_plain(ln.qty))} {ln.unit.short_name or ln.unit.name}",
            "rate": _plain(ln.rate),
            "value": ln.taxable,
            "licence": None,
        }
        if imp is not None:
            unit = imp.unit.short_name or imp.unit.name
            before = list(left[imp.pk])
            left[imp.pk][0] -= in_unit(ln.item_id, ln.qty, ln.unit_id, imp.unit_id)
            left[imp.pk][1] -= ln.taxable
            row["licence"] = {
                "number": imp.licence.number,
                "serial": imp.serial,
                "description": imp.description,
                "currency": imp.licence.currency,
                "before": (f"{printout.indian(_plain(before[0]))} {unit}", before[1]),
                "after": (f"{printout.indian(_plain(left[imp.pk][0]))} {unit}", left[imp.pk][1]),
            }
        out.append(row)
    return out


def licence_list_pdf(o, to: str = "", invoice: str = "", bl: str = "") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        Image,
        LongTable,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    from core import print_mark

    regular, bold = printout._font_names()
    rupee = regular != "Helvetica"

    def t(value: str) -> str:
        value = value if rupee else value.replace("₹", "Rs ")
        return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    green, slate = colors.HexColor(printout.GREEN), colors.HexColor(printout.SLATE)
    base = ParagraphStyle("b", fontName=regular, fontSize=S.PARAGRAPH, leading=S.lead(S.PARAGRAPH))
    small = ParagraphStyle(
        "s", parent=base, fontSize=S.PARAGRAPH, leading=S.lead(S.PARAGRAPH), textColor=slate
    )
    centre = ParagraphStyle("c", parent=base, alignment=TA_CENTER)
    centre_small = ParagraphStyle("cs", parent=small, alignment=TA_CENTER)
    name = ParagraphStyle(
        "n", parent=centre, fontName=bold, fontSize=S.COMPANY, leading=S.lead(S.COMPANY)
    )
    title = ParagraphStyle(
        "t", parent=centre, fontName=bold, fontSize=S.TITLE, leading=S.lead(S.TITLE)
    )
    title.textColor = green
    label = ParagraphStyle("l", parent=base, fontName=bold, textColor=green)
    head = ParagraphStyle(
        "h", parent=base, fontName=bold, fontSize=S.HEAD, leading=S.lead(S.HEAD), textColor=green
    )
    head_r = ParagraphStyle("hr", parent=head, alignment=TA_RIGHT)
    cell = ParagraphStyle("cl", parent=base, fontSize=S.BODY, leading=S.lead(S.BODY))
    cell_r = ParagraphStyle("cr", parent=cell, alignment=TA_RIGHT)

    page = landscape(A4)
    margin = 12 * mm
    width = page[0] - 2 * margin
    lh = _letterhead(o.company)
    rows = rows_for(o)
    licences = sorted({r["licence"]["number"] for r in rows if r["licence"]})
    today = timezone.localdate()
    cur = o.currency

    story = []
    mark = print_mark.mark(o.company)
    if mark:
        from reportlab.lib.utils import ImageReader

        pic = ImageReader(io.BytesIO(mark))
        iw, ih = pic.getSize()
        story.append(Image(io.BytesIO(mark), width=10 * mm * iw / ih, height=10 * mm))
    story.append(Paragraph(t(lh["name"]), name))
    where = ", ".join(
        x for x in (lh["address"].replace("\n", ", "), lh["city"], lh["pincode"]) if x
    )
    numbers = " · ".join(
        x
        for x in (
            where,
            f"GSTIN {lh['gstin']}" if lh["gstin"] else "",
            f"IEC {lh['iec']}" if lh["iec"] else "",
        )
        if x
    )
    story.append(Paragraph(t(numbers), centre_small))
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph("Advance Licence Item List", title))
    story.append(
        Paragraph(
            "For the customs agent: which item on the supplier's invoice goes under which "
            "advance licence and S.No",
            centre_small,
        )
    )
    story.append(Spacer(1, 4 * mm))
    port = ""
    if licences:
        from buying.models import AdvanceLicence

        ports = sorted(
            set(
                AdvanceLicence.objects.filter(company=o.company, number__in=licences).values_list(
                    "port_code", flat=True
                )
            )
        )
        port = ", ".join(ports)
    facts = [
        ("To", to),
        ("Date", _dmy(today)),
        ("Advance Licences", ", ".join(licences) or "None on this order"),
        ("Port of Registration", port),
        ("Supplier", o.supplier.name),
        ("Our Order", f"{o.number or 'Draft'} of {_dmy(o.order_date)}"),
        ("Supplier Invoice No · Date", invoice),
        ("Bill of Lading", bl),
    ]
    grid = []
    for i in range(0, len(facts), 2):
        pair = facts[i : i + 2]
        grid.append(
            [x for k, v in pair for x in (Paragraph(t(k), label), Paragraph(t(v or ""), base))]
        )
    box = Table(grid, colWidths=[width * 0.16, width * 0.34, width * 0.16, width * 0.34])
    box.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor(printout.LINE)),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    story += [box, Spacer(1, 5 * mm)]

    heads = [
        "Sr", "Item (as on invoice)", "HSN", "Qty", f"Unit Price {cur}", f"Value {cur}",
        "Advance Licence · S.No · Item", "Licence Balance Before", "After This Shipment",
    ]  # fmt: skip
    right = {3, 4, 5, 7, 8}
    data = [[Paragraph(h, head_r if i in right else head) for i, h in enumerate(heads)]]
    for r in rows:
        lic = r["licence"]
        if lic:
            on = Paragraph(
                f"<b>{t(lic['number'])}</b> · S.No <b>{lic['serial']}</b><br/>"
                f"<font size={S.NOTE} color='{printout.SLATE}'>{t(lic['description'])}</font>",
                cell,
            )
            before = Paragraph(
                f"{t(lic['before'][0])}<br/><font size={S.NOTE} color='{printout.SLATE}'>"
                f"{lic['currency']} {_money(lic['before'][1])}</font>",
                cell_r,
            )
            after = Paragraph(
                f"{t(lic['after'][0])}<br/><font size={S.NOTE} color='{printout.SLATE}'>"
                f"{lic['currency']} {_money(lic['after'][1])}</font>",
                cell_r,
            )
        else:
            on = Paragraph("<i>Not under a licence: clear on payment of duty</i>", cell)
            before = after = Paragraph("–", cell_r)
        data.append(
            [
                Paragraph(str(r["position"]), cell),
                Paragraph(
                    f"{t(r['item'])}<br/><font size={S.NOTE} color='{printout.SLATE}'>our code "
                    f"{t(r['code'])}</font>",
                    cell,
                ),
                Paragraph(t(r["hsn"]), cell),
                Paragraph(t(r["qty"]), cell_r),
                Paragraph(t(r["rate"]), cell_r),
                Paragraph(_money(r["value"]), cell_r),
                on,
                before,
                after,
            ]
        )
    total = sum((r["value"] for r in rows), ZERO)
    data.append(
        [
            Paragraph("<b>Total</b>", cell),
            "",
            "",
            "",
            "",
            Paragraph(f"<b>{_money(total)}</b>", cell_r),
            "",
            "",
            "",
        ]
    )
    shares = [0.04, 0.2, 0.08, 0.1, 0.08, 0.09, 0.17, 0.12, 0.12]
    table = LongTable(data, colWidths=[width * x for x in shares], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(printout.HEAD_FILL)),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor(printout.LINE)),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("SPAN", (0, -1), (4, -1)),
            ]
        )
    )
    story += [table, Spacer(1, 5 * mm)]
    duty_paid = [str(r["position"]) for r in rows if not r["licence"]]
    ask = (
        "Please file the bill of entry with each line under the advance authorisation and "
        "S.No shown against it (BCD, SWS and IGST exempt), debiting that licence."
    )
    if duty_paid:
        ask += f" Line {', '.join(duty_paid)} {'is' if len(duty_paid) == 1 else 'are'} "
        ask += "to be cleared on payment of duty."
    story.append(Paragraph(t(ask), base))
    story.append(Spacer(1, 2 * mm))
    story.append(
        Paragraph(
            t(
                f"Balances are the licence balance in our books on {_dmy(today)}, after the "
                "bills of entry already filed and our other open orders under it. Values are "
                "the order values; customs work out the CIF value debited."
            ),
            small,
        )
    )
    story.append(Spacer(1, 14 * mm))
    sign = Table(
        [
            [
                "",
                Paragraph(
                    t(f"For {lh['name']}") + "<br/><br/><br/><b>Authorised Signatory</b>",
                    ParagraphStyle(
                        "sg",
                        parent=base,
                        fontSize=S.SIGN,
                        leading=S.lead(S.SIGN),
                        alignment=TA_CENTER,
                    ),
                ),
            ]
        ],
        colWidths=[width * 0.7, width * 0.3],
    )
    story.append(sign)

    out = io.BytesIO()

    def footer(canvas, number: int, total_pages: int) -> None:
        canvas.saveState()
        canvas.setFont(regular, S.FOOTER)
        canvas.setFillColor(slate)
        canvas.drawString(margin, 7 * mm, f"Advance Licence Item List · {o.number or 'Draft'}")
        canvas.setFont(bold, S.PAGE)
        canvas.drawRightString(page[0] - margin, 7 * mm, f"Page {number} of {total_pages}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        out,
        pagesize=page,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=10 * mm,
        bottomMargin=14 * mm,
        title="Advance Licence Item List",
        author="MyERP",
    )
    doc.build(story, canvasmaker=printout._numbered_canvas(footer))
    return out.getvalue()


class LicenceListView(APIView):
    """GET ?to=&invoice=&bl=(&download=1): the order's Licence Item List as a
    PDF, landscape."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        o = _orders(_order(request, pk).company).get(pk=pk)
        q = request.query_params
        body = licence_list_pdf(
            o, q.get("to", "")[:120], q.get("invoice", "")[:120], q.get("bl", "")[:120]
        )
        response = HttpResponse(body, content_type="application/pdf")
        how = "attachment" if q.get("download") == "1" else "inline"
        stem = f"licence-item-list-{o.number or 'draft'}".replace("/", "-")
        response["Content-Disposition"] = f'{how}; filename="{stem}.pdf"'
        return response
