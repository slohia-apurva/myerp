"""Connections: on every entry's view, the entries it came from, the ones made
from it, and the returns, notes and adjustments against it, grouped, each with
its number, date and status (Sidharth, 2026-11-26, previews
mockups/connections/1 and 2, approved "looks good").

One request per view: GET v1/companies/<company>/connections/<kind>/<id>/. The
answer names the chain the entry sits in, then the groups. A kind the person's
role may not see is left out. Entries two steps away are shown too (the invoice
made from an order's delivery note), so the whole chain is visible from any
entry in it. Payments show against the bills they pay; receipts are not built
yet: they show as "later".

Everything is read inside the one company the view is for."""

from django.db.models import Q
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import Signed, _company
from posting.reports import NAMES, PAGES
from selling.hold import rupees

# Who may see each kind (any one of the codes will do), as the entry's own screen.
SEE = {
    "purchase_order": ("purchase.view",),
    "goods_receipt": ("purchase.view", "stock.view"),
    "purchase_invoice": ("purchase.view",),
    "supplementary_bill": ("purchase.view",),
    "purchase_return": ("purchase.view", "stock.view"),
    "debit_note": ("purchase.view",),
    "bill_of_entry": ("purchase.view",),
    "supplier_complaint": ("purchase.view",),
    "transaction_certificate": ("purchase.view",),
    "quality_inspection": ("quality.view", "purchase.view", "stock.view"),
    "tds_adjustment": ("accounts.view",),
    "payment": ("accounts.view",),
    "receipt": ("accounts.view",),
    "tds_payment": ("accounts.view",),
    "contra": ("accounts.view",),
    "journal": ("accounts.view",),
    "sales_order": ("sales.view",),
    "pick_list": ("sales.view", "stock.view"),
    "delivery_note": ("sales.view", "stock.view"),
    "sales_invoice": ("sales.view",),
    "credit_note": ("sales.view",),
    "manufacturing_order": ("production.view",),
    "material_issue": ("production.view",),
    "material_return": ("production.view",),
    "production_entry": ("production.view",),
    "production_plan": ("production.view",),
    "stock_transfer": ("stock.view",),
    "stock_receipt": ("stock.view",),
    "material_request": ("sales.view",),
}
LABELS = {
    **NAMES,
    "supplementary_bill": "Supplementary Bill",
    "original_bill": "Original Bill",
    "expense_bill": "Expense Bills",
}
PAGE = {
    **PAGES,
    "supplementary_bill": "purchase-invoices",
    "original_bill": "purchase-invoices",
    "expense_bill": "purchase-invoices",
}
# Shown as purchase invoices: who may see them, and how they are named.
AS_BILL = ("original_bill", "supplementary_bill", "expense_bill")
SHORT = {
    "purchase_order": "PO",
    "goods_receipt": "GRN",
    "purchase_invoice": "Bill",
    "original_bill": "Original Bill",
    "supplementary_bill": "Supplementary",
    "purchase_return": "Return",
    "debit_note": "Debit Note",
    "bill_of_entry": "Bill of Entry",
    "supplier_complaint": "Complaint",
    "transaction_certificate": "TC",
    "quality_inspection": "QC",
    "tds_adjustment": "TDS Adjustment",
    "payment": "Payment",
    "receipt": "Receipt",
    "tds_payment": "TDS Payment",
    "contra": "Contra",
    "journal": "Journal",
    "sales_order": "SO",
    "pick_list": "Pick List",
    "delivery_note": "DN",
    "sales_invoice": "SI",
    "credit_note": "Credit Note",
    "manufacturing_order": "MO",
    "material_issue": "Issue",
    "material_return": "Return",
    "production_entry": "Production",
    "production_plan": "Plan",
    "stock_transfer": "Transfer",
    "expense_bill": "Expenses",
    "stock_receipt": "Stock Receipt",
    "material_request": "Material Request",
}
PURCHASE_CHAIN = [
    "purchase_order",
    "goods_receipt",
    "purchase_invoice",
    "purchase_return",
    "debit_note",
]
SALES_CHAIN = ["sales_order", "pick_list", "delivery_note", "sales_invoice", "credit_note"]


def _date(obj):
    for f in (
        "posting_date",
        "bill_date",
        "order_date",
        "receipt_date",
        "return_date",
        "note_date",
        "invoice_date",
        "adj_date",
        "issue_date",
        "plan_date",
        "pay_date",
        "boe_date",
        "complaint_date",
        "tc_date",
        "inspection_date",
        "request_date",
        "transfer_date",
        "entry_date",
    ):
        if (d := getattr(obj, f, None)) is not None:
            return d
    created = getattr(obj, "created_at", None)
    return created.date() if created else None


