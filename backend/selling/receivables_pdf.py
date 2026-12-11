"""Accounts Receivable prints (Sidharth, 2026-11-28, previews
mockups/accounts-receivable/3 and 4), in the same colour style as the
Accounts Payable prints (buying/payables_pdf.py), whose parts they use:

* the management print, landscape: the company heading, an ageing strip, one
  row per customer with its Credit Limit ("Over limit" under it in red);
  "with Bills" adds each customer's open invoices after it;
* "Outstanding Bills" for one customer, portrait, to send to them: the
  customer's box (name, address, GSTIN, code, credit limit; no "Bill To"
  label), a "Summary" box, the sentence saying who owes whom (no "In Plain
  Words" label), the open invoices with what came off each (credit notes,
  receipts), the ageing strip, "Please Pay" with the company's bank account,
  "Please Confirm", and the signature box.
"""

from __future__ import annotations

import datetime
import html

from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from buying.api import _letterhead
from buying.payables_pdf import (
    DEEP,
    GREEN,
    INK,
    LEAF,
    RED,
    _build,
    _dmy,
    _grid,
    _heading,
    _inr,
    _Kit,
    _respond,
    _strip,
    _width,
)
from core import india, payment, print_mark, printout
from core import print_sizes as S
from core.api import Signed
from core.models import Ledger, SalesPerson
from selling import receivables
from selling.api import SUBMIT, VIEW, _check, _company

BOX = "#CFE0D4"
CARD = "#F2F8F4"


def _scope(company, a: receivables.Asked) -> list[str]:
    bits = []
    if a.branch:
        b = company.branches.filter(pk=a.branch).first()
        bits.append(b.name if b else "")
    else:
        bits.append("All branches")
    if a.group:
        from core.models import LedgerGroup

        g = LedgerGroup.objects.filter(pk=a.group, company=company).first()
        bits.append(f"Group {g.name}" if g else "")
    if a.salesman:
        p = SalesPerson.objects.filter(pk=a.salesman).first()
        bits.append(f"Salesman {p.name}" if p else "")
    if a.overdue:
        bits.append("Overdue only")
    if a.over_limit:
        bits.append("Over credit limit only")
    return [x for x in bits if x]


def _bill_cells(kit: _Kit, r: dict, red_after: int = 60) -> list:
    late = r["late"]
    note = "Opening bill" if r["opening"] else (f"Your PO {r['po']}" if r["po"] else "")
    return [
        kit.cell(r["invoice_no"], note),
        kit.cell(_dmy(r["invoice_date"])),
        kit.cell(_dmy(r["due_date"])),
        kit.cell(_inr(r["amount"]), right=True),
        kit.cell(_inr(r["cn"], True), r["cn_note"], right=True),
        kit.cell(_inr(r["received"], True), r["received_note"], right=True),
        kit.cell(_inr(r["balance"]), right=True, bold=True),
        kit.p(
            f'<font color="{RED if late > red_after else INK}">{late or ""}</font>',
            size=kit.size,
            align="right",
        ),
    ]


BILL_HEADS = [
    ("Our Invoice No", False),
    ("Invoice Date", False),
    ("Due Date", False),
    ("Invoice Amount ₹", True),
    ("Credit Notes ₹", True),
    ("Received ₹", True),
    ("Balance ₹", True),
    ("Days Overdue", True),
]
SUMS = ("amount", "cn", "received", "balance")


def _subtotal(kit: _Kit, g: dict) -> list:
    return [kit.cell("Customer total", bold=True), "", "", *_sums(kit, g), ""]


def _sums(kit: _Kit, g: dict) -> list:
    return [kit.cell(_inr(g[k], k in ("cn", "received")), right=True, bold=True) for k in SUMS]


