"""Pallet Load on the Sales Invoice (Sidharth, 2026-12-17, previews
mockups/export-docs/10-12), moved from the Delivery Note now that the note is
hidden behind the invoice.

Goods go out on pallets (P-01, P-02 …) or, stuffed loose, in loading lines
(L-01 = the first stack inside the container). Each row puts so much of an
invoice line, from one of its batches, on one pallet; one item or batch may
spread over several pallets and a pallet may carry several. Quantities are in
the item's stock unit; cartons are its next unit up (as on the invoice) and are
numbered 1, 2, 3 … in pallet order, so "C/No 41–60" on the packing list, the
pallet label and the export invoice all agree. Net and gross kg come from the
item's units, plus each empty pallet's weight. The load posts nothing, so it
stays open after Submit.

Prints (export invoices): Packing List by pallet with item and batch totals,
Unloading Sheet for the buyer's warehouse (pallets in the reverse of the
loading order), and one A5 label per pallet.
"""

from __future__ import annotations

import math
from collections import defaultdict
from decimal import Decimal

from django.http import HttpResponse
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import print_units
from core.api import Signed
from core.models import ItemUnit
from selling.models import DeliveryNoteBin, SalesInvoice, SalesInvoicePallet
from selling.pallets import Packing
from tenancy.context import tenant_atomic

ZERO = Decimal("0")
KG = Decimal("0.001")
LOOSE = "loose"


def tag(no: int, loose: bool = False) -> str:
    return f"{'L' if loose else 'P'}-{no:02d}"


def _plain(v: Decimal | None) -> str:
    if v is None:
        return ""
    return f"{v.normalize():f}" if v else "0"


def _kg(v: Decimal | None) -> str | None:
    return None if v is None else str(v.quantize(KG))


def _dmy(day) -> str:
    return f"{day:%d-%m-%Y}" if day else ""


class _Line:
    """An invoice line as the load sees it: stock qty, batches, cartons, kg."""

    def __init__(self, ln, packing: dict[int, Packing]):
        self.ln = ln
        item = ln.item
        self.item = item
        self.unit = item.stock_unit.short_name or item.stock_unit.name
        up = print_units.next_unit(item)
        self.carton = up.factor if up is not None and up.factor else None
        self.carton_name = (up.unit.short_name or up.unit.name) if self.carton else ""
        self.packing = packing.setdefault(item.pk, Packing(item.pk))
        bins = DeliveryNoteBin.objects.filter(line=ln.note_line_id, qty__gt=0)
        self.sent = sum((b.qty for b in bins), ZERO)
        per_batch: dict[int, dict] = {}
        for b in bins.select_related("batch").order_by("batch__number"):
            if b.batch_id is None:
                continue
            got = per_batch.setdefault(
                b.batch_id,
                {"id": b.batch_id, "number": b.batch.number, "expiry": b.batch.expiry_date},
            )
            got["qty"] = got.get("qty", ZERO) + b.qty
        self.batches = per_batch
        if not self.sent:
            row = ItemUnit.objects.filter(item=item, unit=ln.unit).first()
            factor = row.factor if row is not None and row.factor else Decimal("1")
            self.sent = ln.qty * factor

    def cartons(self, qty: Decimal) -> Decimal | None:
        return qty / self.carton if self.carton else None

    def weights(self, qty: Decimal) -> dict:
        return self.packing.of(qty)


def _lines(inv: SalesInvoice) -> dict[int, _Line]:
    """Per delivery note line: the invoice line over it."""
    packing: dict[int, Packing] = {}
    rows = inv.lines.select_related("item__stock_unit", "unit").order_by("position")
    return {ln.note_line_id: _Line(ln, packing) for ln in rows}


