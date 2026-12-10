"""Export sales orders under advance and EPCG licences (Sidharth, 2026-12-09,
preview mockups/so-export-licence/2).

* Only an order for an overseas customer is an export, and only then do its
  lines carry licences.
* Advance licence: a line's quantity may be split over several licences' export
  lines (Export S.No) by quantity. The split fills in by itself: the open
  licence whose export obligation ends first takes what it still has left, the
  next takes the rest, and what no licence has room for is a plain export
  (`fill`). Save refuses a split larger than the line, or a part larger than
  what that licence still has to export (`check`).
* "Left" = the obligation less what was exported (export invoices; with Sales
  invoices in the next step) less what other submitted export orders hold.
* EPCG: each line picks the licence its export counts for. Offered are the
  company's open EPCG licences whose "Products That Count" hold the item's
  full HSN; with exactly one, it fills in by itself.
* Nothing here posts to the books.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from buying.advance_licences import export_valid_till, exported, in_unit
from buying.models import AdvanceLicence, AdvanceLicenceExport, EpcgLicence
from core.models import Party

ZERO = Decimal("0")
TINY = Decimal("0.000001")


def is_export(party: Party | None) -> bool:
    return party is not None and party.gst_type == Party.OVERSEAS


def _plain(v: Decimal) -> str:
    return f"{v.normalize():f}"


def _q(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.001"))


# What submitted orders hold -----------------------------------------------------------


def _held_parts(export_line_ids=None, exclude_order: int | None = None):
    from selling.models import SalesOrder, SalesOrderLineLicence

    rows = SalesOrderLineLicence.objects.exclude(
        line__order__status__in=(SalesOrder.DRAFT, SalesOrder.CANCELLED, SalesOrder.ON_HOLD)
    )
    if export_line_ids is not None:
        rows = rows.filter(export_line_id__in=list(export_line_ids))
    if exclude_order:
        rows = rows.exclude(line__order_id=exclude_order)
    return rows.select_related("line__order__customer", "line__item", "line__unit", "export_line")


def part_held(part, shipped: Decimal = ZERO) -> Decimal:
    """What a part of a submitted order still holds, in its line's unit: what is
    not yet exported under it (`shipped`), and for a closed line only up to the
    share that went out."""
    ln = part.line
    held = part.qty
    if ln.closed_at is not None and ln.qty > 0:
        held = part.qty * min(ln.delivered_qty / ln.qty, Decimal("1"))
    return max(held - shipped, ZERO)


def on_order(export_line_ids, exclude_order: int | None = None) -> dict[int, Decimal]:
    """By export line id: what submitted export orders hold and have not yet
    exported (shipping bill typed), in the licence's unit."""
    parts = list(_held_parts(export_line_ids, exclude_order))
    shipped = shipped_by_part({p.line_id for p in parts})
    out: dict[int, Decimal] = {}
    for p in parts:
        held = part_held(p, shipped.get(p.pk, ZERO))
        q = in_unit(p.line.item_id, held, p.line.unit_id, p.export_line.unit_id)
        out[p.export_line_id] = out.get(p.export_line_id, ZERO) + q
    return out


def _epcg_on_order(licence_ids, exclude_order: int | None = None) -> dict[int, Decimal]:
    """By EPCG licence id: the order value (₹) of submitted export lines picked for
    it, less what has been exported (shipping bill typed)."""
    from selling.models import SalesOrder, SalesOrderLine

    out: dict[int, Decimal] = {}
    rows = list(
        SalesOrderLine.objects.filter(epcg_licence_id__in=list(licence_ids)).exclude(
            order__status__in=(SalesOrder.DRAFT, SalesOrder.CANCELLED, SalesOrder.ON_HOLD)
        )
    )
    if exclude_order:
        rows = [ln for ln in rows if ln.order_id != exclude_order]
    sent = shipped_qty({ln.pk for ln in rows})
    for ln in rows:
        if ln.qty <= 0:
            continue
        upto = ln.qty
        if ln.closed_at is not None:
            upto = min(ln.delivered_qty, ln.qty)
        left = max(upto - sent.get(ln.pk, ZERO), ZERO)
        value = ln.taxable * left / ln.qty
        out[ln.epcg_licence_id] = out.get(ln.epcg_licence_id, ZERO) + value
    return out


