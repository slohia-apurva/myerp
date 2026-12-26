"""The purchase invoice as a PDF (Sidharth, 2026-11-25: "we are missing a
purchase invoice format"). The same layout as the purchase order print
(buying.po_pdf): letterhead with the company's image on page 1, Supplier /
Bill To / Received At boxes, the bill's details, the lines with their goods
receipt and order, the tax summary, totals less TDS to the net payable, due
dates, the ledger posting, notes and the signature.

One print serves all three kinds of bill on the Purchase Invoice model: a bill
against goods receipts, a supplementary bill (rate up) and a bill without a
goods receipt (services and goods not kept in stock)."""

from __future__ import annotations

from decimal import Decimal

from django.db.models import Q
from django.http import HttpResponse
from rest_framework.views import APIView

from buying.models import PurchaseInvoice, PurchaseOrder
from core import words
from core.api import Signed

TITLES = {
    PurchaseInvoice.REGULAR: "PURCHASE INVOICE",
    PurchaseInvoice.SUPPLEMENTARY: "SUPPLEMENTARY BILL",
    PurchaseInvoice.DIRECT: "PURCHASE INVOICE",
}


def _dmy(d) -> str:
    return f"{d:%d-%m-%Y}" if d else ""


def _supplier_box(inv: PurchaseInvoice, orders: list[PurchaseOrder]) -> dict:
    """The supplier's address as the order kept it, else its billing address."""
    from buying.api import _party_address, _party_fssai

    party = inv.supplier.party
    kept = next((o.supplier_address for o in orders if o.supplier_address), None)
    if not kept and party is not None:
        rows = list(party.addresses.all())
        a = next((x for x in rows if x.is_billing), rows[0] if rows else None)
        kept = _party_address(a) if a else {}
    kept = kept or {}
    people = list(party.contacts.all()) if party is not None else []
    people = (
        [c for c in people if "purchase" in (c.kinds or [])]
        or [c for c in people if c.is_primary]
        or people[:1]
    )
    return {
        "name": inv.supplier.name,
        **kept,
        "gstin": kept.get("gstin") or (party.gstin if party else ""),
        "fssai": _party_fssai(party, kept.get("label", "")),
        # The supplier's purchase contact (else its main one), as on the order.
        "contact": next((c.name for c in people if c.name), ""),
        "phone": next((c.phone for c in people if c.phone), ""),
        "email": ", ".join(c.email for c in people if c.email),
    }


def in_stock_units(lines: list[dict], rows) -> list[dict]:
    """Each print line in the item's stock unit with the next unit up under it
    (core.print_units, Sidharth 2026-11-25); `rows` are the lines' own records,
    matched by "id", which know their item and unit. A line with no item (an
    expense ledger) stays as it is."""
    from core.print_units import in_stock_unit

    known = {r.pk: r for r in rows}
    out = []
    for x in lines:
        r = known.get(x.get("id"))
        if r is None or not getattr(r, "item_id", None) or not r.unit_id:
            out.append(x)
            continue
        out.append(in_stock_unit({**x, "unit": r.unit_id}, r.item))
    return out


def order_description(receipt_line) -> str:
    """The line's description on the purchase order (the item's purchase
    description unless changed there)."""
    ol = receipt_line.order_line if receipt_line else None
    return (ol.description or "").strip() if ol else ""


