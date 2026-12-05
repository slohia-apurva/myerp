"""The "Customer Item Stock Report" (Sidharth, 2026-12-05, mockups/customer-stock-report).

Some items we buy and own are white-label packs for one customer
(Item.stock_report_customer); "Customer Provided" items are the customer's own
goods held with us (Item.customer). Each such customer can be mailed the stock
of all of them, daily, weekly or monthly as set on the customer: one mail for
the whole group, from one company's mailbox, with the statement as a PDF and
an Excel file. The statement is grouped by Item Group; each line is an item
and batch: Item Code, Item Name, Customer Item Code, Batch No, Qty, Unit.

The hourly `run_scheduled` calls `run`; each due report is tried once.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from django.db.models import Q, Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core import mail, print_mark, printout
from core.api import EDIT, VIEW, Signed, _check
from core.models import Company, CustomerStockReport, Item, Party, PartyItemName
from posting.models import StockMove
from tenancy.context import tenant_atomic

TITLE = "Customer Item Stock Report"
COLUMNS = ["Item Code", "Item Name", "Customer Item Code", "Batch No", "Qty", "Unit"]
PDF = "application/pdf"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def items_of(party: Party):
    """Every item marked with the customer: their white-label packs and their own goods."""
    return Item.objects.filter(
        Q(stock_report_customer=party)
        | Q(customer=party, default_request_type=Item.CUSTOMER_PROVIDED)
    )


def _qty(q: Decimal) -> str:
    text = f"{q:.6f}".rstrip("0").rstrip(".")
    return printout.indian(text)


def sheets(party: Party) -> list[dict]:
    """The statement: one table per Item Group (by name), each line an item and
    batch with stock now, in all group companies together."""
    items = {i.pk: i for i in items_of(party).select_related("item_group", "stock_unit").order_by()}
    if not items:
        return []
    codes = dict(
        PartyItemName.objects.filter(party=party, item__in=items.keys())
        .exclude(code="")
        .values_list("item_id", "code")
    )
    held = (
        StockMove.objects.filter(item__in=items.keys())
        .values("item", "batch", "batch__number")
        .annotate(q=Sum("qty"))
        .exclude(q=0)
    )
    groups: dict[str, list[tuple]] = {}
    for row in held:
        item = items[row["item"]]
        group = item.item_group.name if item.item_group else "No Item Group"
        groups.setdefault(group, []).append((item, row["batch__number"] or "", row["q"]))
    out = []
    for group in sorted(groups, key=str.lower):
        lines = sorted(groups[group], key=lambda r: (r[0].name.lower(), r[1]))
        out.append(
            {
                "title": group,
                "columns": COLUMNS,
                "rows": [
                    [
                        item.item_number,
                        item.name,
                        codes.get(item.pk, ""),
                        batch,
                        _qty(q),
                        item.stock_unit.short_name if item.stock_unit else "",
                    ]
                    for item, batch, q in lines
                ],
                "text": [0, 2, 3],
            }
        )
    return out


def _scope(party: Party, when) -> str:
    return (
        f"{printout._group_name()} · for {party.name} · as on "
        f"{timezone.localtime(when).strftime('%d %b %Y, %I:%M %p').replace(' 0', ' ')}"
    )


def files(party: Party, when=None) -> tuple[list[dict], list[tuple[str, bytes, str]]]:
    when = when or timezone.now()
    tables = sheets(party)
    stem = f"stock-statement-{printout._slug(party.name)}-{timezone.localdate(when):%d-%m-%Y}"
    scope = _scope(party, when)
    shown = tables or [{"title": "", "columns": COLUMNS, "rows": [["No stock today."]]}]
    mark = print_mark.mark(print_mark.group_company())
    return tables, [
        (f"{stem}.pdf", printout.pdf(TITLE, scope, shown, mark), PDF),
        (f"{stem}.xlsx", printout.xlsx(TITLE, scope, shown), XLSX),
    ]


def recipients(report: CustomerStockReport) -> list[str]:
    """The chosen addresses that are still on one of the party's contacts."""
    have = {
        c.email.strip().lower() for c in report.party.contacts.all() if c.email and c.email.strip()
    }
    return [e for e in report.send_to if e.strip().lower() in have]


