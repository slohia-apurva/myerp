"""Pallet Load on the Delivery Note (Sidharth, 2026-12-09, preview
mockups/pallet-load/2).

Bins, batches and package numbers are chosen on the note's lines as before.
Then each pallet (P-01, P-02 …) gets rows of item and quantity: one line may be
spread over several pallets and one pallet may carry several items. Cartons,
net and gross kg come from the item's units (Items › Units: the biggest unit is
the carton; weights from the biggest unit that has them) plus the pallet's own
weight. The load posts nothing, so it can be changed after Submit too; it fills
the note's "Packages" (the number of pallets) and "Gross Weight", and prints on
the Packing List and as one A5 label per pallet.
"""

from __future__ import annotations

import io
from collections import defaultdict
from decimal import Decimal

from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import Signed
from core.models import ItemUnit
from selling import picking
from selling.models import DeliveryNote, DeliveryNotePallet
from tenancy.context import tenant_atomic

ZERO = Decimal("0")
KG = Decimal("0.001")


def tag(no: int) -> str:
    return f"P-{no:02d}"


def _plain(v: Decimal) -> str:
    return f"{v.normalize():f}" if v else "0"


class Packing:
    """An item's carton and weights per stock unit, from its units."""

    def __init__(self, item_id: int):
        units = list(ItemUnit.objects.filter(item=item_id).select_related("unit"))
        cartons = [u for u in units if u.factor and u.factor > 1]
        self.carton = max(cartons, key=lambda u: u.factor) if cartons else None
        net = [u for u in units if u.net_kg and u.factor]
        gross = [u for u in units if u.gross_kg and u.factor]
        self.net = max(net, key=lambda u: u.factor) if net else None
        self.gross = max(gross, key=lambda u: u.factor) if gross else None

    def of(self, stock_qty: Decimal) -> dict:
        cartons = stock_qty / self.carton.factor if self.carton else None
        net = stock_qty * self.net.net_kg / self.net.factor if self.net else None
        gross = stock_qty * self.gross.gross_kg / self.gross.factor if self.gross else None
        if gross is None and net is not None:
            gross = net
        return {"cartons": cartons, "net": net, "gross": gross}

    @property
    def carton_name(self) -> str:
        if not self.carton:
            return ""
        return self.carton.unit.short_name or self.carton.unit.name


def _kg(v) -> str | None:
    return None if v is None else str(v.quantize(KG))


def _cartons(v) -> str | None:
    if v is None:
        return None
    return _plain(v.quantize(Decimal("0.01")))


def pallets_out(n: DeliveryNote) -> dict:
    """The note's Pallet Load: rows, each pallet's totals, and per line what is
    sent against what is on pallets."""
    lines = {ln.pk: ln for ln in n.lines.select_related("item", "unit", "order_line")}
    packing: dict[int, Packing] = {}
    rows, pallets = [], {}
    on: dict[int, Decimal] = defaultdict(lambda: ZERO)
    where: dict[int, list[str]] = defaultdict(list)
    pallet_kg = n.pallet_kg or ZERO
    for p in n.pallets.all():
        ln = lines.get(p.line_id)
        if ln is None:
            continue
        pk = packing.setdefault(ln.item_id, Packing(ln.item_id))
        w = pk.of(p.qty * picking.factor(ln.order_line))
        unit = ln.unit.short_name or ln.unit.name
        rows.append(
            {
                "pallet_no": p.pallet_no,
                "pallet": tag(p.pallet_no),
                "line": ln.pk,
                "position": ln.position,
                "item_name": ln.item.name,
                "item_number": ln.item.item_number,
                "qty": _plain(p.qty),
                "unit_name": unit,
                "cartons": _cartons(w["cartons"]),
                "carton_name": pk.carton_name,
                "net_kg": _kg(w["net"]),
                "gross_kg": _kg(w["gross"]),
            }
        )
        t = pallets.setdefault(
            p.pallet_no,
            {"cartons": ZERO, "net": ZERO, "gross": ZERO, "items": 0, "missing": False},
        )
        t["items"] += 1
        t["cartons"] += w["cartons"] or ZERO
        if w["net"] is None or w["gross"] is None:
            t["missing"] = True
        t["net"] += w["net"] or ZERO
        t["gross"] += w["gross"] or ZERO
        on[ln.pk] += p.qty
        if tag(p.pallet_no) not in where[ln.pk]:
            where[ln.pk].append(tag(p.pallet_no))
    totals = [
        {
            "pallet_no": no,
            "pallet": tag(no),
            "cartons": _cartons(t["cartons"]),
            "net_kg": _kg(t["net"]),
            "gross_kg": _kg(t["gross"] + pallet_kg),
            "weights_missing": t["missing"],
        }
        for no, t in sorted(pallets.items())
    ]
    check = []
    for ln in sorted(lines.values(), key=lambda x: x.position):
        if not ln.qty and not on[ln.pk]:
            continue
        left = ln.qty - on[ln.pk]
        check.append(
            {
                "line": ln.pk,
                "position": ln.position,
                "item_name": ln.item.name,
                "unit_name": ln.unit.short_name or ln.unit.name,
                "sent": _plain(ln.qty),
                "on_pallets": _plain(on[ln.pk]),
                "left": _plain(left),
                "where": ", ".join(where[ln.pk]),
                "done": left == 0,
                "over": left < 0,
            }
        )
    per_line = {}
    for ln in lines.values():
        pk = packing.setdefault(ln.item_id, Packing(ln.item_id))
        w = pk.of(picking.factor(ln.order_line))
        per_line[ln.pk] = {
            "cartons": None if w["cartons"] is None else _plain(w["cartons"]),
            "carton_name": pk.carton_name,
            "net_kg": None if w["net"] is None else _plain(w["net"]),
            "gross_kg": None if w["gross"] is None else _plain(w["gross"]),
        }
    return {
        # Per one of each line's unit, for the screen to work out a row as typed.
        "per_unit": per_line,
        "pallet_kg": _plain(n.pallet_kg) if n.pallet_kg is not None else "",
        "rows": rows,
        "pallets": totals,
        "check": check,
        "cartons": _cartons(sum((Decimal(t["cartons"] or 0) for t in totals), ZERO)),
        "net_kg": _kg(sum((Decimal(t["net_kg"]) for t in totals), ZERO)),
        "gross_kg": _kg(sum((Decimal(t["gross_kg"]) for t in totals), ZERO)),
        "weights_missing": any(t["weights_missing"] for t in totals),
    }


