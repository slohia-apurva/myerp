"""Bill and Hold, part 3 (Sidharth, 2026-12-01, preview mockups/bill-and-hold/3-v3):
when an invoice for goods we hold for the customer is submitted, the screen
opens "Email Customer" with the invoice and a Held Stock Statement attached.
Nothing goes out until a person presses "Send"; until then the invoice shows
"Not mailed yet". What was sent is written to the invoice's activity.

The Held Stock Statement lists each lot that the customer's Bill and Hold
stock receipts brought in and still lies with us: when it came, the invoice
it was billed on, both item codes, batch, quantity and days held. Above them
"All Your Goods With Us" totals every item of theirs we hold, one line each."""

from __future__ import annotations

import html
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Min, Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from audit.models import AuditEntry
from buying.supplier_mail import _emails, _people
from core import mail, printout
from core.api import Signed
from core.models import Item, PartyContact
from posting.models import StockMove
from selling.invoices import _check, _invoice, invoice_pdf, notes_of, orders_of
from selling.models import SalesInvoice
from stock.models import CustomerStock, CustomerStockLine
from tenancy.context import tenant_atomic

ZERO = Decimal("0")
FIELD = "hold_mail"


def is_held(inv: SalesInvoice) -> bool:
    return any(n.bill_and_hold for n in notes_of(inv))


def _dmy(d) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def _qty(value: Decimal) -> str:
    """1,360 or 12.5, in the Indian style without needless decimals."""
    return printout.indian(f"{value.normalize():f}" if value else "0")


def _unit(item: Item) -> str:
    u = item.stock_unit
    return (u.short_name or u.name) if u else ""


def _ours(item: Item) -> Item | None:
    return item.bought_as.order_by("item_number").first()


def _item_text(item: Item) -> str:
    """Their item with us, then our code: "OHF Assam CTC IT-009001 (our IT-004120)"."""
    ours = _ours(item)
    return f"{item.name} {item.item_number}" + (f" (our {ours.item_number})" if ours else "")


# What this invoice put in their stock ------------------------------------------


def _receipts(inv: SalesInvoice):
    return CustomerStock.objects.filter(
        delivery_note__in=notes_of(inv), status=CustomerStock.SUBMITTED
    ).order_by("entry_date", "id")


def billed_rows(inv: SalesInvoice) -> list[dict]:
    """The invoice's goods as the customer now holds them: one row per item and batch."""
    rows: dict[tuple, dict] = {}
    lines = CustomerStockLine.objects.filter(entry__in=_receipts(inv)).select_related(
        "item__stock_unit"
    )
    for ln in lines.order_by("entry_id", "position"):
        key = (ln.item_id, ln.batch_number)
        r = rows.setdefault(
            key,
            {"item": ln.item, "batch": ln.batch_number, "qty": ZERO, "bags": 0},
        )
        r["qty"] += ln.qty
        r["bags"] += 1 if ln.package_id else ln.bags
    out = []
    for r in rows.values():
        ours = _ours(r["item"])
        out.append(
            {
                "our_item": f"{ours.name} {ours.item_number}" if ours else "",
                "their_item": f"{r['item'].name} {r['item'].item_number}",
                "batch": r["batch"],
                "qty": f"{_qty(r['qty'])} {_unit(r['item'])}",
                "bags": r["bags"],
            }
        )
    return out


# The Held Stock Statement --------------------------------------------------------