def send(report: CustomerStockReport, now=None) -> str:
    """Mail the statement now. Returns "" when sent, or why it was not."""
    now = now or timezone.now()
    party = report.party
    to = recipients(report)
    company = report.send_from
    if not to:
        why = "no contact to send to: pick one under Send To"
    elif company is None:
        why = "no company picked under Send From"
    else:
        tables, attached = files(party, now)
        lines = sum(len(t["rows"]) for t in tables)
        items = len({r[0] for t in tables for r in t["rows"]})
        group = printout._group_name() or company.name
        text = (
            "Dear Sir/Madam,\n\n"
            f"Please find attached the stock of your items with us as on "
            f"{timezone.localtime(now):%d %b %Y, %I:%M %p}.\n\n"
            f"{items} {'item' if items == 1 else 'items'}, "
            f"{lines} {'line' if lines == 1 else 'lines'} (item and batch).\n\n"
            f"Regards,\n{group}"
        )
        subject = f"Stock statement – {party.name} – as on {timezone.localdate(now):%d %b %Y}"
        try:
            mail.send(company, to=to, subject=subject, text=text, files=attached)
            why = ""
        except mail.NotSetUp as exc:
            why = str(exc)
        except ValidationError as exc:
            detail = exc.detail.get("detail") if isinstance(exc.detail, dict) else exc.detail
            why = str(detail)
    if why:
        report.last_error = why[:300]
    else:
        report.last_sent_at, report.last_error = now, ""
    report.save(update_fields=["last_sent_at", "last_error"])
    return why


def last_due(report: CustomerStockReport, now=None) -> datetime:
    """When the latest scheduled mail fell due, at or before now (India time)."""
    now = timezone.localtime(now)
    at = now.replace(hour=report.hour, minute=0, second=0, microsecond=0)
    if report.frequency == CustomerStockReport.WEEKLY:
        at -= timedelta(days=(now.weekday() - report.weekday) % 7)
        if at > now:
            at -= timedelta(days=7)
    elif report.frequency == CustomerStockReport.MONTHLY:
        at = at.replace(day=report.month_day)
        if at > now:
            year, month = (now.year, now.month - 1) if now.month > 1 else (now.year - 1, 12)
            at = at.replace(year=year, month=month)
    elif at > now:
        at -= timedelta(days=1)
    return at


def due(report: CustomerStockReport, now=None) -> datetime | None:
    """The time of a scheduled mail not tried yet, if one fell due in the last
    day (a mail is never sent days late, say after the report is switched on)."""
    now = now or timezone.now()
    if not report.enabled:
        return None
    at = last_due(report, now)
    if now - at > timedelta(days=1):
        return None
    if report.last_due_at and report.last_due_at >= at:
        return None
    return at


def run(now=None) -> tuple[int, int]:
    """The hourly run: send every report that is due. Returns (sent, not sent)."""
    now = now or timezone.now()
    sent = missed = 0
    rows = CustomerStockReport.objects.filter(enabled=True).select_related("party", "send_from")
    for report in rows:
        at = due(report, now)
        if at is None:
            continue
        with tenant_atomic():
            report.last_due_at = at
            report.save(update_fields=["last_due_at"])
            if send(report, now):
                missed += 1
            else:
                sent += 1
    return sent, missed


# The customer's box ------------------------------------------------------------


class SettingsSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()
    frequency = serializers.ChoiceField(choices=CustomerStockReport.FREQUENCIES)
    weekday = serializers.IntegerField(min_value=0, max_value=6)
    month_day = serializers.IntegerField(min_value=1, max_value=28)
    hour = serializers.IntegerField(min_value=0, max_value=23)
    send_to = serializers.ListField(child=serializers.EmailField(), max_length=20)
    send_from = serializers.PrimaryKeyRelatedField(queryset=Company.objects.all(), allow_null=True)