# What export invoices exported ------------------------------------------------------
#
# An export counts once its invoice is submitted and its shipping bill typed
# (Sidharth, 2026-12-09). An invoice line goes under its order line's licence
# parts in their order (the licence ending first first), as far as each part
# reaches; the rest of the line is a plain export.


def invoice_fob(inv) -> tuple[Decimal | None, Decimal | None]:
    """The invoice's FOB in its currency and in rupees: the invoice value at the
    customs rate, less freight and insurance. None without a rate."""
    if not inv.export_rate:
        return None, None
    value = inv.total / inv.export_rate
    fc = value - (inv.export_freight or ZERO) - (inv.export_insurance or ZERO)
    fc = max(fc, ZERO).quantize(Decimal("0.01"))
    return fc, (fc * inv.export_rate).quantize(Decimal("0.01"))


def line_fob(sl) -> tuple[Decimal, Decimal]:
    """An invoice line's share of the invoice FOB, by its value."""
    inv = sl.invoice
    fc, inr = invoice_fob(inv)
    if fc is None:
        return ZERO, ZERO
    total = sum((x.taxable for x in inv.lines.all()), ZERO)
    if total <= 0:
        return ZERO, ZERO
    return fc * sl.taxable / total, inr * sl.taxable / total


def _shipped_lines(order_line_ids):
    from selling.models import SalesInvoice, SalesInvoiceLine

    return (
        SalesInvoiceLine.objects.filter(
            note_line__order_line_id__in=list(order_line_ids),
            invoice__status=SalesInvoice.SUBMITTED,
        )
        .exclude(invoice__shipping_bill_no="")
        .select_related("invoice", "note_line__order_line", "item", "unit")
        .prefetch_related("invoice__lines")
        .order_by("invoice__shipping_bill_date", "invoice_id", "position")
    )


def shipped_qty(order_line_ids) -> dict[int, Decimal]:
    """By order line id: what was exported, in the order line's unit."""
    out: dict[int, Decimal] = {}
    if not order_line_ids:
        return out
    for sl in _shipped_lines(order_line_ids):
        ol = sl.note_line.order_line
        q = in_unit(sl.item_id, sl.qty, sl.unit_id, ol.unit_id)
        out[ol.pk] = out.get(ol.pk, ZERO) + q
    return out


def allocations(order_line_ids) -> list[dict]:
    """Each exported invoice line split over its order line's licence parts:
    {"part", "line" (invoice line), "qty" (order line's unit), "fob_fc", "fob_inr"}."""
    from selling.models import SalesOrderLineLicence

    if not order_line_ids:
        return []
    parts: dict[int, list] = {}
    for p in SalesOrderLineLicence.objects.filter(line_id__in=list(order_line_ids)).select_related(
        "line", "export_line__licence", "export_line__unit"
    ):
        parts.setdefault(p.line_id, []).append(p)
    room = {p.pk: p.qty for rows in parts.values() for p in rows}
    out = []
    for sl in _shipped_lines(order_line_ids):
        ol = sl.note_line.order_line
        whole = in_unit(sl.item_id, sl.qty, sl.unit_id, ol.unit_id)
        if whole <= 0:
            continue
        fc, inr = line_fob(sl)
        rest = whole
        for p in sorted(parts.get(ol.pk, []), key=lambda p: p.position):
            take = min(rest, room[p.pk])
            if take <= 0:
                continue
            room[p.pk] -= take
            rest -= take
            out.append(
                {
                    "part": p,
                    "line": sl,
                    "qty": take,
                    "fob_fc": fc * take / whole,
                    "fob_inr": inr * take / whole,
                }
            )
            if rest <= 0:
                break
    return out


def shipped_by_part(order_line_ids) -> dict[int, Decimal]:
    out: dict[int, Decimal] = {}
    for a in allocations(order_line_ids):
        out[a["part"].pk] = out.get(a["part"].pk, ZERO) + a["qty"]
    return out


