"""Item-wise Purchase Analysis over 2 to 5 years (Sidharth, 2026-12-07, preview
mockups/purchase-mis/2-item-wise-5-years-preview-v2): "Compare With" "Last 2 years"
to "Last 5 years".

One column per year, each the same days as the dates picked, holding the value, the
quantity or the average rate ("Year Columns Show"). Each line also carries, per year,
its bills, suppliers and main supplier, which the screen shows in rows under the same
year columns when the line is opened. Worked out afresh each time, as old years can
still change while the old books are brought in.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from rest_framework.exceptions import ValidationError

from buying import item_analysis as ia
from buying.purchase_mis_years import _growth, year_label, year_spans
from core import print_sizes as S

ZERO = Decimal("0")
SHOWS = {"value", "qty", "rate"}
WATCH = Decimal("5")  # % a year a rate or quantity may move before "Watch" names it
NEW_SHARE = Decimal("2")  # % of this year's value a new item must reach to be named


def _num(v) -> Decimal:
    return v if v is not None else ZERO


def _qty(v) -> str | None:
    if v is None:
        return None
    t = f"{v:f}"
    return t.rstrip("0").rstrip(".") if "." in t else t


def _main(g: dict) -> tuple[str, Decimal | None]:
    """The supplier with the most bill value in the line, and its share."""
    by: dict = defaultdict(lambda: ZERO)
    for x in g["rates"]:
        by[x["supplier"]] += x["value"]
    if not by:
        return "", None
    name, v = max(by.items(), key=lambda kv: kv[1])
    total = sum(by.values(), ZERO)
    return name, ((v * 100 / total).quantize(Decimal("1")) if total > 0 else None)


def _cell(g: dict | None) -> dict | None:
    if g is None:
        return None
    name, share = _main(g)
    return {
        "value": g["value"],
        "qty": g["qty"],
        "avg": g["avg"],
        "bills": len(g["bills"]),
        "suppliers": len(g["suppliers"]),
        "main": name,
        "main_share": share,
    }


def _first(cells: list, field: str) -> int | None:
    for i, c in enumerate(cells):
        if c is not None and c[field]:
            return i
    return None


def _grow(cells: list, field: str) -> str | None:
    i = _first(cells, field)
    last = cells[-1]
    if i is None or last is None or i == len(cells) - 1:
        return None
    return _growth(cells[i][field], last[field], len(cells) - 1 - i)


SORTS = {"item": "name", "group": "group", "growth": "growth_n", "share": "share"}


def years_analysis(company, params, n: int) -> dict:
    today = datetime.date.today()
    start = ia._day(params, "from") or today.replace(day=1)
    end = ia._day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    by = params.get("by", "item") or "item"
    if by not in ia.GROUPS:
        raise ValidationError({"by": [f"Pick one of {', '.join(sorted(ia.GROUPS))}."]})
    spans = year_spans(start, end, n)
    rolled, facts = [], []
    for a, b in spans:
        f = ia.facts(company, a, b, params)
        facts.append(f)
        rolled.append(ia._roll(f, by))
    keys: dict = {}
    for r in rolled:
        for k, g in r.items():
            keys[k] = g  # the latest year's names win
    totals = [sum((g["value"] for g in r.values()), ZERO) for r in rolled]
    rows = []
    for k, g in keys.items():
        cells = [_cell(r.get(k)) for r in rolled]
        last = cells[-1]
        growth = _grow(cells, "value")
        share = (
            (last["value"] * 100 / totals[-1]).quantize(Decimal("0.1"))
            if last and totals[-1]
            else ZERO
        )
        rows.append(
            {
                "key": g["key"],
                "item_id": g["item_id"],
                "unit_id": g["unit_id"],
                "code": g["code"],
                "name": g["name"],
                "group": g["group"],
                "unit": g["unit"],
                "items": len(g["items"]),
                "cells": cells,
                "growth": growth,
                "growth_n": None if growth is None else Decimal(growth),
                "qty_growth": _grow(cells, "qty"),
                "rate_growth": _grow(cells, "avg"),
                "share": share,
            }
        )
    every = list(rows)
    for name, fields in ia.SEARCHES.items():
        for word in ia.paging.words(params.get(name, "")):
            w = word.lower()
            rows = [g for g in rows if any(w in str(g[f] or "").lower() for f in fields)]
    rows.sort(
        key=lambda g: (-_num(g["cells"][-1] and g["cells"][-1]["value"]), str(g["name"]).lower())
    )
    key = params.get("sort", "")
    field = key.removeprefix("-")
    down = key.startswith("-")
    if field.startswith("y") and field[1:].isdigit() and int(field[1:]) < n:
        i = int(field[1:])
        what = {"value": "value", "qty": "qty", "rate": "avg"}[_show(params)]
        have = [g for g in rows if g["cells"][i] and g["cells"][i][what] is not None]
        empty = [g for g in rows if g not in have]
        have.sort(key=lambda g: g["cells"][i][what], reverse=down)
        rows = have + empty
    elif f := SORTS.get(field):
        have = [g for g in rows if g[f] not in (None, "")]
        empty = [g for g in rows if g[f] in (None, "")]
        have.sort(key=lambda g: g[f].lower() if isinstance(g[f], str) else g[f], reverse=down)
        rows = have + empty
    return {
        "start": start,
        "end": end,
        "by": by,
        "n": n,
        "spans": spans,
        "labels": [year_label(a, b) for a, b in spans],
        "every": every,
        "rows": rows,
        "totals": totals,
        "facts": facts,
    }


def _show(params) -> str:
    show = params.get("show", "value") or "value"
    if show not in SHOWS:
        raise ValidationError({"show": [f"Pick one of {', '.join(sorted(SHOWS))}."]})
    return show


def years_summary(a: dict) -> dict:
    every, totals, n, labels = a["every"], a["totals"], a["n"], a["labels"]
    counts = [sum(1 for g in every if g["cells"][i]) for i in range(n)]
    first = next((i for i, t in enumerate(totals) if t), None)
    # Items bought in every year: their average rate's growth, weighted by this year's value.
    same = [g for g in every if all(c and c["avg"] for c in g["cells"])]
    weight = sum((g["cells"][-1]["value"] for g in same), ZERO)
    rate = None
    if same and weight > 0:
        rate = (
            sum((Decimal(g["rate_growth"] or 0) * g["cells"][-1]["value"] for g in same), ZERO)
            / weight
        )
    new = [g for g in every if g["cells"][-1] and not any(g["cells"][:-1])]
    gone = [g for g in every if n > 1 and g["cells"][-2] and not g["cells"][-1]]
    tops = []
    for i in range(n):
        vals = sorted((g["cells"][i]["value"] for g in every if g["cells"][i]), reverse=True)
        top = sum(vals[:10], ZERO)
        tops.append(str((top * 100 / totals[i]).quantize(Decimal("1"))) if totals[i] else None)
    groups: dict = defaultdict(lambda: [ZERO] * n)
    for i, facts in enumerate(a["facts"]):
        for x in facts:
            groups[x["group"] or "No group"][i] += x["value"]
    ranked = sorted(groups.items(), key=lambda kv: (-kv[1][-1], kv[0]))
    by_group = [{"name": k, "values": v} for k, v in ranked[:6]]
    if len(ranked) > 6:
        rest = [sum((v[i] for _, v in ranked[6:]), ZERO) for i in range(n)]
        by_group.append({"name": "Others", "values": rest})
    watch = []
    for g in every:
        c = g["cells"]
        rg, qg = g["rate_growth"], g["qty_growth"]
        i = _first(c, "avg")
        if (
            rg
            and Decimal(rg) > WATCH
            and c[-1]
            and i is not None
            and _num(c[-1]["qty"]) < _num(c[i]["qty"])
        ):
            watch.append(
                {
                    "kind": "rate",
                    "label": "Rate up",
                    "name": g["name"],
                    "note": f"average rate up {rg}% a year (₹{ia._rate(c[i]['avg'])} in "
                    f"{labels[i]} to ₹{ia._rate(c[-1]['avg'])}) while the quantity fell",
                    "order": Decimal(rg),
                }
            )
        elif qg and Decimal(qg) < -WATCH:
            watch.append(
                {
                    "kind": "falling",
                    "label": "Falling",
                    "name": g["name"],
                    "note": f"quantity down {qg.lstrip('-')}% a year since "
                    f"{labels[_first(c, 'qty')]}",
                    "order": -Decimal(qg),
                }
            )
    for g in new:
        if g["share"] >= NEW_SHARE:
            watch.append(
                {
                    "kind": "new",
                    "label": "New",
                    "name": g["name"],
                    "note": f"first bought in {labels[-1]}, now {g['share']}% of purchases",
                    "order": g["share"],
                }
            )
    watch.sort(key=lambda w: -w["order"])
    if gone:
        big = sum(1 for g in gone if g["cells"][-2]["value"] >= 100000)
        watch.append(
            {
                "kind": "gone",
                "label": "Not bought",
                "name": f"{len(gone)} lines",
                "note": f"bought in {labels[-2]}, not in {labels[-1]}"
                + (f"; {big} of them over ₹1 L" if big else ""),
                "order": ZERO,
            }
        )
    return {
        "labels": labels,
        "first": first,
        "counts": counts,
        "count_growth": _growth(counts[first], counts[-1], n - 1 - first)
        if first is not None and first < n - 1
        else None,
        "values": [ia._money(t) if t else None for t in totals],
        "growth": _growth(totals[first], totals[-1], n - 1 - first)
        if first is not None and first < n - 1
        else None,
        "same_rate": None if rate is None else str(rate.quantize(Decimal("0.1"))),
        "same_items": len(same),
        "new": len(new),
        "new_value": ia._money(sum((g["cells"][-1]["value"] for g in new), ZERO)),
        "gone": len(gone),
        "tops": tops,
        "by_group": [
            {
                "name": x["name"],
                "values": [ia._money(v) if v else None for v in x["values"]],
                "growth": _grow([{"v": v} for v in x["values"]], "v"),
            }
            for x in by_group
        ],
        "watch": [{k: v for k, v in w.items() if k != "order"} for w in watch[:6]],
    }


def years_out(g: dict) -> dict:
    return {
        "key": g["key"],
        "item_id": g["item_id"],
        "unit_id": g["unit_id"],
        "code": g["code"],
        "name": g["name"],
        "group": g["group"],
        "unit": g["unit"],
        "items": g["items"],
        "years": [
            None
            if c is None
            else {
                "value": ia._money(c["value"]),
                "qty": _qty(c["qty"]),
                "avg": None if c["avg"] is None else ia._money(c["avg"]),
                "bills": c["bills"],
                "suppliers": c["suppliers"],
                "main": c["main"],
                "main_share": None if c["main_share"] is None else str(c["main_share"]),
            }
            for c in g["cells"]
        ],
        "growth": g["growth"],
        "qty_growth": g["qty_growth"],
        "rate_growth": g["rate_growth"],
        "share": str(g["share"]),
    }


def years_grid_pdf(
    company, title: str, lines: list[str], heads, body, shares, extra=(), total=True
):
    """A landscape year-column table (and smaller tables after it) on paper."""
    from reportlab.platypus import Spacer

    from buying.api import _letterhead
    from buying.payables_pdf import LEAF, _build, _grid, _heading, _Kit, _width
    from core import print_mark

    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3.6
    width = _width(True)
    story = [
        _heading(kit, _letterhead(company), title.upper(), lines, width),
        Spacer(1, S.GAP),
    ]
    rows = [[_pdf_cell(kit, *c) for c in r] for r in body]
    story.append(_grid(kit, heads, rows, [width * s for s in shares], total=total))
    cap = {"size": S.BOX_LABEL, "bold": True, "colour": LEAF}
    for name, h, b, s in extra:
        story += [Spacer(1, S.GAP), kit.p(name.upper(), **cap)]
        story.append(
            _grid(
                kit,
                h,
                [[_pdf_cell(kit, *c) for c in r] for r in b],
                [width * x for x in s],
                total=False,
            )
        )
    return _build(
        story,
        landscape=True,
        footer_text=f"{title} · {company.name} · {lines[0]}",
        mark=print_mark.mark(company),
        title=title,
    )


def _pdf_cell(kit, text, right=False, note="", tone=""):
    from buying.payables_pdf import INK, LEAF, RED, SUB

    ink = {"up": RED, "down": LEAF}.get(tone, INK)
    t = kit.t(text)
    if tone == "bold":
        t = f"<b>{t}</b>"
    if note:
        t += f'<br/><font size="{S.NOTE}" color="{SUB}">{kit.t(note)}</font>'
    return kit.p(
        t, size=kit.size, lead=kit.size * 1.25, colour=ink, align="right" if right else "left"
    )


def pct_cell(v: str | None) -> tuple:
    if not v:
        return ("", True)
    up = not v.startswith("-")
    return (f"{'▲' if up else '▼'} {v.lstrip('-')}%", True, "", "up" if up else "down")


def item_years_pdf(company, params, n: int) -> bytes:
    from core import printout

    a = years_analysis(company, params, n)
    rows = a["rows"]
    if len(rows) > ia.ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = years_summary(a)
    show = _show(params)
    labels = a["labels"]
    what = {"value": "Value ₹", "qty": "Quantity", "rate": "Avg Rate ₹"}[show]
    pick = {"value": "value", "qty": "qty", "rate": "avg"}[show]

    def fmt(c):
        if c is None or c[pick] is None:
            return ""
        return (
            printout.indian(ia._money(c[pick])) if pick != "qty" else printout.indian(_qty(c[pick]))
        )

    label = ia.BY_NAMES[a["by"]]
    heads = [(label, False), ("Unit", False)] + [(y, True) for y in labels]
    heads += [("A Year", True), ("Share", True)]
    body = []
    for g in rows:
        name = f"{g['code']} · {g['name']}" if g["code"] else (g["name"] or "None")
        note = g["group"] if a["by"] == "item" else f"{g['items']} items"
        growth = {"value": g["growth"], "qty": g["qty_growth"], "rate": g["rate_growth"]}[show]
        body.append(
            [(name, False, note), (g["unit"] or "mixed",)]
            + [(fmt(c), True) for c in g["cells"]]
            + [pct_cell(growth), (f"{g['share']}%", True)]
        )
    if show == "value":
        body.append(
            [(f"Total: {len(rows)} lines", False, "", "bold"), ("",)]
            + [(printout.indian(ia._money(t)) if t else "", True, "", "bold") for t in a["totals"]]
            + [pct_cell(s["growth"]), ("100%", True)]
        )
    rest = 1 - 0.3 - 0.05 - 0.08 - 0.06
    shares = [0.3, 0.05] + [rest / n] * n + [0.08, 0.06]
    gh = [("Item Group", False)] + [(y, True) for y in labels] + [("A Year", True)]
    gb = [
        [(x["name"],)]
        + [(printout.indian(v) if v else "", True) for v in x["values"]]
        + [pct_cell(x["growth"])]
        for x in s["by_group"]
    ]
    gs = [0.3] + [0.62 / n] * n + [0.08]
    lines = [
        f"{ia._dmy(a['start'])} to {ia._dmy(a['end'])}",
        f"and the same days of the {n - 1} years before",
        f"Year columns: {what}",
        f"Printed {ia._dmy(datetime.date.today())}",
    ]
    return years_grid_pdf(
        company,
        "Item-wise Purchase Analysis",
        lines,
        heads,
        body,
        shares,
        extra=[("By item group ₹", gh, gb, gs)],
        total=show == "value",
    )
