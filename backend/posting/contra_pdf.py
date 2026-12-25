"""The Contra Voucher print (Sidharth, 2026-12-25, preview
mockups/accounts-layout/8, approved): a "Transfer" box (Mode, From, To,
Branch), a "Bank Details" box (Ref No, Bank), the ledger posting, the amount
in words and the narration. An office paper only: no party copy."""

from __future__ import annotations

from posting.contra import _plan, bank_of
from posting.models import ContraEntry
from posting.voucher_pdf import Line, Print, voucher_pdf


def _group_note(ledger) -> str:
    return " · ".join(x for x in [ledger.group.name, ledger.bank_name, ledger.bank_branch] if x)


def contra_pdf(c: ContraEntry) -> bytes:
    if c.status == ContraEntry.DRAFT:
        posted = [(g.ledger, g.debit, g.credit) for g in _plan(c)]
    else:
        posted = [(c.to_ledger, c.amount, 0), (c.from_ledger, 0, c.amount)]
    return voucher_pdf(
        Print(
            company=c.company,
            title="CONTRA VOUCHER",
            number=c.number,
            date=c.entry_date,
            status=c.status,
            boxes=[
                (
                    "Transfer",
                    [
                        ("Mode", c.get_mode_display()),
                        ("From", c.from_ledger.name),
                        ("To", c.to_ledger.name),
                        ("Branch", c.branch.name),
                    ],
                ),
                (
                    "Bank Details",
                    [
                        ("Ref No", c.reference),
                        ("Bank", bank_of(c.to_ledger) or bank_of(c.from_ledger)),
                    ],
                ),
            ],
            section="LEDGER POSTING",
            columns=[],
            widths=[0.6, 0.2, 0.2],
            lines=[Line(x.name, _group_note(x), [], dr, cr) for x, dr, cr in posted],
            total_label="Total",
            amount=c.amount,
            narration=c.narration,
            made_by=c.created_by.display_name if c.created_by else "",
        )
    )