def held_lots(inv: SalesInvoice, today: date | None = None) -> list[dict]:
    """Every Bill and Hold lot of this customer still with us. What has been
    used since came out of the oldest lots first, so what is left is the newest."""
    today = today or timezone.localdate()
    lines = (
        CustomerStockLine.objects.filter(
            entry__company=inv.company,
            entry__customer=inv.customer,
            entry__kind=CustomerStock.RECEIPT,
            entry__status=CustomerStock.SUBMITTED,
            entry__delivery_note__isnull=False,
        )
        .select_related("entry__delivery_note", "item__stock_unit")
        .order_by("entry__entry_date", "entry_id", "position")
    )
    lots: dict[tuple, dict] = {}
    for ln in lines:
        key = (ln.entry_id, ln.item_id, ln.batch_id)
        lot = lots.setdefault(
            key,
            {"entry": ln.entry, "item": ln.item, "batch": ln.batch_number, "qty": ZERO},
        )
        lot["qty"] += ln.qty
    if not lots:
        return []
    left = {
        (r["item"], r["batch"]): r["q"] or ZERO
        for r in StockMove.objects.filter(
            company=inv.company,
            owner=inv.customer.party,
            item__in={k[1] for k in lots},
        )
        .values("item", "batch")
        .annotate(q=Sum("qty"))
    }
    out = []
    for key in reversed(list(lots)):
        lot = lots[key]
        spare = left.get((key[1], key[2]), ZERO)
        now = min(lot["qty"], max(spare, ZERO))
        left[(key[1], key[2])] = spare - now
        if now <= 0:
            continue
        note = lot["entry"].delivery_note
        billed = note.invoices.filter(status=SalesInvoice.SUBMITTED).first()
        out.append({**lot, "held": now, "invoice": billed.number if billed else "", "note": note})
    out.reverse()
    for lot in out:
        lot["days"] = (today - lot["entry"].entry_date).days
    return out


def totals(lots: list[dict]) -> list[dict]:
    """Per item: what is held now and since when."""
    by: dict[int, dict] = defaultdict(lambda: {"held": ZERO, "since": None})
    for lot in lots:
        t = by[lot["item"].pk]
        t["item"] = lot["item"]
        t["held"] += lot["held"]
        d = lot["entry"].entry_date
        t["since"] = min(t["since"] or d, d)
    return list(by.values())


def goods_with_us(inv: SalesInvoice, lots: list[dict]) -> list[dict]:
    """Every item of this customer in our stock at the invoice's company, one line
    each (Sidharth, 2026-12-14, mockups/held-stock-totals/2): Bill and Hold goods
    and the goods they sent us themselves, with how many lots (batches) are held,
    since when, and the quantity now."""
    moves = StockMove.objects.filter(company=inv.company, owner=inv.customer.party)
    left = {
        (r["item"], r["batch"]): r["q"]
        for r in moves.values("item", "batch").annotate(q=Sum("qty"))
        if r["q"] and r["q"] > 0
    }
    if not left:
        return []
    since: dict[tuple, date] = {}
    for r in (
        moves.filter(qty__gt=0, item__in={k[0] for k in left})
        .values("item", "batch")
        .annotate(first=Min("date"))
    ):
        since[(r["item"], r["batch"])] = r["first"]
    billed = {lot["item"].pk for lot in lots}
    items = {
        i.pk: i
        for i in Item.objects.filter(pk__in={k[0] for k in left}).select_related("stock_unit")
    }
    by: dict[int, dict] = {}
    for (item_id, batch), q in left.items():
        row = by.setdefault(
            item_id,
            {
                "item": items[item_id],
                "lots": 0,
                "since": None,
                "held": ZERO,
                "billed": item_id in billed,
            },
        )
        row["lots"] += 1
        row["held"] += q
        first = since.get((item_id, batch))
        if first and (row["since"] is None or first < row["since"]):
            row["since"] = first
    return sorted(by.values(), key=lambda r: (r["item"].name.lower(), r["item"].item_number))


