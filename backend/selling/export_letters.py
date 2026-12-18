"""Shipping Instructions to the customs agent and forwarder, and the bank's
Export Bill for Collection with its Bill of Exchange (Sidharth, 2026-12-17,
previews mockups/export-docs/5 and 6). Printed from an export invoice; nothing
is stored but what the invoice's "Export Details" and "Shipment" already hold.

The instructions give the agent everything for the shipping bill (IEC, GSTIN,
AD code, LUT, FOB, and per line the scheme: which advance licence and S.No takes
how much, what goes on a free shipping bill, EPCG) and the bill of lading
wording, so nothing is typed from memory. The bank letter is only for D/P, D/A
or LC: documents to send, where the money comes, and the e-BRC note; the bill
of exchange prints FIRST and SECOND on page 2.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from rest_framework.exceptions import ValidationError
from rest_framework.views import APIView

from buying.advance_licences import in_unit
from buying.po_pdf import CARD, DEEP, LEAF, MUTED
from core import print_sizes as S
from core import words
from core.api import Signed
from core.models import Certificate, Currency, Party
from selling.export_packing import _boxes, _document, _grid_style, _num, _qty
from selling.invoice_pallets import _pdf

ZERO = Decimal("0")
CENT = Decimal("0.01")
# Incoterms where we pay the sea freight: the bill of lading says "Prepaid".
PREPAID = {"CFR", "CIF", "CPT", "CIP", "DAP", "DPU", "DDP"}
COLLECTION = (Party.DP, Party.DA, Party.LC)


def _dmy(day) -> str:
    if not day:
        return ""
    if isinstance(day, str):
        y, m, d = day[:10].split("-")
        return f"{d}-{m}-{y}"
    return f"{day:%d-%m-%Y}"


def _fc(v) -> str:
    return _num(Decimal(str(v or 0)).quantize(CENT), 2)


def _party_place(p: Party | None) -> tuple[str, str, str]:
    """A party's name, one-line address and email."""
    if p is None:
        return "", "", ""
    a = p.addresses.order_by("-is_billing", "id").first()
    address = ""
    if a is not None:
        address = ", ".join(
            x
            for x in [
                ", ".join(y.strip() for y in a.address.split("\n") if y.strip()),
                " ".join(x for x in [a.city, a.pincode] if x),
                a.country if a.country and a.country != "India" else "",
            ]
            if x
        )
    c = p.contacts.order_by("-is_primary", "id").first()
    return p.name, address, (c.email if c is not None else "")


def _order_terms(inv) -> tuple[dict, Party]:
    from selling.invoices import notes_of, orders_of

    orders = orders_of(notes_of(inv))
    od = (orders[0].export_details if orders else None) or {}
    party = inv.customer.party
    if not od.get("payment"):
        od = {
            **od,
            "payment": party.export_payment,
            "payment_days": party.export_payment_days,
            "advance_percent": od.get("advance_percent") or party.advance_percent,
        }
    return od, party


def _schemes(sl, taken: dict[int, Decimal]) -> list[tuple[str, Decimal]]:
    """How one invoice line goes on the shipping bill: per advance licence part
    what it takes (in the stock unit), the rest on a free shipping bill; EPCG
    counts the whole line. `taken` carries what earlier lines and invoices used."""
    from selling.export_licences import allocations

    ol = sl.note_line.order_line
    item = sl.item
    stock = item.stock_unit_id
    whole = in_unit(item.pk, sl.qty, sl.unit_id, ol.unit_id)
    rows, rest = [], whole
    for p in ol.licence_parts.select_related("export_line__licence").order_by("position"):
        if p.pk not in taken:
            used = sum(
                (
                    a["qty"]
                    for a in allocations({ol.pk})
                    if a["part"].pk == p.pk and a["line"].invoice_id != sl.invoice_id
                ),
                ZERO,
            )
            taken[p.pk] = used
        room = p.qty - taken[p.pk]
        take = min(rest, room)
        if take <= 0:
            continue
        taken[p.pk] += take
        rest -= take
        x = p.export_line
        rows.append(
            (
                f"Advance Authorisation <b>{x.licence.number}</b> · S.No {x.serial}",
                in_unit(item.pk, take, ol.unit_id, stock),
            )
        )
        if rest <= 0:
            break
    if rows and rest > 0:
        rows.append(("Free shipping bill (no scheme)", in_unit(item.pk, rest, ol.unit_id, stock)))
    if ol.epcg_licence_id:
        also = " (also counts)" if rows else ""
        rows.append(
            (
                f"EPCG <b>{ol.epcg_licence.number}</b>{also}",
                in_unit(item.pk, whole, ol.unit_id, stock),
            )
        )
    if not rows:
        rows.append(("Free shipping bill (no scheme)", in_unit(item.pk, whole, ol.unit_id, stock)))
    return rows