def management_pdf(company, params) -> bytes:
    """Accounts Receivable for management: ageing strip, one row per customer,
    and with ?layout=bills each customer's open invoices after it."""
    from reportlab.platypus import PageBreak, Spacer

    kit = _Kit()
    a = receivables.asked(params)
    rows, totals = receivables.customers_view(company, params, a)
    width = _width(True)
    aged = "Aged by Invoice Date" if a.by_bill else "Aged by Due Date"
    scope = _scope(company, a)
    story = [
        _heading(
            kit,
            _letterhead(company),
            "ACCOUNTS RECEIVABLE",
            [f"As on {_dmy(a.as_on)} · {aged}", " · ".join(scope)],
            width,
        ),
        Spacer(1, S.GAP),
        _strip(kit, a.labels, totals["b"], totals["due"], width, a.by_bill),
        Spacer(1, S.GAP),
    ]
    heads = [("#", False), ("Customer", False), ("Credit Limit ₹", True), ("Bills", True)]
    heads += [(f"{x} ₹", True) for x in a.labels]
    heads += [("Total Due ₹", True), ("Oldest Overdue (Days)", True)]
    body = []
    for n, r in enumerate(rows, 1):
        note = " · ".join(x for x in (r["code"], r["term"], r["salesman"]) if x)
        limit = _inr(r["limit"], True) or "—"
        over = f'<br/><font size="{S.NOTE}" color="{RED}">Over limit</font>'
        line = [
            kit.cell(str(n)),
            kit.cell(r["customer"], note),
            kit.p(
                kit.t(limit) + (over if r["over_limit"] else ""),
                size=kit.size,
                lead=kit.size * 1.25,
                align="right",
            ),
            kit.cell(str(r["bills"]), right=True),
        ]
        for i, v in enumerate(r["b"]):
            red = i >= 3 and float(v) > 0 and not a.by_bill
            line.append(
                kit.p(
                    f'<font color="{RED if red else INK}">{kit.t(_inr(v, True))}</font>',
                    size=kit.size,
                    align="right",
                )
            )
        line += [
            kit.cell(_inr(r["due"]), right=True, bold=True),
            kit.cell(str(r["oldest"] or ""), right=True),
        ]
        body.append(line)
    count = totals["customers"]
    body.append(
        [
            kit.cell(""),
            kit.cell(f"Total · {count} customer{'' if count == 1 else 's'}", bold=True),
            kit.cell(""),
            kit.cell(str(totals["bills"]), right=True, bold=True),
        ]
        + [kit.cell(_inr(v), right=True, bold=True) for v in totals["b"]]
        + [kit.cell(_inr(totals["due"]), right=True, bold=True), kit.cell("")]
    )
    fixed = [22, None, 70, 32] + [66] * 5 + [76, 66]
    rest = width - sum(w for w in fixed if w)
    story.append(_grid(kit, heads, body, [w or rest for w in fixed]))
    if params.get("layout") == "bills":
        bill_rows, _t, groups = receivables.bills_view(company, params, a)
        order = {r["id"]: n for n, r in enumerate(rows)}
        bill_rows.sort(key=lambda r: (order.get(r["customer_id"], 1e9), r["invoice_date"]))
        story += [
            PageBreak(),
            kit.p(
                f"Accounts Receivable with Bills · As on {_dmy(a.as_on)}",
                size=S.SECTION,
                bold=True,
                colour=DEEP,
            ),
            Spacer(1, S.SMALL_GAP),
        ]
        body, group_rows, sub_rows = [], [], []
        current = None
        for r in bill_rows:
            if r["customer_id"] != current:
                if current is not None:
                    body.append(_subtotal(kit, groups[current]))
                    sub_rows.append(len(body))
                current = r["customer_id"]
                bits = (r["customer"], r["code"], r["term"], r["salesman"])
                title = " · ".join(x for x in bits if x)
                body.append([kit.p(kit.t(title), size=S.TOTAL, bold=True, colour=DEEP)] + [""] * 7)
                group_rows.append(len(body))
            body.append(_bill_cells(kit, r))
        if current is not None:
            body.append(_subtotal(kit, groups[current]))
            sub_rows.append(len(body))
        widths = [width * x for x in (0.2, 0.09, 0.09, 0.13, 0.14, 0.13, 0.13, 0.09)]
        story.append(
            _grid(kit, BILL_HEADS, body, widths, groups=group_rows, subtotals=sub_rows, total=False)
        )
    footer = " · ".join(["Accounts Receivable", company.name, *scope, f"As on {_dmy(a.as_on)}"])
    return _build(
        story,
        landscape=True,
        footer_text=footer,
        mark=print_mark.mark(company),
        title="Accounts Receivable",
    )