def statement_sheets(inv: SalesInvoice) -> list[dict]:
    """The statement's two tables: "All Your Goods With Us" (one line per item),
    then "Lots Held" (each Bill and Hold lot still with us)."""
    lots = held_lots(inv)
    goods = goods_with_us(inv, lots)
    summary = [
        [
            _item_text(g["item"]),
            "Bill and Hold" if g["billed"] else "Sent by you",
            str(g["lots"]),
            _dmy(g["since"]),
            f"{_qty(g['held'])} {_unit(g['item'])}",
        ]
        for g in goods
    ] or [["Nothing is held for you now.", "", "", "", ""]]
    rows = [
        [
            _dmy(lot["entry"].entry_date),
            lot["entry"].number,
            lot["invoice"],
            _item_text(lot["item"]),
            lot["batch"],
            f"{_qty(lot['qty'])} {_unit(lot['item'])}",
            f"{_qty(lot['held'])} {_unit(lot['item'])}",
            str(lot["days"]),
        ]
        for lot in lots
    ]
    sheets = [
        {
            "title": "All Your Goods With Us",
            "columns": ["Item (yours, our code)", "How It Came", "Lots", "Held Since", "Held Now"],
            "rows": summary,
            "text": [2],
        }
    ]
    if rows:
        sheets.append(
            {
                "title": "Lots Held",
                "columns": [
                    "Received On",
                    "Stock Receipt",
                    "Invoice",
                    "Item (yours, our code)",
                    "Batch",
                    "Received",
                    "Held Now",
                    "Days Held",
                ],
                "rows": rows,
                "text": [4],  # batch numbers such as 1234 are not amounts
            }
        )
    return sheets


def statement_pdf(inv: SalesInvoice) -> bytes:
    from core import print_mark

    scope = (
        f"{inv.company.name} · held for {inv.customer.name} · as on {_dmy(timezone.localdate())}"
    )
    mark = print_mark.mark(print_mark.group_company())
    return printout.pdf("Held Stock Statement", scope, statement_sheets(inv), mark)


def _files(inv: SalesInvoice, which: list[str]) -> list[tuple[str, bytes, str]]:
    stem = (inv.number or "draft").replace("/", "-")
    out = []
    if "invoice" in which:
        out.append((f"{stem}.pdf", invoice_pdf(inv, ["Original for Recipient"]), "application/pdf"))
    if "statement" in which:
        out.append((f"held-stock-{stem}.pdf", statement_pdf(inv), "application/pdf"))
    return out