def instructions_data(inv) -> dict:
    from selling.export_invoice import SIZES, export_data, shipment_out
    from selling.export_licences import line_fob
    from selling.proforma import payment_terms

    d = export_data(inv)
    b = d["boxes"]
    ship = shipment_out(inv)
    od, party = _order_terms(inv)
    lh = d["letterhead"]
    code = d["currency"]
    agent = Party.objects.filter(pk=ship.get("customs_agent") or 0).first()
    forwarder = Party.objects.filter(pk=ship.get("forwarder") or 0).first()
    bank = inv.company.payment_ledger
    lut = d["lut"]
    lines, taken, licences, epcg = [], {}, set(), False
    rows = inv.lines.select_related(
        "item__stock_unit", "unit", "note_line__order_line__epcg_licence"
    ).order_by("position")
    for sl in rows:
        fc, _ = line_fob(sl)
        stock_qty = in_unit(sl.item_id, sl.qty, sl.unit_id, sl.item.stock_unit_id)
        unit = sl.item.stock_unit.short_name or sl.item.stock_unit.name
        schemes = _schemes(sl, taken)
        for text, _q in schemes:
            if text.startswith("Advance"):
                licences.add(text.split("<b>")[1].split("</b>")[0])
            if text.startswith("EPCG"):
                epcg = True
        lines.append(
            {
                "n": sl.position,
                "name": sl.item.export_description or sl.item.name,
                "code": sl.item.item_number,
                "hsn": sl.item.hsn,
                "qty": f"{_qty(stock_qty)} {unit}",
                "fob": fc.quantize(CENT, rounding=ROUND_HALF_UP),
                "schemes": [(t, f"{_qty(q)} {unit}") for t, q in schemes],
            }
        )
    incoterm = inv.export_terms or od.get("incoterm") or ""
    cons_bl = party.bl_consignee.strip() or ", ".join(
        [b["consignee"][0], *[x for x in b["consignee"][1] if x][:2]]
    )
    notify = " ".join(x.strip() for x in (party.notify_party or "").split("\n") if x.strip())
    size = dict(SIZES).get(ship.get("container_size", ""), "")
    container = " · ".join(x for x in [size and f"1 × {size}", ship.get("container_no", "")] if x)
    names = list(dict.fromkeys(ln["name"].split(",")[0] for ln in lines))
    heads = sorted({(ln["hsn"] or "")[:4] for ln in lines if ln["hsn"]})
    description = " · ".join(
        x
        for x in [
            f"{d['total_pkgs']} {d['pkg_unit']} said to contain "
            + "; ".join(names[:3])
            + (f", HS {', '.join(heads)}" if heads else ""),
            *[p for p in d["packing"].split(" · ")[1:]],
            "Shipped on board",
            d["marks"] and "Marks " + " / ".join(d["marks"]),
        ]
        if x
    )
    docs = set(party.export_documents or [])
    enclosed = [
        ("Export Invoice (2)", True),
        ("Packing List (2)", True),
        ("LUT copy", bool(lut)),
        (f"Advance Authorisation copies ({len(licences)})", bool(licences)),
        ("EPCG copy", epcg),
        ("Certificate of origin request", "origin" in docs),
        ("Phytosanitary certificate request", "phyto" in docs),
        ("Health certificate request", "health" in docs),
    ]
    rcmc = (
        Certificate.objects.filter(company=inv.company, kind=Certificate.RCMC)
        .order_by("-id")
        .first()
    )
    agent_name, agent_addr, agent_mail = _party_place(agent)
    fwd_name, _fwd_addr, _fwd_mail = _party_place(forwarder)
    return {
        "letterhead": lh,
        "rcmc": rcmc and " ".join(x for x in [rcmc.issued_by, rcmc.number] if x),
        "number": d["number"],
        "date": d["date"],
        "status": d["status"],
        "agent": (agent_name, " · ".join(x for x in [agent_addr, agent_mail] if x)),
        "forwarder": (
            fwd_name,
            " · ".join(
                x
                for x in [
                    ship.get("booking_no") and f"Booking {ship['booking_no']}",
                    b["vessel"],
                    ship.get("cut_off") and f"cut-off {ship['cut_off']}",
                ]
                if x
            ),
        ),
        "facts": [
            ("Exporter IEC", lh.get("iec") or ""),
            ("GSTIN", lh.get("gstin") or ""),
            (
                "AD Code",
                " · ".join(x for x in [bank and bank.ad_code, bank and bank.bank_name] if x),
            ),
            ("LUT ARN", lut and f"{lut['number']} · {lut['from']}" or "Not on file"),
            ("Invoice", f"{d['number']} · {d['date']}"),
            ("Terms · Currency", f"{incoterm or '–'} · {code} @ {d['rate'].normalize():f}"),
            ("Invoice Value", f"{code} {_fc(d['total_fc'])}"),
            ("Freight · Insurance", f"{code} {_fc(d['freight'])} · {_fc(d['insurance'])}"),
            ("FOB Value", f"{code} {_fc(d['fob'])}"),
            ("Nature Of Payment", payment_terms(od) or "–"),
            ("RoDTEP", "Claim: Yes" if d["rodtep"] else "Claim: No"),
            ("Port Of Loading", b["port_of_loading"]),
        ],
        "currency": code,
        "lines": lines,
        "fob_total": d["fob"],
        "bl": {
            "shipper": f"{lh['name']}, "
            + ", ".join(
                x
                for x in [
                    ", ".join(y.strip() for y in (lh.get("address") or "").split("\n") if y),
                    " ".join(x for x in [lh.get("city"), lh.get("pincode")] if x),
                    "India",
                    lh.get("iec") and f"IEC {lh['iec']}",
                ]
                if x
            ),
            "consignee": cons_bl,
            "consignee_note": "from the customer's export settings"
            if party.bl_consignee.strip()
            else "the buyer",
            "notify": notify or "Same as consignee",
            "freight": "Prepaid" if incoterm in PREPAID else "Collect",
            "originals": f"{party.bl_originals} · {party.bl_originals} non-negotiable",
            "container": container,
            "seal": ship.get("seal_no", ""),
            "description": description,
        },
        "enclosed": enclosed,
    }