def _licence_fc(a: dict, lic) -> Decimal:
    """An allocation's FOB in the licence's currency: as invoiced when the
    currencies agree, else through the licence's export rate."""
    inv = a["line"].invoice
    if inv.export_currency == lic.currency:
        return a["fob_fc"]
    if lic.export_rate:
        return a["fob_inr"] / lic.export_rate
    return ZERO


def advance_exported(lic: AdvanceLicence) -> dict[int, dict]:
    """By export line id: {"qty" (licence unit), "value_fc", "value_inr"}."""
    from selling.models import SalesOrderLineLicence

    lines = set(
        SalesOrderLineLicence.objects.filter(export_line__licence=lic).values_list(
            "line_id", flat=True
        )
    )
    out: dict[int, dict] = {}
    for a in allocations(lines):
        x = a["part"].export_line
        if x.licence_id != lic.pk:
            continue
        ol = a["part"].line
        row = out.setdefault(x.pk, {"qty": ZERO, "value_fc": ZERO, "value_inr": ZERO})
        row["qty"] += in_unit(ol.item_id, a["qty"], ol.unit_id, x.unit_id)
        row["value_fc"] += _licence_fc(a, lic)
        row["value_inr"] += a["fob_inr"]
    for row in out.values():
        row["qty"] = _q(row["qty"])
        row["value_fc"] = row["value_fc"].quantize(Decimal("0.01"))
        row["value_inr"] = row["value_inr"].quantize(Decimal("0.01"))
    return out


def _epcg_shipped(lic: EpcgLicence):
    from selling.models import SalesOrderLine

    ids = set(SalesOrderLine.objects.filter(epcg_licence=lic).values_list("pk", flat=True))
    return _shipped_lines(ids) if ids else []


def epcg_exported(lic: EpcgLicence) -> dict[int, Decimal]:
    """By financial year of the shipping bill: FOB ₹ of the exports picked for it."""
    from buying.epcg_licences import _fy

    out: dict[int, Decimal] = {}
    for sl in _epcg_shipped(lic):
        fy = _fy(sl.invoice.shipping_bill_date or sl.invoice.invoice_date)
        out[fy] = out.get(fy, ZERO) + line_fob(sl)[1]
    return {k: v.quantize(Decimal("0.01")) for k, v in out.items()}


def _sb(inv) -> str:
    day = f" · {inv.shipping_bill_date:%d-%m-%Y}" if inv.shipping_bill_date else ""
    return f"{inv.shipping_bill_no}{day}"


def exports_under_advance(lic: AdvanceLicence) -> list[dict]:
    """The licence page's "Exports Under This Licence": each exported invoice line."""
    from selling.models import SalesOrderLineLicence

    lines = set(
        SalesOrderLineLicence.objects.filter(export_line__licence=lic).values_list(
            "line_id", flat=True
        )
    )
    out = []
    for a in allocations(lines):
        x, ol, inv = a["part"].export_line, a["part"].line, a["line"].invoice
        if x.licence_id != lic.pk:
            continue
        out.append(
            {
                "invoice": inv.pk,
                "number": inv.number,
                "invoice_date": inv.invoice_date,
                "shipping_bill": _sb(inv),
                "customer_name": inv.customer.name,
                "serial": x.serial,
                "item_name": a["line"].item.name,
                "qty": str(_q(in_unit(ol.item_id, a["qty"], ol.unit_id, x.unit_id))),
                "unit_name": x.unit.short_name or x.unit.name,
                "fob_fc": str(_licence_fc(a, lic).quantize(Decimal("0.01"))),
                "fob_inr": str(a["fob_inr"].quantize(Decimal("0.01"))),
            }
        )
    return out


def exports_under_epcg(lic: EpcgLicence) -> list[dict]:
    out = []
    for sl in _epcg_shipped(lic):
        inv = sl.invoice
        fc, inr = line_fob(sl)
        out.append(
            {
                "invoice": inv.pk,
                "number": inv.number,
                "invoice_date": inv.invoice_date,
                "shipping_bill": _sb(inv),
                "customer_name": inv.customer.name,
                "item_name": sl.item.name,
                "hsn": sl.item.hsn,
                "qty": _plain(sl.qty),
                "unit_name": sl.unit.short_name or sl.unit.name,
                "currency": inv.export_currency,
                "fob_fc": str(fc.quantize(Decimal("0.01"))),
                "fob_inr": str(inr.quantize(Decimal("0.01"))),
            }
        )
    return out