def _note(kind: str, obj) -> str:
    """A few words beside the number: the total, or what kind of note it is."""
    if kind == "expense_bill":
        from buying.expense_against import _what

        return " · ".join(b for b in (obj.supplier.name, _what(obj)) if b)
    if kind == "transaction_certificate":
        return " · ".join(b for b in (obj.standard.name, obj.body.name if obj.body_id else "") if b)
    if kind == "supplier_complaint":
        return " · ".join(b for b in (obj.complaint_type, rupees(obj.value_affected)) if b)
    if kind == "quality_inspection":
        batch = f"batch {obj.batch.number}" if obj.batch_id else ""
        result = obj.get_result_display() if obj.result else ""
        return " · ".join(b for b in (obj.item.name, batch, result) if b)
    bits = []
    if kind == "credit_note":
        bits.append(obj.get_kind_display())
    if kind == "debit_note":
        bits.append(obj.get_reason_display())
    if kind == "manufacturing_order":
        bits.append(f"{obj.item.item_number} · {obj.item.name}" if obj.item_id else "")
    total = getattr(obj, "total", None)
    if total and kind != "purchase_order" and kind != "sales_order":
        bits.append(rupees(total))
    return " · ".join(b for b in bits if b)


def _doc(kind: str, obj) -> dict:
    status = getattr(obj, "status", "")
    out = {
        "id": obj.pk,
        "number": obj.number or "",
        "date": _date(obj),
        "status": status,
        "status_label": obj.get_status_display() if status else "",
        "note": _note(kind, obj),
    }
    if kind == "expense_bill":
        # The part of the expense bill put against this one; "of" when it was split.
        out["amount"] = rupees(obj.against_amount)
        if obj.against_amount != obj.taxable_total:
            out["amount_note"] = f"of {rupees(obj.taxable_total)}"
    return out


def _expense_bills(bill) -> list:
    """The expense bills put against this purchase or sales bill, each carrying
    its amount against it (buying/expense_against.py)."""
    rows = []
    for a in bill.expenses_against.select_related("invoice__supplier").prefetch_related(
        "invoice__expense_lines__booked_to"
    ):
        inv = a.invoice
        inv.against_amount = a.amount
        rows.append(inv)
    return rows


def _expense_group(bill) -> tuple:
    return ("Expenses Against It", [("expense_bill", _expense_bills(bill))])


def _sorted(rows) -> list:
    rows = {r.pk: r for r in rows}.values()
    return sorted(rows, key=lambda r: (str(_date(r) or ""), r.pk))


def _orders_of(receipts):
    """The purchase orders of these receipts: picked on the receipt, or through its lines."""
    from buying.models import PurchaseOrder

    return PurchaseOrder.objects.filter(
        Q(receipts__in=receipts) | Q(lines__receipt_lines__receipt__in=receipts)
    ).distinct()


# --- The links of each kind -----------------------------------------------
# Each returns the chain (kinds, this one marked) and its groups:
# [(title, [(kind, rows) | ("later", name, words)])].


def _po(o):
    from buying.models import (
        BillOfEntry,
        DebitNote,
        GoodsReceipt,
        Payment,
        PurchaseInvoice,
        PurchaseReturn,
    )

    receipts = list(
        GoodsReceipt.objects.filter(Q(orders=o) | Q(lines__order_line__order=o)).distinct()
    )
    # Bills made straight from the order: Bill Only lines and fixed assets.
    invoices = PurchaseInvoice.objects.filter(
        Q(receipts__in=receipts)
        | Q(expense_lines__order_line__order=o)
        | Q(expense_lines__order_asset_line__order=o)
    ).distinct()
    return PURCHASE_CHAIN, [
        ("Came From", [("sales_order", [o.sales_order] if o.sales_order_id else [])]),
        (
            "Received and Billed",
            [
                ("goods_receipt", receipts),
                (
                    "bill_of_entry",
                    BillOfEntry.objects.filter(
                        Q(receipts__in=receipts) | Q(bills__in=invoices)
                    ).distinct(),
                ),
                ("purchase_invoice", invoices),
            ],
        ),
        (
            "Returns and Notes",
            [
                ("purchase_return", PurchaseReturn.objects.filter(receipt__in=receipts)),
                ("debit_note", DebitNote.objects.filter(invoice__in=invoices)),
            ],
        ),
        ("Advances", [("payment", Payment.objects.filter(orders__order=o).distinct())]),
    ]