def _customer_box(kit: _Kit, ledger: Ledger) -> list:
    """The customer's name, address, GSTIN, code and credit limit. No "Bill To"
    label over it (Sidharth, 2026-11-29)."""
    party = ledger.party if ledger.party_id else None
    out = [kit.p(f"<b>{kit.t(ledger.name)}</b>", size=S.PARAGRAPH)]
    place = None
    if party:
        place = party.addresses.filter(is_billing=True).first() or party.addresses.first()
    if place:
        lines = [x.strip() for x in place.address.split("\n") if x.strip()]
        city = place.city + (f" - {place.pincode}" if place.pincode else "")
        if city.strip(" -"):
            lines.append(city)
        state = india.STATES.get(place.state_code, "")
        lines.append(
            " - ".join(
                x for x in (f"{state} ({place.state_code})" if state else "", place.country) if x
            )
        )
        out.append(kit.p("<br/>".join(kit.t(x) for x in lines), size=S.BODY))
    facts = []
    if party:
        term = party.credit_term.name if party.credit_term_id else ""
        facts += [
            ("GSTIN", (place.gstin if place and place.gstin else party.gstin)),
            (
                "Code",
                " · ".join(
                    x for x in (party.customer_number, f"Credit Term {term}" if term else "") if x
                ),
            ),
        ]
    if ledger.credit_limit:
        facts.append(("Credit Limit", f"₹{_inr(str(ledger.credit_limit))}"))
    rows = [f'<font color="{GREEN}"><b>{k}</b></font>&nbsp;&nbsp;{kit.t(v)}' for k, v in facts if v]
    if rows:
        out.append(kit.p("<br/>".join(rows), size=S.BODY))
    return out


def _boxes(kit: _Kit, cells: list, widths: list, *, filled: bool):
    """Side-by-side boxes with a gap: mint cards, or white with a green line."""
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle

    row, ws = [], []
    for n, (c, w) in enumerate(zip(cells, widths, strict=True)):
        if n:
            row.append("")
            ws.append(10)
        row.append(c)
        ws.append(w)
    table = Table([row], colWidths=ws)
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), S.BOX_PAD),
        ("BOTTOMPADDING", (0, 0), (-1, -1), S.BOX_PAD),
    ]
    for n in range(len(cells)):
        col = n * 2
        if filled:
            style.append(("BACKGROUND", (col, 0), (col, 0), colors.HexColor(CARD)))
        else:
            style.append(("BOX", (col, 0), (col, 0), 0.8, colors.HexColor(BOX)))
        if n:
            style += [
                ("LEFTPADDING", (col - 1, 0), (col - 1, 0), 0),
                ("RIGHTPADDING", (col - 1, 0), (col - 1, 0), 0),
            ]
    table.setStyle(TableStyle(style))
    return table