def invoice_rows(inv) -> list[dict]:
    """The invoice's "Exports Counted On Licences": per advance licence export
    line and per EPCG licence, what this invoice exports under it (counted once
    the shipping bill is typed)."""
    from selling.models import SalesOrderLineLicence

    order_lines = {sl.note_line.order_line_id for sl in inv.lines.all()}
    mine = {sl.pk for sl in inv.lines.all()}
    rows: dict = {}
    if inv.shipping_bill_no and inv.status == inv.SUBMITTED:
        for a in allocations(order_lines):
            if a["line"].pk not in mine:
                continue
            x, ol = a["part"].export_line, a["part"].line
            r = rows.setdefault(
                ("a", x.pk),
                {
                    "kind": "advance",
                    "licence": x.licence_id,
                    "number": x.licence.number,
                    "what": f"{x.serial} · {x.description}",
                    "qty": ZERO,
                    "unit_name": x.unit.short_name or x.unit.name,
                    "fob_fc": ZERO,
                    "fob_inr": ZERO,
                },
            )
            r["qty"] += in_unit(ol.item_id, a["qty"], ol.unit_id, x.unit_id)
            r["fob_fc"] += a["fob_fc"]
            r["fob_inr"] += a["fob_inr"]
    else:
        # Not counted yet: what the lines will take, by the order's parts.
        for p in SalesOrderLineLicence.objects.filter(line_id__in=order_lines).select_related(
            "export_line__licence", "export_line__unit", "line"
        ):
            x = p.export_line
            rows.setdefault(
                ("a", x.pk),
                {
                    "kind": "advance",
                    "licence": x.licence_id,
                    "number": x.licence.number,
                    "what": f"{x.serial} · {x.description}",
                    "qty": None,
                    "unit_name": x.unit.short_name or x.unit.name,
                    "fob_fc": None,
                    "fob_inr": None,
                },
            )
    for sl in inv.lines.all():
        e = sl.note_line.order_line.epcg_licence
        if e is None:
            continue
        r = rows.setdefault(
            ("e", e.pk),
            {
                "kind": "epcg",
                "licence": e.pk,
                "number": e.number,
                "what": ", ".join(i.description for i in e.imports.all()),
                "qty": None,
                "unit_name": "",
                "fob_fc": ZERO,
                "fob_inr": ZERO,
            },
        )
        fc, inr = line_fob(sl)
        r["fob_fc"] += fc
        r["fob_inr"] += inr
    counted = bool(inv.shipping_bill_no) and inv.status == inv.SUBMITTED

    def cents(v):
        return None if v is None else str(v.quantize(Decimal("0.01")))

    return [
        {
            **r,
            "qty": None if r["qty"] is None else str(_q(r["qty"])),
            "fob_fc": cents(r["fob_fc"]),
            "fob_inr": cents(r["fob_inr"]),
            "counted": counted,
        }
        for r in rows.values()
    ]


# The pickers ----------------------------------------------------------------------


def _open_licences(company):
    from buying.advance_licences import _licences

    return list(_licences().filter(company=company, status=AdvanceLicence.OPEN))


def _epcg_licences(company):
    return list(
        EpcgLicence.objects.filter(company=company, status=EpcgLicence.OPEN)
        .prefetch_related("products", "imports", "extensions")
        .order_by("licence_date", "number")
    )