def _grn(r):
    from buying.models import DebitNote

    invoices = list(r.invoices.all())
    returns = list(r.returns.all())
    notes = DebitNote.objects.filter(
        Q(invoice__in=invoices) | Q(lines__return_line__ret__in=returns)
    )
    return PURCHASE_CHAIN, [
        ("Came From", [("purchase_order", _orders_of([r]))]),
        ("Billed", [("bill_of_entry", r.bills_of_entry.all()), ("purchase_invoice", invoices)]),
        ("Returns and Notes", [("purchase_return", returns), ("debit_note", notes)]),
        ("Complaints", [("supplier_complaint", _complaints_of(invoices))]),
        ("Quality Checks", [("quality_inspection", r.inspections.all())]),
    ]


def _qi(qi):
    r = qi.receipt
    return PURCHASE_CHAIN, [
        ("Came From", [("purchase_order", _orders_of([r])), ("goods_receipt", [r])]),
        ("Sent Back", [("purchase_return", qi.purchase_returns.all())]),
    ]


def _complaints_of(invoices):
    from buying.models import SupplierComplaint

    return SupplierComplaint.objects.filter(invoice__in=invoices)


def _tcc(tc):
    """A Transaction Certificate: the bills it covers and where they came from."""
    invoices = list(tc.invoices.all())
    receipts = [r for inv in invoices for r in inv.receipts.all()]
    return PURCHASE_CHAIN, [
        (
            "Covers",
            [
                ("purchase_order", _orders_of(receipts)),
                ("goods_receipt", receipts),
                ("purchase_invoice", invoices),
            ],
        ),
    ]


def _sc(c):
    inv = c.invoice
    receipts = list(inv.receipts.all())
    return PURCHASE_CHAIN, [
        (
            "Came From",
            [
                ("purchase_order", _orders_of(receipts)),
                ("goods_receipt", receipts),
                ("purchase_invoice", [inv]),
            ],
        ),
        (
            "Settled By",
            [
                ("debit_note", [c.debit_note] if c.debit_note_id else []),
                ("purchase_return", [c.purchase_return] if c.purchase_return_id else []),
            ],
        ),
    ]


def _pi(inv):
    from buying.models import BillOfEntry, GoodsReceipt, Payment, PurchaseReturn, TdsAdjustment

    base = inv.original if inv.original_id else inv
    receipts = GoodsReceipt.objects.filter(invoices=base)
    from buying.models import PurchaseOrder

    came = [
        (
            "purchase_order",
            PurchaseOrder.objects.filter(
                Q(receipts__in=receipts)
                | Q(lines__receipt_lines__receipt__in=receipts)
                | Q(lines__bill_lines__invoice=base)
                | Q(asset_lines__bill_lines__invoice=base)
            ).distinct(),
        ),
        ("goods_receipt", receipts),
        ("bill_of_entry", BillOfEntry.objects.filter(receipts__in=receipts).distinct()),
    ]
    if inv.original_id:
        came.append(("original_bill", [inv.original]))
    return PURCHASE_CHAIN, [
        ("Came From", came),
        (
            "Returns and Notes",
            [
                ("purchase_return", PurchaseReturn.objects.filter(receipt__in=receipts)),
                ("debit_note", inv.debit_notes.all()),
                ("supplementary_bill", inv.supplementaries.all()),
            ],
        ),
        (
            "Paid and Adjusted",
            [
                (
                    "payment",
                    Payment.objects.filter(
                        Q(lines__invoice=inv)
                        | Q(invoice_uses__invoice=inv, invoice_uses__amount__gt=0)
                    ).distinct(),
                ),
                ("tds_adjustment", TdsAdjustment.objects.filter(lines__invoice=inv)),
            ],
        ),
        ("Complaints", [("supplier_complaint", _complaints_of([inv]))]),
        ("Certificates", [("transaction_certificate", inv.transaction_certificates.all())]),
    ] + _customs_of(inv) + _expense_links(inv)


def _customs_of(inv) -> list:
    """An import bill of fixed assets (no goods receipt) is cleared on bills of
    entry made from it."""
    from buying.models import PurchaseInvoice

    if inv.kind != PurchaseInvoice.DIRECT or inv.currency == "INR":
        return []
    return [("Cleared Through Customs", [("bill_of_entry", inv.bills_of_entry.all())])]