def _band(h: dict, title: str):
    """Our letterhead on the left, the title, number and date on the right."""

    def band(k, width):
        from reportlab.platypus import Paragraph, Table, TableStyle

        lh = h["letterhead"]
        addr = k.style("a", S.ADDRESS + 1, colour=MUTED)
        left = [Paragraph(f"<b>{k.t(lh['name'])}</b>", k.style("cn", S.COMPANY + 2, True))]
        place = ", ".join(
            x
            for x in [
                ", ".join(y.strip() for y in (lh.get("address") or "").split("\n") if y.strip()),
                " ".join(x for x in [lh.get("city"), lh.get("pincode")] if x),
                lh.get("state"),
                "India",
            ]
            if x
        )
        left.append(Paragraph(k.t(place), addr))
        contact = " · ".join(
            x for x in [lh.get("phone") and f"Ph {lh['phone']}", lh.get("email")] if x
        )
        if contact:
            left.append(Paragraph(k.t(contact), addr))
        facts = [
            ("GSTIN", lh.get("gstin")),
            ("PAN", lh.get("pan")),
            ("IEC", lh.get("iec")),
            ("CIN", lh.get("cin")),
            ("FSSAI", lh.get("fssai")),
            ("RCMC", h.get("rcmc")),
        ]
        line = " · ".join(f"<b>{a}</b> {k.t(v)}" for a, v in facts if v)
        if line:
            left.append(Paragraph(line, addr))
        right = [
            Paragraph(k.t(title), k.style("t", S.TITLE + 2, True, DEEP, "right")),
            Paragraph(f"<b>{k.t(h['number'])}</b>", k.style("n", S.NUMBER, True, align="right")),
            Paragraph(k.t(f"Date {h['date']}"), k.style("d", S.BODY + 1, align="right")),
        ]
        tb = Table([[left, right]], colWidths=[width * 0.62, width * 0.38])
        tb.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LINEBELOW", (0, 0), (-1, -1), 1.5, k.c(LEAF)),
                ]
            )
        )
        return tb

    return band