def options(company, day: datetime.date | None = None, exclude_order: int | None = None) -> dict:
    """The export lines of the company's open advance licences and its open EPCG
    licences, for the pickers on an export order line."""
    from buying.epcg_licences import obligation_ends

    licences = _open_licences(company)
    held = on_order([x.pk for lic in licences for x in lic.exports.all()], exclude_order)
    advance = []
    for lic in licences:
        till = export_valid_till(lic)
        if day and day > till:
            continue
        done = exported(lic)
        for x in lic.exports.all():
            left = x.qty - done.get(x.pk, {}).get("qty", ZERO) - held.get(x.pk, ZERO)
            advance.append(
                {
                    "id": x.pk,
                    "licence": lic.pk,
                    "number": lic.number,
                    "serial": x.serial,
                    "description": x.description,
                    "label": f"{lic.number} · {x.serial} {x.description}",
                    "items": [i.pk for i in x.items.all()],
                    "export_valid_till": till,
                    "unit": x.unit_id,
                    "unit_name": x.unit.short_name or x.unit.name,
                    "left_qty": str(_q(max(left, ZERO))),
                }
            )
    advance.sort(key=lambda r: (r["export_valid_till"], r["number"], r["serial"]))
    epcg = []
    for lic in _epcg_licences(company):
        till = obligation_ends(lic)
        if day and day > till:
            continue
        machine = ", ".join(i.description for i in lic.imports.all())
        epcg.append(
            {
                "id": lic.pk,
                "number": lic.number,
                "label": f"{lic.number} · {machine}" if machine else lic.number,
                "hsns": sorted({p.hsn for p in lic.products.all()}),
                "obligation_till": till,
            }
        )
    return {"advance": advance, "epcg": epcg}


def fill(company, day: datetime.date, lines: list[dict], exclude_order: int | None = None):
    """The split each line gets by itself: [{"parts": [{"export_line", "qty"}],
    "epcg": id | None}], lines taken in order so that earlier lines of the same
    order use up a licence first. `lines`: {"item": Item, "unit": id, "qty"}."""
    opts = options(company, day, exclude_order)
    left = {r["id"]: Decimal(r["left_qty"]) for r in opts["advance"]}
    out = []
    for line in lines:
        item, qty = line["item"], line["qty"]
        parts, rest = [], qty
        for r in opts["advance"]:
            if rest <= 0:
                break
            if item.pk not in r["items"] or left[r["id"]] <= 0:
                continue
            room = in_unit(item.pk, left[r["id"]], r["unit"], line["unit"])
            take = min(rest, room)
            if line.get("whole"):
                take = take.to_integral_value(rounding="ROUND_FLOOR")
            if take <= 0:
                continue
            parts.append({"export_line": r["id"], "qty": _plain(take)})
            left[r["id"]] -= in_unit(item.pk, take, line["unit"], r["unit"])
            rest -= take
        fits = [e["id"] for e in opts["epcg"] if item.hsn and item.hsn in e["hsns"]]
        out.append({"parts": parts, "epcg": fits[0] if len(fits) == 1 else None})
    return out


# Checking on Save and Submit -----------------------------------------------------


