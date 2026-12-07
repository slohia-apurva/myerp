"""Supplier-wise Purchase Summary over 2 to 5 years (Sidharth, 2026-12-07, preview
mockups/purchase-mis/3-supplier-wise-5-years-preview-v2): "Compare With" "Last 2
years" to "Last 5 years".

One column per year of net purchases (bills less debit notes, before GST), each the
same days as the dates picked, for every supplier billed in any of the years, so one
that stopped shows with a blank this year. Each line carries per year its bills,
items, GST and debit notes; its Supplier Performance score and main item come when
the line is opened (?detail=<key>), shown in rows under the same year columns.
"""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Min
from rest_framework.exceptions import ValidationError

from buying import item_analysis as ia
from buying import supplier_summary as ss
from buying.item_analysis_years import pct_cell, years_grid_pdf
from buying.models import PurchaseInvoice
from buying.purchase_mis import fy_start
from buying.purchase_mis_years import _growth, year_label, year_spans
from core import india

ZERO = Decimal("0")
FAST = Decimal("50")  # % up on last year before "Watch" names a supplier
WATCH = Decimal("5")  # % a year down before "Watch" names a supplier


def _cell(g: dict | None) -> dict | None:
    if g is None:
        return None
    return {
        "net": g["net"],
        "bills": len(g["bills"]),
        "items": len(g["items"]),
        "gst": g["gst"],
        "notes": g["notes"],
    }


def _grow(values: list) -> str | None:
    first = next((i for i, v in enumerate(values) if v), None)
    if first is None or first == len(values) - 1 or not values[-1]:
        return None
    return _growth(values[first], values[-1], len(values) - 1 - first)


SORTS = {"supplier": "name", "state": "state", "since": "since", "growth": "growth_n"}


def years_data(company, params, n: int) -> dict:
    today = datetime.date.today()
    start = ia._day(params, "from") or today.replace(day=1)
    end = ia._day(params, "to") or today
    if end < start:
        raise ValidationError({"to": ["The end date is before the start date."]})
    same_pan = params.get("same_pan") == "1"
    spans = year_spans(start, end, n)
    rolled = [ss._roll(company, ss.figures(company, a, b, params), same_pan) for a, b in spans]
    keys: dict = {}
    for r in rolled:
        keys.update(r)
    firsts = dict(
        PurchaseInvoice.objects.filter(company=company, status=PurchaseInvoice.SUBMITTED)
        .values("supplier_id")
        .annotate(d=Min("posting_date"))
        .values_list("supplier_id", "d")
    )
    totals = [sum((g["net"] for g in r.values()), ZERO) for r in rolled]
    rows = []
    for k, g in keys.items():
        cells = [_cell(r.get(k)) for r in rolled]
        nets = [c["net"] if c else None for c in cells]
        growth = _grow(nets)
        since = min((firsts[i] for i in g["ids"] if i in firsts), default=None)
        last = cells[-1]
        rows.append(
            {
                "key": k,
                "ids": g["ids"],
                "name": g["name"],
                "names": g["names"],
                "gstin": g["gstin"],
                "pan": g["pan"],
                "state": g["state"],
                "state_code": g["state_code"],
                "since_date": since,
                "since": year_label(fy_start(since), fy_start(since)) if since else "",
                "cells": cells,
                "growth": growth,
                "growth_n": None if growth is None else Decimal(growth),
                "share": (last["net"] * 100 / totals[-1]).quantize(Decimal("0.1"))
                if last and totals[-1]
                else ZERO,
            }
        )
    every = list(rows)
    for word in ia.paging.words(params.get("supplier", "")):
        w = word.lower()
        rows = [
            g for g in rows if any(w in str(g[f] or "").lower() for f in ("name", "gstin", "pan"))
        ]
    for word in ia.paging.words(params.get("state_text", "")):
        rows = [g for g in rows if word.lower() in g["state"].lower()]
    rows.sort(
        key=lambda g: (-(g["cells"][-1]["net"] if g["cells"][-1] else ZERO), g["name"].lower())
    )
    key = params.get("sort", "")
    field, down = key.removeprefix("-"), key.startswith("-")
    if field.startswith("y") and field[1:].isdigit() and int(field[1:]) < n:
        i = int(field[1:])
        have = [g for g in rows if g["cells"][i]]
        empty = [g for g in rows if not g["cells"][i]]
        have.sort(key=lambda g: g["cells"][i]["net"], reverse=down)
        rows = have + empty
    elif field == "share":
        rows.sort(key=lambda g: g["share"], reverse=down)
    elif f := SORTS.get(field):
        if f == "since":
            f = "since_date"
        have = [g for g in rows if g[f] not in (None, "")]
        empty = [g for g in rows if g[f] in (None, "")]
        have.sort(key=lambda g: g[f].lower() if isinstance(g[f], str) else g[f], reverse=down)
        rows = have + empty
    return {
        "start": start,
        "end": end,
        "n": n,
        "spans": spans,
        "labels": [year_label(a, b) for a, b in spans],
        "every": every,
        "rows": rows,
        "totals": totals,
        "home": company.state_code,
    }