def _label(k, text: str):
    from reportlab.platypus import Paragraph

    return Paragraph(k.t(text).upper(), k.style("sec", S.BOX_LABEL + 1, True, DEEP))


def instructions_pdf(h: dict) -> bytes:
    def story(k, width):
        from reportlab.platypus import KeepTogether, Paragraph, Spacer, Table, TableStyle

        out = [Spacer(1, S.GAP)]
        out += _boxes(
            k,
            width,
            [
                [
                    ("To (Customs Agent)", h["agent"][0] or "Not picked yet", h["agent"][1]),
                    ("Forwarder", h["forwarder"][0] or "Not picked yet", h["forwarder"][1]),
                ]
            ],
        )
        out += [Spacer(1, S.GAP), _label(k, "For the shipping bill"), Spacer(1, 2)]
        f = h["facts"]
        out += _boxes(k, width, [[(a, "", v) for a, v in f[i : i + 4]] for i in range(0, 12, 4)])
        out.append(Spacer(1, S.GAP))
        hd = k.style("h", S.HEAD, True, "#FFFFFF")
        hr = k.style("hr", S.HEAD, True, "#FFFFFF", "right")
        body = k.style("b", S.BODY)
        br = k.style("br", S.BODY, align="right")
        note = k.style("n", S.NOTE, colour=MUTED)
        bold = k.style("bo", S.BODY, True)
        boldr = k.style("bor", S.BODY, True, align="right")
        code = h["currency"]
        rows = [
            [
                Paragraph("#", hd),
                Paragraph("Item", hd),
                Paragraph("HS Code", hd),
                Paragraph("Qty", hr),
                Paragraph(f"FOB {code}", hr),
                Paragraph("Scheme · Licence · S.No", hd),
                Paragraph("Qty Under It", hr),
            ]
        ]
        extra = []
        for ln in h["lines"]:
            first = len(rows)
            for i, (text, q) in enumerate(ln["schemes"]):
                if i == 0:
                    rows.append(
                        [
                            Paragraph(str(ln["n"]), body),
                            [
                                Paragraph(f"<b>{k.t(ln['name'])}</b>", body),
                                Paragraph(k.t(ln["code"]), note),
                            ],
                            Paragraph(k.t(ln["hsn"]), body),
                            Paragraph(k.t(ln["qty"]), br),
                            Paragraph(_fc(ln["fob"]), br),
                            Paragraph(text, body),
                            Paragraph(k.t(q), br),
                        ]
                    )
                else:
                    rows.append(["", "", "", "", "", Paragraph(text, body), Paragraph(k.t(q), br)])
            last = len(rows) - 1
            if last > first:
                extra += [("SPAN", (c, first), (c, last)) for c in range(5)]
        n = len(rows)
        rows.append(
            [
                Paragraph("Total", bold),
                "",
                "",
                "",
                Paragraph(_fc(h["fob_total"]), boldr),
                "",
                "",
            ]
        )
        extra += [
            ("SPAN", (0, n), (3, n)),
            ("BACKGROUND", (0, n), (-1, n), k.c(CARD)),
        ]
        w = [16, None, 46, 56, 58, 170, 58]
        w[1] = width - sum(x for x in w if x)
        tb = Table(rows, colWidths=w, repeatRows=1)
        tb.setStyle(_grid_style(k, extra))
        out += [
            tb,
            Spacer(1, 2),
            Paragraph(
                "FOB per line = line value less freight and insurance spread by value.", note
            ),
            Spacer(1, S.GAP),
            _label(k, "For the bill of lading"),
            Spacer(1, 2),
        ]
        bl = h["bl"]
        out += _boxes(
            k,
            width,
            [
                [
                    ("Shipper", "", bl["shipper"]),
                    ("Consignee On BL", bl["consignee"], f"({bl['consignee_note']})"),
                    ("Notify", "", bl["notify"]),
                ],
                [
                    ("Freight", "", bl["freight"]),
                    ("Originals · Copies", "", bl["originals"]),
                    ("Container", "", bl["container"]),
                    ("Seal", "", bl["seal"]),
                ],
                [("Description On BL", "", bl["description"])],
            ],
        )
        # Enclosed, and what to send back, with the signature.
        tick = '<font color="#2E7D4F">■</font>'
        empty = '<font color="#6B7280">□</font>'
        enclosed = [
            Paragraph(f"{tick if on else empty} {k.t(text)}", body) for text, on in h["enclosed"]
        ]
        half = (len(enclosed) + 1) // 2
        grid = Table(
            [
                [enclosed[i], enclosed[i + half] if i + half < len(enclosed) else ""]
                for i in range(half)
            ],
            colWidths=[width * 0.27, width * 0.27],
        )
        grid.setStyle(
            TableStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 1),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                ]
            )
        )
        back = [
            _label(k, "Please send back"),
            Spacer(1, 2),
            Paragraph(
                "Shipping bill copy with LEO date, BL draft for our approval before issue, "
                "and the final BL. The shipping bill number goes into our invoice when received.",
                body,
            ),
            Spacer(1, 10),
            Paragraph(k.t(f"For {h['letterhead']['name']}"), k.style("s", S.SIGN, align="right")),
            Spacer(1, 26),
            Paragraph("Authorised Signatory", k.style("s2", S.SIGN, align="right")),
        ]
        pair = Table(
            [[[_label(k, "Enclosed"), Spacer(1, 2), grid], back]],
            colWidths=[width * 0.56, width * 0.44],
        )
        pair.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        out += [Spacer(1, S.GAP), KeepTogether(pair)]
        return out

    return _document(
        h,
        "SHIPPING INSTRUCTIONS",
        "",
        story,
        "Shipping instructions",
        band_fn=_band(h, "SHIPPING INSTRUCTIONS"),
    )