def load_out(inv: SalesInvoice) -> dict:
    """The invoice's Pallet Load: rows with carton numbers and kg, each pallet's
    totals, item and batch totals, and per line what is sent against loaded."""
    loose = inv.load_type == LOOSE
    lines = _lines(inv)
    pallet_kg = ZERO if loose else (inv.pallet_kg or ZERO)
    sizes = inv.pallet_sizes or {}
    rows, pallets = [], {}
    on: dict[int, Decimal] = defaultdict(lambda: ZERO)
    by_batch: dict[tuple, dict] = {}
    next_carton = 1
    for p in inv.pallets.select_related("batch").order_by("pallet_no", "id"):
        L = lines.get(p.note_line_id)
        if L is None:
            continue
        cartons = L.cartons(p.qty)
        w = L.weights(p.qty)
        cno = ""
        if cartons:
            count = math.ceil(cartons)
            end = next_carton + count - 1
            cno = f"{next_carton}–{end}" if end > next_carton else f"{next_carton}"
            first, last = next_carton, end
            next_carton = end + 1
        else:
            first = last = None
        rows.append(
            {
                "pallet_no": p.pallet_no,
                "pallet": tag(p.pallet_no, loose),
                "line": L.ln.pk,
                "position": L.ln.position,
                "item_name": L.item.name,
                "export_name": L.item.export_description or L.item.name,
                "item_number": L.item.item_number,
                "hsn": L.item.hsn,
                "batch": p.batch_id,
                "batch_number": p.batch.number if p.batch_id else "",
                "best_before": _dmy(p.batch.expiry_date) if p.batch_id else "",
                "qty": _plain(p.qty),
                "unit_name": L.unit,
                "cartons": _plain(cartons.quantize(Decimal("0.01"))) if cartons else None,
                "carton_name": L.carton_name,
                "carton_nos": cno,
                "first_carton": first,
                "last_carton": last,
                "net_kg": _kg(w["net"]),
                "gross_kg": _kg(w["gross"]),
            }
        )
        t = pallets.setdefault(
            p.pallet_no,
            {"cartons": ZERO, "net": ZERO, "gross": ZERO, "missing": False, "first": None},
        )
        t["cartons"] += cartons or ZERO
        t["net"] += w["net"] or ZERO
        t["gross"] += w["gross"] or ZERO
        if w["net"] is None or w["gross"] is None:
            t["missing"] = True
        on[L.ln.pk] += p.qty
        key = (L.ln.pk, p.batch_id)
        b = by_batch.setdefault(
            key,
            {
                "line": L.ln.pk,
                "position": L.ln.position,
                "item_number": L.item.item_number,
                "item_name": L.item.name,
                "batch_number": p.batch.number if p.batch_id else "",
                "cartons": ZERO,
                "qty": ZERO,
                "unit_name": L.unit,
                "pallets": [],
            },
        )
        b["cartons"] += cartons or ZERO
        b["qty"] += p.qty
        if tag(p.pallet_no, loose) not in b["pallets"]:
            b["pallets"].append(tag(p.pallet_no, loose))
    totals = [
        {
            "pallet_no": no,
            "pallet": tag(no, loose),
            "size": sizes.get(str(no), ""),
            "cartons": _plain(t["cartons"].quantize(Decimal("0.01"))),
            "net_kg": _kg(t["net"]),
            "gross_kg": _kg(t["gross"] + pallet_kg),
            "weights_missing": t["missing"],
        }
        for no, t in sorted(pallets.items())
    ]
    check, per_line = [], {}
    for L in sorted(lines.values(), key=lambda x: x.ln.position):
        loaded = on[L.ln.pk]
        left = L.sent - loaded
        check.append(
            {
                "line": L.ln.pk,
                "position": L.ln.position,
                "item_name": L.item.name,
                "unit_name": L.unit,
                "sent": _plain(L.sent),
                "on_pallets": _plain(loaded),
                "left": _plain(left),
                "done": left == 0,
                "over": left < 0,
            }
        )
        one = L.weights(Decimal("1"))
        per_line[L.ln.pk] = {
            "position": L.ln.position,
            "item_name": L.item.name,
            "item_number": L.item.item_number,
            "unit_name": L.unit,
            "sent": _plain(L.sent),
            "batches": [
                {"id": b["id"], "number": b["number"], "qty": _plain(b["qty"])}
                for b in L.batches.values()
            ],
            # Per one stock unit, for the screen to work out a row as typed.
            "cartons": _plain(1 / L.carton) if L.carton else None,
            "carton_name": L.carton_name,
            "net_kg": None if one["net"] is None else _plain(one["net"]),
            "gross_kg": None if one["gross"] is None else _plain(one["gross"]),
        }
    batch_rows = [
        {
            **b,
            "cartons": _plain(b["cartons"].quantize(Decimal("0.01"))),
            "qty": _plain(b["qty"]),
            "pallets": ", ".join(b["pallets"]),
        }
        for b in sorted(by_batch.values(), key=lambda x: (x["position"], x["batch_number"]))
    ]
    return {
        "load_type": inv.load_type,
        "pallet_kg": "" if inv.pallet_kg is None else _plain(inv.pallet_kg),
        "sizes": {str(k): v for k, v in sizes.items()},
        "lines": per_line,
        "rows": rows,
        "pallets": totals,
        "batches": batch_rows,
        "check": check,
        "cartons": _plain(sum((Decimal(t["cartons"]) for t in totals), ZERO)),
        "net_kg": _kg(sum((Decimal(t["net_kg"]) for t in totals), ZERO)),
        "gross_kg": _kg(sum((Decimal(t["gross_kg"]) for t in totals), ZERO)),
        "weights_missing": any(t["weights_missing"] for t in totals),
    }