def problems(n: DeliveryNote) -> list[dict]:
    """Lines with more on pallets than the note sends (Submit stops on these)."""
    if not n.pallets.exists():
        return []
    return [
        {
            "line": c["position"],
            "text": f"Line {c['position']}, {c['item_name']}: {c['on_pallets']} "
            f"{c['unit_name']} is on pallets but the note sends {c['sent']}. "
            'Change "Pallet Load".',
        }
        for c in pallets_out(n)["check"]
        if c["over"]
    ]


class RowSerializer(serializers.Serializer):
    pallet_no = serializers.IntegerField(min_value=1, max_value=999)
    line = serializers.IntegerField()
    qty = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=ZERO)


class PalletSerializer(serializers.Serializer):
    pallet_kg = serializers.DecimalField(
        max_digits=18, decimal_places=6, required=False, allow_null=True, min_value=ZERO
    )
    rows = RowSerializer(many=True)


def save(n: DeliveryNote, data: dict) -> None:
    lines = {ln.pk: ln for ln in n.lines.select_related("item", "unit")}
    errors, kept = [], []
    for k, row in enumerate(data["rows"], start=1):
        ln = lines.get(row["line"])
        if ln is None:
            errors.append(f"Row {k}: pick an item of this note.")
            continue
        if row["qty"]:
            kept.append((row["pallet_no"], ln, row["qty"]))
    if errors:
        raise ValidationError({"rows": errors})
    # Pallets numbered 1, 2, 3 … in the order given, with no gaps.
    order = {no: k for k, no in enumerate(sorted({p for p, _, _ in kept}), start=1)}
    on: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for _, ln, qty in kept:
        on[ln.pk] += qty
    over = [
        f"{ln.item.name}: {_plain(on[ln.pk])} {ln.unit.short_name or ln.unit.name} on pallets, "
        f"but the note sends {_plain(ln.qty)}."
        for ln in sorted(lines.values(), key=lambda x: x.position)
        if on[ln.pk] > ln.qty
    ]
    if over:
        raise ValidationError({"rows": over})
    n.pallets.all().delete()
    DeliveryNotePallet.objects.bulk_create(
        DeliveryNotePallet(note=n, pallet_no=order[p], line=ln, qty=qty) for p, ln, qty in kept
    )
    n.pallet_kg = data.get("pallet_kg")
    if kept:
        load = pallets_out(n)
        n.packages = len(order)
        n.gross_weight = Decimal(load["gross_kg"]) if Decimal(load["gross_kg"]) else None
    n.save()