def _expense_links(inv) -> list:
    """A bill without goods receipt names the bills it was spent for; any bill
    lists the expense bills against it (shown only when there are some on a
    bill without goods receipt, which is itself usually the expense)."""
    from buying.models import PurchaseInvoice
    from selling.models import SalesInvoice

    out = []
    if inv.kind == PurchaseInvoice.DIRECT:
        tags = list(inv.against.all())
        out.append(
            (
                "Expense Against",
                [
                    (
                        "purchase_invoice",
                        PurchaseInvoice.objects.filter(
                            pk__in=[a.purchase_invoice_id for a in tags if a.purchase_invoice_id]
                        ),
                    ),
                    (
                        "sales_invoice",
                        SalesInvoice.objects.filter(
                            pk__in=[a.sales_invoice_id for a in tags if a.sales_invoice_id]
                        ),
                    ),
                ],
            )
        )
        if not inv.expenses_against.exists():
            return out
    if inv.kind != PurchaseInvoice.SUPPLEMENTARY:
        out.append(_expense_group(inv))
    return out


def _pr(r):
    from buying.models import DebitNote

    return PURCHASE_CHAIN, [
        (
            "Came From",
            [
                ("purchase_order", _orders_of([r.receipt])),
                ("goods_receipt", [r.receipt]),
                ("purchase_invoice", r.receipt.invoices.all()),
                ("quality_inspection", [r.inspection] if r.inspection_id else []),
            ],
        ),
        ("Notes", [("debit_note", DebitNote.objects.filter(lines__return_line__ret=r))]),
    ]


def _dn_buy(n):
    from buying.models import GoodsReceipt, PurchaseReturn

    receipts = GoodsReceipt.objects.filter(invoices=n.invoice)
    return PURCHASE_CHAIN, [
        (
            "Came From",
            [
                ("purchase_order", _orders_of(receipts)),
                ("goods_receipt", receipts),
                ("purchase_invoice", [n.invoice]),
            ],
        ),
        (
            "Goods Sent Back",
            [("purchase_return", PurchaseReturn.objects.filter(lines__debit_lines__note=n))],
        ),
    ]


def _boe(e):
    receipts = list(e.receipts.all())
    came = [("purchase_order", _orders_of(receipts)), ("goods_receipt", receipts)]
    if bills := list(e.bills.all()):  # an imported fixed asset: from its import bill
        came.append(("purchase_invoice", bills))
    if e.into_bond_id:  # an ex-bond bill takes goods from its into-bond bill
        came.append(("bill_of_entry", [e.into_bond]))
    groups = [("Came From", came), ("Billed", [("purchase_invoice", _invoices_of(receipts))])]
    if e.boe_type == "into_bond":
        groups.append(("Cleared From Bond", [("bill_of_entry", e.ex_bonds.all())]))
    return PURCHASE_CHAIN, groups


def _invoices_of(receipts):
    from buying.models import PurchaseInvoice

    return PurchaseInvoice.objects.filter(receipts__in=receipts).distinct()


def _tdsa(a):
    from buying.models import PurchaseInvoice

    return [], [
        (
            "For Bills",
            [
                (
                    "purchase_invoice",
                    PurchaseInvoice.objects.filter(tds_adjustment_lines__adjustment=a),
                )
            ],
        )
    ]


def _pv(p):
    from buying.models import PurchaseInvoice, PurchaseOrder

    return [], [
        ("For Orders", [("purchase_order", PurchaseOrder.objects.filter(advances__payment=p))]),
        (
            "For Bills",
            [
                (
                    "purchase_invoice",
                    PurchaseInvoice.objects.filter(
                        Q(payment_lines__payment=p)
                        | Q(order_advances__advance=p, order_advances__amount__gt=0)
                    ).distinct(),
                )
            ],
        ),
    ]


def _so(o):
    from manufacturing.models import ManufacturingOrder
    from selling.models import CreditNote, Receipt, SalesInvoice

    notes = list(o.delivery_notes.all())
    invoices = SalesInvoice.objects.filter(delivery_notes__in=notes)
    return SALES_CHAIN, [
        (
            "Made For It",
            [
                ("purchase_order", o.purchase_orders.all()),
                (
                    "manufacturing_order",
                    ManufacturingOrder.objects.filter(
                        Q(sales_order=o) | Q(for_sales__sales_order=o)
                    ).distinct(),
                ),
                ("stock_transfer", o.stock_transfers.all()),
                ("material_request", o.material_requests.all()),
            ],
        ),
        (
            "Sent",
            [
                ("pick_list", o.pick_lists.all()),
                ("delivery_note", notes),
                ("sales_invoice", invoices),
                *_held(notes),
            ],
        ),
        (
            "Returns and Receipts",
            [
                ("credit_note", CreditNote.objects.filter(invoice__in=invoices)),
                ("receipt", _receipts_for(invoices)),
            ],
        ),
        ("Advances", [("receipt", Receipt.objects.filter(orders__order=o).distinct())]),
    ]