def carton_ranges(inv: SalesInvoice) -> dict[int, str]:
    """Per invoice line: its carton numbers from the Pallet Load ("1–80, 121–130"),
    for the export invoice; empty when nothing is loaded."""
    load = load_out(inv) if inv.pallets.exists() else None
    if not load:
        return {}
    spans: dict[int, list[list[int]]] = defaultdict(list)
    for r in load["rows"]:
        if r["first_carton"] is None:
            continue
        got = spans[r["line"]]
        if got and got[-1][1] + 1 == r["first_carton"]:
            got[-1][1] = r["last_carton"]
        else:
            got.append([r["first_carton"], r["last_carton"]])
    return {
        line: ", ".join(f"{a}–{b}" if b > a else f"{a}" for a, b in got)
        for line, got in spans.items()
    }


def problems(inv: SalesInvoice) -> list[str]:
    """Loaded more than the invoice sends (lines changed after loading)."""
    if not inv.pallets.exists():
        return []
    load = load_out(inv)
    out = [
        f"Line {c['position']}, {c['item_name']}: {c['on_pallets']} {c['unit_name']} is on "
        f'pallets but the invoice sends {c["sent"]}. Change "Pallet Load".'
        for c in load["check"]
        if c["over"]
    ]
    lines = {L.ln.pk: L for L in _lines(inv).values()}
    for b in load["batches"]:
        L = lines.get(b["line"])
        if L is None or not b["batch_number"]:
            continue
        have = next((x["qty"] for x in L.batches.values() if x["number"] == b["batch_number"]), 0)
        if Decimal(b["qty"]) > have:
            out.append(
                f"{L.item.name}, batch {b['batch_number']}: {b['qty']} {L.unit} on pallets "
                f'but {_plain(have)} goes out. Change "Pallet Load".'
            )
    return out


class RowSerializer(serializers.Serializer):
    pallet_no = serializers.IntegerField(min_value=1, max_value=999)
    line = serializers.IntegerField()
    batch = serializers.IntegerField(required=False, allow_null=True)
    qty = serializers.DecimalField(max_digits=18, decimal_places=6, min_value=ZERO)


class LoadSerializer(serializers.Serializer):
    load_type = serializers.ChoiceField(choices=["pallet", LOOSE], required=False)
    pallet_kg = serializers.DecimalField(
        max_digits=18, decimal_places=6, required=False, allow_null=True, min_value=ZERO
    )
    sizes = serializers.DictField(
        child=serializers.CharField(max_length=30, allow_blank=True), required=False
    )
    rows = RowSerializer(many=True)