def _lines(data: dict, inv: PurchaseInvoice) -> list[dict]:
    """The bill's lines in the order print's shape: item, HSN, qty, rate, taxable."""
    if inv.kind == PurchaseInvoice.SUPPLEMENTARY:
        return [
            {
                **x,
                "item_number": x["item_number"],
                "rate": str(Decimal(x["new_rate"]) - Decimal(x["rate"])),
                "description": f"Rate {x['rate']} → {x['new_rate']} on {x['qty']} {x['unit_name']}",
            }
            for x in data.get("rate_lines") or []
        ]
    if inv.kind == PurchaseInvoice.DIRECT:
        return [
            {
                **x,
                "item_name": x["name"],
                "item_number": "",
                "description": " · ".join(
                    y
                    for y in [x["description"], x["booked_to_name"] and f"To {x['booked_to_name']}"]
                    if y
                ),
            }
            for x in data.get("expense_lines") or []
        ]
    described = {
        ln.pk: order_description(ln.receipt_line)
        for ln in inv.lines.select_related("receipt_line__order_line")
    }
    return [
        {
            **x,
            "description": "\n".join(
                y
                for y in [
                    described.get(x["id"], ""),
                    " · ".join(
                        z
                        for z in [
                            x["receipt_number"] and f"GRN {x['receipt_number']}",
                            x["order_number"] and f"PO {x['order_number']}",
                        ]
                        if z
                    ),
                ]
                if y
            ),
        }
        for x in data["lines"]
    ]


