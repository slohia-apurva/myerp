"""The Journal Voucher print (Sidharth, 2026-12-25, preview
mockups/accounts-layout/7, approved): an "Entry" box (Branch, Ref No, Status)
and a "Parties In This Entry" box (each customer or supplier with its GSTIN or
PAN), then the lines (#, Ledger with its group and line note, Against, Dr,
Cr), the totals, the amount in words and the narration. An office paper only."""

from __future__ import annotations

from django.utils import timezone

from posting.journal import against_label, journal_lines, party_code
from posting.models import JournalEntry
from posting.voucher_pdf import Line, Print, voucher_pdf


def _status(e: JournalEntry) -> str:
    if e.status == JournalEntry.SUBMITTED and e.submitted_at:
        return f"Submitted {timezone.localtime(e.submitted_at):%d-%m-%Y %H:%M}"
    return e.get_status_display()


def journal_pdf(e: JournalEntry) -> bytes:
    lines = list(journal_lines(e))
    parties: list[tuple[str, str]] = []
    for ln in lines:
        ledger = ln.ledger
        if not ledger.party_side or not ledger.party_id:
            continue
        label = "Customer" if ledger.party_side == "customer" else "Supplier"
        party = ledger.party
        tax = f"GSTIN {party.gstin}" if party.gstin else (f"PAN {party.pan}" if party.pan else "")
        row = (label, " · ".join(x for x in [ledger.name, tax] if x))
        if row not in parties:
            parties.append(row)
    rows = []
    for ln in lines:
        note = " · ".join(x for x in [ln.ledger.group.name, party_code(ln.ledger), ln.note] if x)
        rows.append(Line(ln.ledger.name, note, [against_label(ln)], ln.debit, ln.credit))
    n = len(lines)
    return voucher_pdf(
        Print(
            company=e.company,
            title="JOURNAL VOUCHER",
            number=e.number,
            date=e.entry_date,
            status=e.status,
            boxes=[
                (
                    "Entry",
                    [("Branch", e.branch.name), ("Ref No", e.reference), ("Status", _status(e))],
                ),
                ("Parties In This Entry", parties or [("Parties", "None")]),
            ],
            section="LINES",
            columns=["Against"],
            widths=[0.05, 0.37, 0.28, 0.15, 0.15],
            lines=rows,
            total_label=f"{n} line{'' if n == 1 else 's'}",
            amount=e.total,
            narration=e.narration,
            made_by=e.created_by.display_name if e.created_by else "",
            numbered=True,
        )
    )