def _pick(p):
    from selling.models import CreditNote, SalesInvoice

    notes = list(p.delivery_notes.all())
    invoices = SalesInvoice.objects.filter(delivery_notes__in=notes)
    return SALES_CHAIN, [
        ("Came From", [("sales_order", [p.order])]),
        ("Sent", [("delivery_note", notes), ("sales_invoice", invoices)]),
        ("Returns", [("credit_note", CreditNote.objects.filter(invoice__in=invoices))]),
    ]


def _dn_sell(n):
    from selling.models import CreditNote

    invoices = list(n.invoices.all())
    return SALES_CHAIN, [
        ("Came From", [("sales_order", [n.order]), ("pick_list", [n.pick_list])]),
        ("Billed", [("sales_invoice", invoices), *_held([n])]),
        ("Returns", [("credit_note", CreditNote.objects.filter(invoice__in=invoices))]),
    ]


def _held(notes) -> list:
    """Bill and Hold: the customer's stock receipts made with these notes."""
    from stock.models import CustomerStock

    found = CustomerStock.objects.filter(delivery_note__in=[n.pk for n in notes])
    return [("stock_receipt", found)] if found.exists() else []


def _si(inv):
    from selling.models import PickList, SalesOrder

    notes = list(inv.delivery_notes.all())
    return SALES_CHAIN, [
        (
            "Came From",
            [
                ("sales_order", SalesOrder.objects.filter(delivery_notes__in=notes)),
                ("pick_list", PickList.objects.filter(delivery_notes__in=notes)),
                ("delivery_note", notes),
                *_held(notes),
            ],
        ),
        (
            "Returns and Receipts",
            [("credit_note", inv.credit_notes.all()), ("receipt", _receipts_for([inv]))],
        ),
        _expense_group(inv),
    ]


def _receipts_for(invoices):
    from selling.models import Receipt

    return Receipt.objects.filter(
        Q(lines__invoice__in=invoices)
        | Q(invoice_uses__invoice__in=invoices, invoice_uses__amount__gt=0)
    ).distinct()


def _jv(e):
    """A journal entry: the bills its lines are against."""
    from buying.models import PurchaseInvoice
    from selling.models import SalesInvoice

    return [], [
        (
            "Against Bills",
            [
                (
                    "purchase_invoice",
                    PurchaseInvoice.objects.filter(journal_lines__entry=e).distinct(),
                ),
                ("sales_invoice", SalesInvoice.objects.filter(journal_lines__entry=e).distinct()),
            ],
        )
    ]


def _rv(r):
    from selling.models import SalesInvoice, SalesOrder

    return [], [
        ("For Orders", [("sales_order", SalesOrder.objects.filter(advances__receipt=r))]),
        (
            "For Invoices",
            [
                (
                    "sales_invoice",
                    SalesInvoice.objects.filter(
                        Q(receipt_lines__receipt=r)
                        | Q(order_advances__advance=r, order_advances__amount__gt=0)
                    ).distinct(),
                )
            ],
        ),
    ]


def _cn(n):
    from selling.models import SalesOrder

    notes = list(n.invoice.delivery_notes.all())
    return SALES_CHAIN, [
        (
            "Came From",
            [
                ("sales_order", SalesOrder.objects.filter(delivery_notes__in=notes)),
                ("delivery_note", notes),
                ("sales_invoice", [n.invoice]),
            ],
        ),
    ]


def _requests_for(mo):
    from selling.models import MaterialRequest

    return MaterialRequest.objects.filter(lines__uses__contains=[{"mo": mo.pk}]).distinct()


def _sales_of(o):
    """The sales orders a manufacturing order makes for (preview 9), its own first."""
    from selling.models import SalesOrder

    ids = {o.sales_order_id, *o.for_sales.values_list("sales_order", flat=True)} - {None}
    return SalesOrder.objects.filter(pk__in=ids).order_by("pk")