def years_summary(a: dict) -> dict:
    every, totals, n, labels = a["every"], a["totals"], a["n"], a["labels"]
    counts = [sum(1 for g in every if g["cells"][i]) for i in range(n)]
    first = next((i for i, t in enumerate(totals) if t), None)
    new = [g for g in every if g["cells"][-1] and not any(g["cells"][:-1])]
    stopped = [g for g in every if n > 1 and g["cells"][-2] and not g["cells"][-1]]
    tops = []
    for i in range(n):
        vals = sorted((g["cells"][i]["net"] for g in every if g["cells"][i]), reverse=True)
        tops.append(
            str((sum(vals[:5], ZERO) * 100 / totals[i]).quantize(Decimal("1")))
            if totals[i]
            else None
        )
    states: dict = defaultdict(lambda: [ZERO] * n)
    for g in every:
        for i, c in enumerate(g["cells"]):
            if c:
                states[g["state_code"]][i] += c["net"]
    ranked = sorted(states.items(), key=lambda kv: -kv[1][-1])
    by_state = [
        {
            "name": india.STATES.get(code, "") or "No state",
            "home": code == a["home"],
            "values": [ia._money(v) if v else None for v in vals],
            "growth": _grow(vals),
        }
        for code, vals in ranked[:6]
    ]
    if len(ranked) > 6:
        rest = [sum((v[i] for _, v in ranked[6:]), ZERO) for i in range(n)]
        by_state.append(
            {
                "name": "Others",
                "home": False,
                "values": [ia._money(v) if v else None for v in rest],
                "growth": _grow(rest),
            }
        )
    watch = []
    money = ia._rate
    for g in every:
        c = g["cells"]
        if n > 1 and c[-1] and c[-2] and c[-2]["net"] > 0:
            up = (c[-1]["net"] - c[-2]["net"]) * 100 / c[-2]["net"]
            if up > FAST and g["share"] >= 1:
                watch.append(
                    {
                        "kind": "fast",
                        "label": "Growing fast",
                        "name": g["name"],
                        "note": f"₹{money(c[-2]['net'])} to ₹{money(c[-1]['net'])} on "
                        f"{labels[-2]}; check its terms and a second source",
                        "order": up,
                    }
                )
                continue
        if g["growth_n"] is not None and g["growth_n"] < -WATCH and c[-1]:
            watch.append(
                {
                    "kind": "falling",
                    "label": "Falling",
                    "name": g["name"],
                    "note": f"down {str(g['growth']).lstrip('-')}% a year",
                    "order": -g["growth_n"],
                }
            )
    watch.sort(key=lambda w: -w["order"])
    if first is not None and first < n - 1 and totals[first] and totals[-1]:
        big = max(every, key=lambda g: g["cells"][-1]["net"] if g["cells"][-1] else ZERO)
        was = big["cells"][first]
        then = (was["net"] * 100 / totals[first]).quantize(Decimal("0.1")) if was else ZERO
        if big["cells"][-1] and big["share"] - then >= 2:
            watch.insert(
                0,
                {
                    "kind": "one",
                    "label": "One supplier",
                    "name": big["name"],
                    "note": f"share up from {then}% in {labels[first]} to {big['share']}%",
                    "order": ZERO,
                },
            )
    if stopped:
        stopped.sort(key=lambda g: -g["cells"][-2]["net"])
        names = ", ".join(f"{g['name']} ₹{money(g['cells'][-2]['net'])}" for g in stopped[:3])
        watch.append(
            {
                "kind": "stopped",
                "label": "Stopped",
                "name": f"{len(stopped)} suppliers",
                "note": f"billed in {labels[-2]}, none in {labels[-1]}: {names}"
                + (", …" if len(stopped) > 3 else ""),
                "order": ZERO,
            }
        )
    grow = first is not None and first < n - 1
    return {
        "labels": labels,
        "first": first,
        "counts": counts,
        "count_growth": _growth(counts[first], counts[-1], n - 1 - first) if grow else None,
        "values": [ia._money(t) if t else None for t in totals],
        "growth": _growth(totals[first], totals[-1], n - 1 - first) if grow else None,
        "new": len(new),
        "new_value": ia._money(sum((g["cells"][-1]["net"] for g in new), ZERO)),
        "new_share": str(
            (sum((g["cells"][-1]["net"] for g in new), ZERO) * 100 / totals[-1]).quantize(
                Decimal("0.1")
            )
        )
        if totals[-1]
        else None,
        "stopped": len(stopped),
        "stopped_value": ia._money(sum((g["cells"][-2]["net"] for g in stopped), ZERO)),
        "tops": tops,
        "by_state": by_state,
        "watch": [{k: v for k, v in w.items() if k != "order"} for w in watch[:6]],
    }


