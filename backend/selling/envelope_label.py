"""Envelope label from the Sales Invoice (Sidharth, 2026-12-29, previews
mockups/envelope-label/1-2): one 100 × 50 mm sticker with the customer's name
and address, to post the invoice in an envelope. Two kinds from "Print ▾":
the billing address (the invoice's Bill To) and the despatch address (its Ship
To, else the Bill To). "Kind Attn:" names the customer's Accounting contact on
the billing label and its Shipping contact on the despatch label, else the
primary contact, else the line is left out. A small "From:" line gives our
billing branch as the return address, with the invoice number."""

import io

from django.http import HttpResponse
from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from buying.api import _branch_address
from core.api import Signed
from core.models import Party
from selling.models import SalesInvoice

KINDS = {"billing": "accounts", "despatch": "shipping"}
WIDTH_MM, HEIGHT_MM = 100, 50


def _contact(party: Party | None, kind: str) -> str:
    """ "Mr. A (Accounts) · 98310 45672": the contact of this kind, else the
    primary one, else the first with a name; blank when the customer has none."""
    if party is None:
        return ""
    people = [c for c in party.contacts.all() if c.name.strip()]
    pick = (
        next((c for c in people if kind in (c.kinds or [])), None)
        or next((c for c in people if c.is_primary), None)
        or (people[0] if people else None)
    )
    if pick is None:
        return ""
    title = pick.designation.strip()
    name = pick.name.strip() + (f" ({title})" if title else "")
    return " · ".join(x for x in [name, pick.phone.strip()] if x)


def _place_lines(a: dict) -> list[tuple[str, bool]]:
    """(line, bold): the address lines, then "City – PIN, State" in bold so the
    post office reads it at a glance, then the country in capitals abroad."""
    lines = [
        (x.strip().rstrip(","), False) for x in (a.get("address") or "").split("\n") if x.strip()
    ]
    city, pin = (a.get("city") or "").strip(), (a.get("pincode") or "").strip()
    last = " – ".join(x for x in [city, pin] if x)
    state = (a.get("state") or "").strip()
    if state and state.lower() not in last.lower():
        last = ", ".join(x for x in [last, state] if x)
    if last:
        lines.append((last, True))
    country = (a.get("country") or "India").strip()
    if country and country.lower() != "india":
        lines.append((country.upper(), True))
    return lines


def label_data(inv: SalesInvoice, kind: str) -> dict:
    """What one label prints."""
    party = inv.customer.party
    place = (inv.ship_address or inv.bill_address) if kind == "despatch" else inv.bill_address
    ours = _branch_address(inv.bill_from or inv.branch)
    street = (ours["address"] or "").split("\n")[0].strip().rstrip(",")
    town = " – ".join(x for x in [ours["city"], ours["pincode"]] if x)
    return {
        "name": inv.customer.name,
        "attn": _contact(party, KINDS[kind]),
        "lines": _place_lines(place or {}),
        "from": ", ".join(x for x in [ours["name"], street, town] if x),
        "number": inv.number or "Draft",
    }


def label_pdf(d: dict) -> bytes:
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen.canvas import Canvas

    from core.printout import _font_names

    regular, bold = _font_names()
    width, height = WIDTH_MM * mm, HEIGHT_MM * mm
    left, top, inner = 4.5 * mm, 3.5 * mm, (WIDTH_MM - 9) * mm
    foot = 8 * mm  # the "From:" line and the rule above it
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(width, height))
    c.setTitle(f"Envelope Label {d['number']}")

    # The largest address size (9.5 down to 6.5 pt) at which everything fits.
    for size in (9.5, 9, 8.5, 8, 7.5, 7, 6.5):
        name = simpleSplit(d["name"], bold, size + 2.5, inner)[:2]
        attn = simpleSplit(f"Kind Attn: {d['attn']}", bold, size - 0.5, inner) if d["attn"] else []
        lines = [
            (part, strong)
            for text, strong in d["lines"]
            for part in simpleSplit(text, bold if strong else regular, size, inner)
        ]
        need = 8 + len(name) * (size + 3.5) + len(attn) * size * 1.2 + len(lines) * size * 1.25
        if need <= height - top - foot:
            break
    y = height - top - 6
    c.setFont(regular, 7)
    c.drawString(left, y, "To,")
    y -= 2
    for part in name:
        y -= size + 3.5
        c.setFont(bold, size + 2.5)
        c.drawString(left, y, part)
    for part in attn:
        y -= size * 1.2
        c.setFont(bold, size - 0.5)
        c.drawString(left, y, part)
    y -= 1
    for part, strong in lines:
        y -= size * 1.25
        if y < foot:
            break
        c.setFont(bold if strong else regular, size)
        c.drawString(left, y, part)

    c.setLineWidth(0.4)
    c.line(left, foot - 1.5 * mm, width - left, foot - 1.5 * mm)
    small, base = 5.5, 3 * mm
    ref = f"Inv {d['number']}"
    c.setFont(regular, small)
    c.drawRightString(width - left, base, ref)
    label = "From: "
    room = inner - c.stringWidth(ref, regular, small) - 3 * mm - c.stringWidth(label, bold, small)
    back = simpleSplit(d["from"], regular, small, room)
    c.setFont(bold, small)
    c.drawString(left, base, label.strip())
    if back:
        c.setFont(regular, small)
        c.drawString(left + c.stringWidth(label, bold, small), base, back[0])
    c.showPage()
    c.save()
    return buf.getvalue()


class InvoiceEnvelopeLabelView(APIView):
    """GET ?address=billing|despatch (&download=1): the 100 × 50 mm envelope label."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from selling.invoices import _check, _invoice

        _check(request, "view")
        inv = _invoice(request, pk)
        kind = request.query_params.get("address", "billing")
        if kind not in KINDS:
            raise ValidationError({"address": "Choose billing or despatch."})
        body = label_pdf(label_data(inv, kind))
        name = f"Envelope-Label-{kind}-{(inv.number or 'draft').replace('/', '-')}.pdf"
        response = HttpResponse(body, content_type="application/pdf")
        how = "attachment" if request.query_params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{name}"'
        return response