def check(
    order, party, rows: list, given: list[dict], old: dict | None = None, day=None
) -> list[str]:
    """Why the lines' licences cannot be kept, or []. `rows` are the new
    SalesOrderLine objects, `given` their parts and EPCG as sent: {"parts":
    [{"export_line": id, "qty"}], "epcg": id | None}. `old`: what the order
    held before, by export line id (in licence units) and EPCG ids, which may
    stay although the licence has since closed."""
    old = old or {"parts": {}, "epcg": set()}
    day = day or order.order_date
    errors: list[str] = []
    wanted = {int(p["export_line"]) for g in given for p in g["parts"]}
    epcg_ids = {int(g["epcg"]) for g in given if g.get("epcg")}
    if not wanted and not epcg_ids:
        return errors
    if not is_export(party):
        return ["Only an order for an overseas customer goes under an export licence."]
    lines = {
        x.pk: x
        for x in AdvanceLicenceExport.objects.filter(pk__in=wanted)
        .select_related("licence", "unit")
        .prefetch_related("items", "licence__extensions")
    }
    held = on_order(wanted, order.pk)
    done: dict[int, dict] = {}
    epcgs = {
        e.pk: e
        for e in EpcgLicence.objects.filter(pk__in=epcg_ids).prefetch_related(
            "products", "extensions"
        )
    }
    taking: dict[int, Decimal] = {}
    for n, (row, g) in enumerate(zip(rows, given, strict=True), start=1):
        total = ZERO
        seen = set()
        for p in g["parts"]:
            x = lines.get(int(p["export_line"]))
            qty = Decimal(str(p["qty"]))
            if x is None:
                errors.append(f"Line {n}: pick the advance licence again.")
                continue
            lic = x.licence
            if x.pk in seen:
                errors.append(f"Line {n}: licence {lic.number} S.No {x.serial} is there twice.")
                continue
            seen.add(x.pk)
            if qty <= 0:
                errors.append(f"Line {n}: give the quantity under licence {lic.number}.")
                continue
            total += qty
            if lic.company_id != order.company_id:
                errors.append(f"Line {n}: pick an advance licence of this company.")
                continue
            if not any(i.pk == row.item_id for i in x.items.all()):
                errors.append(
                    f"Line {n}: {row.item.name} is not linked to export S.No {x.serial} of "
                    f'advance licence {lic.number}; add it under "Our Items" on the licence first.'
                )
                continue
            in_lic = in_unit(row.item_id, qty, row.unit_id, x.unit_id)
            taking[x.pk] = taking.get(x.pk, ZERO) + in_lic
            if x.pk in old["parts"] and taking[x.pk] <= old["parts"][x.pk] + TINY:
                continue  # unchanged since it was accepted
            if lic.status != AdvanceLicence.OPEN:
                errors.append(f"Line {n}: advance licence {lic.number} is not open.")
                continue
            till = export_valid_till(lic)
            if day > till:
                errors.append(
                    f"Line {n}: advance licence {lic.number} counts exports only till "
                    f"{till:%d-%m-%Y}."
                )
                continue
            if lic.pk not in done:
                done[lic.pk] = exported(lic)
            left = x.qty - done[lic.pk].get(x.pk, {}).get("qty", ZERO) - held.get(x.pk, ZERO)
            if taking[x.pk] > left + TINY:
                unit = x.unit.short_name or x.unit.name
                errors.append(
                    f"Line {n}: advance licence {lic.number} S.No {x.serial} has only "
                    f"{_q(max(left, ZERO)).normalize():f} {unit} left to export; put the rest "
                    "under another licence or leave it as a plain export."
                )
        if total > row.qty + TINY:
            errors.append(
                f"Line {n}: the licences take {total.normalize():f}, more than the line's "
                f"{row.qty.normalize():f}."
            )
        e_id = g.get("epcg")
        if e_id:
            e = epcgs.get(int(e_id))
            if e is None or e.company_id != order.company_id:
                errors.append(f"Line {n}: pick an EPCG licence of this company.")
            elif e.pk in old["epcg"]:
                pass
            elif e.status != EpcgLicence.OPEN:
                errors.append(f"Line {n}: EPCG licence {e.number} is not open.")
            elif not row.item.hsn or row.item.hsn not in {p.hsn for p in e.products.all()}:
                errors.append(
                    f"Line {n}: HSN {row.item.hsn or '(none)'} of {row.item.name} is not on "
                    f'the "Products That Count" of EPCG licence {e.number}.'
                )
            else:
                from buying.epcg_licences import obligation_ends

                till = obligation_ends(e)
                if day > till:
                    errors.append(
                        f"Line {n}: EPCG licence {e.number} counts exports only till "
                        f"{till:%d-%m-%Y}."
                    )
    return errors


def held_before(order) -> dict:
    """What the order's lines held before this save, for `check`'s `old`."""
    parts: dict[int, Decimal] = {}
    epcg = set()
    if order.pk:
        for ln in order.lines.prefetch_related("licence_parts__export_line"):
            if ln.epcg_licence_id:
                epcg.add(ln.epcg_licence_id)
            for p in ln.licence_parts.all():
                q = in_unit(ln.item_id, p.qty, ln.unit_id, p.export_line.unit_id)
                parts[p.export_line_id] = parts.get(p.export_line_id, ZERO) + q
    return {"parts": parts, "epcg": epcg}


def check_submit(order) -> None:
    """Submit checks the stored split again: another order may have taken what
    was left since the draft was saved."""
    lines = list(order.lines.select_related("item", "unit").prefetch_related("licence_parts"))
    given = [
        {
            "parts": [
                {"export_line": p.export_line_id, "qty": p.qty} for p in ln.licence_parts.all()
            ],
            "epcg": ln.epcg_licence_id,
        }
        for ln in lines
    ]
    errors = check(order, order.customer.party, lines, given)
    if errors:
        raise ValidationError({"lines": errors})