# The bank letter and bill of exchange ----------------------------------------------


def bank_data(inv) -> dict:
    from selling.export_invoice import export_data, shipment_out

    od, party = _order_terms(inv)
    how = od.get("payment") or ""
    if how not in COLLECTION:
        raise ValidationError(
            {
                "detail": "The bank letter is only for D/P, D/A or LC payment. This order is "
                f'"{dict(Party.EXPORT_PAYMENTS).get(how, "not set")}": set the payment under '
                "the order's Export Details or the customer's Export box."
            }
        )
    d = export_data(inv)
    ship = shipment_out(inv)
    code = d["currency"]
    days = od.get("payment_days")
    advance = Decimal(str(ship.get("advance_received") or 0))
    amount = (d["total_fc"] - advance).quantize(CENT)
    bank = inv.company.payment_ledger
    if how == Party.DP:
        terms = "<b>Documents against Payment (D/P) at sight</b>, under URC 522"
        tenor, due = "sight", "At sight"
        deliver = f"Deliver documents only against payment of {code} {_fc(amount)}."
    elif how == Party.DA:
        tenor = f"{days} days after sight" if days else "sight"
        due = f"{days} days after sight" if days else "At sight"
        terms = f"<b>Documents against Acceptance (D/A), {due}</b>, under URC 522"
        deliver = "Deliver documents only against acceptance of the bill of exchange."
    else:
        tenor = f"{days} days after sight" if days else "sight"
        due = f"{days} days after sight" if days else "At sight"
        lc = ship.get("lc_no") or "____________"
        terms = f"<b>for negotiation under Letter of Credit No {lc}</b>, as per UCP 600"
        deliver = "Check the documents against the credit and negotiate or send them for payment."
    docs = [
        ("Bill of exchange", "2", "–"),
        ("Export invoice", "3", "1"),
        ("Packing list", "3", "1"),
        (
            "Bill of lading (full set)",
            f"{party.bl_originals}/{party.bl_originals}",
            str(party.bl_originals),
        ),
    ]
    named = dict(Party.EXPORT_DOCUMENTS)
    for key in party.export_documents or []:
        if key in named:
            docs.append((named[key], "1", "1"))
    docs.append(("Shipping bill (exporter copy)", "–", "1"))
    steps = [
        deliver,
        "Your charges are ours; charges outside India are for the drawee's account.",
        "Do not protest for non-payment; advise us by SWIFT and hold the goods' documents.",
        "Credit the proceeds to our account above and quote this invoice. Please mark the "
        "shipping bill as realised on EDPMS so the e-BRC is issued.",
    ]
    if advance:
        ref = ship.get("advance_ref")
        steps.append(
            f"The advance of {code} {_fc(advance)}"
            + (f" (your reference {ref})" if ref else "")
            + " is to be set against this shipping bill."
        )
    buyer_bank = [x.strip() for x in (party.buyer_bank or "").split("\n") if x.strip()]
    name = Currency.objects.filter(code=code).values_list("name", flat=True).first() or ""
    drawee_name, drawee_addr, _ = _party_place(party)
    lh = d["letterhead"]
    return {
        "letterhead": lh,
        "number": d["number"],
        "date": d["date"],
        "status": d["status"],
        "bank": {
            "name": bank.bank_name if bank else "",
            "branch": bank.bank_branch if bank else "",
            "ad_code": bank.ad_code if bank else "",
            "account": bank.account_number if bank else "",
        },
        "terms": terms,
        "drawee": (inv.customer.name, drawee_addr),
        "buyer_bank": (
            buyer_bank[0] if buyer_bank else "Not set in the customer's Export box",
            ", ".join(
                [
                    *buyer_bank[1:],
                    *([f"SWIFT {party.buyer_bank_swift}"] if party.buyer_bank_swift else []),
                ]
            ),
        ),
        "facts": [
            ("Invoice", f"{d['number']} · {d['date']}"),
            ("Invoice Value", f"{code} {_fc(d['total_fc'])}"),
            (
                "Advance Received",
                f"{code} {_fc(advance)}"
                + (f" · {_dmy(ship.get('advance_date'))}" if ship.get("advance_date") else "")
                if advance
                else "None",
            ),
            ("Bill Amount", f"{code} {_fc(amount)}"),
            (
                "Shipping Bill",
                " · ".join(x for x in [inv.shipping_bill_no, _dmy(inv.shipping_bill_date)] if x)
                or "Not yet",
            ),
            ("Port Code", inv.port_of_loading),
            (
                "Bill Of Lading",
                " · ".join(x for x in [ship.get("bl_no", ""), _dmy(ship.get("bl_date"))] if x),
            ),
            ("Due", due),
        ],
        "docs": docs,
        "steps": steps,
        "amount": f"{code} {_fc(amount)}",
        "words": words.amount(amount, code, name),
        "tenor": tenor,
        "city": lh.get("city") or "",
        "drawee_lines": [x for x in drawee_addr.split(", ") if x],
    }