def years_out(g: dict) -> dict:
    return {
        "key": g["key"],
        "ledger_id": g["ids"][0],
        "ids": g["ids"],
        "name": g["name"],
        "names": g["names"],
        "gstin": g["gstin"],
        "state": g["state"],
        "since": g["since"],
        "years": [
            None
            if c is None
            else {
                "net": ia._money(c["net"]),
                "bills": c["bills"],
                "items": c["items"],
                "gst": ia._money(c["gst"]),
                "notes": ia._money(c["notes"]),
            }
            for c in g["cells"]
        ],
        "growth": g["growth"],
        "share": str(g["share"]),
    }


def detail(company, a: dict, key: str, params) -> list[dict]:
    """Per year for one line: its Supplier Performance score and its main item."""
    from buying import supplier_performance as sp

    g = next((x for x in a["every"] if x["key"] == key), None)
    if g is None:
        return []
    asked = {
        "notes": params.get("notes", "1"),
        "expense": "1" if params.get("direct", "1") == "1" else "0",
        "branch": params.get("branch", ""),
        "group": params.get("group", ""),
    }
    out = []
    for (start, end), c in zip(a["spans"], g["cells"], strict=True):
        if c is None:
            out.append(None)
            continue
        lines = []
        for pk in g["ids"]:
            lines += ia.facts(company, start, end, {**asked, "supplier": str(pk)})
        items = ia._roll(lines, "item")
        top = max(items.values(), key=lambda x: x["value"], default=None)
        # The score of the supplier's biggest ledger (one ledger unless PANs are joined).
        perf = sp.facts(
            company, start, end, {"branch": asked["branch"], "supplier": str(g["ids"][0])}
        )
        s = perf.get(g["ids"][0])
        score = s["score"] if s else None
        out.append(
            {
                "main_item": top["name"] if top else "",
                "score": score,
                "grade": sp.grade(score) if score is not None else "",
            }
        )
    return out


def supplier_years_pdf(company, params, n: int) -> bytes:
    from core import printout

    a = years_data(company, params, n)
    rows = a["rows"]
    if len(rows) > ss.ALL_LIMIT:
        raise ValidationError({"detail": f"{len(rows):,} lines is too many to print."})
    s = years_summary(a)
    labels = a["labels"]
    heads = [("Supplier", False), ("State", False), ("With Us Since", True)]
    heads += [(y, True) for y in labels] + [("A Year", True), ("Share", True)]
    body = []
    for g in rows:
        body.append(
            [(g["name"], False, g["gstin"]), (g["state"],), (g["since"], True)]
            + [(printout.indian(ia._money(c["net"])) if c else "", True) for c in g["cells"]]
            + [pct_cell(g["growth"]), (f"{g['share']}%", True)]
        )
    sums = [sum((g["cells"][i]["net"] for g in rows if g["cells"][i]), ZERO) for i in range(n)]
    body.append(
        [(f"Total: {len(rows)} suppliers", False, "", "bold"), ("",), ("",)]
        + [(printout.indian(ia._money(t)) if t else "", True, "", "bold") for t in sums]
        + [pct_cell(_grow(sums)), ("100%", True)]
    )
    rest = 1 - 0.26 - 0.1 - 0.08 - 0.08 - 0.06
    shares = [0.26, 0.1, 0.08] + [rest / n] * n + [0.08, 0.06]
    sh = [("State", False)] + [(y, True) for y in labels] + [("A Year", True)]
    sb = [
        [(x["name"],)]
        + [(printout.indian(v) if v else "", True) for v in x["values"]]
        + [pct_cell(x["growth"])]
        for x in s["by_state"]
    ]
    lines = [
        f"{ia._dmy(a['start'])} to {ia._dmy(a['end'])}",
        f"and the same days of the {n - 1} years before",
        "Net purchases: bills less debit notes, before GST",
        f"Printed {ia._dmy(datetime.date.today())}",
    ]
    return years_grid_pdf(
        company,
        "Supplier-wise Purchase Summary",
        lines,
        heads,
        body,
        shares,
        extra=[("By state ₹", sh, sb, [0.3] + [0.62 / n] * n + [0.08])],
    )