# Showing ----------------------------------------------------------------------------


def line_out(ln) -> dict:
    return {
        "licence_parts": [
            {
                "export_line": p.export_line_id,
                "licence": p.export_line.licence_id,
                "number": p.export_line.licence.number,
                "serial": p.export_line.serial,
                "description": p.export_line.description,
                "qty": _plain(p.qty),
            }
            for p in ln.licence_parts.all()
        ],
        "epcg_licence": ln.epcg_licence_id,
        "epcg_number": ln.epcg_licence.number if ln.epcg_licence_id else "",
    }


def summary(order) -> dict:
    """The saved order's "Advance Licences On This Order" and "EPCG Licences On
    This Order"."""
    lines = [
        {
            "item": ln.item_id,
            "unit": ln.unit_id,
            "taxable": ln.taxable,
            "parts": [(p.export_line, p.qty) for p in ln.licence_parts.all()],
            "epcg": ln.epcg_licence,
        }
        for ln in order.lines.all()
    ]
    return work_out(lines, order.pk)


def draft_summary(company, lines: list[dict], exclude_order: int | None = None) -> dict:
    """The same for a form not yet saved; `lines`: {"item": Item, "unit", "qty",
    "rate", "parts": [{"export_line", "qty"}], "epcg"}. Licences of another
    company, and parts of an item not linked, are left out (Save says why)."""
    wanted = {int(p["export_line"]) for ln in lines for p in ln["parts"]}
    xs = {
        x.pk: x
        for x in AdvanceLicenceExport.objects.filter(pk__in=wanted, licence__company=company)
        .select_related("licence", "unit")
        .prefetch_related("items", "licence__extensions")
    }
    es = {
        e.pk: e
        for e in EpcgLicence.objects.filter(
            pk__in={int(ln["epcg"]) for ln in lines if ln.get("epcg")}, company=company
        ).prefetch_related("imports", "extensions", "products")
    }
    rows = []
    for ln in lines:
        item = ln["item"]
        parts = []
        for p in ln["parts"]:
            x = xs.get(int(p["export_line"]))
            qty = Decimal(str(p["qty"] or 0))
            if x is not None and qty > 0 and any(i.pk == item.pk for i in x.items.all()):
                parts.append((x, qty))
        rows.append(
            {
                "item": item.pk,
                "unit": ln["unit"],
                "taxable": (ln["qty"] * ln.get("rate", ZERO)).quantize(Decimal("0.01")),
                "parts": parts,
                "epcg": es.get(int(ln["epcg"])) if ln.get("epcg") else None,
            }
        )
    return work_out(rows, exclude_order)