class NotePalletsView(APIView):
    """POST: the note's Pallet Load, draft or submitted (it posts nothing)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        from selling.delivery import _check, _fresh, _note

        _check(request, "create")
        n = _note(request, pk, lock=True)
        if n.status == DeliveryNote.CANCELLED:
            raise ValidationError({"detail": "This note is cancelled."})
        serializer = PalletSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        save(n, dict(serializer.validated_data))
        return Response(_fresh(n))


def packing_sheet(load: dict) -> dict:
    """The Packing List's pallet-by-pallet table."""
    rows = []
    totals = {t["pallet_no"]: t for t in load["pallets"]}
    last = None
    for r in load["rows"]:
        if last is not None and r["pallet_no"] != last:
            rows.append(_pallet_total(totals[last]))
        rows.append(
            [
                r["pallet"] if r["pallet_no"] != last else "",
                f"{r['item_name']} ({r['item_number']})" if r["item_number"] else r["item_name"],
                f"{r['qty']} {r['unit_name']}",
                f"{r['cartons']} {r['carton_name']}".strip() if r["cartons"] else "",
                r["net_kg"] or "",
                r["gross_kg"] or "",
            ]
        )
        last = r["pallet_no"]
    if last is not None:
        rows.append(_pallet_total(totals[last]))
    rows.append(
        [
            f"{len(load['pallets'])} pallets",
            "Total",
            "",
            load["cartons"] or "",
            load["net_kg"],
            load["gross_kg"],
        ]
    )
    return {
        "title": "Pallet Load",
        "columns": ["Pallet", "Item", "Qty", "Cartons", "Net Kg", "Gross Kg"],
        "rows": rows,
        "text": [2],
    }


def _pallet_total(t: dict) -> list[str]:
    total = f"{t['pallet']} total (with pallet)"
    return ["", total, "", t["cartons"] or "", t["net_kg"], t["gross_kg"]]


def labels_pdf(data: dict, load: dict, company_name: str) -> bytes:
    """One A5 landscape label per pallet: from, to, note, pallet n of m, contents
    and weights."""
    from reportlab.lib.pagesizes import A5, landscape
    from reportlab.pdfgen.canvas import Canvas

    from core.printout import _font_names

    regular, bold = _font_names()
    width, height = landscape(A5)
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=(width, height))
    count = len(load["pallets"])
    by_pallet: dict[int, list[dict]] = defaultdict(list)
    for r in load["rows"]:
        by_pallet[r["pallet_no"]].append(r)
    ship = (data.get("ship_address") or {}).get("label", "")
    for k, t in enumerate(load["pallets"], start=1):
        m = 28
        y = height - m
        c.setFont(bold, 13)
        c.drawString(m, y - 4, company_name)
        c.setFont(bold, 34)
        c.drawRightString(width - m, y - 18, t["pallet"])
        c.setFont(regular, 11)
        c.drawRightString(width - m, y - 34, f"Pallet {k} of {count}")
        y -= 26
        c.setFont(regular, 11)
        number = data["number"] or "Draft"
        c.drawString(m, y, f"Delivery Note {number} · {data['note_date']:%d-%m-%Y}")
        y -= 16
        c.drawString(m, y, f"Sales Order {data['order_number']}")
        y -= 26
        c.setFont(bold, 12)
        c.drawString(m, y, "To")
        c.setFont(bold, 15)
        c.drawString(m + 30, y, data["customer_name"][:60])
        if ship:
            y -= 16
            c.setFont(regular, 10)
            c.drawString(m + 30, y, ship[:95])
        y -= 24
        c.setLineWidth(0.6)
        c.line(m, y + 8, width - m, y + 8)
        c.setFont(bold, 10)
        c.drawString(m, y - 6, "Item")
        c.drawRightString(width - m - 170, y - 6, "Qty")
        c.drawRightString(width - m - 80, y - 6, "Cartons")
        c.drawRightString(width - m, y - 6, "Net Kg")
        y -= 22
        c.setFont(regular, 11)
        for r in by_pallet[t["pallet_no"]][:8]:
            c.drawString(m, y, r["item_name"][:48])
            c.drawRightString(width - m - 170, y, f"{r['qty']} {r['unit_name']}")
            c.drawRightString(width - m - 80, y, r["cartons"] or "")
            c.drawRightString(width - m, y, r["net_kg"] or "")
            y -= 17
        c.line(m, 74, width - m, 74)
        c.setFont(bold, 14)
        c.drawString(m, 50, f"Cartons {t['cartons'] or '–'}")
        c.drawString(m + 170, 50, f"Net {t['net_kg']} kg")
        c.drawString(m + 340, 50, f"Gross {t['gross_kg']} kg")
        c.showPage()
    c.save()
    return buf.getvalue()


class NotePalletLabelsView(APIView):
    """GET (&download=1): one A5 label per pallet."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from selling.delivery import _check, _fresh, _note

        _check(request, "view")
        n = _note(request, pk)
        load = pallets_out(n)
        if not load["pallets"]:
            raise ValidationError({"detail": 'No pallets yet: fill "Pallet Load" first.'})
        data = _fresh(n)
        body = labels_pdf(data, load, n.company.name)
        response = HttpResponse(body, content_type="application/pdf")
        how = "attachment" if request.query_params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="pallet-labels-{pk}.pdf"'
        return response