def print_data(inv: PurchaseInvoice, self_invoice: bool = False) -> dict:
    from buying.api import _branch_address, _letterhead
    from buying.invoices import _fresh

    data = _fresh(inv)
    orders = list(
        PurchaseOrder.objects.filter(
            Q(receipts__invoices=inv) | Q(receipts__invoices__supplementaries=inv)
        ).distinct()
    )
    receipts = list(inv.receipts.select_related("branch"))
    if inv.original_id:
        receipts = list(inv.original.receipts.select_related("branch"))
    data["doc_title"] = TITLES[inv.kind]
    data["order_date"] = inv.posting_date or inv.bill_date
    data["currency"], data["currency_symbol"] = "INR", "₹"
    data["letterhead"] = _letterhead(inv.company)
    data["box_titles"] = ("Supplier", "Bill To", "Received At")
    received = receipts[0].branch if receipts else inv.branch
    data["addresses"] = {
        "supplier": _supplier_box(inv, orders),
        "bill_to": _branch_address(inv.branch),
        "ship_to": _branch_address(received),
    }
    data["lines"] = in_stock_units(
        _lines(data, inv),
        inv.rate_lines.select_related("item__stock_unit")
        if inv.kind == PurchaseInvoice.SUPPLEMENTARY
        else inv.expense_lines.select_related("item__stock_unit")
        if inv.kind == PurchaseInvoice.DIRECT
        else inv.lines.select_related("item__stock_unit"),
    )
    if inv.kind != PurchaseInvoice.REGULAR:
        data["charges"] = []
    for x in data.get("charges") or []:
        x["basis_label"] = "Added to stock cost" if x["in_stock_cost"] else "Expense"
    grns = ", ".join(r.number for r in receipts if r.number)
    pos = ", ".join(sorted(o.number for o in orders if o.number))
    dues = data.get("dues") or []
    data["print_meta"] = [
        (k, v or "")
        for k, v in [
            ("Supplier Bill No", inv.bill_no),
            ("Bill Date", _dmy(inv.bill_date)),
            ("Posting Date", _dmy(inv.posting_date)),
            ("Credit Term", data["credit_term_name"]),
            (
                "Against Bill",
                inv.original_id
                and f"{inv.original.number} (bill {inv.original.bill_no}"
                f" of {_dmy(inv.original.bill_date)})",
            ),
            ("Goods Receipt" + ("s" if len(receipts) > 1 else ""), grns),
            ("Purchase Order" + ("s" if len(orders) > 1 else ""), pos),
            ("Bill Type", inv.kind == PurchaseInvoice.DIRECT and data["kind_label"]),
            ("Entered By", data["created_by_name"]),
        ]
    ]
    after = []
    if inv.reverse_charge and not self_invoice:
        # The supplier's bill has no GST: the print shows none, and names the
        # GST we pay ourselves under reverse charge.
        ours = [
            (name, Decimal(data[key] or 0))
            for name, key in (
                ("CGST", "cgst_total"),
                ("SGST", "sgst_total"),
                ("IGST", "igst_total"),
            )
        ]
        ours = [(n, v) for n, v in ours if v]
        for row in data["lines"]:
            for k in ("cgst", "sgst", "igst"):
                row[k] = Decimal(0)
        for k in ("cgst_total", "sgst_total", "igst_total"):
            data[k] = Decimal(0)
        data["print_meta"].append(("Reverse Charge", "Yes"))
        if ours:
            parts = " + ".join(f"{n} {_money(v)}" for n, v in ours)
            after.append(
                (
                    f"GST payable by us under reverse charge ({parts})",
                    f"₹{_money(sum(v for _, v in ours))}",
                    False,
                )
            )
    box = data.get("tds") or {}
    # One line per section, named as the TDS Payable ledger names it.
    by_section: dict[str, Decimal] = {}
    for r in box.get("rows") or []:
        if Decimal(r["amount"] or 0):
            key = r["section"] or ""
            by_section[key] = by_section.get(key, Decimal(0)) + Decimal(r["amount"])
    for code, amount in by_section.items():
        after.append((f"Less TDS {code}".strip(), f"-{_money(amount)}", False))
    if inv.tds_total:
        after.append(("Net Payable", f"₹{_money(inv.total - inv.tds_total)}", True))
    # Advances against the bill's purchase orders, adjusted on Submit (order_advances.py).
    from buying.order_advances import bill_text

    if adjusted := bill_text(inv):
        for label, amount in adjusted:
            after.append((label, f"-{_money(amount)}", False))
        left = inv.total - inv.tds_total - sum((a for _, a in adjusted), Decimal(0))
        after.append(("Still to pay", f"₹{_money(left)}", True))
    data["after_total"] = after
    data["dues"] = dues if inv.status != PurchaseInvoice.CANCELLED else []
    data["posting"] = [e for e in data.get("entries") or [] if e.get("ledger")]
    data["amount_words"] = words.amount(inv.total, "INR", "Indian Rupee")
    if inv.currency != "INR" and inv.exchange_rate and not self_invoice:
        # An import bill: its own currency first, rupees under each amount
        # (Sidharth, 2026-12-09).
        from core.models import Currency

        name = Currency.objects.filter(code=inv.currency).values_list("name", flat=True).first()
        data["fc"] = {"currency": inv.currency, "rate": inv.exchange_rate, "total": inv.fc_total}
        shown = inv.exchange_rate.normalize()
        if shown == shown.quantize(Decimal("0.01")):
            shown = shown.quantize(Decimal("0.01"))
        at = len([k for k, _ in data["print_meta"] if k != "Entered By"])
        data["print_meta"][at:at] = [
            ("Currency", inv.currency),
            ("Exchange Rate", f"₹{shown:f} per {inv.currency}"),
        ]
        data["amount_words"] = (
            f"{words.amount(inv.fc_total, inv.currency, name or '')} ({data['amount_words']})"
        )
    data["submitted_by_signature"] = (
        inv.submitted_by.signature_url()
        if inv.submitted_by and inv.status != PurchaseInvoice.DRAFT
        else ""
    )
    data["terms"] = f"Notes:\n{inv.notes}" if inv.notes.strip() else ""
    if not self_invoice:
        from buying.expense_against import print_tables

        data["linked_tables"] = print_tables(inv)
        if inv.kind == PurchaseInvoice.REGULAR:  # bills without goods move no stock
            from posting.print_postings import stock_table

            data["linked_tables"].insert(0, stock_table(inv.company, "purchase_invoice", inv.pk))
    if self_invoice:
        _as_self_invoice(data, inv)
    return data