def customer_pdf(company, ledger: Ledger, params) -> bytes:
    """Outstanding Bills for one customer, to send to them."""
    from decimal import Decimal

    from reportlab.lib import colors
    from reportlab.platypus import KeepTogether, Spacer, Table, TableStyle

    kit = _Kit()
    kit.size, kit.pad = S.BODY, 3
    a = receivables.asked(params)
    a.customer = ledger.pk
    a.branch = a.salesman = a.group = None
    a.overdue = a.over_limit = False
    rows, totals, _g = receivables.bills_view(company, {}, a)
    sums = receivables.customer_rows(receivables.report_bills(company, a))
    b = [receivables.money(v) for v in sums[0]["b"]] if sums else ["0.00"] * 5
    overdue = receivables.money(sums[0]["overdue"]) if sums else "0.00"
    width = _width(False)
    lh = _letterhead(company)
    story = [
        _heading(
            kit,
            lh,
            "OUTSTANDING BILLS",
            [f"As on {_dmy(a.as_on)}", f"Printed {_dmy(datetime.date.today())}"],
            width,
        ),
        Spacer(1, S.GAP),
    ]
    less = sum(Decimal(totals[k]) for k in ("cn", "received"))
    summary = [
        ("Invoices open", str(totals["bills"])),
        ("Invoice amounts", _inr(totals["amount"])),
        ("Less credit notes, receipts", _inr(f"{less:.2f}")),
        ("Of which overdue", _inr(overdue)),
    ]
    sum_rows = [
        [kit.p(kit.t(k), size=S.BODY), kit.p(kit.t(v), size=S.BODY, align="right")]
        for k, v in summary
    ]
    balance = totals["balance"]
    owes = Decimal(balance) >= 0
    side = "Dr" if owes else "Cr"
    plain = balance.lstrip("-")
    sum_rows.append(
        [
            kit.p("Balance Receivable", size=S.GRAND, bold=True, colour=DEEP),
            kit.p(
                kit.t(f"{_inr(plain)} {side}"), size=S.GRAND, bold=True, colour=DEEP, align="right"
            ),
        ]
    )
    sum_table = Table(sum_rows, colWidths=[None, 90])
    sum_table.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 1.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5),
                ("LINEABOVE", (0, -1), (-1, -1), 1.6, colors.HexColor(LEAF)),
                ("TOPPADDING", (0, -1), (-1, -1), S.HEAD_PAD),
            ]
        )
    )
    owe = (
        f"As per our books, <b>you owe us ₹{kit.t(_inr(plain))}</b> on {_dmy(a.as_on)} "
        "against the invoices below."
        if owes
        else f"As per our books, <b>we owe you ₹{kit.t(_inr(plain))}</b> on {_dmy(a.as_on)}."
    )
    story += [
        _boxes(
            kit,
            [
                _customer_box(kit, ledger),
                [kit.p("SUMMARY", size=S.BOX_LABEL, bold=True, colour=LEAF), sum_table],
            ],
            [width * 0.55 - 5, width * 0.45 - 5],
            filled=True,
        ),
        Spacer(1, S.GAP),
        # The sentence stays; its "In Plain Words" label went (Sidharth, 2026-11-29).
        kit.p(owe, size=S.PARAGRAPH),
        Spacer(1, S.GAP),
    ]
    body = [_bill_cells(kit, r, 30) for r in rows]
    n = totals["bills"]
    body.append(
        [kit.cell(f"Total · {n} open invoice{'' if n == 1 else 's'}", bold=True), "", ""]
        + _sums(kit, totals)
        + [""]
    )
    widths = [width * x for x in (0.19, 0.11, 0.11, 0.13, 0.14, 0.11, 0.12, 0.09)]
    story.append(_grid(kit, BILL_HEADS, body, widths, span=3))
    story += [
        Spacer(1, S.GAP),
        _strip(kit, a.labels, b, balance, width, a.by_bill, S.GRAND),
        Spacer(1, S.GAP),
    ]
    mail = lh.get("email") or ""
    pay = payment.details(company)
    pay_text = (
        f"Please pay the overdue <b>₹{kit.t(_inr(overdue))}</b> at the earliest, and the rest "
        "by its due date"
        if Decimal(overdue) > 0
        else "Please pay each invoice by its due date"
    )
    if pay and pay["rows"]:
        pay_text += ", to:<br/>" + " · ".join(
            f"<b>{kit.t(k)}</b> {kit.t(v)}" for k, v in pay["rows"] if v
        )
    else:
        pay_text += "."
    pay_text += (
        "<br/>Quote our invoice numbers with the payment. If you deduct TDS, please send "
        "the certificate (Form 16A)."
    )
    confirm = (
        "Please check these invoices against your books and confirm the balance of "
        f"<b>₹{kit.t(_inr(plain))} {side}</b>, or tell us what differs, within 15 days"
        + (f" to {kit.t(mail)}" if mail else "")
        + "."
    )
    blocks = []
    if owes:
        blocks.append(
            _boxes(
                kit,
                [
                    [
                        kit.p("PLEASE PAY", size=S.BOX_LABEL, bold=True, colour=LEAF),
                        kit.p(pay_text, size=S.BODY),
                    ],
                    [
                        kit.p("PLEASE CONFIRM", size=S.BOX_LABEL, bold=True, colour=LEAF),
                        kit.p(confirm, size=S.BODY),
                    ],
                ],
                [width * 0.58 - 5, width * 0.42 - 5],
                filled=False,
            )
        )
    else:
        blocks.append(
            _boxes(
                kit,
                [
                    [
                        kit.p("PLEASE CONFIRM", size=S.BOX_LABEL, bold=True, colour=LEAF),
                        kit.p(confirm, size=S.BODY),
                    ]
                ],
                [width],
                filled=False,
            )
        )
    sign = Table(
        [
            [
                "",
                [
                    kit.p(
                        kit.t(f"FOR {company.name.upper()}"),
                        size=S.BOX_LABEL,
                        bold=True,
                        colour=LEAF,
                    ),
                    Spacer(1, 30),
                    kit.p("Authorised Signatory", size=S.BODY),
                ],
            ]
        ],
        colWidths=[width * 0.62, width * 0.38],
    )
    sign.setStyle(
        TableStyle(
            [
                ("BOX", (1, 0), (1, 0), 0.8, colors.HexColor(BOX)),
                ("LEFTPADDING", (1, 0), (1, 0), 10),
                ("TOPPADDING", (1, 0), (1, 0), S.BOX_PAD),
                ("BOTTOMPADDING", (1, 0), (1, 0), S.BOX_PAD),
            ]
        )
    )
    story.append(KeepTogether([*blocks, Spacer(1, S.GAP), sign]))
    footer = f"Outstanding Bills · {ledger.name} · As on {_dmy(a.as_on)}"
    return _build(
        story,
        landscape=False,
        footer_text=footer,
        mark=print_mark.mark(company),
        title="Outstanding Bills",
    )


def customer_file(company, ledger: Ledger, params) -> tuple[str, bytes, str]:
    stem = printout._slug(f"outstanding-bills-{ledger.name}-{receivables.asked(params).as_on}")
    return f"{stem}.pdf", customer_pdf(company, ledger, params), "application/pdf"