def save(inv: SalesInvoice, data: dict) -> None:
    by_line = {L.ln.pk: L for L in _lines(inv).values()}
    errors, kept = [], []
    for k, row in enumerate(data["rows"], start=1):
        L = by_line.get(row["line"])
        if L is None:
            errors.append(f"Row {k}: pick an item of this invoice.")
            continue
        if not row["qty"]:
            continue
        batch = row.get("batch")
        if L.batches and batch not in L.batches:
            errors.append(f"Row {k}, {L.item.name}: pick one of the batches going out.")
            continue
        if not L.batches:
            batch = None
        kept.append((row["pallet_no"], L, batch, row["qty"]))
    if errors:
        raise ValidationError({"rows": errors})
    # Numbered 1, 2, 3 … in the order given, with no gaps.
    order = {no: k for k, no in enumerate(sorted({p for p, *_ in kept}), start=1)}
    on: dict[int, Decimal] = defaultdict(lambda: ZERO)
    on_batch: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    for _, L, batch, qty in kept:
        on[L.ln.pk] += qty
        if batch:
            on_batch[(L.ln.pk, batch)] += qty
    over = [
        f"{L.item.name}: {_plain(on[L.ln.pk])} {L.unit} on pallets, "
        f"but the invoice sends {_plain(L.sent)}."
        for L in sorted(by_line.values(), key=lambda x: x.ln.position)
        if on[L.ln.pk] > L.sent
    ]
    for (line, batch), qty in on_batch.items():
        L = by_line[line]
        have = L.batches[batch]["qty"]
        if qty > have:
            over.append(
                f"{L.item.name}, batch {L.batches[batch]['number']}: {_plain(qty)} {L.unit} "
                f"on pallets, but {_plain(have)} goes out."
            )
    if over:
        raise ValidationError({"rows": over})
    inv.pallets.all().delete()
    SalesInvoicePallet.objects.bulk_create(
        SalesInvoicePallet(
            invoice=inv, pallet_no=order[p], note_line_id=L.ln.note_line_id, batch_id=b, qty=q
        )
        for p, L, b, q in kept
    )
    if "load_type" in data:
        inv.load_type = data["load_type"]
    inv.pallet_kg = data.get("pallet_kg")
    sizes = data.get("sizes") or {}
    inv.pallet_sizes = {
        str(order[int(k)]): v.strip()
        for k, v in sizes.items()
        if k.isdigit() and int(k) in order and v.strip()
    }
    inv.save(update_fields=["load_type", "pallet_kg", "pallet_sizes"])


class InvoicePalletsView(APIView):
    """POST: the invoice's Pallet Load, draft or submitted (it posts nothing)."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        from selling.invoices import _check, _fresh, _invoice

        _check(request, "create")
        inv = _invoice(request, pk, lock=True)
        if inv.status == SalesInvoice.CANCELLED:
            raise ValidationError({"detail": "This invoice is cancelled."})
        serializer = LoadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        save(inv, dict(serializer.validated_data))
        return Response(_fresh(inv))


# Prints --------------------------------------------------------------------------


def _pdf(request, body: bytes, name: str) -> HttpResponse:
    response = HttpResponse(body, content_type="application/pdf")
    how = "attachment" if request.query_params.get("download") == "1" else "inline"
    response["Content-Disposition"] = f'{how}; filename="{name}"'
    return response


def _loaded(inv: SalesInvoice) -> dict:
    load = load_out(inv)
    if not load["rows"]:
        raise ValidationError({"detail": 'Nothing loaded yet: fill "Pallet Load" first.'})
    return load


class InvoicePackingListView(APIView):
    """GET (&download=1): the Packing List by pallet or loading line."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from selling import export_packing
        from selling.invoices import _check, _invoice

        _check(request, "view")
        inv = _invoice(request, pk)
        body = export_packing.packing_pdf(export_packing.head(inv), _loaded(inv))
        return _pdf(request, body, f"Packing-List-{(inv.number or 'draft').replace('/', '-')}.pdf")


class InvoiceUnloadingView(APIView):
    """GET (&download=1): the Unloading Sheet for the buyer's warehouse."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from selling import export_packing
        from selling.invoices import _check, _invoice

        _check(request, "view")
        inv = _invoice(request, pk)
        body = export_packing.unloading_pdf(export_packing.head(inv), _loaded(inv))
        name = f"Unloading-Sheet-{(inv.number or 'draft').replace('/', '-')}.pdf"
        return _pdf(request, body, name)


class InvoicePalletLabelsView(APIView):
    """GET (&download=1): one A5 label per pallet (or loading line)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from selling import export_packing
        from selling.invoices import _check, _invoice

        _check(request, "view")
        inv = _invoice(request, pk)
        body = export_packing.labels_pdf(export_packing.head(inv), _loaded(inv))
        return _pdf(request, body, f"Pallet-Labels-{(inv.number or 'draft').replace('/', '-')}.pdf")