def _pp(p):
    """A production plan: the orders it made (preview 8)."""
    from buying.models import PurchaseOrder
    from manufacturing.models import ManufacturingOrder

    return [], [
        ("Came From", [("sales_order", [p.sales_order] if p.sales_order_id else [])]),
        (
            "Made From It",
            [
                ("manufacturing_order",
                 ManufacturingOrder.objects.filter(pk__in=p.made.get("mos", []))),
                ("purchase_order", PurchaseOrder.objects.filter(pk__in=p.made.get("pos", []))),
            ],
        ),
    ]  # fmt: skip


def _mo(o):
    return [], [
        ("Came From", [("sales_order", _sales_of(o))]),
        ("Customer's Goods", [("material_request", _requests_for(o))]),
        (
            "Made From It",
            [
                ("material_issue", o.issues.all()),
                ("material_return", o.returns.all()),
                ("production_entry", o.entries.all()),
            ],
        ),
    ]


def _mi(e):
    return [], [("Came From", [("manufacturing_order", [e.order])])]


def _mr(r):
    from manufacturing.models import ManufacturingOrder

    mos = {u.get("mo") for ln in r.lines.all() for u in ln.uses if u.get("mo")}
    return [], [
        (
            "Came From",
            [
                ("sales_order", [r.sales_order] if r.sales_order_id else []),
                ("manufacturing_order", ManufacturingOrder.objects.filter(pk__in=mos)),
            ],
        ),
        ("Received", [("stock_receipt", r.stock_receipts.all())]),
    ]


def _st(t):
    return [], [("Came From", [("sales_order", [t.sales_order] if t.sales_order_id else [])])]


def _models():
    from buying.models import (
        BillOfEntry,
        DebitNote,
        GoodsReceipt,
        Payment,
        PurchaseInvoice,
        PurchaseOrder,
        PurchaseReturn,
        QualityInspection,
        SupplierComplaint,
        TdsAdjustment,
        TdsPayment,
        TransactionCertificate,
    )
    from manufacturing.models import (
        ManufacturingOrder,
        MaterialIssue,
        MaterialReturn,
        ProductionEntry,
        ProductionPlan,
    )
    from posting.models import ContraEntry, JournalEntry
    from selling.models import (
        CreditNote,
        DeliveryNote,
        MaterialRequest,
        PickList,
        Receipt,
        SalesInvoice,
        SalesOrder,
    )
    from stock.models import StockTransfer

    return {
        "material_request": (MaterialRequest, _mr),
        "supplier_complaint": (SupplierComplaint, _sc),
        "transaction_certificate": (TransactionCertificate, _tcc),
        "quality_inspection": (QualityInspection, _qi),
        "bill_of_entry": (BillOfEntry, _boe),
        "purchase_order": (PurchaseOrder, _po),
        "goods_receipt": (GoodsReceipt, _grn),
        "purchase_invoice": (PurchaseInvoice, _pi),
        "purchase_return": (PurchaseReturn, _pr),
        "debit_note": (DebitNote, _dn_buy),
        "tds_adjustment": (TdsAdjustment, _tdsa),
        "payment": (Payment, _pv),
        "receipt": (Receipt, _rv),
        "tds_payment": (TdsPayment, lambda p: ([], [])),
        "contra": (ContraEntry, lambda c: ([], [])),
        "journal": (JournalEntry, _jv),
        "sales_order": (SalesOrder, _so),
        "pick_list": (PickList, _pick),
        "delivery_note": (DeliveryNote, _dn_sell),
        "sales_invoice": (SalesInvoice, _si),
        "credit_note": (CreditNote, _cn),
        "manufacturing_order": (ManufacturingOrder, _mo),
        "material_issue": (MaterialIssue, _mi),
        "material_return": (MaterialReturn, _mi),
        "production_entry": (ProductionEntry, _mi),
        "production_plan": (ProductionPlan, _pp),
        "stock_transfer": (StockTransfer, _st),
    }


def _expense_total(bill, rows) -> str:
    """ "total ₹ 16,900.00 · 3.7% of bill": the submitted expense bills only."""
    from decimal import Decimal

    spent = sum((r.against_amount for r in rows if r.status == "submitted"), Decimal("0"))
    if not spent:
        return ""
    words = f"total {rupees(spent)}"
    if bill.taxable_total:
        words += f" · {spent * 100 / bill.taxable_total:.1f}% of bill"
    return words


def _may(user, kind: str) -> bool:
    return any(user.can(code) for code in SEE.get(kind, ()))