def _customer(pk: int) -> Party:
    party = Party.objects.filter(pk=pk).first()
    if party is None:
        raise NotFound("No such party.")
    if not party.customer_number:
        raise ValidationError({"detail": f"{party.name} is not a customer."})
    return party


def _report(party: Party, lock: bool = False) -> CustomerStockReport:
    rows = CustomerStockReport.objects.select_related("party", "send_from")
    if lock:
        rows = rows.select_for_update(of=("self",))
    return rows.filter(party=party).first() or CustomerStockReport(party=party)


def _out(report: CustomerStockReport) -> dict:
    party = report.party
    contacts = [
        {"name": c.name, "email": c.email.strip()}
        for c in party.contacts.all()
        if c.email and c.email.strip()
    ]
    companies = [
        {"id": c.pk, "name": c.name, "mail_ready": bool((a := mail.account_of(c)) and a.password)}
        for c in Company.objects.order_by("name")
    ]
    return {
        "enabled": report.enabled,
        "frequency": report.frequency,
        "weekday": report.weekday,
        "month_day": report.month_day,
        "hour": report.hour,
        "send_to": report.send_to,
        "send_from": report.send_from_id,
        "send_from_name": report.send_from.name if report.send_from else None,
        "last_sent_at": report.last_sent_at,
        "last_error": report.last_error,
        "contacts": contacts,
        "companies": companies,
        "item_count": items_of(party).filter(is_active=True).count(),
    }


class SettingsView(APIView):
    """GET / PUT parties/<id>/stock-report/: the customer's box."""

    permission_classes = [Signed]

    def get(self, request, pk: int):
        _check(request, VIEW)
        return Response(_out(_report(_customer(pk))))

    @tenant_atomic()
    def put(self, request, pk: int):
        _check(request, EDIT)
        report = _report(_customer(pk), lock=True)
        s = SettingsSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data
        have = {c["email"].lower() for c in _out(report)["contacts"]}
        to = list(dict.fromkeys(e.strip() for e in data["send_to"]))
        stray = [e for e in to if e.lower() not in have]
        if stray:
            raise ValidationError(
                {"send_to": [f"{', '.join(stray)} is not on any of this party's contacts."]}
            )
        if data["enabled"] and not to:
            raise ValidationError({"send_to": ["Pick at least one contact to send to."]})
        if data["enabled"] and data["send_from"] is None:
            raise ValidationError({"send_from": ["Pick the company whose mailbox sends it."]})
        for field in ("enabled", "frequency", "weekday", "month_day", "hour", "send_from"):
            setattr(report, field, data[field])
        report.send_to = to
        # A change never sends at once ("Send Now" does): the first mail goes at
        # the next time set.
        report.last_due_at = last_due(report)
        report.save()
        return Response(_out(report))


class StatementView(APIView):
    """GET parties/<id>/stock-report/<pdf|xlsx>/: "Preview Report"."""

    permission_classes = [Signed]

    def get(self, request, pk: int, kind: str):
        _check(request, VIEW)
        if kind not in ("pdf", "xlsx"):
            raise NotFound("Ask for pdf or xlsx.")
        party = _customer(pk)
        _, attached = files(party)
        name, data, content = attached[0] if kind == "pdf" else attached[1]
        response = HttpResponse(data, content_type=content)
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response


class SendNowView(APIView):
    """POST parties/<id>/stock-report/send/: "Send Now", whatever the schedule."""

    permission_classes = [Signed]

    @tenant_atomic()
    def post(self, request, pk: int):
        _check(request, EDIT)
        report = _report(_customer(pk), lock=True)
        if report.pk is None:
            raise ValidationError({"detail": "Save the report's settings first."})
        why = send(report)
        if why:
            # Answered, not raised, so the reason stays saved on the report.
            return Response({**_out(report), "detail": f"Not sent: {why}."}, status=400)
        return Response(_out(report))