def _as_self_invoice(data: dict, inv: PurchaseInvoice) -> None:
    """The Self Invoice we make for a reverse charge bill of an unregistered or
    overseas supplier (preview mockups/reverse-charge/3): the bill's lines with
    the GST we pay, our number and date, and what the supplier is paid."""
    from core import india

    party = inv.supplier.party
    abroad = party is not None and party.gst_type == party.OVERSEAS
    tax = inv.cgst_total + inv.sgst_total + inv.igst_total
    state = inv.branch.state_code
    data["doc_title"] = "SELF INVOICE"
    data["box_titles"] = (
        "Supplier (Abroad)" if abroad else "Supplier (Unregistered)",
        "Recipient",
        "Service Received At",
    )
    data["print_meta"] = [
        ("Self Invoice No", inv.self_invoice_no or "Given on Submit"),
        ("Self Invoice Date", _dmy(inv.posting_date)),
        ("Supplier Bill No", inv.bill_no),
        ("Supplier Bill Date", _dmy(inv.bill_date)),
        ("Our Entry", inv.number or "Draft"),
        ("Place Of Supply", f"{state} {india.STATES.get(state, '')}".strip()),
        ("Tax Payable On Reverse Charge", "Yes"),
    ]
    for row in data["lines"]:
        row["amount"] = Decimal(row["taxable"]) + sum(
            Decimal(row[k] or 0) for k in ("cgst", "sgst", "igst")
        )
    data["total"] = inv.taxable_total + tax
    data["round_off"] = Decimal(0)
    data["hide_round_off"] = True
    data["total_label"] = "Invoice Value"
    after = [("Tax payable by us on reverse charge", f"₹{_money(tax)}", True)]
    if inv.tds_total:
        after.append(("Less TDS from the supplier", f"-{_money(inv.tds_total)}", False))
    after.append(("Paid to the supplier", f"₹{_money(inv.total - inv.tds_total)}", False))
    data["after_total"] = after
    data["dues"], data["posting"] = [], []
    data["amount_words"] = words.amount(data["total"], "INR", "Indian Rupee")
    data["terms"] = (
        "Under section 31(3)(f) of the CGST Act read with rule 46: the supplier is not "
        "registered under GST, so the recipient issues this invoice and pays the tax."
        if not abroad
        else "Import of service: the recipient pays IGST on reverse charge."
    )


def _money(v: Decimal) -> str:
    from buying.po_pdf import _indian_int

    return _indian_int(f"{Decimal(v).quantize(Decimal('0.01')):f}")


def invoice_pdf(inv: PurchaseInvoice) -> bytes:
    from buying.po_pdf import order_pdf

    return order_pdf(print_data(inv))


class SelfInvoicePdfView(APIView):
    """GET (&download=1): the Self Invoice of a reverse charge bill (one whose
    supplier has no GST registration or is abroad)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from rest_framework.exceptions import ValidationError

        from buying import reverse_charge
        from buying.api import VIEW, _check
        from buying.invoices import _invoice
        from buying.po_pdf import order_pdf

        _check(request, VIEW)
        inv = _invoice(request, pk)
        if not (inv.reverse_charge and reverse_charge.needs_self_invoice(inv.supplier.party)):
            raise ValidationError(
                {"detail": "Only a reverse charge bill of an unregistered supplier has one."}
            )
        response = HttpResponse(
            order_pdf(print_data(inv, self_invoice=True)), content_type="application/pdf"
        )
        name = (inv.self_invoice_no or "draft-self-invoice").replace("/", "-")
        how = "attachment" if request.query_params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{name}.pdf"'
        return response


class InvoicePdfView(APIView):
    """GET (&download=1): the purchase invoice, supplementary bill or bill without
    goods receipt as a PDF, inline unless asked to download."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        from buying.api import VIEW, _check
        from buying.invoices import _invoice

        _check(request, VIEW)
        inv = _invoice(request, pk)
        response = HttpResponse(invoice_pdf(inv), content_type="application/pdf")
        name = (inv.number or "draft-purchase-invoice").replace("/", "-")
        how = "attachment" if request.query_params.get("download") == "1" else "inline"
        response["Content-Disposition"] = f'{how}; filename="{name}.pdf"'
        return response