def connections(user, company, kind: str, pk: int) -> dict:
    table = _models()
    if kind not in table or not _may(user, kind):
        raise NotFound("No such entry.")
    model, links = table[kind]
    obj = model.objects.filter(pk=pk, company=company).first()
    if obj is None:
        raise NotFound("No such entry.")
    if kind == "purchase_invoice" and obj.kind == model.SUPPLEMENTARY:
        me = "supplementary_bill"
    else:
        me = kind
    chain, groups = links(obj)
    out, summary = [], []
    for title, kinds in groups:
        shown = []
        for k in kinds:
            if k[0] == "later":
                shown.append({"type": "later", "name": k[1], "later": k[2]})
                continue
            name, rows = k
            see_as = "purchase_invoice" if name in AS_BILL else name
            if not _may(user, see_as):
                continue
            rows = [
                r
                for r in _sorted(rows)
                if getattr(r, "company_id", company.pk) == company.pk and r != obj
            ]
            if name == "purchase_invoice":
                rows = [r for r in rows if r.kind != r.SUPPLEMENTARY]
            docs = [_doc(name, r) for r in rows]
            if docs:
                summary.append(f"{SHORT.get(name, LABELS.get(name, name))} {len(docs)}")
            entry = {
                "type": name,
                "name": LABELS.get(name, name),
                "page": PAGE.get(name, ""),
                "count": len(docs),
                "docs": docs,
            }
            if name == "expense_bill":
                entry["total"] = _expense_total(obj, rows)
            shown.append(entry)
        if shown:
            out.append({"title": title, "kinds": shown})
    return {
        "type": me,
        "chain": [{"type": k, "name": LABELS[k], "me": k == kind} for k in chain],
        "groups": out,
        "summary": " · ".join(summary) or "Nothing yet",
    }


# --- Masters: parties and items (preview mockups/connections/3) ------------
# Counts only for a party, for the company being worked in, with "All n" opening
# that list already searched for the party (`col`, `q`) and showing every
# status. An item's entries cannot be searched for in the lists, so the latest
# few are named instead.

LATEST = 5
LABELS.update({"stock_receipt": "Stock Receipt", "stock_delivery": "Stock Delivery"})
LABELS.update({"bom": "BOM", "bom_material": "BOM (as Material)", "batch": "Batch"})
SEE.update({"stock_receipt": ("stock.view",), "stock_delivery": ("stock.view",)})
SEE.update(
    {"bom": ("masters.view",), "bom_material": ("masters.view",), "batch": ("masters.view",)}
)
SHORT.update({"stock_receipt": "Stock Receipt", "stock_delivery": "Stock Delivery"})
SHORT.update({"bom": "BOM", "bom_material": "BOM Material", "batch": "Batch"})


def _party_groups(company, party):
    from buying.models import (
        BillOfEntry,
        DebitNote,
        GoodsReceipt,
        Payment,
        PurchaseInvoice,
        PurchaseOrder,
        PurchaseReturn,
        TdsAdjustment,
    )
    from core.models import Ledger
    from manufacturing.models import ManufacturingOrder
    from selling.models import CreditNote, DeliveryNote, Receipt, SalesInvoice, SalesOrder
    from stock.models import CustomerStock

    ledgers = list(Ledger.objects.filter(company=company, party=party))
    name = ledgers[0].name if ledgers else party.name
    c = {"company": company}

    def by(model, field):
        return model.objects.filter(**c, **{f"{field}__in": ledgers})

    stock = CustomerStock.objects.filter(**c, customer__in=ledgers)
    return name, [
        (
            "Sales",
            [
                ("sales_order", by(SalesOrder, "customer"), "customer"),
                ("delivery_note", by(DeliveryNote, "customer"), "customer"),
                ("sales_invoice", by(SalesInvoice, "customer"), "customer"),
                ("credit_note", by(CreditNote, "customer"), "customer"),
            ],
        ),
        (
            "Purchase",
            [
                ("purchase_order", by(PurchaseOrder, "supplier"), "supplier"),
                ("goods_receipt", by(GoodsReceipt, "supplier"), "supplier"),
                ("purchase_invoice", by(PurchaseInvoice, "supplier"), "supplier"),
                ("purchase_return", by(PurchaseReturn, "supplier"), "supplier"),
                ("debit_note", by(DebitNote, "supplier"), "supplier"),
                ("bill_of_entry", by(BillOfEntry, "supplier"), "supplier"),
            ],
        ),
        (
            "Other",
            [
                ("stock_receipt", stock.filter(kind=CustomerStock.RECEIPT), "customer"),
                ("stock_delivery", stock.filter(kind=CustomerStock.DELIVERY), "customer"),
                (
                    "manufacturing_order",
                    ManufacturingOrder.objects.filter(**c, customer=party),
                    None,
                ),
                ("tds_adjustment", by(TdsAdjustment, "supplier"), "supplier"),
                ("payment", by(Payment, "supplier"), "supplier"),
                ("receipt", by(Receipt, "customer"), "customer"),
            ],
        ),
    ]