def bank_pdf(h: dict) -> bytes:
    def story(k, width):
        from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Spacer, Table, TableStyle

        body = k.style("b", S.BODY + 1.5)
        bank = h["bank"]
        to = [
            Paragraph("To", body),
            Paragraph("<b>The Manager, Trade Finance</b>", body),
            Paragraph(k.t(", ".join(x for x in [bank["name"], bank["branch"]] if x)), body),
            Paragraph(
                k.t(
                    " · ".join(
                        x
                        for x in [
                            bank["ad_code"] and f"AD Code {bank['ad_code']}",
                            bank["account"] and f"Our account {bank['account']}",
                        ]
                        if x
                    )
                ),
                body,
            ),
            Spacer(1, 8),
            Paragraph("Dear Sir / Madam,", body),
            Spacer(1, 4),
            Paragraph(
                "Please send the documents below to the buyer's bank for collection, "
                f"{h['terms']}.",
                body,
            ),
            Spacer(1, S.GAP),
        ]
        out = [Spacer(1, S.GAP), *to]
        out += _boxes(
            k,
            width,
            [
                [
                    ("Drawee (Buyer)", h["drawee"][0], h["drawee"][1]),
                    ("Buyer's Bank (Collecting Bank)", *h["buyer_bank"]),
                ],
                [(a, "", v) for a, v in h["facts"][:4]],
                [(a, "", v) for a, v in h["facts"][4:]],
            ],
        )
        hd = k.style("h", S.HEAD, True, "#FFFFFF")
        hc = k.style("hc", S.HEAD, True, "#FFFFFF", "center")
        cen = k.style("c", S.BODY + 0.5, align="center")
        cell = k.style("cl", S.BODY + 0.5)
        rows = [[Paragraph("Document", hd), Paragraph("Originals", hc), Paragraph("Copies", hc)]]
        rows += [
            [Paragraph(k.t(a), cell), Paragraph(k.t(o), cen), Paragraph(k.t(c), cen)]
            for a, o, c in h["docs"]
        ]
        tb = Table(rows, colWidths=[width * 0.6, width * 0.2, width * 0.2])
        tb.setStyle(_grid_style(k))
        steps = [
            Paragraph(f"{i}. {k.t(s)}", k.style(f"st{i}", S.BODY + 1))
            for i, s in enumerate(h["steps"], 1)
        ]
        sign = [
            Paragraph(
                k.t(f"Yours faithfully, for {h['letterhead']['name']}"),
                k.style("s", S.SIGN, align="right"),
            ),
            Spacer(1, 30),
            Paragraph("Authorised Signatory", k.style("s2", S.SIGN, align="right")),
        ]
        out += [
            Spacer(1, S.GAP),
            tb,
            Spacer(1, S.GAP),
            _label(k, "Instructions"),
            Spacer(1, 2),
            *steps,
            Spacer(1, S.GAP),
            KeepTogether(sign),
            PageBreak(),
        ]
        # Page 2: FIRST and SECOND of exchange.
        big = k.style("big", S.GRAND + 4, True, DEEP)
        text = k.style("bx", S.BODY + 2.5)
        for which, other in (("FIRST", "Second"), ("SECOND", "First")):
            inner = [
                Table(
                    [
                        [
                            Paragraph("<b>BILL OF EXCHANGE</b>", k.style("bt", S.NUMBER, True)),
                            Paragraph(
                                k.t(f"No. {h['number']} · {h['city']}, {h['date']}"),
                                k.style("bn", S.BODY + 1.5, align="right"),
                            ),
                        ]
                    ],
                    colWidths=[(width - 30) / 2] * 2,
                ),
                Spacer(1, 6),
                Paragraph(k.t(f"For {h['amount']}"), big),
                Spacer(1, 6),
                Paragraph(
                    f"At <b>{k.t(h['tenor'])}</b> of this {which} of Exchange ({other} of the "
                    "same tenor and date being unpaid) pay to the order of "
                    f"<b>{k.t(', '.join(x for x in [h['bank']['name'], h['city']] if x))}</b> "
                    f"the sum of <b>{k.t(h['words'])}</b> for value received, being the "
                    f"balance of our invoice {k.t(h['number'])} dated {k.t(h['date'])}.",
                    text,
                ),
                Spacer(1, 10),
                Table(
                    [
                        [
                            [
                                Paragraph("To", text),
                                Paragraph(f"<b>{k.t(h['drawee'][0])}</b>", text),
                                *[Paragraph(k.t(x), text) for x in h["drawee_lines"]],
                            ],
                            [
                                Paragraph(
                                    k.t(f"For {h['letterhead']['name']}"),
                                    k.style("s3", S.SIGN, align="right"),
                                ),
                                Spacer(1, 30),
                                Paragraph(
                                    "Authorised Signatory", k.style("s4", S.SIGN, align="right")
                                ),
                            ],
                        ]
                    ],
                    colWidths=[(width - 30) / 2] * 2,
                ),
            ]
            frame = Table([[inner]], colWidths=[width])
            frame.setStyle(
                TableStyle(
                    [
                        ("BOX", (0, 0), (-1, -1), 1.2, k.c(DEEP)),
                        ("LEFTPADDING", (0, 0), (-1, -1), 14),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 14),
                        ("TOPPADDING", (0, 0), (-1, -1), 12),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
                    ]
                )
            )
            out += [KeepTogether(frame), Spacer(1, 24)]
        return out

    return _document(
        h,
        "EXPORT BILL FOR COLLECTION",
        "",
        story,
        "Bank covering letter and bill of exchange",
        band_fn=_band(h, "EXPORT BILL FOR COLLECTION"),
    )


class ShippingInstructionsView(APIView):
    """GET (&download=1): the Shipping Instructions for the customs agent."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from selling.invoices import _check, _invoice

        _check(request, "view")
        inv = _invoice(request, pk)
        body = instructions_pdf(instructions_data(inv))
        name = f"Shipping-Instructions-{(inv.number or 'draft').replace('/', '-')}.pdf"
        return _pdf(request, body, name)


class BankLetterView(APIView):
    """GET (&download=1): the bank's covering letter and the bill of exchange."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from selling.invoices import _check, _invoice

        _check(request, "view")
        inv = _invoice(request, pk)
        body = bank_pdf(bank_data(inv))
        name = f"Bank-Letter-{(inv.number or 'draft').replace('/', '-')}.pdf"
        return _pdf(request, body, name)