class StatementPdfView(APIView):
    """GET: the customer's Held Stock Statement as of today (?download=1 saves it)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "view")
        inv = _invoice(request, pk)
        response = HttpResponse(statement_pdf(inv), content_type="application/pdf")
        how = "attachment" if request.query_params.get("download") else "inline"
        stem = (inv.number or "draft").replace("/", "-")
        response["Content-Disposition"] = f'{how}; filename="held-stock-{stem}.pdf"'
        return response


# The mail -----------------------------------------------------------------------


def _contacts(inv: SalesInvoice) -> list[PartyContact]:
    return list(
        PartyContact.objects.filter(party_id=inv.customer.party_id)
        .exclude(email="")
        .order_by("-is_primary", "name")
    )


def _to(inv: SalesInvoice) -> list[dict]:
    """Those the order's mail went to, else the customer's main contact."""
    from selling.customer_mail import _to as order_to

    for o in orders_of(notes_of(inv)):
        found = order_to(o)
        if found:
            return found
    return []


def _cc(inv: SalesInvoice, user) -> list[dict]:
    out = []
    for o in orders_of(notes_of(inv)):
        man = o.salesman or o.customer.salesman
        if man and man.email:
            out.append({"name": f"{man.name} (salesman)", "email": man.email})
            break
    if user.email and user.email.lower() not in {p["email"].lower() for p in out}:
        out.append({"name": user.display_name, "email": user.email})
    return out


def _place(inv: SalesInvoice) -> str:
    return (inv.bill_from or inv.branch).name


def subject(inv: SalesInvoice) -> str:
    return f"Invoice {inv.number}: goods held at our {_place(inv)} for you"


def message(inv: SalesInvoice) -> str:
    orders = orders_of(notes_of(inv))
    asked = next((o for o in orders if o.customer_po_no), orders[0] if orders else None)
    if asked and asked.customer_po_no:
        when = asked.customer_po_date or asked.order_date
        start = f"As you asked in your order {asked.customer_po_no} dated {_dmy(when)}"
    elif asked:
        start = f"As you asked on {_dmy(asked.order_date)}"
    else:
        start = "As you asked"
    return (
        f"{start}, we have billed the goods below on our invoice {inv.number} dated "
        f"{_dmy(inv.invoice_date)} and are keeping them at our {_place(inv)} on your behalf. "
        "They are now held as your stock and will be used only for your orders."
    )


def closing(inv: SalesInvoice) -> str:
    held = totals(held_lots(inv))
    if not held:
        return "The attached statement lists each lot and how long it has been held."
    parts = [
        f"{t['item'].name} {_qty(t['held'])} {_unit(t['item'])} (oldest from {_dmy(t['since'])})"
        for t in held
    ]
    return (
        f"Your total held with us now: {'; '.join(parts)}. "
        "The attached statement lists each lot and how long it has been held."
    )


def _signature(user, inv: SalesInvoice) -> str:
    bits = [inv.company.name]
    if user.phone:
        bits.append(user.phone)
    return f"{user.display_name}\n{' · '.join(bits)}"


def _bodies(greeting: str, intro: str, rows: list[dict], end: str, signature: str):
    width = max([len(f"{r['our_item']} / {r['their_item']}") for r in rows] + [10])
    grid_text = [f"  {'Item (our code / your item with us)'.ljust(width)}  Batch  Qty  Bags"]
    for r in rows:
        grid_text.append(
            f"  {(r['our_item'] + ' / ' + r['their_item']).ljust(width)}  "
            f"{r['batch'] or '-'}  {r['qty']}  {r['bags']}"
        )
    text = (
        f"Dear {greeting},\n\n{intro}\n\n"
        + "\n".join(grid_text)
        + f"\n\n{end}\n\nRegards,\n{signature}\n"
    )
    e = html.escape
    th = 'style="background:#155c39;color:#fff;text-align:left;padding:6px 10px;font-size:13px"'
    thr = th.replace("text-align:left", "text-align:right")
    td = 'style="padding:6px 10px;border-bottom:1px solid #dfe7e2;font-size:13px"'
    tdr = td.replace('style="', 'style="text-align:right;')
    grid = (
        '<table cellspacing="0" style="border-collapse:collapse;'
        'border:1px solid #cbd2d9;margin:8px 0 14px">'
        f"<tr><th {th}>Item (our code / your item with us)</th><th {th}>Batch</th>"
        f"<th {thr}>Qty</th><th {thr}>Bags</th></tr>"
        + "".join(
            f"<tr><td {td}>{e(r['our_item'])} / <b>{e(r['their_item'])}</b></td>"
            f"<td {td}>{e(r['batch'])}</td><td {tdr}>{e(r['qty'])}</td>"
            f"<td {tdr}>{r['bags']}</td></tr>"
            for r in rows
        )
        + "</table>"
    )

    def para(t: str) -> str:
        return "".join(
            f'<p style="margin:0 0 10px">{e(p).replace(chr(10), "<br>")}</p>'
            for p in t.split("\n\n")
            if p.strip()
        )

    body = (
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#1f2933">'
        f"{para('Dear ' + greeting + ',')}{para(intro)}{grid}{para(end)}"
        f"{para('Regards,' + chr(10) + signature)}</div>"
    )
    return text, body


def mailed(inv: SalesInvoice) -> dict | None:
    """When and to whom the held-goods mail last went, from the invoice's activity."""
    entry = (
        AuditEntry.objects.filter(
            record_type="sales_invoice", record_id=inv.pk, changes__contains=[{"field": FIELD}]
        )
        .order_by("-id")
        .first()
    )
    if entry is None:
        return None
    return {"at": entry.at, "by": entry.user_name, "text": entry.changes[0]["new"]}