def _item_groups(company, item):
    from buying.models import (
        BillOfEntry,
        GoodsReceipt,
        PurchaseInvoice,
        PurchaseOrder,
        PurchaseReturn,
    )
    from core.models import Batch
    from manufacturing.models import Bom, ManufacturingOrder
    from selling.models import CreditNote, DeliveryNote, SalesInvoice, SalesOrder

    c = {"company": company}

    def by(model):
        return model.objects.filter(**c, lines__item=item).distinct()

    return item.name, [
        (
            "Sales",
            [
                ("sales_order", by(SalesOrder), None),
                ("delivery_note", by(DeliveryNote), None),
                ("sales_invoice", by(SalesInvoice), None),
                ("credit_note", by(CreditNote), None),
            ],
        ),
        (
            "Purchase",
            [
                ("purchase_order", by(PurchaseOrder), None),
                ("goods_receipt", by(GoodsReceipt), None),
                ("bill_of_entry", by(BillOfEntry), None),
                ("purchase_invoice", by(PurchaseInvoice), None),
                ("purchase_return", by(PurchaseReturn), None),
            ],
        ),
        (
            "Production and Stock",
            [
                ("bom", Bom.objects.filter(item=item), None),
                ("bom_material", Bom.objects.filter(lines__item=item).distinct(), None),
                ("manufacturing_order", ManufacturingOrder.objects.filter(**c, item=item), None),
                ("batch", Batch.objects.filter(item=item), None),
            ],
        ),
    ]


def _latest(rows) -> list:
    newest = sorted(rows, key=lambda r: (str(_date(r) or ""), r.pk), reverse=True)
    return newest[:LATEST]


def _master_doc(what: str, obj) -> dict:
    """An entry as `_doc` gives it; a BOM or a batch (not a company's) carries its own link."""
    doc = _doc(what, obj)
    if what in ("bom", "bom_material"):
        doc["href"] = f"#/boms?view={obj.pk}"
        doc["note"] = f"{obj.item.name} · version {obj.version}"
    elif what == "batch":
        doc["href"] = f"#/batches/{obj.pk}/trace"
        doc["note"] = "Batch Trace"
    return doc


def master_connections(user, company, kind: str, pk: int) -> dict:
    from core.models import Item, Party

    if not user.can("masters.view"):
        raise NotFound("No such record.")
    if kind == "party":
        obj = Party.objects.filter(pk=pk).first()
        groups = _party_groups if obj else None
    elif kind == "item":
        obj = Item.objects.filter(pk=pk).first()
        groups = _item_groups if obj else None
    else:
        obj = groups = None
    if obj is None:
        raise NotFound("No such record.")
    name, layout = groups(company, obj)
    out, summary = [], []
    for title, kinds in layout:
        shown = []
        for k in kinds:
            if k[0] == "later":
                shown.append({"type": "later", "name": k[1], "later": k[2]})
                continue
            what, rows, col = k
            if not _may(user, what):
                continue
            count = rows.count()
            entry = {
                "type": what,
                "name": LABELS.get(what, what),
                "page": PAGE.get(what, ""),
                "count": count,
            }
            if kind == "party":
                entry["all"] = {"col": col, "q": name} if col and count else None
            else:
                entry["docs"] = [_master_doc(what, r) for r in _latest(rows)] if count else []
            if count:
                summary.append(f"{SHORT.get(what, LABELS.get(what, what))} {count}")
            shown.append(entry)
        if shown:
            out.append({"title": title, "kinds": shown})
    return {
        "type": kind,
        "chain": [],
        "groups": out,
        "summary": " · ".join(summary) or "Nothing yet",
    }


class ConnectionsView(APIView):
    permission_classes = [Signed]

    def get(self, request, pk: int, kind: str, entry: int):
        company = _company(request, pk)
        if kind in ("party", "item"):
            return Response(master_connections(request.user, company, kind, entry))
        return Response(connections(request.user, company, kind, entry))