def _customer(company, pk: int) -> Ledger:
    ledger = (
        Ledger.objects.filter(company=company, party_side="customer", pk=pk)
        .select_related("party__credit_term")
        .first()
    )
    if ledger is None:
        raise NotFound("No such customer in this company.")
    return ledger


class ReceivablesPdfView(APIView):
    """GET companies/<id>/accounts-receivable/pdf/?layout=summary|bills and the
    report's own filters (&download=1 to download)."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        company = _company(request, pk)
        params = request.query_params
        data = management_pdf(company, params)
        stem = printout._slug(f"accounts-receivable-{receivables.asked(params).as_on}")
        return _respond(data, f"{stem}.pdf", params)


class CustomerPdfView(APIView):
    """GET companies/<id>/accounts-receivable/customers/<ledger>/pdf/?as_on=&age_by="""

    permission_classes = [Signed]

    def get(self, request, pk: int, ledger: int):
        _check(request, VIEW)
        company = _company(request, pk)
        name, data, _kind = customer_file(company, _customer(company, ledger), request.query_params)
        return _respond(data, name, request.query_params)


class CustomerMailView(APIView):
    """ "Email Outstanding Statement": GET the draft (who it goes to, subject,
    message); POST {to, cc, subject, message} sends it from the company's mailbox
    with the Outstanding Bills PDF attached."""

    permission_classes = [Signed]

    def _contacts(self, ledger: Ledger):
        if not ledger.party_id:
            return []
        people = list(ledger.party.contacts.exclude(email="").order_by("-is_primary", "name"))
        # Accounts people first: a statement is for whoever pays the bills.
        return sorted(people, key=lambda c: "accounts" not in (c.kinds or []))

    def get(self, request, pk: int, ledger: int):
        from core import mail

        _check(request, SUBMIT)
        company = _company(request, pk)
        cust = _customer(company, ledger)
        a = receivables.asked(request.query_params)
        contacts = self._contacts(cust)
        acct = mail.account_of(company)
        options = [{"name": c.name, "email": c.email, "of": "Customer"} for c in contacts]
        return Response(
            {
                "supplier_name": cust.name,
                "mail_ready": bool(acct and acct.password),
                "from": acct.address if acct else "",
                "to": [{"name": c.name, "email": c.email} for c in contacts[:1]],
                "to_options": options,
                "cc": [{"name": request.user.display_name, "email": request.user.email}]
                if request.user.email
                else [],
                "cc_options": options,
                "subject": f"Outstanding bills as on {_dmy(a.as_on)}: {company.name}",
                "message": (
                    "Please find attached the list of your invoices outstanding in our books "
                    f"as on {_dmy(a.as_on)}. Kindly arrange payment of the overdue invoices, "
                    "and check the list against your books and confirm the balance, or let us "
                    "know the invoices that differ."
                ),
                "signature": f"{request.user.display_name}\n{company.name}",
                "attachment": customer_file(company, cust, request.query_params)[0],
            }
        )

    def post(self, request, pk: int, ledger: int):
        from buying.supplier_mail import _emails
        from core import mail

        _check(request, SUBMIT)
        company = _company(request, pk)
        cust = _customer(company, ledger)
        data = request.data
        to = _emails(data.get("to"), "to")
        if not to:
            raise ValidationError({"to": ["Give at least one address to send to."]})
        cc = [e for e in _emails(data.get("cc"), "cc") if e not in to]
        subject = str(data.get("subject") or "").strip()[:200]
        if not subject:
            raise ValidationError({"subject": ["Give the subject."]})
        message = str(data.get("message") or "").strip()
        names = {c.email.lower(): c.name for c in self._contacts(cust)}
        greeting = names.get(to[0].lower(), "Sir/Madam")
        signature = f"{request.user.display_name}\n{company.name}"
        text = f"Dear {greeting},\n\n{message}\n\nRegards,\n{signature}\n"
        para = '<p style="margin:0 0 10px">{}</p>'
        body = (
            '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#1f2933">'
            + "".join(
                para.format(html.escape(p).replace("\n", "<br>"))
                for p in [f"Dear {greeting},", *message.split("\n\n"), f"Regards,\n{signature}"]
                if p.strip()
            )
            + "</div>"
        )
        try:
            mail.send(
                company,
                to=to,
                cc=cc,
                subject=subject,
                text=text,
                html=body,
                reply_to=[request.user.email] if request.user.email else [],
                files=[customer_file(company, cust, data)],
            )
        except mail.NotSetUp as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        return Response({"sent_to": to, "cc": cc})