def _held_invoice(request, pk: int) -> SalesInvoice:
    inv = _invoice(request, pk)
    if not is_held(inv):
        raise ValidationError({"detail": "This invoice is not for goods held for the customer."})
    if inv.status != SalesInvoice.SUBMITTED:
        raise ValidationError({"detail": "Submit the invoice before mailing the customer."})
    return inv


class HeldMailView(APIView):
    """ "Email Customer" on a Bill and Hold invoice: GET the draft mail; POST
    {to, cc, subject, message, closing, attach: ["invoice", "statement"]} sends it."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, "submit")
        inv = _held_invoice(request, pk)
        contacts = _contacts(inv)
        acct = mail.account_of(inv.company)
        to = _to(inv)
        greeting = (to[0]["name"] if to else "") or inv.customer.name
        stem = (inv.number or "draft").replace("/", "-")
        orders = orders_of(notes_of(inv))
        team = _people(orders[0]) if orders else []
        return Response(
            {
                "invoice_number": inv.number,
                "party_name": inv.customer.name,
                "mail_ready": bool(acct and acct.password),
                "from": acct.address if acct else "",
                "to": to,
                "to_options": [
                    {"name": c.name, "email": c.email, "of": "Customer"} for c in contacts
                ],
                "cc": _cc(inv, request.user),
                "cc_options": [
                    {"name": u.display_name, "email": u.email, "of": "Our team"} for u in team
                ]
                + [{"name": c.name, "email": c.email, "of": "Customer"} for c in contacts],
                "greeting": greeting,
                "subject": subject(inv),
                "message": message(inv),
                "closing": closing(inv),
                "rows": billed_rows(inv),
                "signature": _signature(request.user, inv),
                "attachments": [
                    {
                        "key": "invoice",
                        "label": f"Sales Invoice {inv.number} (PDF)",
                        "file": f"{stem}.pdf",
                    },
                    {
                        "key": "statement",
                        "label": "Held Stock Statement (PDF)",
                        "file": f"held-stock-{stem}.pdf",
                    },
                ],  # fmt: skip
                "mailed": mailed(inv),
            }
        )

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, "submit")
        inv = _held_invoice(request, pk)
        data = request.data
        to = _emails(data.get("to"), "to")
        if not to:
            raise ValidationError({"to": ["Give at least one address to send to."]})
        cc = [e for e in _emails(data.get("cc"), "cc") if e not in to]
        subj = str(data.get("subject") or "").strip()[:200]
        if not subj:
            raise ValidationError({"subject": ["Give the subject."]})
        intro = str(data.get("message") or "").strip()
        end = str(data.get("closing") or "").strip()
        which = [w for w in data.get("attach") or [] if w in ("invoice", "statement")]
        names = {c.email.lower(): c.name for c in _contacts(inv)}
        greeting = names.get(to[0].lower(), inv.customer.name)
        signature = _signature(request.user, inv)
        text, body = _bodies(greeting, intro, billed_rows(inv), end, signature)
        try:
            mail.send(
                inv.company,
                to=to,
                cc=cc,
                subject=subj,
                text=text,
                html=body,
                reply_to=[request.user.email] if request.user.email else [],
                files=_files(inv, which),
            )
        except mail.NotSetUp as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        record = f'Held goods mailed: "{subj}" to {", ".join(to)}' + (
            f", copy to {', '.join(cc)}" if cc else ""
        )
        AuditEntry.objects.create(
            user=request.user,
            user_name=request.user.display_name[:150],
            company=inv.company,
            record_type="sales_invoice",
            record_id=inv.pk,
            record_name=str(inv)[:200],
            action=AuditEntry.UPDATE,
            changes=[{"field": FIELD, "label": "Mail", "old": None, "new": record}],
        )
        return Response({"sent_to": to, "cc": cc, "mailed": mailed(inv)})