def work_out(lines: list[dict], exclude_order: int | None) -> dict:
    from buying.epcg_licences import figures as epcg_figures

    mine: dict[int, Decimal] = {}
    export_lines: dict[int, AdvanceLicenceExport] = {}
    for ln in lines:
        for x, qty in ln["parts"]:
            export_lines[x.pk] = x
            mine[x.pk] = mine.get(x.pk, ZERO) + in_unit(ln["item"], qty, ln["unit"], x.unit_id)
    advance = []
    if export_lines:
        others = on_order(export_lines, exclude_order)
        done_by_lic: dict[int, dict] = {}
        for pk, x in sorted(
            export_lines.items(), key=lambda kv: (kv[1].licence.number, kv[1].serial)
        ):
            lic = x.licence
            if lic.pk not in done_by_lic:
                done_by_lic[lic.pk] = exported(lic)
            done = done_by_lic[lic.pk].get(pk, {}).get("qty", ZERO)
            after = x.qty - done - others.get(pk, ZERO) - mine[pk]
            advance.append(
                {
                    "licence": lic.pk,
                    "number": lic.number,
                    "serial": x.serial,
                    "description": x.description,
                    "export_valid_till": export_valid_till(lic),
                    "unit_name": x.unit.short_name or x.unit.name,
                    "obligation_qty": str(_q(x.qty)),
                    "obligation_fc": str(x.value_fc),
                    "currency": lic.currency,
                    "exported_qty": str(_q(done)),
                    "other_qty": str(_q(others.get(pk, ZERO))),
                    "this_qty": str(_q(mine[pk])),
                    "after_qty": str(_q(max(after, ZERO))),
                    "over": after < -TINY,
                    "done_share": str(
                        min((x.qty - max(after, ZERO)) / x.qty, Decimal("1")).quantize(
                            Decimal("0.0001")
                        )
                        if x.qty > 0
                        else ZERO
                    ),
                }
            )
    epcg_value: dict[int, Decimal] = {}
    epcg_lic: dict[int, EpcgLicence] = {}
    for ln in lines:
        e = ln["epcg"]
        if e is not None:
            epcg_lic[e.pk] = e
            epcg_value[e.pk] = epcg_value.get(e.pk, ZERO) + ln["taxable"]
    epcg = []
    if epcg_lic:
        others = _epcg_on_order(epcg_lic, exclude_order)
        for pk, lic in sorted(epcg_lic.items(), key=lambda kv: kv[1].number):
            f = epcg_figures(lic)
            after = f["obligation"] - f["counted"] - others.get(pk, ZERO) - epcg_value[pk]
            epcg.append(
                {
                    "licence": pk,
                    "number": lic.number,
                    "machine": ", ".join(i.description for i in lic.imports.all()),
                    "block_till": f["block_ends"],
                    "obligation": str(f["obligation"]),
                    "counted": str(f["counted"]),
                    "other": str(others.get(pk, ZERO).quantize(Decimal("0.01"))),
                    "this": str(epcg_value[pk]),
                    "after": str(max(after, ZERO).quantize(Decimal("0.01"))),
                    "done_share": str(
                        min(
                            (f["obligation"] - max(after, ZERO)) / f["obligation"], Decimal("1")
                        ).quantize(Decimal("0.0001"))
                        if f["obligation"] > 0
                        else ZERO
                    ),
                }
            )
    return {"advance": advance, "epcg": epcg}


# On the licence pages -------------------------------------------------------------


def orders_under_advance(lic: AdvanceLicence) -> list[dict]:
    """Submitted export orders with lines under this licence, with what each still holds."""
    out = []
    rows = list(_held_parts().filter(export_line__licence=lic).select_related("export_line__unit"))
    shipped = shipped_by_part({p.line_id for p in rows})
    for p in sorted(rows, key=lambda p: (p.line.order.order_date, p.line.order_id), reverse=True):
        o, ln, x = p.line.order, p.line, p.export_line
        out.append(
            {
                "order": o.pk,
                "number": o.number,
                "order_date": o.order_date,
                "customer_name": o.customer.name,
                "serial": x.serial,
                "item_name": ln.item.name,
                "qty": _plain(p.qty),
                "unit_name": ln.unit.short_name or ln.unit.name,
                "pending_qty": str(
                    _q(
                        in_unit(
                            ln.item_id, part_held(p, shipped.get(p.pk, ZERO)), ln.unit_id, x.unit_id
                        )
                    )
                ),
                "pending_unit": x.unit.short_name or x.unit.name,
            }
        )
    return out


def orders_under_epcg(lic: EpcgLicence) -> list[dict]:
    from selling.models import SalesOrder, SalesOrderLine

    rows = (
        SalesOrderLine.objects.filter(epcg_licence=lic)
        .exclude(order__status__in=(SalesOrder.DRAFT, SalesOrder.CANCELLED, SalesOrder.ON_HOLD))
        .select_related("order__customer", "item", "unit")
        .order_by("-order__order_date", "order_id", "position")
    )
    return [
        {
            "order": ln.order_id,
            "number": ln.order.number,
            "order_date": ln.order.order_date,
            "customer_name": ln.order.customer.name,
            "item_name": ln.item.name,
            "hsn": ln.item.hsn,
            "qty": _plain(ln.qty),
            "unit_name": ln.unit.short_name or ln.unit.name,
            "value": str(ln.taxable),
        }
        for ln in rows
    ]


def epcg_on_order(lic: EpcgLicence) -> Decimal:
    return _epcg_on_order([lic.pk]).get(lic.pk, ZERO).quantize(Decimal("0.01"))
